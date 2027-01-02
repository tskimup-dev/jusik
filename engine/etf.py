"""국내 지수·업종 ETF 목록 (해외·채권·레버리지·인버스·커버드콜 제외) — 네이버 ETF 목록 한 번 조회, 무료"""
import json
import re

from data import _get

URL = "https://finance.naver.com/api/sise/etfItemList.nhn"
KIND = {1: "지수", 2: "업종"}
NO = re.compile(r"레버리지|인버스|2X|3X|선물|커버드콜|콜매도|채권|국채|혼합|금리|KOFR|CD|TDF|TRF|머니마켓|단기|미국|나스닥|S&P|다우|차이나|중국|항셍|일본|니케이|인도|베트남|유로|유럽|글로벌|선진국|신흥국|대만|아시아|월드|달러|엔화|골드|구리|은현물|금현물|원유|WTI|리츠|부동산|인프라|비트코인|버퍼|타겟|프리미엄|위클리|데일리", re.I)


def parse(raw):
    for enc in ("utf-8", "cp949"):
        try:
            js = json.loads(raw.decode(enc))
            break
        except (UnicodeDecodeError, ValueError):
            continue
    else:
        raise ValueError("ETF 목록을 읽지 못함")
    return js["result"]["etfItemList"]


def etf_list():
    """[{code, name, kind, chg(%), val(원), cap(억)}] 거래대금 큰 순"""
    out = []
    for x in parse(_get(URL).content):
        kind, name, code = KIND.get(int(x.get("etfTabCode") or 0)), str(x.get("itemname") or "").strip(), str(x.get("itemcode") or "")
        if not kind or not name or NO.search(name) or not re.fullmatch(r"\d[0-9A-Z]{5}", code):
            continue
        out.append({"code": code, "name": name, "kind": kind, "chg": float(x.get("changeRate") or 0), "val": float(x.get("amonut") or x.get("amount") or 0) * 1e6, "cap": float(x.get("marketSum") or 0)})
    return sorted(out, key=lambda x: -x["val"])


# ── 갈래 이름: 이름에 든 말로 나눔 (표시와 겹침 정리에 씀) ──
THEMES = [("코스닥150", r"코스닥\s*150"), ("코스닥", r"코스닥"), ("방산·우주", r"방산|우주|항공|K디펜스"), ("조선", r"조선|해운"), ("원자력", r"원자력|원전|SMR"), ("전력·전선", r"전력|전선|그리드"),
          ("로봇", r"로봇|휴머노이드"), ("2차전지", r"2차전지|배터리|리튬|전고체"), ("반도체", r"반도체|HBM|소부장|비메모리|메모리"), ("바이오·헬스", r"바이오|헬스|제약|의료|메디"), ("은행·증권·보험", r"은행|금융|증권|보험"),
          ("자동차", r"자동차|모빌리티|전기차|수소"), ("소프트웨어·AI", r"소프트|인터넷|게임|IT|AI|플랫폼|데이터|보안|사이버"), ("건설", r"건설"), ("철강·소재·화학", r"철강|소재|화학|정유|에너지"), ("화장품·소비", r"화장품|뷰티|소비|음식|푸드|여행|레저|유통"),
          ("엔터·미디어", r"엔터|미디어|콘텐츠|K-?POP|웹툰|드라마"), ("통신", r"통신|5G"), ("배당·주주환원", r"배당|주주|밸류업|가치|지주"), ("그룹주", r"그룹|삼성|현대차|LG|SK|한화"), ("기계·산업재", r"기계|중공업|산업재|인더스트리"),
          ("코스피200", r"(?<![0-9])200(?!\d)|KOSPI\s*200"), ("코스피·한국 전체", r"코스피|KRX\s*300|KRX300|MSCI|TOP\s*10|대형주|중형|소형|한국")]


def theme(name):
    body = name.split(" ", 1)[1] if " " in name else name
    return next((t for t, w in THEMES if re.search(w, body, re.I)), "그 밖의 업종")


