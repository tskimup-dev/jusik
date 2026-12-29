"""2차 검증 (통계만, 종목 이름 없음): 1차에서 살아남은 종가 매수 규칙이 우연인지 확인.
1) 조건을 조금씩 바꾼 243가지가 앞·뒤 구간 모두 버는지  2) 같은 날 거래대금 50위 안 종목 평균보다 나은지
3) 거래량 급감 음봉·바닥 대량거래·긴 베이스 돌파·외국인/기관 수급  4) 파는 방법 비교  5) 지수 ETF와 비교.
비용 왕복 0.5%, 같은 날 익절·손절이 모두 닿으면 손절. 한계: 일봉, 상장폐지 종목 없음, 업종 분류는 현재 기준."""
import itertools
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from close_lab import ma  # noqa: E402
from early_lab import roll, summ  # noqa: E402
from overhaul_lab import index_gates  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "final_result.json"
COST, H = 0.5, 20
MAIN = "익절20 손절10 20일"
PLANS = (MAIN, "익절10 손절10 20일", "익절10 손절5 10일", "익절 없음 손절10 20일", "절반 +10% 익절, 나머지 본전선 20일", "손절10 고점대비10% 20일",
         "손절10 5일선 이탈 종가", "손절10 20일선 이탈 종가", "다음날 시가 매도")
FIX = {PLANS[0]: (20, 10, 20), PLANS[1]: (10, 10, 20), PLANS[2]: (10, 5, 10), PLANS[3]: (None, 10, 20)}


def exits(k, i, e, o, h, l, c, m5, m20):
    n = len(e)
    R = {p: np.full(n, np.nan) for p in PLANS}
    X = {p: np.full(n, H) for p in PLANS}

    def out(p, q, px, j):
        q = q & np.isnan(R[p])
        R[p][q] = (px / e - 1)[q]
        X[p][q] = j
    last, peak = e.copy(), e.copy()
    half = np.zeros(n, bool)
    dead, best = np.zeros(n, bool), np.zeros(n)
    s10 = e * 0.9
    for j in range(1, H + 1):
        O, Hh, L, C = (a[k, i + j] for a in (o, h, l, c))
        C = np.where(np.isfinite(C), C, last)
        O, Hh, L = (np.where(np.isfinite(a), a, last) for a in (O, Hh, L))
        al = np.ones(n, bool)
        for p, (tp, sl, hold) in FIX.items():
            s = e * (1 - sl / 100)
            out(p, L <= s, np.minimum(O, s), j)
            if tp:
                out(p, Hh >= e * (1 + tp / 100), np.maximum(O, e * (1 + tp / 100)), j)
            if j == hold:
                out(p, al, C, j)
        p = PLANS[4]                                    # 절반은 +10%에, 나머지는 본전 손절선으로
        s = np.where(half, e, s10)
        q = (L <= s) & np.isnan(R[p])
        px = np.minimum(O, s) / e - 1
        R[p][q] = np.where(half, 0.05 + px / 2, px)[q]
        X[p][q] = j
        half |= (Hh >= e * 1.1) & np.isnan(R[p])
        if j == H:
            q = np.isnan(R[p])
            R[p][q] = np.where(half, 0.05 + (C / e - 1) / 2, C / e - 1)[q]
        p = PLANS[5]
        s = np.maximum(s10, peak * 0.9)
        out(p, L <= s, np.minimum(O, s), j)
        for p, m in ((PLANS[6], m5), (PLANS[7], m20)):
            out(p, L <= s10, np.minimum(O, s10), j)
            out(p, C < m[k, i + j], C, j)
        if j == 1:
            out(PLANS[8], al, O, 1)
        if j == H:
            for p in PLANS[5:8]:
                out(p, al, C, j)
        dead |= L <= s10
        best = np.where(dead, best, np.maximum(best, Hh / e - 1))
        peak = np.maximum(peak, Hh)
        last = C
    return R, X, best


def account(i, r, x, order, D, start, slots, perday=2):
    by = {}
    for q in np.argsort(order, kind="stable"):
        by.setdefault(int(i[q]), []).append(q)
    eq, op, curve, n = 1.0, [], [], 0
    for t in range(start, len(D)):
        for z in [z for z in op if z[0] <= t]:
            eq += z[1] * z[2]
            op.remove(z)
        for q in by.get(t, [])[:perday]:
            if len(op) < slots:
                op.append((t + int(x[q]), eq / slots, r[q] - COST / 100))
                n += 1
        curve.append(eq)
    return stats(np.array(curve), D[start:], n)


