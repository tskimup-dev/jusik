"""
종목 발굴: 네이버 증권 메뉴(국내 실시간 랭킹·배당·외국인 보유·신규상장 / 해외 실시간·배당)를 따라
카테고리별 종목을 모읍니다. 네이버 데이터를 먼저 시도하고, 실패하면
  국내 → 한국거래소(KRX) 데이터(pykrx), 미국 → 야후 파이낸스 스크리너(yfinance)
로 같은 정보를 대신 가져옵니다. 로그에는 어느 출처를 썼는지와 개수만 남깁니다.
"""
import re
from datetime import datetime, timedelta

from data import _get

CATS = {
    "kr_up": "국내 실시간 상승률", "kr_value": "국내 거래대금 상위", "kr_div": "국내 배당",
    "kr_foreign": "국내 외국인 보유", "kr_ipo": "국내 신규상장",
    "us_up": "미국 실시간 상승률", "us_active": "미국 거래 활발", "us_div": "미국 배당",
}


# ───────── 네이버 (응답 구조를 모르므로 종목코드가 든 목록을 찾아 읽음) ─────────
def _walk(obj):
    if isinstance(obj, list) and obj and isinstance(obj[0], dict):
        yield obj
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _naver_list(urls, market, n):
    for u in urls:
        try:
            js = _get(u).json()
        except Exception:  # noqa: BLE001
            continue
        for lst in _walk(js):
            out = []
            for it in lst:
                code = it.get("itemCode") or it.get("symbolCode") or it.get("code")
                name = it.get("stockName") or it.get("stockNameEng") or it.get("name")
                if not code or not name:
                    continue
                if market == "KR" and not re.fullmatch(r"\d{6}", str(code)):
                    continue
                metric = it.get("fluctuationsRatio") or it.get("dividendYieldRatio") or it.get("foreignRate")
                out.append({"code": str(code), "name": name, "market": market,
                            "metric": f"{metric}" if metric not in (None, "") else ""})
            if len(out) >= 3:
                return out[:n], u.split("/api/")[-1].split("?")[0]
    return None, None


NAVER = {
    "kr_up": [f"https://m.stock.naver.com/api/stocks/up/{m}?page=1&pageSize=30" for m in ("KOSPI", "KOSDAQ")],
    "kr_value": [f"https://m.stock.naver.com/api/stocks/priceTop/{m}?page=1&pageSize=30" for m in ("KOSPI", "KOSDAQ")],
    "kr_div": ["https://m.stock.naver.com/api/stocks/dividend/KOSPI?page=1&pageSize=30"],
    "kr_foreign": ["https://m.stock.naver.com/api/stocks/foreignHold/KOSPI?page=1&pageSize=30"],
    "kr_ipo": ["https://m.stock.naver.com/api/stocks/newListing?page=1&pageSize=30"],
    "us_up": [f"https://api.stock.naver.com/stock/exchange/{x}/up?page=1&pageSize=30" for x in ("NASDAQ", "NYSE")],
    "us_active": [f"https://api.stock.naver.com/stock/exchange/{x}/priceTop?page=1&pageSize=30" for x in ("NASDAQ", "NYSE")],
    "us_div": [f"https://api.stock.naver.com/stock/exchange/{x}/dividend?page=1&pageSize=30" for x in ("NYSE", "NASDAQ")],
}


