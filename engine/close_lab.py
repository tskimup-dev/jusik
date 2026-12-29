"""종가 매수·눌림 매매 규칙이 실제로 통했는가 (통계만, 종목 이름 없음).
영상·책에서 공통으로 말한 조건을 숫자로 바꿔 '그날 종가 매수'로 시험. 비용 왕복 0.5%, 상한가 근처(29%↑)는 못 산 것으로 제외.
같은 날 익절·손절이 모두 닿으면 손절로 봄. 한계: 일봉, 상장폐지 종목 없음, 업종 분류는 현재 기준, 재료(뉴스)·프로그램 수급은 반영 못 함."""
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from early_lab import roll, summ  # noqa: E402
from overhaul_lab import index_gates  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "close_result.json"
COST, H, SLOTS = 0.5, 20, 5
PLANS = ("다음날 시가 매도", "다음날 종가 매도", "시가 손실이면 손절, 이익이면 본전선 두고 3일", "익절5 손절5 5일", "손절5 10일보유",
         "손절5 고점대비7% 10일", "익절20 손절10 20일", "절반 시가 + 절반 손절5 10일")


def ma(a, n):
    x = np.nan_to_num(a)
    cs = np.concatenate([np.zeros((a.shape[0], 1)), np.cumsum(x, 1)], 1)
    k = np.concatenate([np.zeros((a.shape[0], 1)), np.cumsum(np.isfinite(a), 1)], 1)
    out = np.full(a.shape, np.nan)
    m = k[:, n:] - k[:, :-n]
    out[:, n - 1:] = np.where(m >= n * 0.8, (cs[:, n:] - cs[:, :-n]) / np.maximum(m, 1), np.nan)
    return out


def exits(k, i, e, o, h, l, c):
    """규칙별 (수익률, 나간 날까지 거래일수)"""
    n = len(e)
    R = {p: np.full(n, np.nan) for p in PLANS}
    X = {p: np.full(n, H) for p in PLANS}

    def out(p, q, px, j):
        q = q & np.isnan(R[p])
        R[p][q] = (px / e - 1)[q] if isinstance(px, np.ndarray) else px / e[q] - 1
        X[p][q] = j
    last, peak = e.copy(), e.copy()
    dead = np.zeros(n, bool)
    best = np.zeros(n)
    gap = None
    for j in range(1, H + 1):
        O, Hh, L, C = (a[k, i + j] for a in (o, h, l, c))
        halt = ~np.isfinite(C)
        C = np.where(halt, last, C)
        O, Hh, L = (np.where(np.isfinite(a), a, last) for a in (O, Hh, L))
        al = np.ones(n, bool)
        if j == 1:
            gap = O / e - 1
            out(PLANS[0], al, O, 1)
            out(PLANS[1], al, C, 1)
            out(PLANS[2], O < e, O, 1)
        out(PLANS[2], L <= e, np.minimum(O, e), j)
        if j == 3:
            out(PLANS[2], al, C, j)
        for p, tp, sl, hold in ((PLANS[3], 5, 5, 5), (PLANS[4], None, 5, 10), (PLANS[6], 20, 10, 20)):
            s = e * (1 - sl / 100)
            out(p, L <= s, np.minimum(O, s), j)
            if tp:
                t = e * (1 + tp / 100)
                out(p, Hh >= t, np.maximum(O, t), j)
            if j == hold:
                out(p, al, C, j)
        s = np.maximum(e * 0.95, peak * 0.93)          # 전날까지의 고점 기준
        out(PLANS[5], L <= s, np.minimum(O, s), j)
        if j == 10:
            out(PLANS[5], al, C, j)
        if j <= 5:                                      # 사람이 고를 수 있는 기회: 손절 5% 전에 닿은 최고 수익
            dead |= L <= e * 0.95
            best = np.where(dead, best, np.maximum(best, Hh / e - 1))
        peak = np.maximum(peak, Hh)
        last = C
    R[PLANS[7]] = (R[PLANS[0]] + R[PLANS[4]]) / 2
    X[PLANS[7]] = X[PLANS[4]]
    return R, X, gap, best


