"""추가 데이터: KIND 시장경보·관리종목, 네이버 증권사 리포트, 매크로 신호등 (모두 로그인 없이)"""
import datetime as dt
import re

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
K = "https://kind.krx.co.kr/investwarn/"


def _norm(s):
    return re.sub(r"[\s()·.,\-]", "", s or "").upper()


def _rows(html):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
        cells = [c for c in cells if c]
        if cells:
            out.append(cells)
    return out


def kind_alerts(log):
    """{정규화된 종목명: {"level", "reason", "date"}} — 투자위험 > 투자경고 > 관리종목 > 투자주의"""
    S = requests.Session()
    S.headers.update(UA)
    today = dt.date.today()
    out, cnt = {}, {}
    rank = {"투자위험": 4, "투자경고": 3, "관리종목": 2, "투자주의": 1}

    def put(name, level, reason, date):
        k = _norm(name)
        if k and (k not in out or rank[level] > rank[out[k]["level"]]):
            out[k] = {"level": level, "reason": reason, "date": date}
        cnt[level] = cnt.get(level, 0) + 1
    try:
        S.get(K + "investattentwarnrisky.do", params={"method": "investattentwarnriskyMain"}, timeout=20)
        for mi, fw, level, days in (("1", "invstcautnisu_sub", "투자주의", 5), ("2", "invstwarnisu_sub", "투자경고", 60), ("3", "invstriskisu_sub", "투자위험", 60)):
            d = {"method": "investattentwarnriskySub", "currentPageSize": "3000", "pageIndex": "1", "orderMode": "4" if mi == "1" else "3",
                 "orderStat": "D", "searchCodeType": "", "searchCorpName": "", "repIsuSrtCd": "", "menuIndex": mi, "forward": fw,
                 "searchFromDate": today.isoformat(), "marketType": "",
                 "startDate": (today - dt.timedelta(days=days)).isoformat(), "endDate": today.isoformat()}
            r = S.post(K + "investattentwarnrisky.do", data=d, timeout=40,
                       headers={"Referer": K + "investattentwarnrisky.do?method=investattentwarnriskyMain", "X-Requested-With": "XMLHttpRequest"})
            for c in _rows(r.text):
                if len(c) < 3 or not c[0].isdigit():
                    continue
                dates = [x for x in c if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)]
                if not dates:
                    continue
                name = c[1]
                if level == "투자주의":  # 하루짜리 지정: 최근 2거래일 안에 지정된 것만
                    if (today - dt.date.fromisoformat(dates[0])).days > 3:
                        continue
                    reason = next((x for x in c[2:] if not re.fullmatch(r"[\d\-]+", x)), "")
                else:  # 경고·위험: 해제일이 '-'이면 아직 지정 중
                    if len(dates) >= 2 and c[-1] != "-" and dt.date.fromisoformat(dates[-1]) <= today:
                        continue
                    reason = "단기 급등 등 시장경보"
                put(name, level, reason, dates[0])
    except Exception as e:  # noqa: BLE001
        log(f"[KIND] 시장경보 실패: {e}")
    try:
        r = S.post(K + "adminissue.do", data={"method": "searchAdminIssueSub", "currentPageSize": "3000", "pageIndex": "1", "menuIndex": "1"}, timeout=40)
        for c in _rows(r.text):
            dates = [x for x in c if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)]
            if len(c) >= 2 and dates:
                put(c[0], "관리종목", c[-1], dates[0])
    except Exception as e:  # noqa: BLE001
        log(f"[KIND] 관리종목 실패: {e}")
    log(f"[KIND] 시장경보·관리종목: {cnt}")
    return out


def naver_research(codes, log, pages=4, detail_cap=150):
    """최근 증권사 종목 리포트 → {종목코드: {"items": [...], "up": n, "down": n}}"""
    S = requests.Session()
    S.headers.update(UA)
    want = set(codes)
    by = {}
    try:
        for p in range(1, pages + 1):
            lst = S.get("https://m.stock.naver.com/api/research/company", params={"page": p, "pageSize": 100}, timeout=20).json()
            if not lst:
                break
            for x in lst:
                if x.get("itemCode") in want:
                    by.setdefault(x["itemCode"], []).append(x)
    except Exception as e:  # noqa: BLE001
        log(f"[리포트] 목록 실패: {e}")
        return {}
    out, n_det = {}, 0
    for code, lst in by.items():
        items = []
        for x in sorted(lst, key=lambda x: x.get("writeDate", ""), reverse=True)[:4]:
            it = {"date": x.get("writeDate", ""), "broker": x.get("brokerName", ""), "title": x.get("title", ""), "tp": None, "dir": ""}
            if n_det < detail_cap:
                try:
                    j = S.get(f"https://m.stock.naver.com/api/research/company/{x['researchId']}", timeout=15).json()
                    rc = j.get("researchContent") or j
                    txt = re.sub(r"<[^>]+>", " ", str(rc.get("content", ""))) + " " + it["title"]
                    m = re.search(r"목표\s*주?가[^0-9]{0,25}([0-9][0-9,]{2,})\s*원?", txt)
                    if m:
                        it["tp"] = int(m.group(1).replace(",", ""))
                    if re.search(r"목표\s*주?가[^.]{0,30}(상향|올려|높)", txt) or "상향" in it["title"]:
                        it["dir"] = "상향"
                    elif re.search(r"목표\s*주?가[^.]{0,30}(하향|낮춰|내려)", txt) or "하향" in it["title"]:
                        it["dir"] = "하향"
                    it["pdf"] = rc.get("attachUrl")
                    n_det += 1
                except Exception:  # noqa: BLE001
                    pass
            items.append(it)
        out[code] = {"items": items, "n": len(lst), "up": sum(i["dir"] == "상향" for i in items),
                     "down": sum(i["dir"] == "하향" for i in items)}
    log(f"[리포트] 최근 리포트 있는 종목 {len(out)}개 (상세 {n_det}건)")
    return out


