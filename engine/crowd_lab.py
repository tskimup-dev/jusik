"""돈이 몰린 종목을 다음 날 시가에 사면 익절 기회가 오는가 (통계만, 종목 이름 없음).
장 마감 뒤 알 수 있는 값만으로 고르고 다음 날 시가 매수. 5거래일 안에 익절선·손절선 중 먼저 닿는 쪽 (같은 날 둘 다면 손절로 봄).
비용 왕복 0.5%. 한계: 일봉이라 장중 순위·장중 진입은 확인 못 함, 상장폐지 종목 없음."""
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
from audit_lab import pool  # noqa: E402
from overhaul_lab import index_gates  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "crowd_result.json"
COST, HOLD = 0.5, 5
PLANS = [(3, 3), (5, 3), (5, 5), (10, 5), (None, 5), (None, None)]


def summ(x, day):
    """x: 거래별 수익률. t값은 같은 날 신호를 하나로 묶어 계산 (한날 몰린 신호를 부풀리지 않게)"""
    if len(x) < 30:
        return {"n": int(len(x))}
    _, inv = np.unique(day, return_inverse=True)
    m = np.bincount(inv, x) / np.bincount(inv)
    gp, gl = x[x > 0].sum(), -x[x < 0].sum()
    return {"n": int(len(x)), "days": int(len(m)), "win": round(float((x > 0).mean()) * 100, 1), "avg": round(float(x.mean()), 2),
            "med": round(float(np.median(x)), 2), "pf": round(float(gp / gl), 2) if gl else None,
            "day_avg": round(float(m.mean()), 2), "t": round(float(m.mean() / m.std(ddof=1) * math.sqrt(len(m))), 1)}


def main():
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 1500)
            return b if len(b) >= 100 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        Bars = [b for b in ex.map(one, items) if b]
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(Bars) * 0.3)
    ix = {d: i for i, d in enumerate(D)}
    N, T = len(Bars), len(D)
    M = {k: np.full((N, T), np.nan) for k in "ohlcv"}
    for k, b in enumerate(Bars):
        for x in b:
            i = ix.get(x["d"])
            if i is not None and x["v"] > 0:
                for f in "ohlcv":
                    M[f][k, i] = x[f]
    o, h, l, c = (M[f] for f in "ohlc")
    val = np.nan_to_num(c * M["v"])
    cs = np.concatenate([np.zeros((N, 1)), np.cumsum(val, 1)], 1)
    avg20 = np.full((N, T), np.nan)
    avg20[:, 20:] = (cs[:, 20:-1] - cs[:, :-21]) / 20   # 오늘 뺀 앞 20일
    prev = np.full((N, T), np.nan)
    prev[:, 1:] = c[:, :-1]
    chg = c / prev - 1
    bad = np.nan_to_num((l < prev * 0.69) | (h > prev * 1.31)).astype(bool)
    rank = (-val).argsort(0).argsort(0)
    top = np.where(h > l, (c - l) / np.where(h > l, h - l, 1), 0.5)
    surge = val / np.where(avg20 > 0, avg20, np.nan)
    nd, ab, _ = index_gates(D)
    G = np.array([d in nd for d in D])
    liq = avg20 >= 1e9
    hot = liq & (surge >= 5) & (val >= 1e10) & (chg >= 0.05)
    SETS = {
        "비교: 거래되는 종목 아무거나": liq,
        "거래대금 상위 30위": rank < 30,
        "거래대금 상위 30위 + 3% 이상 상승": (rank < 30) & (chg >= 0.03),
        "거래대금 5배 급증 + 5% 이상 상승": hot,
        "위 + 고가 근처 마감": hot & (top >= 0.75),
        "위 + 상한가 근처 제외": hot & (top >= 0.75) & (chg < 0.2),
        "상위 100위 + 3배 급증 + 3% 이상 상승": (rank < 100) & (surge >= 3) & (chg >= 0.03),
    }
    # 결과: (종목, 신호일) → 계획별 수익률
    R = {p: np.full((N, T), np.nan) for p in PLANS}
    touch = {k: np.zeros((N, T), bool) for k in (3, 5, 10)}
    ent = np.full((N, T), np.nan)
    ent[:, :-1] = o[:, 1:]
    okay = np.isfinite(ent) & (ent < c * 1.25)
    for j in range(1, HOLD + 1):   # 이후 5일 자료가 온전하고 이상한 일봉이 없는 것만
        s = np.zeros((N, T), bool)
        s[:, :-j] = np.isfinite(c[:, j:]) & ~bad[:, j:]
        okay &= s
    okay &= ~bad & np.isfinite(chg)
    sh = lambda a, j: np.concatenate([a[:, j:], np.full((N, j), np.nan)], 1)  # noqa: E731
    with np.errstate(invalid="ignore"):
        for k in touch:
            for j in range(1, HOLD + 1):
                touch[k] |= sh(h, j) >= ent * (1 + k / 100)
        for tp, sl in PLANS:
            r = R[(tp, sl)]
            for j in range(1, HOLD + 1):
                O, H, L = sh(o, j), sh(h, j), sh(l, j)
                op = np.isnan(r)
                if sl:
                    S = ent * (1 - sl / 100)
                    hit = op & (L <= S)
                    r[hit] = (np.minimum(O, S) / ent - 1)[hit]
                    op = np.isnan(r)
                if tp:
                    P = ent * (1 + tp / 100)
                    hit = op & (H >= P)
                    r[hit] = (np.maximum(O, P) / ent - 1)[hit]
            op = np.isnan(r)
            r[op] = (sh(c, HOLD) / ent - 1)[op]
            r *= 100
            r -= COST
    dd = np.broadcast_to(np.arange(T), (N, T))
    P = lambda p: f"익절 {p[0]}% / 손절 {p[1]}%" if p[0] and p[1] else (f"5일 보유, 손절 {p[1]}%" if p[1] else "5일 보유")  # noqa: E731
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[20], "to": D[-1], "sets": {}}
    for name, S in SETS.items():
        S = S & okay
        row = {"touch": {f"+{k}%": round(float(touch[k][S].mean()) * 100, 1) for k in touch}}
        gap = np.nan_to_num(ent / c - 1)
        for lab, cond in (("전체", True), ("방어 제외", G), ("방어", ~G), ("최근 1년", dd >= T - 252), ("시가 갭 3% 미만", gap < 0.03),
                          ("방어 제외+갭 3% 미만", G & (gap < 0.03)), ("방어 제외+갭 3% 미만+최근 1년", G & (gap < 0.03) & (dd >= T - 252))):
            Q = S & cond
            row[lab] = {P(p): summ(R[p][Q], dd[Q]) for p in PLANS}
        res["sets"][name] = row
        print(name, row["touch"], row["전체"][P((5, 3))], flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