def account(i, r, x, order, D, start):
    """계좌 하나로: 동시 5종목, 종목당 계좌의 20%, 하루 새로 사는 건 최대 2종목(거래대금 큰 순). 판 날에 손익 반영"""
    by = {}
    for q in np.argsort(order):
        by.setdefault(int(i[q]), []).append(q)
    eq, open_, curve, n = 1.0, [], [], 0
    for t in range(start, len(D)):
        for z in [z for z in open_ if z[0] <= t]:
            eq += z[1] * z[2]
            open_.remove(z)
        for q in by.get(t, [])[:2]:
            if len(open_) < SLOTS:
                open_.append((t + int(x[q]), eq / SLOTS, r[q] - COST / 100))
                n += 1
        curve.append(eq)
    eqs = np.array(curve)
    mon = {}
    for d, v in zip(D[start:], eqs):
        mon[d[:6]] = v
    v = np.array([1.0] + list(mon.values()))
    m = v[1:] / v[:-1] - 1
    dd = (eqs / np.maximum.accumulate(eqs) - 1).min()
    y = eqs[-1] / eqs[-min(246, len(eqs))] - 1
    return {"거래": n, "총": round(float(eqs[-1] - 1) * 100, 1), "최근1년": round(float(y) * 100, 1), "월평균": round(float(m.mean()) * 100, 2),
            "번 달": round(float((m > 0).mean()) * 100), "3% 넘은 달": round(float((m >= 0.03).mean()) * 100), "최대낙폭": round(float(dd) * 100, 1)}