RULES = {"etf_hi": {"name": "ETF 새 고점", "kind": "스윙", "why": "최근 60일 최고가를 넘음 · 거래대금 평소의 1.5배 이상 · 오늘 +1% 이상", "sell": "−7% 손절 · +14% 익절 · 길어도 5거래일"}}
LAB = {"etf_hi": "60일 새 고점+거래대금 1.5배 → 5일"}
# 시장이 나쁠 때 보는 인버스(1배)만. 2배 인버스는 예탁금·사전교육 조건이 있어 뺌
INV = {"코스피200": ("069500", "114800", "KODEX 인버스"), "코스닥150": ("229200", "251340", "KODEX 코스닥150선물인버스")}


def signals(b):
    """마지막 봉 = 오늘. 시험(etf_lab)과 같은 조건"""
    if len(b) < 71:
        return []
    x, past = b[-1], b[:-1]
    chg, avg = x["c"] / b[-2]["c"] - 1, sum(y["c"] * y["v"] for y in b[-21:-1]) / 20
    if avg <= 0 or sum(y["c"] * y["v"] for y in b[-20:]) / 20 < 1e9:
        return []
    return ["etf_hi"] if x["c"] > max(y["h"] for y in past[-60:]) and x["c"] * x["v"] / avg >= 1.5 and .01 <= chg < .29 else []


INVERSE = {"why": "코스피200이 하락 추세(20일선 아래, 20일선도 60일선 아래)이고 어젯밤 미국 S&P 500이 1% 넘게 내림", "sell": "−5% 손절 · +20% 익절 · 길어도 3거래일"}


def inverse(bars_of, C=None):
    """시장이 나쁠 때의 인버스(1배). 나쁨 = 지수 ETF가 20일선 아래이고 20일선이 60일선 아래. C = 미국 종가 {날짜: 값}
    sig = 그날 조건이 맞음(코스피200만), next = 다음 거래일에 쓸 미국 움직임(지금까지)"""
    import us
    out, C = [], C or {}
    iso = lambda d: f"{str(d)[:4]}-{str(d)[4:6]}-{str(d)[6:8]}"  # noqa: E731
    for name, (base, inv, title) in INV.items():
        b, v = bars_of.get(base) or [], [x["c"] for x in bars_of.get(inv) or []]
        c = [x["c"] for x in b]
        if len(c) < 61 or len(v) < 21:
            continue
        m20, m60 = sum(c[-20:]) / 20, sum(c[-60:]) / 60
        g = lambda z, n: round((z[-1] / z[-1 - n] - 1) * 100, 2)  # noqa: E731
        day = iso(b[-1]["d"])
        mv, nx = us.move(C, day, iso(b[-2]["d"])), us.move(C, "9999-12-31", day)
        bad = c[-1] < m20 < m60
        out.append({"k": name, "bad": bad, "under": c[-1] < m20, "r5": g(c, 5), "r20": g(c, 20), "code": inv, "n": title, "p": v[-1], "chg": g(v, 1), "i5": g(v, 5), "i20": g(v, 20), "usday": max(C) if C else None,
                    "us": None if mv is None else round(mv * 100, 2), "next": None if nx is None else round(nx * 100, 2), "sig": bool(name == "코스피200" and bad and mv is not None and mv <= -.01)})
    return out


