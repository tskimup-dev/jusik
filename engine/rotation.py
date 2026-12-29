"""업종별 돈의 이동 — 업데이트할 때마다 전 종목 일봉으로 새로 계산 (외부 자료·유료 서비스 없음)

- 최근 5일 거래대금이 시장에서 차지하는 몫을 지난 3개월과 비교 → 돈이 들어오는 업종 / 나가는 업종
- 분기마다 어느 업종이 거래대금을 많이 차지했는지 → 해가 바뀌어도 계속 이어지는 주도 업종 변화표
참고 자료이며 추천에는 쓰지 않음."""
import statistics


def _q(d):
    d = str(d).replace("-", "")
    return f"{d[2:4]}년 {(int(d[4:6]) + 2) // 3}분기"


def piece(bars):
    """종목 하나에서 필요한 값만 (메모리 절약)"""
    n = len(bars)
    if n < 70:
        return None
    val = [b["c"] * b["v"] for b in bars[-330:]]
    m = len(val)
    c = [b["c"] for b in bars[-330:]]
    h = [b["h"] for b in bars[-330:]]
    qs, end = {}, {}
    for k, b in enumerate(bars[-330:]):
        q = _q(b["d"])
        qs[q] = qs.get(q, 0) + val[k]
        end[q] = b["c"]
    ret = lambda k: (c[-1] / c[-1 - k] - 1) * 100 if m > k and c[-1 - k] else None  # noqa: E731
    top = lambda w: any(h[k] >= max(h[max(0, k - w):k] or [1e18]) for k in range(m - 5, m)) if m > w + 5 else False  # noqa: E731
    bad = any(c[k - 1] and not .69 <= c[k] / c[k - 1] <= 1.31 for k in range(max(1, m - 64), m))
    return {"d": str(bars[-1]["d"]), "v5": sum(val[-5:]), "v60": sum(val[-65:-5]), "r5": None if bad else ret(5), "r20": None if bad else ret(20), "r60": None if bad else ret(60),
            "nh": top(250), "q": qs, "e": end,
            "last": [(str(bars[k]["d"]), val[k - n], bars[k]["c"] / bars[k - 1]["c"] - 1 if bars[k - 1]["c"] else 0, bars[k]["c"]) for k in range(n - 6, n)]}


def table(pieces, sector):
    """pieces {코드: piece}, sector {코드: 업종}"""
    P = {k: p for k, p in pieces.items() if p}
    if not P:
        return None
    day = max(p["d"] for p in P.values())
    P = {k: p for k, p in P.items() if p["d"] == day}
    t5, t60 = sum(p["v5"] for p in P.values()) or 1, sum(p["v60"] for p in P.values()) or 1
    by = {}
    for k, p in P.items():
        s = sector.get(k)
        if s and s not in ("미분류", "기타"):
            by.setdefault(s, []).append((k, p))
    qn = sorted({q for p in P.values() for q in p["q"]})[-5:]
    qt = {q: sum(p["q"].get(q, 0) for p in P.values()) or 1 for q in qn}
    med = lambda L: round(statistics.median(L), 1) if L else None  # noqa: E731
    rows = []
    for s, L in by.items():
        if len(L) < 3:
            continue
        a, b = sum(p["v5"] for _, p in L) / t5 * 100, sum(p["v60"] for _, p in L) / t60 * 100
        g = {k: [p[k] for _, p in L if p[k] is not None] for k in ("r5", "r20", "r60")}
        rows.append({"s": s, "n": len(L), "now": round(a, 2), "was": round(b, 2), "x": round(a / b, 2) if b else None, "r5": med(g["r5"]), "r20": med(g["r20"]), "r60": med(g["r60"]),
                     "nh": sum(p["nh"] for _, p in L), "q": [round(sum(p["q"].get(q, 0) for _, p in L) / qt[q] * 100, 1) for q in qn],
                     "top": [k for k, _ in sorted(L, key=lambda x: -x[1]["v5"])[:3]]})
    for r in rows:
        big = r["now"] >= .5 or r["was"] >= .5
        ok = (r["r5"] or 0) > 0 or ((r["r5"] or 0) > -1 and (r["r20"] or 0) > 0)
        r["tag"] = ("돈이 들어오는 중" if big and (r["x"] or 0) >= 1.3 and ok else
                    "돈은 몰리는데 하락" if big and (r["x"] or 0) >= 1.3 else "돈이 빠지는 중" if big and (r["x"] or 9) <= .7 else "")
    rows.sort(key=lambda r: -r["now"])
    return {"day": day, "quarters": qn, "rows": rows}


