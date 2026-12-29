"""차트 읽기: 일봉·거래량·이동평균선·추세선·지지와 저항·수급을 쉬운 말로 풀고, 차트에 그을 선을 계산.
기준은 차트 기초 영상에서 공통으로 말한 것. 추천이나 순위에는 쓰지 않음 (5년 시험에서 도움이 확인된 것만 규칙에 들어감 → lab/quality_result.json)
칸: k 항목, v 한마디, s 1 좋음 / 0 보통 / -1 주의, t 설명"""
from ind import pivots

LEVELS = ((10, "폭발"), (3, "터짐"), (1.5, "받쳐줌"), (.7, "보통"), (0, "마름"))


def pc(x):
    return f"{x * 100:+.1f}%"


def times(B, i):
    """오늘 거래대금 ÷ 직전 20거래일 평균"""
    if i < 21:
        return None
    avg = sum(B["c"][k] * B["v"][k] for k in range(i - 20, i)) / 20
    return B["c"][i] * B["v"][i] / avg if avg > 0 else None


def candle(B, i):
    b = B["bars"][i]
    o, h, l, c = b["o"], b["h"], b["l"], b["c"]
    rng = h - l
    if rng <= 0:
        return dict(k="일봉", v="움직임 없음", s=0, t="하루 동안 가격이 거의 움직이지 않았어요")
    body, top, bot, chg = abs(c - o), h - max(o, c), min(o, c) - l, c / B["c"][i - 1] - 1
    if top >= body * 2 and top / c >= .03 and top > bot:
        return dict(k="일봉", v="윗꼬리가 긴 봉", s=-1, t=f"고가에서 {top / c * 100:.1f}% 밀려 끝났어요. 위에서 판 사람이 많았다는 뜻이에요")
    if bot >= body * 2 and bot / c >= .03 and bot > top:
        return dict(k="일봉", v="아래꼬리가 긴 봉", s=1, t="많이 내렸다가 되사는 힘이 들어와 끌어올렸어요")
    if body / rng >= .6 and body / o >= .05:
        return dict(k="일봉", v="장대양봉", s=1, t=f"시작부터 끝까지 사는 힘이 강했어요 (몸통 {pc((c - o) / o)})") if c > o else dict(k="일봉", v="장대음봉", s=-1, t=f"파는 힘이 하루 내내 강했어요 (몸통 {pc((c - o) / o)})")
    if body / rng <= .15:
        return dict(k="일봉", v="도지(십자)", s=0, t="사는 힘과 파는 힘이 비겼어요. 방향이 바뀌기 전에 자주 나와요")
    return dict(k="일봉", v="양봉" if c > o else "음봉", s=0, t=f"전날보다 {pc(chg)}로 끝난 보통 크기의 봉이에요")


def volume(B, i):
    x = times(B, i)
    if x is None:
        return None
    word = next(w for lo, w in LEVELS if x >= lo)
    b, up = B["bars"][i], B["c"][i] >= B["c"][i - 1]
    top = (b["h"] - max(b["o"], b["c"])) / b["c"]
    if x >= 3 and (not up or b["c"] < b["o"] or top >= .03):
        s, t = -1, "거래가 터졌는데 밀려 끝났어요. 큰돈이 파는 쪽일 수 있어요"
    elif x >= 1.5 and up:
        s, t = 1, "오르는 날 거래대금이 함께 늘었어요. 오름에 돈이 받쳐 주는 모습이에요"
    elif x >= 1.5:
        word, s, t = "늘며 하락" if x < 3 else word, 0, "내리는 날 거래가 늘었어요. 파는 쪽이 더 서둘렀어요"
    elif x < .7 and up:
        s, t = 0, "올랐지만 거래가 적어요. 사는 힘이 약할 수 있어요"
    elif x < .7:
        s, t = 0, "내리면서 거래가 말랐어요. 팔 사람이 적은, 쉬는 모습일 수 있어요"
    else:
        s, t = 0, "평소와 비슷한 거래예요"
    n = sum((times(B, k) or 0) >= 3 for k in range(max(21, i - 19), i + 1))
    return dict(k="거래량", v=f"{word} ({x:.1f}배)", s=-1 if n >= 4 else s, t=t + (f". 한 달에 {n}번이나 터졌어요. 너무 잦으면 힘이 빠질 때가 많아요" if n >= 4 else ""))