# ───────── 국내 대체: 한국거래소 (pykrx) ─────────
class KRX:
    def __init__(self):
        from pykrx import stock
        self.s = stock
        self.day = stock.get_nearest_business_day_in_a_week()
        self._cap = None

    def name(self, t):
        try:
            return self.s.get_market_ticker_name(t)
        except Exception:  # noqa: BLE001
            return t

    def cap(self):
        if self._cap is None:
            self._cap = self.s.get_market_cap(self.day, market="ALL")
        return self._cap

    def rows(self, df, n, metric):
        return [{"code": t, "name": self.name(t), "market": "KR", "metric": metric(r)} for t, r in df.head(n).iterrows()]

    def kr_up(self, n):
        df = self.s.get_market_ohlcv(self.day, market="ALL")
        df = df[df["거래대금"] >= 10_000_000_000].sort_values("등락률", ascending=False)  # 거래대금 100억 이상만
        return self.rows(df, n, lambda r: f"{r['등락률']:+.2f}%")

    def kr_value(self, n):
        df = self.s.get_market_ohlcv(self.day, market="ALL").sort_values("거래대금", ascending=False)
        return self.rows(df, n, lambda r: f"{r['거래대금'] / 1e8:,.0f}억")

    def kr_div(self, n):
        f = self.s.get_market_fundamental(self.day, market="ALL")
        big = self.cap()
        f = f.join(big[["시가총액"]], how="inner")
        f = f[(f["시가총액"] >= 1_000_000_000_000) & (f["DIV"] > 0)].sort_values("DIV", ascending=False)  # 시총 1조 이상
        return self.rows(f, n, lambda r: f"배당 {r['DIV']:.2f}%")

    def kr_foreign(self, n):
        out = []
        for m in ("KOSPI", "KOSDAQ"):
            df = self.s.get_exhaustion_rates_of_foreign_investment(self.day, market=m)
            out.append(df)
        import pandas as pd
        df = pd.concat(out).join(self.cap()[["시가총액"]], how="inner")
        df = df[df["시가총액"] >= 1_000_000_000_000].sort_values("지분율", ascending=False)
        return self.rows(df, n, lambda r: f"외인 {r['지분율']:.1f}%")

    def kr_ipo(self, n):
        old_day = (datetime.strptime(self.day, "%Y%m%d") - timedelta(days=120)).strftime("%Y%m%d")
        old_day = self.s.get_nearest_business_day_in_a_week(old_day)
        new = set(self.s.get_market_ticker_list(self.day, market="ALL")) - set(
            self.s.get_market_ticker_list(old_day, market="ALL"))
        cap = self.cap()
        df = cap[cap.index.isin(new)].sort_values("시가총액", ascending=False)
        return self.rows(df, n, lambda r: "최근 4개월 상장")

    def foreign_net(self, n=10):
        """외국인 당일 순매수·순매도 상위 (금액 백만원)"""
        res = {}
        for m, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
            df = self.s.get_market_net_purchases_of_equities(self.day, self.day, m, "외국인")
            df = df.sort_values("순매수거래대금", ascending=False)
            buy = [(r["종목명"], t, r["순매수거래대금"] / 1e6) for t, r in df.head(n).iterrows()]
            sell = [(r["종목명"], t, -r["순매수거래대금"] / 1e6) for t, r in df.tail(5)[::-1].iterrows()]
            res[label] = {"buy": buy, "sell": sell}
        return res


# ───────── 미국 대체: 야후 파이낸스 스크리너 ─────────
US_DIV_DEFAULT = [("KO", "코카콜라"), ("PEP", "펩시코"), ("JNJ", "존슨앤존슨"), ("PG", "P&G"), ("XOM", "엑슨모빌"),
                  ("CVX", "셰브론"), ("ABBV", "애브비"), ("VZ", "버라이즌"), ("O", "리얼티인컴"), ("SCHD", "SCHD ETF")]


def yahoo(cat, n):
    import yfinance as yf
    if cat == "us_div":
        try:
            from yfinance import EquityQuery
            q = EquityQuery("and", [EquityQuery("eq", ["region", "us"]),
                                    EquityQuery("gt", ["intradaymarketcap", 50_000_000_000]),
                                    EquityQuery("gt", ["forward_dividend_yield", 3])])
            r = yf.screen(q, sortField="forward_dividend_yield", sortAsc=False, size=n)
        except Exception:  # noqa: BLE001
            return [{"code": c, "name": nm, "market": "US", "metric": "기본 배당주"} for c, nm in US_DIV_DEFAULT[:n]]
    else:
        r = yf.screen("day_gainers" if cat == "us_up" else "most_actives", count=n)
    out = []
    for q in (r or {}).get("quotes", [])[:n]:
        sym = q.get("symbol")
        if not sym or "." in sym:
            continue
        m = q.get("regularMarketChangePercent")
        dy = q.get("dividendYield") or q.get("trailingAnnualDividendYield")
        metric = f"배당 {dy:.2f}%" if cat == "us_div" and dy else (f"{m:+.2f}%" if m is not None else "")
        out.append({"code": sym, "name": q.get("shortName") or sym, "market": "US", "metric": metric})
    return out


def collect(sizes, log):
    """sizes: {카테고리: 개수}. 반환: ({카테고리: [종목...]}, 외국인 순매수 표 또는 None)"""
    res, krx = {}, None
    for cat, n in sizes.items():
        if not n or cat not in CATS:
            continue
        items, src = _naver_list(NAVER.get(cat, []), "KR" if cat.startswith("kr") else "US", n)
        if items:
            res[cat] = items
            log(f"[발굴] {CATS[cat]}: 네이버({src}) {len(items)}개")
            continue
        try:
            if cat.startswith("kr"):
                krx = krx or KRX()
                items = getattr(krx, cat)(n)
                src = "KRX"
            else:
                items, src = yahoo(cat, n), "야후"
            res[cat] = items
            log(f"[발굴] {CATS[cat]}: {src} {len(items)}개")
        except Exception as e:  # noqa: BLE001
            log(f"[발굴] {CATS[cat]}: 실패 ({type(e).__name__}: {str(e)[:120]})")
    fnet = None
    try:
        krx = krx or KRX()
        fnet = krx.foreign_net()
        log("[발굴] 외국인 순매수 표: KRX")
    except Exception as e:  # noqa: BLE001
        log(f"[발굴] 외국인 순매수 표: 실패 ({type(e).__name__})")
    return res, fnet