def flows(ev, D):
    """신호 날 외국인·기관 순매수 (네이버 투자자 동향). 안 되면 빈 값"""
    def one(z):
        code, d = z
        try:
            js = data._get(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=5&bizdate={d}").json()
            x = next((x for x in js if str(x.get("bizdate")) == d), None)
            return (data._n(x.get("foreignerPureBuyQuant")), data._n(x.get("organPureBuyQuant"))) if x else None
        except Exception:  # noqa: BLE001
            return None
    if not ev:
        return []
    if not any(one(z) for z in ev[:: max(1, len(ev) // 12)][:12]):
        return [None] * len(ev)
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, ev))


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
    val = np.nan_to_num(c * v)
    lag = lambda a, n: np.concatenate([np.full((N, n), np.nan), a[:, :-n]], 1)  # noqa: E731
    a20 = lag(ma(val, 20), 1)
    prev = lag(c, 1)
    chg = c / prev - 1
    sg = val / np.where(a20 > 0, a20, np.nan)
    pos = np.where(h > l, (c - l) / (h - l), 0.5)
    wick = (h - c) / c
    bad = (l < prev * 0.69) | (h > prev * 1.31)
    rank = (-val).argsort(0).argsort(0)
    hs, ls = np.nan_to_num(h, nan=0), np.nan_to_num(l, nan=1e12)
    hi250, hi120, lo120 = roll(hs, 250, np.max), roll(hs, 120, np.max), roll(ls, 120, np.min)
    hi20, lo10 = roll(hs, 20, np.max), roll(ls, 10, np.min)
    m5, m20, m60, m120 = ma(c, 5), ma(c, 20), ma(c, 60), ma(c, 120)
    liq = a20 >= 1e9
    quiet = roll(np.nan_to_num(sg), 20, np.max) < 3
    A = (rank < 100) & (chg >= 0.05)
    B3 = np.array([A[sid == s].sum(0) for s in range(len(names))]) if names else np.zeros((1, T))
    secon = np.where(sid[:, None] >= 0, (B3 >= 3)[sid], False)
    nz = lambda a: np.nan_to_num(a, nan=0.0)  # noqa: E731
    big15 = nz(chg) >= 0.15
    big10 = nz(chg) >= 0.10
    cnt15, cnt10 = roll(big15.astype(float), 20, np.sum), roll(big10.astype(float), 30, np.sum)
    near = (c >= hi250 * 0.95) & (hi20 < hi250 * 0.999)      # 1년 고점 코앞, 고점은 20일보다 전(기간 조정)
    clean = (c > o) & (wick <= 0.01)
    sj = (rank < 50) & near & clean & (sg >= 2) & (chg >= 0.02)
    lo_after = lo10
    half = (hi20 + lo_after) / 2
    drop = 1 - lo_after / hi20
    dd20 = 1 - c / hi20
    yb = lag(big15.astype(float), 1) == 1
    yclean = lag(((wick <= 0.02) & (rank < 50)).astype(float), 1) == 1
    first = lambda S: S & ~(lag(S.astype(float), 1) == 1)  # noqa: E731
    SETS = {
        "비교: 거래되는 종목 아무거나": liq & (c > 0),
        "비교: 거래대금 50위 안 아무거나": rank < 50,
        "종가1: 신고가 코앞·긴 조정·윗꼬리 없는 양봉·대금 2배": sj,
        "종가1+: 위 조건 + 같은 업종 3종목 동반 상승": sj & secon,
        "종가2: 대금 50위 안, 고가로 끝난 5% 이상 상승": (rank < 50) & (wick <= 0.003) & (chg >= 0.05),
        "종가3: 신고가·대금 50위·정배열·업종 동반 상승": (rank < 50) & (c > hi250) & (m5 > m20) & (m20 > m60) & secon,
        "종가4: 최근 3일 안 대금 1등급 급등주의 숨 고르기": ((lag(((rank < 20) & (chg >= 0.10)).astype(float), 1) == 1) | (lag(((rank < 20) & (chg >= 0.10)).astype(float), 2) == 1))
        & (chg <= 0) & (chg > -0.07) & (val < lag(val, 1)) & (c > m5),
        "눌림1: 전날 15% 이상 급등 마감, 오늘 0~-7%": yb & yclean & (chg <= 0) & (chg > -0.07),
        "눌림2: 급등 끼(15%↑ 2번) 종목이 25% 이상 하락, 120일선 위 음봉": first((cnt15 >= 2) & (dd20 >= 0.25) & (c < m20 * 0.95) & (c > m120)) & (c < o) & liq,
        "눌림3: 강했던 종목(10%↑ 3번)이 고점에서 20~40% 하락": first((cnt10 >= 3) & (dd20 >= 0.20) & (dd20 < 0.40)) & liq,
        "눌림4: 15% 이상 빠진 뒤 하락폭 절반 회복": (rank < 100) & (drop >= 0.15) & (c >= half) & (prev < half) & (sg >= 1),
        "후보A: 동반 상승 업종의 신고가 (지난 검증 생존)": secon & liq & (sg >= 2) & (c > hi250) & (prev <= hi250) & (chg < 0.25),
        "후보B: 첫 급증 + 반년 횡보 돌파 (지난 검증 생존)": liq & (sg >= 3) & (chg >= 0.03) & (chg <= 0.2) & (pos >= 0.7) & quiet & (hi120 / lo120 < 1.5) & (c > hi120) & (prev <= hi120),
    }
    nd, ab, idx = index_gates(D)

    def over5(code):
        ds = sorted(idx[code])
        cc = [idx[code][d] for d in ds]
        return {d for q, d in enumerate(ds) if q >= 4 and cc[q] > sum(cc[q - 4:q + 1]) / 5}
    f5 = over5("^KS11") & over5("^KQ11")
    G1 = np.array([d in nd for d in D])
    G5 = np.array([d in f5 for d in D])
    split = T - 420
    start = 250
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[start], "to": D[-1], "split": D[split],
           "방어 아닌 날": round(float(G1[start:].mean()) * 100), "지수 5일선 위인 날": round(float(G5[start:].mean()) * 100), "sets": {}}
    okF = np.ones((N, T), bool)
    for j in range(1, H + 1):
        s = np.zeros((N, T), bool)
        s[:, :-j] = ~bad[:, j:]
        okF &= s
    base = okF & ~bad & np.isfinite(chg) & (nz(chg) < 0.29)
    base[:, :start] = False
    for name, S in SETS.items():
        k, i = np.where(S & base)
        e = c[k, i]
        row = {"per_day": round(len(i) / (T - start), 2)}
        if len(e):
            R, X, gap, best = exits(k, i, e, o, h, l, c)
            Q0 = G1[i] & G5[i]
            for lab, Q in (("전체", np.ones(len(e), bool)), ("방어 제외", G1[i]), ("지수 5일선 위", G5[i]), ("둘 다", Q0),
                           ("앞구간·방어 제외", G1[i] & (i < split - H)), ("확인구간·방어 제외", G1[i] & (i >= split)), ("최근 1년", i >= T - 246)):
                z = {p: summ(R[p][Q] * 100 - COST, i[Q]) for p in PLANS}
                if Q.sum() >= 30:
                    z["다음날 시가"] = {"오른 비율": round(float((gap[Q] > 0).mean()) * 100, 1), "평균": round(float(gap[Q].mean()) * 100, 2)}
                    z["손절5% 전 5일 안 기회"] = {f"+{w}%": round(float((best[Q] >= w / 100).mean()) * 100, 1) for w in (3, 5, 10, 20)}
                row[lab] = z
            if not name.startswith("비교: 거래되는"):
                row["계좌"] = {g: {p: account(i[Q], R[p][Q], X[p][Q], rank[k, i][Q], D, start) for p in PLANS}
                             for g, Q in (("방어 제외", G1[i]), ("둘 다", Q0)) if Q.sum() >= 30}
            if name[:3] in ("종가1", "후보A", "후보B") and "+" not in name[:4]:
                pick = np.where(G1[i])[0][-1500:]
                fl = flows([(codes[k[q]], D[i[q]]) for q in pick], D)
                ok = np.array([x is not None for x in fl], bool)
                both = np.array([bool(x and x[0] > 0 and x[1] > 0) for x in fl], bool)
                row["수급"] = {"확인된 신호": int(ok.sum()),
                             "외국인·기관 둘 다 삼": {p: summ(R[p][pick[both]] * 100 - COST, i[pick[both]]) for p in PLANS} if both.any() else {},
                             "그 외": {p: summ(R[p][pick[ok & ~both]] * 100 - COST, i[pick[ok & ~both]]) for p in PLANS} if (ok & ~both).any() else {}}
        res["sets"][name] = row
        print(name, len(i), flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
