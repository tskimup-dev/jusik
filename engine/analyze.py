"""종목별 현재 상태 분석: 매수 규칙 신호, 보유 종목 매도 체크리스트, 차트용 데이터"""
from ind import find_box, pivots, regime, volume_profile
from strategies import ALL, BY_KEY

# 보유 종목 매도 체크리스트 항목 (전략별로 어떤 항목이 '내 규칙'인지)
STRAT_EXITS = {
    "turtle20": ["atr2", "ll10"], "turtle55": ["atr2", "ll20", "atr4"], "macross": ["atr2", "dead"],
    "qulla": ["sma10", "be"], "patrick": ["mystop", "mytarget", "be", "boxbrk", "fakeout"],
    "ict": ["mystop", "mytarget", "be", "sweephi"], "kang": ["sma5", "sma20", "spike"],
}


def _r(x, mkt):
    if x is None:
        return None
    return round(x, 0 if mkt == "KR" else 2)


def grade(strat, sig, B, i, n_strats, flow_cum, mkt_ok, vp):
    reasons = []
    reg = regime(B, i)
    above200 = B["sma200"][i] is not None and B["c"][i] > B["sma200"][i]
    if reg == "상승":
        reasons.append("장세 상승(돈타쿠)")
    if above200:
        reasons.append("200일선 위")
    if n_strats >= 2:
        reasons.append(f"전략 {n_strats}개 동시 신호")
    if vp and B["c"][i] > vp["poc"]:
        reasons.append("POC 위")
    if flow_cum is not None and flow_cum > 0:
        reasons.append("외국인+기관 20일 순매수")
    if mkt_ok:
        reasons.append("시장 지수 양호")
    trend = sig.get("trend", strat.trend)
    counter = (not trend) or reg == "하락" or not above200
    if counter:
        g = "C"
        reasons.append("역추세·하락장 → C급 고정(파비오)")
    else:
        g = "A" if len(reasons) >= 4 else "B" if len(reasons) >= 2 else "C"
    return g, reasons


