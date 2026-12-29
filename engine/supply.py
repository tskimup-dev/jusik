"""수급판: 외국인·기관이 어디를 사고파는지 (코스피·코스닥 보통주 전체, 네이버 종목별 최근 5거래일)
금액 = 그날 순매수 수량 × 그날 종가. 참고용: 5년 시험에서 수급만으로 사는 것은 도움이 확인되지 않았음(lab/quality_result.json, confirm_result.json)"""
from analyze import ETF_WORDS

TOP = 15


def rows(stocks, closes):
    out = []
    for s in stocks:
        deal = (s.get("fund") or {}).get("deal") or []
        if s.get("market") != "KR" or not deal or s["name"].upper().startswith(ETF_WORDS):
            continue
        px = {str(b[0]): b[1] for b in closes.get(s["code"], [])}
        p = lambda d: px.get(str(d), s.get("price") or 0) / 1e8  # noqa: E731, B023
        days = sorted(deal, key=lambda d: str(d[0]), reverse=True)[:5]
        f, o, i = ([d[k] * p(d[0]) for d in days] for k in (1, 2, 3))
        out.append({"c": s["code"], "n": s["name"], "s": s.get("sector") or "미분류", "g": s.get("chg"), "day": str(days[0][0]), "k": len(days),
                    "f": f, "o": o, "i": i, "pass": bool((s.get("combo") or {}).get("pass"))})
    return out


def board(stocks, closes):
    R = rows(stocks, closes)
    if not R:
        return None
    day = max(r["day"] for r in R)
    R = [r for r in R if r["day"] == day]
    one = lambda r, *k: sum(r[x][0] for x in k)  # noqa: E731
    all5 = lambda r, *k: sum(sum(r[x]) for x in k)  # noqa: E731

    def pick(val, ok=lambda r: True, sell=False):
        L = sorted((r for r in R if ok(r)), key=val, reverse=not sell)
        L = [r for r in L if (val(r) < 0 if sell else val(r) > 0)][:TOP]
        return [[r["c"], r["n"], r["s"], r["g"], round(val(r), 1), round(all5(r, "f"), 1), round(all5(r, "o"), 1), int(r["pass"])] for r in L]
    f1, o1 = (lambda r: one(r, "f")), (lambda r: one(r, "o"))
    f5, o5, b5 = (lambda r: all5(r, "f")), (lambda r: all5(r, "o")), (lambda r: all5(r, "f", "o"))
    good, bad = (lambda r: f5(r) > 0 and o5(r) > 0), (lambda r: f5(r) < 0 and o5(r) < 0)
    every = lambda k: (lambda r: r["k"] >= 5 and all(x > 0 for x in r[k]))  # noqa: E731
    sec = {}
    for r in R:
        if r["s"] != "미분류":
            x = sec.setdefault(r["s"], [0, 0, 0, None])
            x[0] += b5(r)
            x[1] += one(r, "f", "o")
            x[2] += 1
            if x[3] is None or b5(r) > x[3][1]:
                x[3] = (r["n"], b5(r), r["c"])
    S = sorted(((k, round(v[0]), round(v[1]), v[2], v[3][0], v[3][2]) for k, v in sec.items()), key=lambda x: -x[1])
    return {"day": day, "n": len(R), "sum": {k: [round(sum(one(r, k) for r in R)), round(sum(all5(r, k) for r in R))] for k in ("f", "o", "i")},
            "f1": pick(f1), "f1s": pick(f1, sell=True), "o1": pick(o1), "o1s": pick(o1, sell=True), "f5": pick(f5), "f5s": pick(f5, sell=True), "o5": pick(o5), "o5s": pick(o5, sell=True),
            "both": pick(b5, good), "bad": pick(b5, bad, True), "fe": pick(f5, every("f")), "oe": pick(o5, every("o")),
            "sec": [x for x in S if x[1] > 0][:10], "secs": [x for x in S[::-1] if x[1] < 0][:10]}