def board(bars_of, items, day, C=None):
    """화면용 ETF 판. bars_of = {코드: 일봉}, day = 기준일. 거의 같은 ETF(상관 0.97↑)는 거래대금이 가장 큰 하나로 묶음"""
    import numpy as np
    use = []
    for it in items:
        b = bars_of.get(it["code"]) or []
        if len(b) < 21 or str(b[-1]["d"]) != str(day):
            continue
        v20 = sum(x["c"] * x["v"] for x in b[-20:]) / 20
        if v20 >= 1e9:
            use.append((v20, it, b))
    use.sort(key=lambda x: -x[0])
    days = sorted({x["d"] for _, _, b in use for x in b})[-121:]
    M = np.array([[c.get(d, np.nan) for d in days] for c in ({x["d"]: x["c"] for x in b} for _, _, b in use)], float) if use else np.zeros((0, 2))
    with np.errstate(all="ignore"):
        R = M[:, 1:] / M[:, :-1] - 1
    rep, rows = {}, []
    for a, (v20, it, b) in enumerate(use):
        if it["code"] in rep:
            continue
        rep[it["code"]], same = it["code"], []
        for q in range(a + 1, len(use)):
            o = use[q][1]
            if o["code"] in rep:
                continue
            w = np.isfinite(R[a]) & np.isfinite(R[q])
            if w.sum() >= 15 and np.corrcoef(R[a, w], R[q, w])[0, 1] >= .97:
                rep[o["code"]] = it["code"]
                same.append(o["name"])
        c = [x["c"] for x in b]
        ago = lambda n: round((c[-1] / c[-1 - n] - 1) * 100, 2) if len(c) > n else None  # noqa: E731
        v60 = sum(x["c"] * x["v"] for x in b[-60:]) / len(b[-60:])
        prev20 = sum(x["c"] * x["v"] for x in b[-21:-1]) / 20
        rows.append({"c": it["code"], "n": it["name"], "k": it["kind"], "th": theme(it["name"]), "p": c[-1], "chg": ago(1), "r5": ago(5), "r20": ago(20), "r60": ago(60), "v20": round(v20 / 1e8), "tm": round(c[-1] * b[-1]["v"] / prev20, 2) if prev20 else None,
                     "fl": round(v20 / v60, 2) if v60 and len(b) >= 60 else None, "up20": c[-1] > sum(c[-20:]) / 20, "near": round(c[-1] / max(x["h"] for x in b[-250:]) * 100, 1), "sig": signals(b), "same": same[:4], "more": len(same), "s": c[-30:]})
    return {"day": str(day), "inv": inverse(bars_of, C), "inv_rule": INVERSE, "rows": rows, "rep": {k: v for k, v in rep.items() if k != v}, "rules": RULES, "seen": len(items), "live": len(use)}


def today(day, workers=4, most=200):
    """실제 자료로 ETF 판 만들기 (거래대금 큰 순 200개의 일봉만)"""
    from concurrent.futures import ThreadPoolExecutor

    import data
    import us
    items = etf_list()[:most]

    def one(x):
        try:
            return x["code"], data.naver_daily(x["code"], 270)
        except Exception:  # noqa: BLE001
            return x["code"], []
    need = items + [{"code": k} for v in INV.values() for k in v[:2] if all(k != x["code"] for x in items)]
    with ThreadPoolExecutor(workers) as ex:
        return board(dict(ex.map(one, need)), items, day, us.closes())


def demo(day):
    """데모 화면용 가짜 ETF"""
    import random
    from datetime import date, timedelta
    g, d0, out, items = random.Random(7), date(int(str(day)[:4]), int(str(day)[4:6]), int(str(day)[6:8])), {}, []
    for i, n in enumerate(["데모 200", "데모 코스닥150", "데모 코스피", "데모 K방산", "데모 반도체", "데모 조선TOP10", "데모 원자력테마", "데모 바이오", "데모 은행", "데모 로봇", "데모 소프트웨어", "데모 전력설비", "데모 2차전지", "데모 자동차"]):
        p, b = 10000. + 3000 * i, []
        for q in range(120, -1, -1):
            r = g.gauss(.001, .012) if q else (.032 if i in (3, 10) else g.gauss(0, .01))
            o, p = p * (1 + r * .2), p * (1 + r)
            b.append({"d": (d0 - timedelta(days=q)).strftime("%Y%m%d"), "o": o, "h": max(o, p) * 1.003, "l": min(o, p) * .997, "c": round(p), "v": (1 + .8 * (q == 0)) * g.uniform(8, 12) * 1e5})
        out[f"DE{i:04d}"] = b
        items.append({"code": f"DE{i:04d}", "name": n, "kind": "지수" if i < 3 else "업종"})
    R = board(out, items, day)
    for r in R["rows"]:
        if r["c"] in ("DE0003", "DE0010"):
            r["sig"] = ["etf_hi"]
    R["inv"] = [{"k": "코스피200", "bad": True, "under": True, "r5": -2.1, "r20": -6.3, "code": "114800", "n": "데모 인버스", "p": 4200, "chg": .8, "i5": 2.0, "i20": 5.9, "us": -1.6, "next": -1.73, "usday": "2026-12-31", "sig": True}, {"k": "코스닥150", "bad": False, "under": False, "r5": 1.2, "r20": 3.3, "code": "251340", "n": "데모 코스닥150 인버스", "p": 3100, "chg": -.5, "i5": -1.3, "i20": -3.6, "us": -1.6, "next": -1.73, "usday": "2026-12-31", "sig": False}]
    return R