def leaders(pieces, sector, names):
    """최근 5거래일의 주도 업종과 주도주. 주도 업종 = 거래대금 100위 안에서 5% 이상 오른 종목이 2개 이상인 업종 (3개 이상이면 '강한 주도')"""
    by = {}
    for k, p in pieces.items():
        for n, (d, v, g, c) in enumerate(p["last"] if p else []):
            nxt = p["last"][n + 1][2] if n + 1 < len(p["last"]) else None
            by.setdefault(d, {})[k] = (v, g, nxt, c)
    big = max((len(x) for x in by.values()), default=0)
    ds = sorted(d for d, x in by.items() if len(x) >= big * .5)[-6:]
    out, prev = [], set()
    pc = lambda x: None if x is None else round(x * 100, 1)  # noqa: E731
    for d in ds:
        x = by[d]
        order = sorted((k for k in x if x[k][0] > 0), key=lambda k: -x[k][0])[:100]
        cnt = {}
        for r, k in enumerate(order):
            s = sector.get(k)
            if x[k][1] >= .05 and s and s not in ("미분류", "기타"):
                cnt.setdefault(s, []).append((k, r))
        rows = sorted(((s, L) for s, L in cnt.items() if len(L) >= 2), key=lambda y: (-len(y[1]), y[1][0][1]))[:6]
        item = lambda k, r: {"c": k, "n": names.get(k, k), "g": pc(x[k][1]), "r": r + 1, "next": pc(x[k][2])}  # noqa: E731
        out.append({"d": d, "sectors": [{"s": s, "n": len(L), "again": s in prev, "top": [item(k, r) for k, r in L[:4]]} for s, L in rows],
                    "stocks": [item(k, r) for r, k in enumerate(order) if x[k][1] >= .05][:8]})
        prev = {s for s, L in cnt.items() if len(L) >= 3}
    return out[1:][::-1] if len(out) > 1 else out


# 뉴스·정부 발표 제목에서 업종 낱말 세기 (제목만, 기사 본문은 받지 않음)
WORDS = {"반도체": ("반도체", "HBM", "D램", "메모리", "파운드리"), "AI·데이터센터": ("AI", "인공지능", "데이터센터", "GPU"), "로봇·피지컬AI": ("로봇", "휴머노이드", "피지컬"),
         "이차전지·ESS": ("이차전지", "2차전지", "배터리", "ESS", "양극재", "리튬"), "전력·원전": ("전력기기", "전력망", "변압기", "원전", "SMR", "송전"),
         "방산·우주": ("방산", "K-방산", "우주", "미사일", "전투기", "무기"), "조선·해운": ("조선", "선박", "LNG선", "해운"), "바이오·제약": ("바이오", "제약", "신약", "임상", "비만약"),
         "자동차": ("자동차", "전기차", "자율주행", "현대차", "기아"), "금융·배당": ("배당", "자사주", "은행", "증권사", "밸류업", "토큰증권"), "콘텐츠·화장품": ("K팝", "콘텐츠", "화장품", "엔터", "게임", "웹툰"),
         "건설·부동산": ("건설", "부동산", "재건축", "주택공급"), "재생에너지": ("태양광", "풍력", "재생에너지", "수소")}


def tally(news):
    if not news:
        return []
    out = {}
    for sec in ("market", "flash", "gov"):
        for x in news.get(sec) or []:
            for k, ws in WORDS.items():
                if any(w in x["t"] for w in ws):
                    r = out.setdefault(k, {"k": k, "n": 0, "gov": 0, "ex": None})
                    r["n"] += 1
                    r["gov"] += sec == "gov"
                    r["ex"] = r["ex"] or {"t": x["t"], "u": x.get("u"), "o": x.get("o")}
    return sorted(out.values(), key=lambda r: (-r["n"], -r["gov"]))
