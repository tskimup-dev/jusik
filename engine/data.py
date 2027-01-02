"""시세·수급 데이터 수집. 국내는 네이버 → 실패 시 야후, 미국·지수는 야후(yfinance)."""
import math
import random
import re
import time
from datetime import datetime, timedelta, timezone

import requests

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://finance.naver.com/",
}


# 연결을 다시 쓰는 세션: 종목마다 새로 접속(암호화 연결 맺기)하던 시간을 줄임. 여러 스레드가 같이 써도 됨
_S = requests.Session()
_S.headers.update(UA)
_S.mount("https://", requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0))


def _get(url):
    for k in range(3):
        try:
            r = _S.get(url, timeout=15)
            r.raise_for_status()
            return r
        except Exception:  # noqa: BLE001
            if k == 2:
                raise
            time.sleep(1.5 * (k + 1))


def naver_daily(code, count):
    r = _get(f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={count}&requestType=0")
    bars = []
    for item in re.findall(r'data="([^"]+)"', r.text):
        d, o, h, l, c, v = item.split("|")
        if float(c) > 0 and float(h) > 0:
            c_, o = float(c), float(o) or float(c)
            h_, l_ = max(float(h), o, c_), float(l)
            if l_ <= 0 or l_ > min(o, c_):  # 저가 0(거래정지일 등)·뒤집힌 값 보정
                l_ = min(o, c_)
            bars.append({"d": d, "o": o, "h": h_, "l": l_, "c": c_, "v": float(v)})
    if len(bars) < 20:
        raise ValueError("네이버 데이터 부족")
    return bars


def yahoo_daily(ticker, count):
    import yfinance as yf
    years = max(2, math.ceil(count / 250) + 1)
    df = yf.Ticker(ticker).history(period=f"{years}y", auto_adjust=True)
    if df is None or df.empty:
        raise ValueError(f"{ticker} 야후 데이터 없음")
    bars = [{"d": idx.strftime("%Y%m%d"), "o": float(r.Open), "h": float(r.High), "l": float(r.Low),
             "c": float(r.Close), "v": float(r.Volume)} for idx, r in df.iterrows() if r.Close > 0]
    return bars[-count:]


def daily(item, count):
    code, mkt = item["code"], item.get("market", "KR")
    if mkt == "KR":
        errors = []
        try:
            return naver_daily(code, count), "naver"
        except Exception as e:  # noqa: BLE001
            errors.append(f"naver: {e}")
        for suf in (".KS", ".KQ"):
            try:
                return yahoo_daily(code + suf, count), "yahoo"
            except Exception as e:  # noqa: BLE001
                errors.append(f"yahoo{suf}: {e}")
        raise RuntimeError(" / ".join(errors))
    return yahoo_daily(code.split(".")[0], count), "yahoo"


INDICES = [
    {"code": "^KS11", "name": "코스피", "market": "IDX"},
    {"code": "^KQ11", "name": "코스닥", "market": "IDX"},
    {"code": "^GSPC", "name": "S&P 500", "market": "IDX"},
    {"code": "^IXIC", "name": "나스닥", "market": "IDX"},
]


def index_daily(idx, count):
    return yahoo_daily(idx["code"], count)


def _n(v):
    """'+1,234' · '-56' · '12.3%' → 숫자 (없으면 0)"""
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(v)) or 0)
    except ValueError:
        return 0.0


