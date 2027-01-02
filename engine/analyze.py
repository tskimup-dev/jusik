"""종목별 현재 상태 분석: 매수 규칙 신호, 보유 종목 매도 체크리스트, 차트용 데이터"""
from ind import find_box, pivots, regime, volume_profile
from strategies import ALL, BY_KEY, PRINCIPLES, confirm, facts, plan

# 보유 종목 매도 점검에서 '내 규칙'으로 볼 항목
STRAT_EXITS = {"close_ab": ["dd10"], "mover10": ["dd10"], "friday": [], "highsec": ["dd10"], "ob": ["be", "ll10"], "bnf": []}


def _r(x, mkt):
    if x is None:
        return None
    return round(x, 0 if mkt == "KR" else 2)


def context(B, i, flow_cum, mkt_ok, vp):
    """함께 보면 좋은 참고 사실 (등급이나 추천 순서에는 쓰지 않음 — 시험으로 확인되지 않아서)"""
    out = []
    if regime(B, i) == "상승":
        out.append("이 종목은 오르는 흐름")
    if B["sma200"][i] is not None and B["c"][i] > B["sma200"][i]:
        out.append("200일선 위")
    if flow_cum is not None and flow_cum > 0:
        out.append("외국인+기관 20일 순매수")
    if not mkt_ok:
        out.append("시장 지수는 약한 편")
    return out


