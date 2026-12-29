"""등급별 검증 (통계만, 종목 이름 없음): 종가 매수 A등급(엄격)·B등급(조금 넓힘)을 시장 단계와 함께 비교.
업종 분류표(종목코드 → 업종, 공개 정보)도 lab/sector_map.json 으로 남겨 PC 프로그램이 같은 분류를 쓰게 함.
비용 왕복 0.5%, 같은 날 익절·손절이 모두 닿으면 손절. 한계: 일봉, 상장폐지 종목 없음, 업종 분류는 현재 기준."""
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
from final_lab import PLANS, account, exits  # noqa: E402
from overhaul_lab import index_gates  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "grade_result.json"
COST, H = 0.5, 20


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
    if sec:
        (OUT.parent / "sector_map.json").write_text(json.dumps({"at": time.strftime("%Y-%m-%d"), "map": {k: v[0] for k, v in sorted(sec.items())}}, ensure_ascii=False), encoding="utf-8")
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
    def rule(near, wk, s_, rk, n_):
        return (c >= hi250 * near) & (hi20 < hi250 * 0.999) & (c > o) & (wick <= wk) & (sg >= s_) & (rank < rk) & (nchg >= 0.02) & (nsec >= n_)
    Aa = rule(0.95, 0.01, 2, 50, 3)
    GR = {"A": Aa, "B(A 제외)": rule(0.93, 0.02, 1.5, 50, 2) & ~Aa, "A+B": Aa | rule(0.93, 0.02, 1.5, 50, 2),
          "B2(업종3, A 제외)": rule(0.93, 0.02, 1.5, 50, 3) & ~Aa, "A+B2": Aa | rule(0.93, 0.02, 1.5, 50, 3),
          "넓게(대금100·업종3)": rule(0.93, 0.02, 1.5, 100, 3)}
    nd, _, _ = index_gates(D)
    ok = np.array([d in nd for d in D])
    split, start = T - 420, 250
    okF = np.ones((N, T), bool)
    for j in range(1, H + 1):
        s = np.zeros((N, T), bool)
        s[:, :-j] = ~bad[:, j:]
        okF &= s
    base = okF & ~bad & np.isfinite(chg) & (nchg < 0.29)
    base[:, :start] = False
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "from": D[start], "to": D[-1], "split": D[split], "months": round((T - start) / 20.6, 1), "grades": {}}
    for name, S in GR.items():
        k, i = np.where(S & base)
        R, X, best = exits(k, i, c[k, i], o, h, l, c, m5, m20)
        row = {"신호": len(i)}
        for lab, Q in (("늘", np.ones(len(i), bool)), ("방어 때만", ~ok[i]), ("방어 아닐 때", ok[i]), ("늘·앞", i < split - H), ("늘·뒤", i >= split)):
            row[lab] = {p: summ(R[p][Q] * 100 - COST, i[Q]) for p in PLANS}
            if Q.sum() >= 20:
                row[lab]["기회"] = {f"+{w}%": round(float((best[Q] >= w / 100).mean()) * 100) for w in (5, 10, 20)}
        row["계좌 5종목"] = {g: {p: account(i[Q], R[p][Q], X[p][Q], rank[k, i][Q], D, start, 5) for p in PLANS[:5]} for g, Q in (("늘", np.ones(len(i), bool)), ("방어 아닐 때", ok[i]))}
        res["grades"][name] = row
        print(name, len(i), flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