def size(entry, stop, g, pf, mkt):
    acct = pf.get("account", {}).get("krw" if mkt == "KR" else "usd", 0) or 0
    if not acct or entry <= stop:
        return None, None
    pct = min(2.0, pf.get("risk_pct", {}).get(g, {"A": 1.0, "B": 0.7, "C": 0.5}[g]))
    risk = acct * pct / 100
    qty = int(risk // (entry - stop))
    cap = int(acct * pf.get("max_position_pct", 30) / 100 // entry)
    qty = min(qty, cap)
    return qty, round((entry - stop) * qty, 2)


def holding_check(B, h, mkt):
    i = len(B["c"]) - 1
    c, bars = B["c"], B["bars"]
    avg = h.get("avg_price")
    a = B["atr20"][i] or 0
    items = []

    def add(key, rule, hit, level=None, detail="", src=""):
        items.append({"key": key, "rule": rule, "hit": bool(hit), "level": _r(level, mkt), "detail": detail, "src": src})

    stop, tgt = h.get("stop"), h.get("target")
    if stop:
        add("mystop", "내가 정한 손절가", c[i] <= stop, stop)
    if tgt:
        add("mytarget", "내가 정한 목표가", c[i] >= tgt, tgt)
    if stop and avg and stop < avg:
        add("be", "+1R 도달 → 손절을 본전으로", c[i] >= avg + (avg - stop), avg + (avg - stop),
            "도달했다면 손절가를 매수가로 올리기", "파비오")
    if avg:
        add("atr2", "매수가 − 2ATR 손절", c[i] <= avg - 2 * a, avg - 2 * a, "", "터틀")
    if B["ll10"][i]:
        add("ll10", "10일 신저가 이탈", c[i] < B["ll10"][i], B["ll10"][i], "", "터틀 20일")
    if B["ll20"][i]:
        add("ll20", "20일 신저가 이탈", c[i] < B["ll20"][i], B["ll20"][i], "", "터틀 55일")
    # 4ATR 추적: 매수일 이후 최고 종가 (매수일 없으면 최근 60일)
    start = max(0, i - 60)
    if h.get("buy_date"):
        key = h["buy_date"].replace("-", "")
        start = next((k for k, b in enumerate(bars) if b["d"] >= key), start)
    peak = max(c[start:i + 1])
    add("atr4", "최고 종가 − 4ATR 추적청산", c[i] < peak - 4 * a, peak - 4 * a, f"기준 최고 종가 {peak:,.0f}" if mkt == "KR" else f"기준 최고 종가 {peak:,.2f}", "터틀 55일")
    for key, n, src in (("sma5", "5일선", "강창권"), ("sma10", "10일선", "쿨라매기"), ("sma20", "20일선", "강창권")):
        if B[key][i]:
            add(key, f"종가 {n} 이탈", c[i] < B[key][i], B[key][i], "", src)
    if B["sma60"][i]:
        add("dead", "20일선 < 60일선 (데드크로스)", B["sma20"][i] < B["sma60"][i], None, "", "이평 교차")
    if i >= 2:
        g2 = c[i] / c[i - 2] - 1
        add("spike", "이틀 50% 이상 급등 = 단기 고점", g2 >= 0.5, None, f"이틀 {g2 * 100:+.1f}%", "강창권")
    box = find_box(B, i)
    if box:
        add("boxbrk", "박스 하단 이탈", c[i] < box["bot"], box["bot"], "", "패트릭")
        add("fakeout", "박스 상단 가짜 돌파 (돌파 후 복귀)", c[i - 1] > box["top"] and c[i] < box["top"], box["top"], "", "패트릭")
    highs = [p for p in pivots(B, i, k=3, lookback=40) if p[2] == "H"]
    if highs:
        lv = max(highs[-3:], key=lambda p: p[1])[1]
        add("sweephi", "스윙 고점 스윕 후 되밀림", B["h"][i] > lv and c[i] < lv, lv, "", "ICT")

    mine = STRAT_EXITS.get(h.get("strategy"), [])
    for it in items:
        it["mine"] = it["key"] in mine or it["key"] in ("mystop", "mytarget")
    pnl = (c[i] / avg - 1) * 100 if avg else None
    return {"items": items, "pnl_pct": round(pnl, 2) if pnl is not None else None,
            "pnl_amt": round((c[i] - avg) * h.get("qty", 0), 2) if avg else None,
            "hits_mine": sum(1 for it in items if it["hit"] and it["mine"]),
            "hits_all": sum(1 for it in items if it["hit"]), "strategy": h.get("strategy")}


def analyze(item, B, pf, flow, mkt_ok):
    mkt = item.get("market", "KR")
    i = len(B["c"]) - 1
    c = B["c"]
    vp = volume_profile(B, i)
    flow_cum, div = None, None
    if flow:
        inst = sum(f[1] for f in flow)
        frgn = sum(f[2] for f in flow)
        flow_cum = inst + frgn
        chg20 = (c[i] / c[i - 20] - 1) * 100 if i >= 20 else 0
        if flow_cum > 0 and chg20 < -3:
            div = f"20일 {chg20:+.1f}% 하락 중 외인+기관 순매수 → 매집 가능성"
        elif flow_cum < 0 and chg20 > 3:
            div = f"20일 {chg20:+.1f}% 상승 중 외인+기관 순매도 → 분배 가능성"
    raw = [(s, s.entry(B, i)) for s in ALL]
    raw = [(s, x) for s, x in raw if x]
    sigs = []
    for s, x in raw:
        g, reasons = grade(s, x, B, i, len(raw), flow_cum, mkt_ok, vp)
        entry = c[i]
        qty, risk_amt = size(entry, x["stop"], g, pf, mkt)
        rr = round((x["target"] - entry) / (entry - x["stop"]), 1) if x["target"] else None
        sigs.append({"key": s.key, "short": s.short, "name": s.name, "note": x["note"], "grade": g, "reasons": reasons,
                     "entry": _r(entry, mkt), "stop": _r(x["stop"], mkt), "target": _r(x["target"], mkt), "rr": rr,
                     "stop_pct": round((entry - x["stop"]) / entry * 100, 2), "qty": qty, "risk_amt": risk_amt})
    sigs.sort(key=lambda s: s["grade"])
    n = 130
    lo = max(0, i + 1 - n)
    ser = lambda k: [None if v is None else round(v, 4) for v in B[k][lo:]]  # noqa: E731
    box = find_box(B, i)
    out = {
        "code": item["code"], "name": item.get("name", item["code"]), "market": mkt,
        "date": B["bars"][i]["d"], "price": _r(c[i], mkt), "chg": round((c[i] / c[i - 1] - 1) * 100, 2),
        "regime": regime(B, i), "above200": B["sma200"][i] is not None and c[i] > B["sma200"][i],
        "atr": _r(B["atr20"][i], mkt), "adr": round(B["adr20"][i] or 0, 2),
        "vp": {k: _r(v, mkt) for k, v in vp.items()} if vp else None,
        "box": {"top": _r(box["top"], mkt), "bot": _r(box["bot"], mkt)} if box else None,
        "flow": {"cum": flow_cum, "div": div, "days": [list(f) for f in flow[:10]]} if flow else None,
        "signals": sigs,
        "chart": {"d": [b["d"] for b in B["bars"][lo:]], "o": [round(b["o"], 4) for b in B["bars"][lo:]],
                  "h": ser("h"), "l": ser("l"), "c": ser("c"), "v": ser("v"),
                  "sma20": ser("sma20"), "sma60": ser("sma60"), "sma200": ser("sma200")},
    }
    # 모든 종목을 보유했다고 가정한 매도 점검 (평단 없이 판단 가능한 규칙만)
    v = holding_check(B, {}, mkt)
    w = {"sma5": 0.5, "sma10": 0.5}
    score = sum(w.get(it["key"], 1) for it in v["items"] if it["hit"])
    out["virt"] = {"items": v["items"], "score": score,
                   "level": "강한 매도" if score >= 3.5 else "매도 주의" if score >= 2 else ""}
    grades = [g["grade"] for g in sigs]
    out["buy_level"] = ("강한 매수" if "A" in grades or (grades.count("B") + grades.count("A") >= 1 and len(sigs) >= 2)
                        else "매수 신호" if sigs else "")
    if item.get("avg_price"):
        out["holding"] = {**{k: item.get(k) for k in ("qty", "avg_price", "buy_date", "stop", "target", "strategy")},
                          **holding_check(B, item, mkt)}
    return out


def strategy_catalog():
    from strategies import PRINCIPLES
    return {"strategies": [{"key": s.key, "short": s.short, "name": s.name, "rules": s.rules,
                            "videos": s.videos, "trend": s.trend} for s in ALL],
            "principles": PRINCIPLES, "exits": STRAT_EXITS, "by_key": list(BY_KEY)}