def size(entry, stop, g, pf, mkt):
    acct = pf.get("account", {}).get("krw" if mkt == "KR" else "usd", 0) or 0
    if not acct or entry <= stop:
        return None, None
    pct = min(2.0, pf.get("risk_pct", {}).get(g, {"A": 1.0, "B": 0.7, "C": 0.5}[g]))
    risk = acct * pct / 100
    qty = int(risk // (entry - stop))
    cap = int(acct * pf.get("max_position_pct", 30) / 100 // entry)
    amt = (pf.get("max_position_amt") or {}).get("krw" if mkt == "KR" else "usd")
    if amt:  # 종목당 최대 금액 (기본 500만원 / $3,500)
        cap = min(cap, int(amt // entry))
    qty = min(qty, cap)
    if qty == 0 and amt and entry > amt:  # 한 주가 한도보다 비싸도 신호는 보여주고 1주 기준으로 안내
        return -1, round(entry - stop, 2)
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

    # 고점 대비 10% 하락 (이종호)
    hi20 = max(B["h"][max(0, i - 19):i + 1])
    add("dd10", "최근 고점 대비 −10% (주도주라도 손절)", c[i] <= hi20 * 0.90, hi20 * 0.90, "", "이종호")
    # 거래량 경고 (슈퍼트레이더 거래량 · 리버모어 병합)
    if i >= 30 and B["vol20"][i]:
        def upper_wick(b):
            rng = b["h"] - b["l"]
            return rng > 0 and (b["h"] - max(b["o"], b["c"])) >= 0.5 * rng
        hi60 = max(B["h"][i - 59:i + 1])
        t1, t0 = bars[i - 1], bars[i]
        add("vclimax", "고점권 긴 윗꼬리 2연속 + 거래량 증가 (설거지)",
            upper_wick(t1) and upper_wick(t0) and t0["v"] > t1["v"] > B["vol20"][i] and t0["h"] >= hi60 * 0.95,
            None, "", "슈퍼트레이더 거래량")
        hp = [p for p in pivots(B, i + 1, k=3, lookback=60) if p[2] == "H"][-2:]
        if len(hp) == 2:
            (a, pa, _), (b2, pb, _) = hp
            va, vb = max(B["v"][a - 1:a + 2]), max(B["v"][b2 - 1:b2 + 2])
            add("voldiv", "신고점인데 거래량 고점은 낮아짐 (거래량 다이버전스)", pb > pa and vb < va * 0.7 and c[i] >= pb * 0.93,
                pb, "", "리버모어 · 슈퍼트레이더")
            mf = B["mfi"]
            if mf[a] is not None and mf[b2] is not None:
                add("mfidiv", "가격 고점↑ · MFI 고점↓ (MFI 하락 다이버전스)", pb > pa and mf[b2] < mf[a] - 3 and mf[a] >= 70 and c[i] >= pb * 0.93,
                    None, f"MFI {mf[a]:.0f}→{mf[b2]:.0f}", "슈퍼트레이더 거래량")
        # 하락 오더블록: 양봉 몸통을 감싼 음봉 → 그 양봉 몸통이 저항 구간
        for k in range(i - 1, i - 15, -1):
            p0, q0 = bars[k - 1], bars[k]
            if p0["c"] > p0["o"] and q0["c"] < q0["o"] and q0["o"] >= p0["c"] and q0["c"] <= p0["o"]:
                add("obdown", "하락 오더블록 구간 되돌림 (매도 구간)", p0["o"] <= B["h"][i] and c[i] <= p0["c"] and c[i] < c[k - 1],
                    p0["o"], f"{p0['o']:,.2f}~{p0['c']:,.2f}", "쉽알남")
                break

    mine = STRAT_EXITS.get(h.get("strategy"), [])
    for it in items:
        it["mine"] = it["key"] in mine or it["key"] in ("mystop", "mytarget")
    pnl = (c[i] / avg - 1) * 100 if avg else None
    return {"items": items, "pnl_pct": round(pnl, 2) if pnl is not None else None,
            "pnl_amt": round((c[i] - avg) * h.get("qty", 0), 2) if avg else None,
            "hits_mine": sum(1 for it in items if it["hit"] and it["mine"]),
            "hits_all": sum(1 for it in items if it["hit"]), "strategy": h.get("strategy")}


def pre_signal(B, i, mkt):
    """내일 볼 종목: '종가 신호'의 자리(1년 최고가 근처까지 와서 쉬는 중)에는 왔고, 오늘의 힘(상승·거래대금)만 아직인 종목"""
    f = facts(B, i)
    c = B["c"]
    if not f or not f["hi250"] or f["v20"] < 3e9 or B["sma60"][i] is None or c[i] < B["sma60"][i]:
        return None
    near = c[i] / f["hi250"]
    if not .90 <= near <= 1 or f["hi20"] >= f["hi250"] * .999 or f["chg"] >= .29:
        return None
    return {"near": round(near * 100, 1), "gap": round((1 / near - 1) * 100, 2), "go": _r(c[i] * 1.02, mkt), "v20": round(f["v20"]), "vr": round(f["vr"], 2),
            "why": [f"1년 최고가까지 {(1 / near - 1) * 100:.1f}% 남음", f"최근 20일은 쉬는 중 · 하루 평균 거래대금 {f['v20'] / 1e8:,.0f}억"]}


MAX_STOP_PCT = 15


def levels(out):
    """쓰는 규칙(1·2위)의 신호가 있으면 '매수 신호'. 3~6위는 참고만"""
    ok = [g for g in out["signals"] if g["passed"]]
    out["buy_level"] = out["buy_ok"] = "매수 신호" if ok else ""


def settle(out, ctx):
    """시장 전체 조건(거래대금 순위·업종 동반 상승)을 맞춰 보고 신호를 확정"""
    keep = []
    for g in out.pop("maybe", []):
        ok, why = confirm(g["need"], out["code"], ctx)
        if not ok:
            continue
        if g["key"] == "close_ab" and g["grade"] == "A" and ctx["npeer"].get(out["code"], 0) < 3:
            g["grade"] = "B"
        g["reasons"] = [why] + g["reasons"]
        keep.append(g)
    out["signals"] = sorted(out["signals"] + keep, key=lambda g: g["rank"])
    out["val_rank"], out["nsec"], out["npeer"] = ctx["rank"].get(out["code"]), ctx["nsec"].get(out["code"], 0), ctx["npeer"].get(out["code"], 0)
    levels(out)
    return out


def analyze(item, B, pf, flow, mkt_ok, tags=()):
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
    # 안전장치(16차 점검): ① 가격 데이터 이상(하루 ±30% 제한을 넘는 일봉 = 수정주가 누락) 최근 120일 안에 있으면 매수 신호 없음
    #                    ② 손절이 15% 넘게 먼 신호는 버림 (3년 검증: 20% 넘는 손절은 손실, 데이터 오류로 −76% 손절도 나왔음)
    data_bad = None
    if mkt == "KR":
        for k in range(max(1, i - 119), i + 1):
            p0 = c[k - 1]
            if p0 and (B["l"][k] < p0 * 0.69 or B["h"][k] > p0 * 1.31):
                data_bad = B["bars"][k]["d"]
                break
    dropped = []
    if data_bad:
        dropped = [f"{s.short}: 가격 데이터 이상({data_bad} 일봉이 ±30% 제한 밖 — 액면분할·감자 미반영 가능)" for s, _ in raw]
        raw = []
    keep = []
    for s, x in raw:
        e0 = x.get("limit") or c[i]
        if e0 > 0 and (e0 - x["stop"]) / e0 * 100 > MAX_STOP_PCT:
            dropped.append(f"{x.get('sub_name', s.short)}: 손절폭 {(e0 - x['stop']) / e0 * 100:.0f}% > {MAX_STOP_PCT}%")
            continue
        keep.append((s, x))
    raw = keep
    sigs = []
    more = context(B, i, flow_cum, mkt_ok, vp)
    for s, x in raw:
        g = "A" if x.get("strict") else "B" if s.passed else "C"
        entry = c[i]
        qty, risk_amt = size(entry, x["stop"], g, pf, mkt)
        rr = round((x["target"] - entry) / (entry - x["stop"]), 1) if x["target"] else None
        sigs.append({"key": s.key, "short": s.short, "name": s.name, "note": x["note"], "grade": g, "reasons": list(more), "rank": s.rank, "passed": s.passed,
                     "entry": _r(entry, mkt), "stop": _r(x["stop"], mkt), "target": _r(x["target"], mkt), "rr": rr,
                     "stop_pct": round((entry - x["stop"]) / entry * 100, 2), "qty": qty, "risk_amt": risk_amt, "chase": None,
                     "fam": s.fam(), "fit": "ok" if s.passed else "hard", "fit_why": s.fit_why, "sub": s.key, "sub_name": s.short, "kinds": list(s.kinds),
                     "morning": bool(s.exit.get("morning")), "half": x.get("half", False), "need": x.get("need"), "plan": plan(s, entry, x["stop"], x["target"])})
    sigs.sort(key=lambda s: s["rank"])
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
        "signals": [g for g in sigs if not g["need"]], "maybe": [g for g in sigs if g["need"]], "dropped": dropped[:6], "data_bad": data_bad,
        "chart": {"d": [b["d"] for b in B["bars"][lo:]], "o": [round(b["o"], 4) for b in B["bars"][lo:]],
                  "h": ser("h"), "l": ser("l"), "c": ser("c"), "v": ser("v"),
                  "sma20": ser("sma20"), "sma60": ser("sma60"), "sma200": ser("sma200")},
    }
    # 모든 종목을 보유했다고 가정한 매도 점검 (평단 없이 판단 가능한 규칙만)
    v = holding_check(B, {}, mkt)
    w = {"sma5": 0.5, "sma10": 0.5, "dd10": 0.5, "obdown": 0.5}
    score = sum(w.get(it["key"], 1) for it in v["items"] if it["hit"])
    hard_exit = {"sweephi"}  # 분봉 성격(ICT) — 직장인 적용 어려움
    for it in v["items"]:
        it["fit"] = "hard" if it["key"] in hard_exit else "ok"
    score_ok = sum(w.get(it["key"], 1) for it in v["items"] if it["hit"] and it["fit"] == "ok")
    out["virt"] = {"items": v["items"], "score": score, "score_ok": score_ok,
                   "level": "강한 매도" if score >= 3.5 else "매도 주의" if score >= 2 else ""}
    levels(out)
    out["style"] = style(item, B, tags)
    out["pre"] = None if data_bad else pre_signal(B, i, mkt)
    r = lambda k: round((c[i] / c[i - k] - 1) * 100, 2) if i >= k else None  # noqa: E731
    hi252 = max(B["h"][max(0, i - 251):i + 1])
    v20 = sum(c[k] * B["v"][k] for k in range(max(0, i - 19), i + 1)) / min(20, i + 1)
    v60 = sum(c[k] * B["v"][k] for k in range(max(0, i - 59), i + 1)) / min(60, i + 1)
    out["fs"] = {"r5": r(5), "r21": r(21), "r63": r(63), "r126": r(126),
                 "a50": B["sma50"][i] is not None and c[i] > B["sma50"][i], "a200": out["above200"],
                 "nh": c[i] >= hi252 * 0.97, "nh10": max(B["h"][i - 9:i + 1]) >= hi252 * 0.999 if i >= 9 else False,
                 "vi": round(v20 / v60, 2) if v60 else None, "val": round(v20)}
    if item.get("avg_price"):
        out["holding"] = {**{k: item.get(k) for k in ("qty", "avg_price", "buy_date", "stop", "target", "strategy")},
                          **holding_check(B, item, mkt)}
    return out


ETF_WORDS = ("ETF", "KODEX", "TIGER", "ACE", "SOL ", "RISE", "KBSTAR", "HANARO", "ARIRANG", "PLUS", "KIWOOM")
US_ETF = {"SPY", "QQQ", "VOO", "IVV", "VTI", "DIA", "IWM", "SCHD", "TLT", "GLD", "SOXX", "SMH", "XLK", "XLF", "JEPI"}


def style(item, B, tags):
    """단타형 / 스윙형 분류 (점수와 근거)"""
    i = len(B["c"]) - 1
    c = B["c"]
    name, code, mkt = item.get("name", ""), item["code"], item.get("market", "KR")
    adr = B["adr20"][i] or 0
    rets = [c[k] / c[k - 1] - 1 for k in range(max(1, i - 249), i + 1)]
    vol_ann = (sum(r * r for r in rets) / len(rets)) ** 0.5 * (250 ** 0.5) * 100 if rets else 0
    r1y = (c[i] / c[max(0, i - 249)] - 1) * 100
    r3m = (c[i] / c[max(0, i - 62)] - 1) * 100
    peak, mdd = c[max(0, i - 249)], 0.0
    for x in c[max(0, i - 249):i + 1]:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    val20 = sum(B["c"][k] * B["v"][k] for k in range(i - 19, i + 1)) / 20
    big_val = val20 >= (3e10 if mkt == "KR" else 5e8)
    spikes = sum(1 for k in range(i - 19, i + 1) if c[k] / c[k - 1] - 1 >= 0.08 or (B["vol20"][k - 1] and B["v"][k] >= 3 * B["vol20"][k - 1]))
    is_etf = any(w in name.upper() for w in ETF_WORDS) or code in US_ETF
    tagnames = [t[0] for t in tags]
    s200 = B["sma200"]
    up200 = s200[i] is not None and c[i] > s200[i] and s200[i] > (s200[i - 20] or s200[i])
    d, l = 0, 0
    dr, lr = [], []
    if adr >= 4: d += 2; dr.append(f"하루 평균 변동폭 {adr:.1f}%로 큼")  # noqa: E702
    elif adr >= 2.5: d += 1; dr.append(f"하루 평균 변동폭 {adr:.1f}%")  # noqa: E701,E702
    if spikes >= 2: d += 1; dr.append(f"최근 20일 급등·거래량 폭발 {spikes}회")  # noqa: E701,E702
    if r3m >= 30: d += 1; dr.append(f"3개월 {r3m:+.0f}% 급등")  # noqa: E701,E702
    if any(("상승률" in t or "거래대금" in t or "거래 활발" in t) for t in tagnames): d += 1; dr.append("실시간 순위 인기주")  # noqa: E701,E702
    if big_val: d += 1; dr.append("거래대금 풍부(단타 체결 용이)")  # noqa: E701,E702
    if is_etf: l += 2; lr.append("지수·섹터 ETF (분산)")  # noqa: E701,E702
    if adr < 2.5: l += 1; lr.append(f"변동폭 작음({adr:.1f}%)")  # noqa: E701,E702
    if any("배당" in t for t in tagnames): l += 1; lr.append("배당주")  # noqa: E701,E702
    if any("외국인 보유" in t for t in tagnames): l += 1; lr.append("외국인 보유 높은 대형주")  # noqa: E701,E702
    if up200: l += 1; lr.append("200일선 위 장기 상승")  # noqa: E701,E702
    if r1y > 0: l += 1; lr.append(f"1년 {r1y:+.0f}%")  # noqa: E701,E702
    if mdd > -0.30: l += 1; lr.append(f"1년 최대낙폭 {mdd * 100:.0f}%로 안정")  # noqa: E701,E702
    kind = "단타형" if d >= 4 else "스윙형"       # 장기 보유용 분류는 없앰 (단타·스윙만 다룸)
    return {"kind": kind, "d": d, "l": l, "dr": dr, "lr": lr, "adr": round(adr, 2), "vol": round(vol_ann, 1),
            "r1y": round(r1y, 1), "r3m": round(r3m, 1), "mdd": round(mdd * 100, 1), "etf": is_etf}


def strategy_catalog():
    return {"strategies": [{"key": s.key, "short": s.short, "name": s.name, "rules": s.rules, "rank": s.rank, "passed": s.passed, "bold": s.bold, "source": s.source, "exit": s.exit,
                            "members": [], "kinds": list(s.kinds), "videos": s.videos, "trend": s.trend, "fam": s.fam(), "fit": "ok" if s.passed else "hard", "fit_why": s.fit_why} for s in ALL],
            "principles": PRINCIPLES, "exits": STRAT_EXITS, "by_key": list(BY_KEY), "alias": {}}