def _yf_series(sym, period="1y"):
    import yfinance as yf
    h = yf.Ticker(sym).history(period=period)["Close"].dropna()
    return [round(float(v), 3) for v in h.values]


def macro(log):
    """매크로 신호등: 물가·고용(BLS), 단기금리·10년물·VIX(야후)"""
    out = {"items": [], "score": 0}

    def add(key, name, value, state, note, good):
        out["items"].append({"key": key, "name": name, "value": value, "state": state, "note": note, "good": good})
        out["score"] += 1 if good is True else -1 if good is False else 0
    try:
        S = requests.Session()
        S.headers.update(UA)
        def bls(sid):
            j = S.get(f"https://api.bls.gov/publicAPI/v1/timeseries/data/{sid}", timeout=30).json()
            return [(d["year"], d["period"], float(d["value"])) for d in j["Results"]["series"][0]["data"]
                    if d["period"].startswith("M") and re.fullmatch(r"-?\d+(\.\d+)?", d["value"].strip())]  # 발표 안 된 달('-')은 건너뜀
        cpi = bls("CUUR0000SA0")  # 최신 순
        def yoy(k):
            prev = next((v for y, p, v in cpi if int(y) == int(cpi[k][0]) - 1 and p == cpi[k][1]), None)
            return (cpi[k][2] / prev - 1) * 100 if prev else None
        ys = [(k, yoy(k)) for k in range(len(cpi)) if yoy(k) is not None]
        k0, now = ys[0]
        before = next(v for k, v in ys if k >= k0 + 3)
        add("cpi", "미국 물가(CPI, 전년 대비)", f"{now:.1f}%", "안정되는 중" if now < before - 0.1 else "다시 오르는 중" if now > before + 0.1 else "제자리",
            f"3개월 전 {before:.1f}% → 지금 {now:.1f}% ({cpi[k0][0]}년 {int(cpi[k0][1][1:])}월 발표치)", True if now < before - 0.1 else False if now > before + 0.1 else None)
        un = bls("LNS14000000")
        u0, umin = un[0][2], min(v for _, _, v in un[:12])
        add("unemp", "미국 실업률", f"{u0:.1f}%", "고용 둔화(금리 인하 압력)" if u0 >= umin + 0.3 else "고용 탄탄",
            f"최근 1년 최저 {umin:.1f}% 대비 {u0 - umin:+.1f}%p", True if u0 >= umin + 0.3 else None)
    except Exception as e:  # noqa: BLE001
        log(f"[매크로] BLS 실패: {e}")
    try:
        irx = _yf_series("^IRX")
        if len(irx) > 70:
            d = irx[-1] - irx[-64]
            add("rate", "미국 단기금리(3개월 국채)", f"{irx[-1]:.2f}%", "내려가는 중(완화)" if d < -0.15 else "올라가는 중(긴축)" if d > 0.15 else "제자리",
                f"3개월 전보다 {d:+.2f}%p", True if d < -0.15 else False if d > 0.15 else None)
        tnx = _yf_series("^TNX")
        if len(tnx) > 70:
            d = tnx[-1] - tnx[-64]
            add("t10", "미국 10년물 금리", f"{tnx[-1]:.2f}%", "급등(주식에 부담)" if d > 0.5 else "하락(주식에 우호)" if d < -0.3 else "보통",
                f"3개월 전보다 {d:+.2f}%p", False if d > 0.5 else True if d < -0.3 else None)
        vix = _yf_series("^VIX", "6mo")
        if vix:
            v = vix[-1]
            add("vix", "공포지수(VIX)", f"{v:.1f}", "패닉 — 분할 매수 관심" if v >= 30 else "불안" if v >= 20 else "과열·안심 — 추격 주의" if v <= 13 else "보통",
                "30 이상은 공포가 극심한 구간(역발상 기회), 13 이하는 낙관이 과한 구간", True if v >= 30 else False if v <= 13 else None)
    except Exception as e:  # noqa: BLE001
        log(f"[매크로] 야후 실패: {e}")
    s = out["score"]
    out["light"] = "초록" if s >= 2 else "빨강" if s <= -2 else "노랑"
    out["summary"] = ("완화 신호가 우세 — 주식 비중을 늘리기 좋은 환경" if s >= 2 else
                      "긴축·과열 신호가 우세 — 비중을 줄이고 현금을 늘릴 때" if s <= -2 else "신호가 엇갈림 — 평소 규칙대로, 비중은 보통")
    log(f"[매크로] {out['light']} ({s:+d}) {[i['key'] for i in out['items']]}")
    return out


def demo_macro():
    return {"light": "노랑", "score": 0, "summary": "신호가 엇갈림 — 평소 규칙대로, 비중은 보통 (데모)", "items": [
        {"key": "cpi", "name": "미국 물가(CPI, 전년 대비)", "value": "2.9%", "state": "안정되는 중", "note": "데모", "good": True},
        {"key": "unemp", "name": "미국 실업률", "value": "4.1%", "state": "고용 탄탄", "note": "데모", "good": None},
        {"key": "rate", "name": "미국 단기금리(3개월 국채)", "value": "3.80%", "state": "제자리", "note": "데모", "good": None},
        {"key": "t10", "name": "미국 10년물 금리", "value": "4.40%", "state": "급등(주식에 부담)", "note": "데모", "good": False},
        {"key": "vix", "name": "공포지수(VIX)", "value": "21.6", "state": "불안", "note": "데모", "good": None}]}