def kr_trend(code, days=20):
    """투자자별 매매동향 (네이버 모바일, 최근→과거): [{d, organ, foreign, indiv, fhold, close}]"""
    js = _get(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize={int(days)}").json()
    out = []
    for x in js if isinstance(js, list) else []:
        d = str(x.get("bizdate") or "")
        if len(d) != 8:
            continue
        out.append({"d": f"{d[:4]}.{d[4:6]}.{d[6:]}", "organ": _n(x.get("organPureBuyQuant")), "foreign": _n(x.get("foreignerPureBuyQuant")),
                    "indiv": _n(x.get("individualPureBuyQuant")), "fhold": _n(x.get("foreignerHoldRatio")), "close": _n(x.get("closePrice"))})
    return out[:days]


def kr_flow(code, days=20):
    """최근 N일 [(날짜, 기관 순매매, 외국인 순매매)] 최근→과거
    18차: 예전 네이버 PC 페이지(frgn)가 GitHub에서 막혀서(빈 응답) 모바일 투자자 동향 API로 바꿈"""
    return [(t["d"], t["organ"], t["foreign"]) for t in kr_trend(code, days)]


def kr_integration(code):
    """종목 종합 정보 (네이버 모바일) — 시세 요약·밸류(PER·PBR·배당)·컨센서스·리포트·동종업계·최근 5일 수급, 짧게 줄인 모양"""
    js = _get(f"https://m.stock.naver.com/api/stock/{code}/integration").json()
    tot = [[x.get("key"), x.get("value")] for x in (js.get("totalInfos") or []) if x.get("key")]
    cs = js.get("consensusInfo") or {}
    op = cs.get("recommMean")
    try:
        x = float(op)
        op = "강력매수" if x >= 4.5 else "매수" if x >= 3.5 else "중립" if x >= 2.5 else "매도"
    except (TypeError, ValueError):
        op = op or None
    peers = [{"c": p.get("itemCode"), "n": p.get("stockName"), "chg": _n(p.get("fluctuationsRatio")),
              "cap": p.get("marketValue"), "r3m": p.get("threeMonthEarningRate")} for p in (js.get("industryCompareInfo") or [])[:6]]
    res = [{"t": r.get("tit"), "b": r.get("bnm"), "d": r.get("wdt"), "id": r.get("id")} for r in (js.get("researches") or [])[:5]]
    deal = [[str(x.get("bizdate")), _n(x.get("foreignerPureBuyQuant")), _n(x.get("organPureBuyQuant")),
             _n(x.get("individualPureBuyQuant")), _n(x.get("foreignerHoldRatio"))] for x in (js.get("dealTrendInfos") or [])[:5]]
    return {"tot": tot, "cons": {"target": _n(cs.get("priceTargetMean")) or None, "opinion": op, "date": cs.get("createDate")} if cs else None,
            "res": res, "peers": peers, "deal": deal, "ind": js.get("industryCode")}


def kr_finance(code, period="annual"):
    """재무 요약 (네이버 모바일): 열 제목(연도·분기, 추정 여부) + 주요 행(매출·영업이익·순이익·ROE·부채비율 등)"""
    js = _get(f"https://m.stock.naver.com/api/stock/{code}/finance/{period}").json()
    fi = js.get("financeInfo") or {}
    cols = [{"k": c.get("key"), "t": c.get("title"), "e": c.get("isConsensus") == "Y"} for c in fi.get("trTitleList") or []]
    rows = []
    for r in fi.get("rowList") or []:
        vals = r.get("columns") or {}
        rows.append([r.get("title"), [(vals.get(c["k"]) or {}).get("value") if isinstance(vals.get(c["k"]), dict) else vals.get(c["k"]) for c in cols]])
    cs = js.get("corporationSummary") or {}
    return {"cols": cols, "rows": rows, "summary": [v for v in (cs.get("comment1"), cs.get("comment2"), cs.get("comment3")) if v]}


def kr_stock_news(code, n=6):
    """종목 뉴스 제목·언론사·시각·링크 (본문은 안 가져옴)"""
    js = _get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize={int(n)}&page=1").json()
    out = []
    for grp in js if isinstance(js, list) else []:
        for it in grp.get("items") or []:
            url = it.get("mobileNewsUrl") or (f"https://n.news.naver.com/mnews/article/{it.get('officeId')}/{it.get('articleId')}"
                                              if it.get("officeId") and it.get("articleId") else None)
            d = re.sub(r"\D", "", str(it.get("datetime") or ""))
            out.append({"t": it.get("titleFull") or it.get("title"), "o": it.get("officeName"),
                        "dt": f"{d[:4]}-{d[4:6]}-{d[6:8]} {d[8:10]}:{d[10:12]}" if len(d) >= 12 else it.get("datetime"), "u": url})
    return out[:n]


def foreign_top(market="01", kind="buy", n=10, investor="9000"):
    """외국인(9000)·기관(1000) 순매수(또는 순매도) 상위: [(종목명, 코드, 금액 백만원)]"""
    from bs4 import BeautifulSoup
    r, last = None, None
    for base in ("sise_deal_rank.naver", "sise_deal_rank_iframe.naver"):
        try:
            r = _get(f"https://finance.naver.com/sise/{base}?sosok={market}&investor_gubun={investor}&type={kind}")
            if 'code=' in r.text:
                break
            r = None
        except Exception as e:  # noqa: BLE001
            last = e
    if r is None:
        raise last or ValueError("순매수 상위 표를 찾지 못함")
    r.encoding = "euc-kr"
    soup = BeautifulSoup(r.text, "html.parser")
    table = soup.find("table")
    heads = [th.get_text(strip=True) for th in table.find_all("th")]
    ai = next((k for k, h in enumerate(heads) if "금액" in h), None)
    out = []
    for tr in table.find_all("tr"):
        a = tr.find("a", href=re.compile(r"code=\d[0-9A-Z]{5}"))
        if not a:
            continue
        tds = tr.find_all("td")
        amt = None
        if ai is not None and ai < len(tds):
            try:
                amt = float(tds[ai].get_text(strip=True).replace(",", ""))
            except ValueError:
                pass
        out.append((a.get_text(strip=True), re.search(r"code=(\d[0-9A-Z]{5})", a["href"]).group(1), amt))
        if len(out) >= n:
            break
    return out


# ───────── 데모 데이터 (인터넷 없이 화면 확인용) ─────────
def _demo_day(k):
    """오늘에서 k 거래일 (k<=0) 떨어진 날"""
    w = datetime.now(timezone(timedelta(hours=9))).date()
    while w.weekday() > 4:
        w -= timedelta(1)
    q, r = divmod(-k, 5)
    w -= timedelta(weeks=q)
    while r:
        w -= timedelta(1)
        r -= w.weekday() < 5
    return w.strftime("%Y%m%d")


def demo_daily(seed, count, start=100.0):
    rnd = random.Random(seed)
    p, bars = start, []
    for i in range(count):
        phase = ((i + seed * 37) // 110) % 4
        drift = {0: 0.0025, 1: 0.0, 2: -0.0018, 3: 0.0008}[phase]
        o = p * (1 + rnd.gauss(0, 0.004))
        c = o * (1 + drift + rnd.gauss(0, 0.016))
        h = max(o, c) * (1 + abs(rnd.gauss(0, 0.007)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, 0.007)))
        bars.append({"d": _demo_day(i - count + 1), "o": o, "h": h, "l": l, "c": c, "v": float(rnd.randint(100000, 900000))})
        p = c
    return bars


def demo_flow(seed, days=20):
    rnd = random.Random(seed)
    return [(f"D{k}", rnd.randint(-40000, 50000), rnd.randint(-60000, 80000)) for k in range(days)]


def consensus(item):
    """증권사 컨센서스 목표주가·투자의견. 국내: 네이버(증권사 리포트 집계), 미국: 야후"""
    code, mkt = item["code"], item.get("market", "KR")
    if mkt == "KR":
        js = _get(f"https://m.stock.naver.com/api/stock/{code}/integration").json()
        tgt = op = None
        stack = [js]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                for k, v in o.items():
                    kl = k.lower()
                    if tgt is None and ("pricetargetmean" in kl or kl in ("targetprice", "goalprice")):
                        tgt = _num(v)
                    if op is None and ("recommmean" in kl or "opinion" in kl) and v not in (None, ""):
                        op = str(v)
                key = str(o.get("key", ""))
                if "목표주가" in key and tgt is None:
                    tgt = _num(o.get("value"))
                if "투자의견" in key and op is None and o.get("value"):
                    op = str(o.get("value"))
                stack.extend(o.values())
            elif isinstance(o, list):
                stack.extend(o)
        if op and re.fullmatch(r"[\d.]+", op):
            x = float(op)
            op = "강력매수" if x >= 4.5 else "매수" if x >= 3.5 else "중립" if x >= 2.5 else "매도"
        return {"target": tgt, "opinion": op} if tgt else None
    import yfinance as yf
    info = yf.Ticker(code.split(".")[0]).info
    tgt = info.get("targetMeanPrice")
    rec = {"strong_buy": "강력매수", "buy": "매수", "hold": "중립", "underperform": "비중축소", "sell": "매도"}.get(
        info.get("recommendationKey", ""), "")
    n = info.get("numberOfAnalystOpinions")
    return {"target": tgt, "opinion": f"{rec} ({n}명)" if rec and n else rec} if tgt else None


def _num(v):
    m = re.search(r"-?[\d,]*\.?\d+", str(v))
    return float(m.group(0).replace(",", "")) if m else None


def yahoo_bulk(tickers, count, chunk=80):
    """미국 종목 여러 개를 한 번에 (야후). {티커: bars}"""
    import yfinance as yf
    out = {}
    years = max(2, math.ceil(count / 250) + 1)
    for k in range(0, len(tickers), chunk):
        part = tickers[k:k + chunk]
        try:
            df = yf.download(part, period=f"{years}y", auto_adjust=True, group_by="ticker", threads=True, progress=False)
        except Exception:  # noqa: BLE001
            continue
        for t in part:
            try:
                d = df[t] if len(part) > 1 else df
                d = d.dropna()
                bars = [{"d": idx.strftime("%Y%m%d"), "o": float(r["Open"]), "h": float(r["High"]), "l": float(r["Low"]),
                         "c": float(r["Close"]), "v": float(r["Volume"])} for idx, r in d.iterrows() if r["Close"] > 0]
                if len(bars) >= 30:
                    out[t] = bars[-count:]
            except Exception:  # noqa: BLE001
                continue
        time.sleep(1)
    return out


# ───────── 공시: 미국 SEC EDGAR (무료·공식), 국내 OpenDART (무료 키 필요) ─────────
import os as _os
SEC_UA = {"User-Agent": f"jusik personal {_os.environ.get('SEC_CONTACT_EMAIL') or 'tskimup-dev@users.noreply.github.com'}",
          "Accept-Encoding": "gzip, deflate"}
_sec_map = None
RISK_FORMS = {"8-K": "주요 사건 보고", "S-1": "증권 발행 등록", "S-3": "추가 발행 등록", "424B5": "증자·채권 발행",
              "SC 13D": "5% 이상 지분 취득", "4": "내부자 거래"}


def sec_filings(ticker, n=8):
    global _sec_map
    if _sec_map is None:
        r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_UA, timeout=20)
        if r.status_code != 200:
            print(f"SEC 티커 목록 응답 {r.status_code}: {r.text[:120]!r}")
            _sec_map = {}
            raise RuntimeError(f"SEC {r.status_code}")
        _sec_map = {v["ticker"].upper(): int(v["cik_str"]) for v in r.json().values()}
    if not _sec_map:
        return None
    cik = _sec_map.get(ticker.upper().replace("-", "."), _sec_map.get(ticker.upper()))
    if not cik:
        return None
    r = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=SEC_UA, timeout=20)
    if r.status_code != 200:
        print(f"SEC 제출목록 응답 {r.status_code} ({ticker})")
        return None
    rec = r.json()["filings"]["recent"]
    rows = []
    for k in range(min(40, len(rec["form"]))):
        acc = rec["accessionNumber"][k].replace("-", "")
        rows.append({"form": rec["form"][k], "date": rec["filingDate"][k],
                     "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{rec['primaryDocument'][k]}"})
    time.sleep(0.15)
    from datetime import date, timedelta
    cut = (date.today() - timedelta(days=30)).isoformat()
    form4 = sum(1 for x in rows if x["form"] == "4" and x["date"] >= cut)
    offering = [x for x in rows if x["form"] in ("S-1", "S-3", "424B5") and x["date"] >= cut]
    return {"items": [x for x in rows if x["form"] != "4"][:n], "form4_30d": form4,
            "warn": "최근 30일 증자·발행 관련 공시" if offering else "", "src": "SEC EDGAR",
            "link": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}"}