def averages(B, i):
    c, a, b, d = B["c"][i], B["sma5"][i], B["sma20"][i], B["sma60"][i]
    if None in (a, b, d):
        return None
    gap = c / b - 1
    up20 = B["sma20"][i - 5] is not None and b > B["sma20"][i - 5]
    if a > b > d:
        v, s, t = "정배열", 1, "5·20·60일선이 위에서부터 차례로 놓였어요. 짧은 기간에 산 사람일수록 비싸게 산, 오르는 흐름이에요"
    elif a < b < d:
        v, s, t = "역배열", -1, "선들이 거꾸로 놓인 내리는 흐름이에요. 위에 물린 사람이 많아요"
    else:
        v, s, t = "섞임", 0, "선들이 엉켜 있어요. 방향이 정해지지 않았어요"
    t += f". 20일선보다 {abs(gap) * 100:.1f}% {'위' if gap >= 0 else '아래'}이고 20일선은 {'오르는' if up20 else '내리거나 평평한'} 중이에요"
    if gap >= .15:
        s, t = min(s, 0), t + ". 20일선에서 많이 벌어져 쉬어 갈 수 있어요"
    return dict(k="이동평균선", v=v + (" · 20일선 위" if gap >= 0 else " · 20일선 아래"), s=s, t=t)


def lines(B, i, look=70):
    """추세선: 꼭짓점 두 개를 잇는 선 가운데 가장 많이 닿고 그 뒤로 깨지지 않은 것. 지지·저항: 꼭짓점이 모인 가격"""
    P = pivots(B, i + 1, 3, look)
    lo, hi, c = [p for p in P if p[2] == "L"], [p for p in P if p[2] == "H"], B["c"][i]
    tol = max(.008, min(.02, (B["atr20"][i] or c * .02) / c * .4))

    def best(pts, low):
        got = None
        for x in range(len(pts)):
            for y in range(x + 1, len(pts)):
                (i0, p0, _), (i1, p1, _) = pts[x], pts[y]
                if i1 - i0 < 8 or (p1 <= p0 if low else p1 >= p0):
                    continue
                f = lambda k: p0 + (p1 - p0) * (k - i0) / (i1 - i0)  # noqa: E731, B023
                side = B["l"] if low else B["h"]
                if any((side[k] < f(k) * (1 - tol)) if low else (side[k] > f(k) * (1 + tol)) for k in range(i0, i)):
                    continue
                n = sum(abs(p / f(k) - 1) <= tol for k, p, _ in pts)
                key = (n, i1 - i0)
                if f(i) > 0 and (got is None or key > got[0]):
                    got = (key, dict(i0=i0, p0=p0, i1=i, p1=f(i), n=n, days=i - i0, side="up" if low else "down"))
        return got[1] if got else None
    levels = []
    for i0, p, kind in P:
        for g in levels:
            if abs(p / g["p"] - 1) <= tol * 1.2:
                g["p"], g["n"] = (g["p"] * g["n"] + p) / (g["n"] + 1), g["n"] + 1
                break
        else:
            levels.append(dict(p=p, n=1))
    under = [g for g in levels if g["p"] <= c * (1 - tol / 2)]
    above = [g for g in levels if g["p"] >= c * (1 + tol / 2)]
    pick = lambda L, near: min(L, key=lambda g: abs(g["p"] / c - 1) - .02 * min(g["n"], 4)) if L else None  # noqa: E731
    return dict(up=best(lo, True), down=best(hi, False), sup=pick(under, 1), res=pick(above, 1))