def stats(eqs, days, n):
    mon, yr = {}, {}
    for d, v in zip(days, eqs):
        mon[d[:6]] = v
        yr[d[:4]] = v
    f = lambda z: (lambda v: v[1:] / v[:-1] - 1)(np.array([1.0] + list(z.values())))  # noqa: E731
    m, y = f(mon), f(yr)
    return {"거래": int(n), "총": round(float(eqs[-1] - 1) * 100, 1), "월평균": round(float(m.mean()) * 100, 2), "번 달": round(float((m > 0).mean()) * 100),
            "잃은 달": round(float((m < 0).mean()) * 100), "최대낙폭": round(float((eqs / np.maximum.accumulate(eqs) - 1).min()) * 100, 1),
            "연도별": {k: round(float(v) * 100, 1) for k, v in zip(yr, y)}}


def main():
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 1500)
            return (it["code"], b) if len(b) >= 200 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes = [x for x, _ in got]
    sec = universe.kr_sectors(print, codes)
    names = sorted({v[0] for v in sec.values()})
    sid = np.array([names.index(sec[x][0]) if x in sec else -1 for x in codes])
    cnt = {}
    for _, b in got:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(got) * 0.3)
    ix = {d: i for i, d in enumerate(D)}
    N, T = len(got), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, (_, b) in enumerate(got):
        for x in b:
            i = ix.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    np.seterr(all="ignore")
    lag = lambda a, n: np.concatenate([np.full((N, n), np.nan), a[:, :-n]], 1)  # noqa: E731
    val = np.nan_to_num(c * v)
    a20 = lag(ma(val, 20), 1)
    prev = lag(c, 1)
    chg = c / prev - 1
    nchg = np.nan_to_num(chg)
    sg = val / np.where(a20 > 0, a20, np.nan)
    wick = (h - c) / c
    bad = (l < prev * 0.69) | (h > prev * 1.31)
    rank = (-val).argsort(0).argsort(0)
    hs, ls = np.nan_to_num(h, nan=0), np.nan_to_num(l, nan=1e12)
    hi250, hi120, hi20 = roll(hs, 250, np.max), roll(hs, 120, np.max), roll(hs, 20, np.max)
    lo250, lo60 = roll(ls, 250, np.min), roll(ls, 60, np.min)
    m5, m20, m50, m60 = ma(c, 5), ma(c, 20), ma(c, 50), ma(c, 60)
    v50 = lag(ma(np.nan_to_num(v), 50), 1)
    liq = a20 >= 1e9
    A = (rank < 100) & (nchg >= 0.05)
    ns = max(1, len(names))
    B = np.zeros((ns, T))
    RS = np.full((ns, T), np.nan)
    r60 = c / lag(c, 60) - 1
    for s in range(len(names)):
        m = sid == s
        B[s] = A[m].sum(0)
        if m.sum() >= 5:
            RS[s] = np.nanmedian(np.where(liq[m], r60[m], np.nan), 0)
    pr = np.full((ns, T), np.nan)
    for t in range(T):
        g = np.isfinite(RS[:, t])
        if g.sum() >= 10:
            pr[g, t] = RS[g, t].argsort().argsort() / (g.sum() - 1)
    has = sid[:, None] >= 0
    nsec = np.where(has, B[sid], 0)
    topsec = np.where(has, np.nan_to_num(pr[sid]) >= 0.8, False)

    def dry():
        """10% 이상 대량 양봉 뒤 5일 안, 거래대금이 그날의 35% 밑으로 마른 작은 음봉 (양봉 몸통 절반 위)"""
        z = np.zeros((N, T), bool)
        big = (nchg >= 0.10) & (sg >= 3) & (rank < 100) & (wick <= 0.03)
        for p in range(1, 6):
            z |= (lag(big.astype(float), p) == 1) & (val <= 0.35 * lag(val, p)) & (c >= (lag(o, p) + lag(c, p)) / 2)
        return z & (c < o) & (nchg > -0.05) & (val > 0)
    D1 = dry()
    base1 = (c >= hi250 * 0.95) & (hi20 < hi250 * 0.999) & (c > o) & (wick <= 0.01) & (sg >= 2) & (rank < 50) & (nchg >= 0.02) & (nsec >= 3)
    trend = (rank < 50) & (c > hi250) & (m5 > m20) & (m20 > m60) & (nsec >= 3)
    newh = liq & (sg >= 2) & (c > hi250) & (prev <= hi250) & (nsec >= 3) & (nchg < 0.25)
    longb = liq & (c > hi120) & (prev <= hi120) & (hi20 < hi120 * 0.999) & (1 - lo60 / hi120 >= 0.12) & (1 - lo60 / hi120 <= 0.35) & (v >= 1.5 * v50)
    SETS = {"비교: 거래대금 50위 안": rank < 50, "가: 신고가 코앞+쉼+깔끔한 양봉+대금2배+업종3": base1, "나: 신고가+대금50위+정배열+업종3": trend,
            "다: 신고가 돌파+대금2배+업종3": newh, "라: 긴 베이스 돌파+거래량1.5배 (17년차 직장인)": longb, "라+: 위 + 최근 3개월 강한 업종": longb & topsec,
            "라++: 위 + 업종3 동반": longb & topsec & (nsec >= 3), "마: 대량 양봉 뒤 거래량 마른 음봉": D1, "마+: 위 + 강한 업종": D1 & topsec,
            "바: 바닥권 대량거래 양봉": liq & (sg >= 5) & (c <= lo250 * 1.2) & (c > o) & (nchg >= 0.03), "합본: 가+나+라++": base1 | trend | (longb & topsec & (nsec >= 3))}
    nd, _, idx = index_gates(D)

    def line3(code):
        ds = sorted(idx[code])
        a = np.array([idx[code][d] for d in ds])
        s = lambda q, n: a[q - n + 1:q + 1].mean()  # noqa: E731
        return {ds[q] for q in range(225, len(ds)) if a[q] > s(q, 50) and s(q, 50) > s(q - 5, 50) and s(q, 200) > s(q - 20, 200)}
    k3, q3 = line3("^KS11"), line3("^KQ11")
    G = {"방어 제외": np.array([d in nd for d in D]), "코스피 50·200일선 좋음": np.array([d in k3 for d in D]),
         "둘 다 50·200일선 좋음": np.array([d in k3 and d in q3 for d in D]), "늘": np.ones(T, bool)}
    split, start = T - 420, 250
    okF = np.ones((N, T), bool)
    for j in range(1, H + 1):
        s = np.zeros((N, T), bool)
        s[:, :-j] = ~bad[:, j:]
        okF &= s
    base = okF & ~bad & np.isfinite(chg) & (nchg < 0.29)
    base[:, :start] = False
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[start], "to": D[-1], "split": D[split],
           "장세별 날 비율": {g: round(float(x[start:].mean()) * 100) for g, x in G.items()}, "sets": {}}
    k, i = np.where((rank < 50) & base)
    R, X, _ = exits(k, i, c[k, i], o, h, l, c, m5, m20)
    day = {p: np.divide(np.bincount(i, R[p], T), np.maximum(np.bincount(i, minlength=T), 1)) for p in PLANS}   # 같은 날 비교 기준
    for name, S in SETS.items():
        k, i = np.where(S & base)
        if not len(k):
            continue
        R, X, best = exits(k, i, c[k, i], o, h, l, c, m5, m20)
        row = {"per_month": round(len(i) / (T - start) * 21, 1)}
        for g, ok in G.items():
            Q = ok[i]
            row[g] = {"전체": {p: summ(R[p][Q] * 100 - COST, i[Q]) for p in PLANS},
                      "앞": {p: summ(R[p][Q & (i < split - H)] * 100 - COST, i[Q & (i < split - H)]) for p in PLANS},
                      "뒤": {p: summ(R[p][Q & (i >= split)] * 100 - COST, i[Q & (i >= split)]) for p in PLANS},
                      "같은 날 50위 평균과의 차이": {p: summ((R[p][Q] - day[p][i[Q]]) * 100, i[Q]) for p in PLANS},
                      "20일 안 손절10% 전 기회": {f"+{w}%": round(float((best[Q] >= w / 100).mean()) * 100) for w in (5, 10, 20, 30)} if Q.sum() >= 20 else None,
                      "계좌": {f"{s}종목": {p: account(i[Q], R[p][Q], X[p][Q], rank[k, i][Q], D, start, s) for p in PLANS} for s in (3, 5)}}
        res["sets"][name] = row
        print(name, len(i), flush=True)
    # 조건을 조금씩 바꿔 보기
    loose = base & (c >= hi250 * 0.93) & (hi20 < hi250 * 0.999) & (c > o) & (wick <= 0.02) & (sg >= 1.5) & (rank < 100) & (nchg >= 0.02) & (nsec >= 2)
    k, i = np.where(loose)
    R, _, _ = exits(k, i, c[k, i], o, h, l, c, m5, m20)
    g = G["방어 제외"][i]
    near, wk, s_, rk, ns_ = (c / hi250)[k, i], wick[k, i], sg[k, i], rank[k, i], nsec[k, i]
    grid = []
    for a, b, d, e, f in itertools.product((0.93, 0.95, 0.97), (0.005, 0.01, 0.02), (1.5, 2, 3), (30, 50, 100), (2, 3, 4)):
        Q = g & (near >= a) & (wk <= b) & (s_ >= d) & (rk < e) & (ns_ >= f)
        r = R[MAIN] * 100 - COST
        x1, x2 = r[Q & (i < split - H)], r[Q & (i >= split)]
        ex = (R[MAIN][Q] - day[MAIN][i[Q]]) * 100
        grid.append({"set": [a, b, d, e, f], "n": int(Q.sum()), "avg": round(float(r[Q].mean()), 2) if Q.any() else None,
                     "앞": round(float(x1.mean()), 2) if len(x1) >= 10 else None, "뒤": round(float(x2.mean()), 2) if len(x2) >= 10 else None,
                     "초과": round(float(ex.mean()), 2) if Q.any() else None})
    z = [x for x in grid if x["n"] >= 30 and x["앞"] is not None and x["뒤"] is not None]
    res["이웃 설정"] = {"가짓수": len(z), "평균 플러스": sum(x["avg"] > 0 for x in z), "앞뒤 모두 플러스": sum(x["앞"] > 0 and x["뒤"] > 0 for x in z),
                    "50위 평균보다 나음": sum(x["초과"] > 0 for x in z), "평균의 중앙값": round(float(np.median([x["avg"] for x in z])), 2) if z else None,
                    "초과의 중앙값": round(float(np.median([x["초과"] for x in z])), 2) if z else None, "많이 나온 설정": sorted(z, key=lambda x: -x["n"])[:12],
                    "각 조건별 중앙값": {f"{q}={w}": round(float(np.median([x["avg"] for x in z if x["set"][q] == w])), 2)
                                  for q in range(5) for w in sorted({x["set"][q] for x in z})}}
    # 지수 ETF
    etf = {}
    for code, nm in (("069500", "코스피200 ETF"), ("229200", "코스닥150 ETF")):
        try:
            b = {x["d"]: x["c"] for x in data.naver_daily(code, 1500)}
            p = np.array([b.get(d, np.nan) for d in D])
            r = np.nan_to_num(p[1:] / p[:-1] - 1)
            for g, ok in G.items():
                w = np.concatenate([[False], ok[:-1]])[1:]           # 어제 종가 판단 → 오늘 수익
                sw = np.abs(np.diff(np.concatenate([[0], w.astype(int)])))
                y = np.cumprod(1 + (r * w - sw * 0.0010)[start - 1:])
                etf[f"{nm} · {g}"] = stats(y, D[start:], sw[start - 1:].sum())
        except Exception as e:  # noqa: BLE001
            etf[nm] = str(e)[:100]
    res["지수 ETF"] = etf
    # 외국인·기관 수급 (받을 수 있는 기간만)
    fl = {}
    try:
        js = data._get("https://m.stock.naver.com/api/stock/005930/trend?pageSize=250").json()
        fl["한 번에 받은 날수"] = len(js)
        fl["가장 옛날"] = str(js[-1].get("bizdate"))
        rows = len(js)
        if rows >= 60:
            w0 = T - rows
            pick = np.where(((rank < 100) & base)[:, w0:].any(1))[0]

            def tr(z):
                try:
                    return z, data._get(f"https://m.stock.naver.com/api/stock/{codes[z]}/trend?pageSize=250").json()
                except Exception:  # noqa: BLE001
                    return z, []
            F, I = np.full((N, T), np.nan), np.full((N, T), np.nan)
            with ThreadPoolExecutor(4) as ex:
                for z, js in ex.map(tr, pick):
                    for x in js:
                        t = ix.get(str(x.get("bizdate")))
                        if t is not None:
                            F[z, t], I[z, t] = data._n(x.get("foreignerPureBuyQuant")), data._n(x.get("organPureBuyQuant"))
            fr, ir = F / v, I / v
            U = (rank < 100) & base & np.isfinite(F)
            seq = lambda a: (a > 0) & (lag(a, 1) > 0) & (lag(a, 2) > 0)  # noqa: E731
            flip = lambda a: (a > 0.03) & (lag(a, 1) <= 0) & (lag(a, 2) <= 0)  # noqa: E731
            FS = {"비교: 대금 100위 안": U, "외국인·기관 같은 날 순매수": U & (F > 0) & (I > 0), "둘 다 거래량의 3% 이상": U & (fr >= 0.03) & (ir >= 0.03),
                  "기관 3일 연속": U & seq(I), "외국인 3일 연속": U & seq(F), "기관이 팔다가 크게 삼": U & flip(ir), "외국인이 팔다가 크게 삼": U & flip(fr),
                  "기관 매수 + 신고가 근처": U & (ir >= 0.03) & (c >= hi250 * 0.95), "둘 다 매수 + 신고가 근처": U & (fr >= 0.03) & (ir >= 0.03) & (c >= hi250 * 0.95),
                  "둘 다 매도": U & (F < 0) & (I < 0)}
            for nm, S in FS.items():
                k, i = np.where(S)
                if len(k) >= 30:
                    R, _, _ = exits(k, i, c[k, i], o, h, l, c, m5, m20)
                    fl[nm] = {p: summ(R[p] * 100 - COST, i) for p in (MAIN, PLANS[3], PLANS[8])}
    except Exception as e:  # noqa: BLE001
        fl["오류"] = str(e)[:200]
    res["수급"] = fl
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