_dart_map = None
DART_RISK = ("유상증자", "전환사채", "신주인수권", "교환사채", "감자", "관리종목", "불성실", "상장폐지", "거래정지", "횡령", "배임", "소송")


def dart_filings(code, key, n=8):
    global _dart_map
    import io
    import zipfile
    import xml.etree.ElementTree as ET
    if _dart_map is None:
        r = requests.get(f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={key}", timeout=60)
        r.raise_for_status()
        z = zipfile.ZipFile(io.BytesIO(r.content))
        root = ET.fromstring(z.read(z.namelist()[0]))
        _dart_map = {el.findtext("stock_code").strip(): el.findtext("corp_code") for el in root.iter("list")
                     if (el.findtext("stock_code") or "").strip()}
    corp = _dart_map.get(code)
    if not corp:
        return None
    from datetime import date, timedelta
    bgn = (date.today() - timedelta(days=90)).strftime("%Y%m%d")
    js = requests.get("https://opendart.fss.or.kr/api/list.json",
                      params={"crtfc_key": key, "corp_code": corp, "bgn_de": bgn, "page_count": 20}, timeout=20).json()
    rows = [{"form": x["report_nm"].strip(), "date": f"{x['rcept_dt'][:4]}-{x['rcept_dt'][4:6]}-{x['rcept_dt'][6:]}",
             "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcept_no']}"} for x in js.get("list", [])]
    risky = [x for x in rows if any(w in x["form"] for w in DART_RISK)]
    time.sleep(0.1)
    return {"items": rows[:n], "warn": ("악재성 공시: " + ", ".join(sorted({w for x in risky for w in DART_RISK if w in x['form']})))
            if risky else "", "src": "DART", "link": f"https://dart.fss.or.kr/dsab007/main.do?autoSearch=Y&textCrpNm={code}"}