def trend(B, i, L):
    if i < 62:
        return None
    y = B["c"][i - 59:i + 1]
    mx, my = 29.5, sum(y) / 60
    sxy, sxx, syy = sum((k - mx) * (v - my) for k, v in enumerate(y)), sum((k - mx) ** 2 for k in range(60)), sum((v - my) ** 2 for v in y)
    slope, fit = sxy / sxx / my, sxy ** 2 / (sxx * syy) if syy else 0
    h1, h0, l1, l0 = max(B["h"][i - 9:i + 1]), max(B["h"][i - 29:i - 9]), min(B["l"][i - 9:i + 1]), min(B["l"][i - 29:i - 9])
    c = B["c"][i]
    if h1 > h0 and l1 > l0:
        v, s, t = "오르는 추세", 1, "최근 고점과 저점이 함께 높아졌어요"
    elif h1 < h0 and l1 < l0:
        v, s, t = "내리는 추세", -1, "최근 고점과 저점이 함께 낮아졌어요"
    else:
        v, s, t = "옆으로 가는 중", 0, "고점과 저점이 같은 방향이 아니에요"
    if fit >= .5:
        t += f". 60일 전체로는 하루 평균 {slope * 100:+.2f}%씩 꾸준히 {'올랐어요' if slope > 0 else '내렸어요'}"
    u = L["up"]
    if u:
        d = c / u["p1"] - 1
        t += f". 저점을 이은 오름 추세선(점 {u['n']}개, {u['days']}거래일)이 지금 가격의 {abs(d) * 100:.1f}% {'아래' if d >= 0 else '위'}에 있어요"
        if d < -.005:
            s, t = -1, t + ". 추세선을 깨고 내려왔어요"
    return dict(k="추세선", v=v, s=s, t=t)


def levels(B, i, L):
    c, out, s = B["c"][i], [], 0
    top = max(B["h"][max(0, i - 251):i + 1])
    if L["res"]:
        out.append(f"위쪽 저항 {L['res']['p']:,.0f}원 ({(L['res']['p'] / c - 1) * 100:+.1f}%, 꼭짓점 {L['res']['n']}개)")
    elif c >= top * .97:
        out.append("위에 막는 가격대가 없는 1년 최고가 근처예요")
        s = 1
    if L["sup"]:
        out.append(f"아래쪽 지지 {L['sup']['p']:,.0f}원 ({(L['sup']['p'] / c - 1) * 100:+.1f}%, 꼭짓점 {L['sup']['n']}개)")
    if not out:
        return None
    return dict(k="지지·저항", v="최고가 근처" if s else "지지와 저항 사이", s=s, t=" · ".join(out))


def supply(flow, vols):
    """flow = 최근→과거 [(날짜, 기관, 외국인)]. 5거래일 합계로 좋음·보통·불량"""
    if not flow or len(flow) < 3:
        return None
    d = flow[:5]
    org, frg = sum(x[1] for x in d), sum(x[2] for x in d)
    vol = sum(vols[-len(d):]) or 1
    share, n = (org + frg) / vol, len(d)
    amt = lambda q: ("순매수" if q > 0 else "순매도" if q < 0 else "0") + f" {abs(q):,.0f}주"  # noqa: E731
    t = f"최근 {n}거래일 외국인 {amt(frg)}, 기관 {amt(org)} (거래량의 {share * 100:+.1f}%)"
    if org > 0 and frg > 0:
        return dict(k="수급", v="좋음 (둘 다 사는 중)", s=1, t=t)
    if org < 0 and frg < 0:
        return dict(k="수급", v="불량 (둘 다 파는 중)", s=-1, t=t)
    return dict(k="수급", v="보통 (엇갈림)", s=0, t=t + (". 합치면 사는 쪽이에요" if share > 0 else ". 합치면 파는 쪽이에요"))


def read(B, flow=None, n=130):
    """(읽기 목록, 차트에 그을 선). 선의 자리는 차트 자료(마지막 n봉) 기준"""
    i = len(B["c"]) - 1
    if i < 62:
        return [], None
    L = lines(B, i)
    rows = [candle(B, i), volume(B, i), averages(B, i), trend(B, i, L), levels(B, i, L), supply(flow, B["v"])]
    base = max(0, i + 1 - n)
    seg = lambda x: None if not x or x["i0"] < base else dict(a=x["i0"] - base, pa=round(x["p0"], 2), b=x["i1"] - base, pb=round(x["p1"], 2), n=x["n"])  # noqa: E731
    lv = lambda g: dict(p=round(g["p"], 2), n=g["n"]) if g else None  # noqa: E731
    return [r for r in rows if r], dict(up=seg(L["up"]), down=seg(L["down"]), sup=lv(L["sup"]), res=lv(L["res"]))
