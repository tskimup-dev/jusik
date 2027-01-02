"""
종목 발굴: 네이버 증권 메뉴(국내 실시간 랭킹·배당·외국인 보유·신규상장 / 해외 실시간·배당)를 따라
카테고리별 종목을 모읍니다. 네이버 데이터를 먼저 시도하고, 실패하면
  국내 → 시총 상위 종목의 네이버 종목 페이지에서 직접 계산, 미국 → 야후 파이낸스 스크리너(yfinance)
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


def _one(u, market):
    try:
        js = _get(u).json()
    except Exception:  # noqa: BLE001
        return []
    for lst in _walk(js):
        out = []
        for it in lst:
            code = it.get("itemCode") or it.get("symbolCode") or it.get("code")
            name = it.get("stockName") or it.get("stockNameEng") or it.get("name")
            if not code or not name:
                continue
            code = str(code)
            if market == "KR" and not re.fullmatch(r"\d[0-9A-Z]{5}", code):   # 2024년부터 새로 상장한 종목은 코드에 영문이 섞임 (예: 0091L0)
                continue
            if market == "US" and (not re.fullmatch(r"[A-Z]{1,5}", code) or "우선주" in name or "preferred" in name.lower()):
                continue
            m = it.get("fluctuationsRatio") or it.get("dividendYieldRatio") or it.get("dividendYield")
            out.append({"code": code, "name": name, "market": market, "metric": f"{m}" if m not in (None, "") else ""})
        if len(out) >= 3:
            return out
    return []


def _naver_list(urls, market, n):
    """여러 주소(예: 코스피·코스닥)를 받아 번갈아 섞음"""
    got = [(u, _one(u, market)) for u in urls]
    got = [(u, l) for u, l in got if l]
    if not got:
        return None, None
    out, seen = [], set()
    for k in range(max(len(l) for _, l in got)):
        for _, l in got:
            if k < len(l) and l[k]["code"] not in seen:
                out.append(l[k])
                seen.add(l[k]["code"])
    return out[:n], ", ".join(u.split("/api/")[-1].split("?")[0] for u, _ in got)


NAVER = {
    "kr_up": [f"https://m.stock.naver.com/api/stocks/up/{m}?page=1&pageSize=30" for m in ("KOSPI", "KOSDAQ")],
    "kr_value": [f"https://m.stock.naver.com/api/stocks/priceTop/{m}?page=1&pageSize=30" for m in ("KOSPI", "KOSDAQ")],
    "kr_div": [], "kr_foreign": [], "kr_ipo": [],  # 네이버 순위 주소 없음 → NaverScan 으로 계산
    "us_up": [f"https://api.stock.naver.com/stock/exchange/{x}/up?page=1&pageSize=30" for x in ("NASDAQ", "NYSE")],
    "us_active": [f"https://api.stock.naver.com/stock/exchange/{x}/priceTop?page=1&pageSize=30" for x in ("NASDAQ", "NYSE")],
    "us_div": [f"https://api.stock.naver.com/stock/exchange/{x}/dividend?page=1&pageSize=80" for x in ("NYSE", "NASDAQ")],
    "kr_pool": [f"https://m.stock.naver.com/api/stocks/marketValue/{m}?page=1&pageSize=100" for m in ("KOSPI", "KOSDAQ")],
}


# ───────── 국내 대체: 시가총액 상위 종목의 네이버 종목 페이지에서 직접 계산 ─────────
def _num(v):
    m = re.search(r"-?[\d,]*\.?\d+", str(v))
    return float(m.group(0).replace(",", "")) if m else None


def _integration(code):
    """네이버 모바일 종목 종합정보에서 (배당수익률, 외인소진율)"""
    div = frg = None
    try:
        js = _get(f"https://m.stock.naver.com/api/stock/{code}/integration").json()
    except Exception:  # noqa: BLE001
        return None, None
    stack = [js]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            k = str(o.get("key", "")) + str(o.get("code", ""))
            if "value" in o:
                if div is None and ("배당수익률" in k or "dividendYield" in k):
                    div = _num(o["value"])
                if frg is None and ("외인소진율" in k or "외국인소진율" in k or "foreignRate" in k):
                    frg = _num(o["value"])
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return div, frg


def _frgn_hold(code):
    """외국인·기관 매매 페이지 첫 줄의 외국인 보유율"""
    try:
        from bs4 import BeautifulSoup
        r = _get(f"https://finance.naver.com/item/frgn.naver?code={code}")
        r.encoding = "euc-kr"
        for tr in BeautifulSoup(r.text, "html.parser").select("table.type2 tr"):
            tds = [td.get_text(strip=True) for td in tr.find_all("td")]
            if len(tds) >= 9 and re.match(r"\d{4}\.\d{2}\.\d{2}", tds[0]):
                return _num(tds[8])
    except Exception:  # noqa: BLE001
        pass
    return None


class NaverScan:
    """시총 상위 풀에서 배당수익률·외국인 소진율·상장 기간을 읽어 순위를 만듦"""

    def __init__(self, pool_size=100, log=print):
        pool, _ = _naver_list(NAVER["kr_pool"], "KR", pool_size)
        if not pool:
            raise RuntimeError("시가총액 순위를 가져오지 못함")
        import time
        from data import naver_daily
        self.rows = []
        for it in pool:
            row = {**it, "div": None, "frgn": None, "days": None}
            row["div"], row["frgn"] = _integration(it["code"])
            if row["frgn"] is None:
                row["frgn"] = _frgn_hold(it["code"])
            try:
                row["days"] = len(naver_daily(it["code"], 130))
            except Exception:  # noqa: BLE001
                pass
            self.rows.append(row)
            time.sleep(0.15)
        log(f"[발굴] 국내 시총 상위 {len(self.rows)}개 점검 (배당 {sum(r['div'] is not None for r in self.rows)}, "
            f"외국인 {sum(r['frgn'] is not None for r in self.rows)}, 상장기간 {sum(r['days'] is not None for r in self.rows)})")

    def _pick(self, key, n, fmt, cond=lambda r: True, rev=True):
        rs = [r for r in self.rows if r[key] is not None and cond(r)]
        rs.sort(key=lambda r: r[key], reverse=rev)
        return [{"code": r["code"], "name": r["name"], "market": "KR", "metric": fmt(r)} for r in rs[:n]]

    def kr_div(self, n):
        return self._pick("div", n, lambda r: f"배당 {r['div']:.2f}%", lambda r: r["div"] > 0)

    def kr_foreign(self, n):
        return self._pick("frgn", n, lambda r: f"외인 {r['frgn']:.1f}%")

    def kr_ipo(self, n):
        return self._pick("days", n, lambda r: f"상장 {r['days']}거래일", lambda r: r["days"] < 120, rev=False)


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
    res, scan = {}, None
    for cat, n in sizes.items():
        if not n or cat not in CATS:
            continue
        items, src = _naver_list(NAVER.get(cat, []), "KR" if cat.startswith("kr") else "US", n)
        if items and cat.startswith("kr"):  # 발굴 목록에도 보통주만 (ETN·인버스·레버리지·우선주·스팩 제외)
            items = [x for x in items if is_common_kr(x.get("name", ""))]
        if items:
            res[cat] = items
            log(f"[발굴] {CATS[cat]}: 네이버({src}) {len(items)}개")
            continue
        try:
            if cat.startswith("kr"):
                scan = scan or NaverScan(log=log)
                items = getattr(scan, cat)(n)
                src = "네이버 종목 페이지 계산"
            else:
                items, src = yahoo(cat, n), "야후"
            if cat.startswith("kr"):
                items = [x for x in items if is_common_kr(x.get("name", ""))]
            res[cat] = items
            log(f"[발굴] {CATS[cat]}: {src} {len(items)}개")
        except Exception as e:  # noqa: BLE001
            log(f"[발굴] {CATS[cat]}: 실패 ({type(e).__name__}: {str(e)[:120]})")
    fnet = None  # 시장 전체 외국인 순매수 표는 현재 무료 출처 없음 → build.py 에서 점검 종목 기준으로 대체
    return res, fnet


# ───────── 지수 구성 종목 (코스피200·코스닥150·나스닥100·S&P500) ─────────
def _wiki_symbols(url, col_names):
    from bs4 import BeautifulSoup
    r = _get(url)
    soup = BeautifulSoup(r.text, "html.parser")
    for tb in soup.select("table.wikitable"):
        heads = [th.get_text(strip=True) for th in tb.select("tr th")]
        idx = next((k for k, h in enumerate(heads) if any(h.startswith(c) for c in col_names)), None)
        name_idx = next((k for k, h in enumerate(heads) if h in ("Security", "Company")), None)
        sec_idx = next((k for k, h in enumerate(heads) if h.startswith("GICS Sector")), None)
        sub_idx = next((k for k, h in enumerate(heads) if h.startswith("GICS Sub")), None)
        if idx is None:
            continue
        out = []
        for tr in tb.select("tr")[1:]:
            tds = tr.find_all(["td", "th"])
            if len(tds) > idx:
                sym = tds[idx].get_text(strip=True).replace(".", "-")
                nm = tds[name_idx].get_text(strip=True) if name_idx is not None and len(tds) > name_idx else sym
                sec = tds[sec_idx].get_text(strip=True) if sec_idx is not None and len(tds) > sec_idx else ""
                sub = tds[sub_idx].get_text(strip=True) if sub_idx is not None and len(tds) > sub_idx else ""
                if re.fullmatch(r"[A-Z][A-Z\-]{0,6}", sym):
                    out.append((sym, nm, sec, sub))
        if len(out) >= 90:
            return out
    return []


def index_members(cfg, log):
    """{그룹명: [종목...]} — 코스피200/코스닥150은 시가총액 상위로 근사"""
    res = {}
    if cfg.get("kospi200", True):
        lst = []
        for pg in (1, 2):
            lst += _one(f"https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page={pg}&pageSize=100", "KR")
        res["코스피200"] = lst[:200]
    if cfg.get("kosdaq150", True):
        lst = []
        for pg in (1, 2):
            lst += _one(f"https://m.stock.naver.com/api/stocks/marketValue/KOSDAQ?page={pg}&pageSize=100", "KR")
        res["코스닥150"] = lst[:150]
    for key, url, cols, fb in (("nasdaq100", "https://en.wikipedia.org/wiki/Nasdaq-100", ("Ticker", "Symbol"), ("NASDAQ", 100)),
                               ("sp500", "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", ("Symbol", "Ticker"), ("NYSE", 400))):
        if not cfg.get(key, True):
            continue
        label = "나스닥100" if key == "nasdaq100" else "S&P500"
        try:
            syms = _wiki_symbols(url, cols)
            res[label] = [{"code": c, "name": n, "market": "US", "metric": "", "sector": GICS_KO.get(sc, sc), "industry": sb}
                          for c, n, sc, sb in syms]
            src = "위키백과"
        except Exception:  # noqa: BLE001
            syms = []
        if not syms:  # 대체: 네이버 해외 시가총액 순위
            ex, n = fb
            lst = []
            for pg in range(1, n // 100 + 1):
                lst += _one(f"https://api.stock.naver.com/stock/exchange/{ex}/marketValue?page={pg}&pageSize=100", "US")
            res[label] = lst[:n]
            src = "네이버 시총순위(근사)"
        log(f"[지수] {label}: {src} {len(res[label])}개")
    for k in ("코스피200", "코스닥150"):
        if k in res:
            log(f"[지수] {k}: 네이버 시총 상위(근사) {len(res[k])}개")
    # 국내 전체 훑기: 코스피·코스닥 보통주 전부 (ETF·ETN·스팩·우선주 제외) — 신호 난 종목만 사이트에 남김
    if cfg.get("kr_all", True):
        for mk, label, pages in (("KOSPI", "코스피 전체", 15), ("KOSDAQ", "코스닥 전체", 25)):
            lst = []
            for pg in range(1, pages + 1):
                got = _one(f"https://m.stock.naver.com/api/stocks/marketValue/{mk}?page={pg}&pageSize=100", "KR")
                if not got:
                    break
                lst += got
            lst = [x for x in lst if is_common_kr(x["name"])]
            res[label] = lst
            log(f"[전체] {label}: 보통주 {len(lst)}개")
    # 미국 중형주: S&P 400 (대형주 S&P500·나스닥100과 함께)
    if cfg.get("sp400", True):
        try:
            syms = _wiki_symbols("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies", ("Symbol", "Ticker"))
            res["S&P400"] = [{"code": c, "name": n, "market": "US", "metric": "", "sector": GICS_KO.get(sc, sc), "industry": sb}
                             for c, n, sc, sb in syms]
        except Exception as e:  # noqa: BLE001
            log(f"[지수] S&P400 실패: {e}")
        log(f"[지수] S&P400: 위키백과 {len(res.get('S&P400', []))}개")
    return res


SCAN_GROUPS = ("코스피 전체", "코스닥 전체", "S&P400")  # 훑기만 하고 신호가 있을 때만 남기는 그룹
_NOT_COMMON = ("ETF", "ETN", "KODEX", "TIGER", "ACE ", "SOL ", "RISE ", "KBSTAR", "HANARO", "ARIRANG", "PLUS ", "KIWOOM", "스팩", "기업인수목적",
               "인버스", "레버리지", "2X", "3X", "선물", "(H)", "TRUE ", "QV ", "신한 ", "미래에셋 ", "한투 ", "삼성 인버스", "KB ", "N2 ", "대신 ", "메리츠 ", "하나 ", "키움 ", "NH ")


def is_common_kr(name):
    """보통주만: 우선주(…우, …우B, …(전환)), 스팩, ETF·ETN 제외"""
    n = name.strip()
    if any(w in n.upper() for w in _NOT_COMMON) or "스팩" in n:
        return False
    if n.endswith("대우"):
        return True
    return not re.search(r"(\d?우[A-Z]?|\(전환\))$", n)


GICS_KO = {"Information Technology": "정보기술", "Health Care": "헬스케어", "Financials": "금융",
           "Consumer Discretionary": "경기소비재", "Communication Services": "커뮤니케이션", "Industrials": "산업재",
           "Consumer Staples": "필수소비재", "Energy": "에너지", "Utilities": "유틸리티", "Real Estate": "부동산",
           "Materials": "소재"}


YF_SECTOR_KO = {"Technology": "정보기술", "Healthcare": "헬스케어", "Financial Services": "금융",
                "Consumer Cyclical": "경기소비재", "Consumer Defensive": "필수소비재", "Industrials": "산업재",
                "Basic Materials": "소재", "Energy": "에너지", "Utilities": "유틸리티",
                "Communication Services": "커뮤니케이션", "Real Estate": "부동산"}


TODAY_CHG = {}  # 업종 API에서 함께 받은 오늘 등락률 {종목코드: (업종, 등락률%)}


def leaders_today(min_pct=5.0, min_n=3):
    """오늘 업종 대장: 같은 업종에서 +min_pct% 이상 오른 종목이 min_n개 이상이면 그중 1등 → {코드: (개수, 업종)}"""
    by = {}
    for code, (sec, chg) in TODAY_CHG.items():
        if chg is not None and chg >= min_pct:
            by.setdefault(sec, []).append((chg, code))
    out = {}
    for sec, lst in by.items():
        if len(lst) >= min_n:
            lst.sort(reverse=True)
            out[lst[0][1]] = (len(lst), sec)
    return out


def _kr_sectors_mobile(log):
    """m.stock 업종 API: 업종 목록 → 업종별 종목"""
    js = _get("https://m.stock.naver.com/api/stocks/industry?page=1&pageSize=100").json()
    groups = {}
    for lst in _walk(js):
        for g in lst:
            no = g.get("no") or g.get("industryCode") or g.get("groupNo") or g.get("code")
            nm = g.get("name") or g.get("industryName") or g.get("groupName")
            if no and nm and not str(no).isalpha():
                groups[str(no)] = nm
    if not groups:
        log(f"[섹터] 모바일 업종 목록 비어 있음: {str(js)[:200]}")
    out = {}
    import time as _t
    for no, nm in groups.items():
        try:
            for page in range(1, 6):        # 한 번에 100개까지만 줘서, 큰 업종은 다음 쪽도 받음
                j = _get(f"https://m.stock.naver.com/api/stocks/industry/{no}?page={page}&pageSize=100").json()
                new = 0
                for lst in _walk(j):
                    for x in lst:
                        code = x.get("itemCode") or x.get("reutersCode") or x.get("code")
                        if code and re.fullmatch(r"\d[0-9A-Z]{5}", str(code)) and str(code) not in out:
                            new += 1
                            out[str(code)] = nm
                            try:
                                TODAY_CHG[str(code)] = (nm, float(str(x.get("fluctuationsRatio")).replace(",", "")))
                            except (TypeError, ValueError):
                                pass
                if new < 90:
                    break
        except Exception:  # noqa: BLE001
            pass
        _t.sleep(0.05)
    log(f"[섹터] 네이버 모바일 업종 {len(groups)}개, 종목 {len(out)}개 매핑")
    return out


def _kr_sectors_yahoo(codes, log):
    """야후 종목 정보의 섹터(영문 → 한글)"""
    import yfinance as yf
    from concurrent.futures import ThreadPoolExecutor

    def one(code):
        for suf in (".KS", ".KQ"):
            try:
                inf = yf.Ticker(code + suf).info or {}
                if inf.get("sector"):
                    return code, YF_SECTOR_KO.get(inf["sector"], inf["sector"]), inf.get("industry", "")
            except Exception:  # noqa: BLE001
                pass
        return code, None, ""
    out = {}
    with ThreadPoolExecutor(8) as ex:
        for code, sc, ind in ex.map(one, codes):
            if sc:
                out[code] = (sc, ind)
    log(f"[섹터] 야후 섹터 {len(out)}/{len(codes)}개 매핑")
    return out


def kr_sectors(log, codes=()):
    """국내 업종 → {종목코드: (업종명, 세부)}. 네이버 모바일 API → 야후 섹터 순으로 시도"""
    out = {}
    try:
        out = {k: (v, "") for k, v in _kr_sectors_mobile(log).items()}
    except Exception as e:  # noqa: BLE001
        log(f"[섹터] 네이버 업종 실패: {e}")
    rest = [c for c in codes if c not in out]
    if rest and len(out) < len(codes) * 0.5:
        try:
            out.update(_kr_sectors_yahoo(rest, log))
        except Exception as e:  # noqa: BLE001
            log(f"[섹터] 야후 섹터 실패: {e}")
    return out
