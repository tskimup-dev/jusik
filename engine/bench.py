"""시험용 공통 자료와 계좌 모의 (improve_lab 과 같은 식을 함수로 떼어 낸 것). 규칙·계좌·비용은 모두 같음"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import overhaul_lab as L  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from close_lab import ma  # noqa: E402
from early_lab import roll  # noqa: E402
from improve_lab import COST, COUNT, CUT, OLD0  # noqa: E402
from quality_lab import lag, say  # noqa: E402


def build():
    np.seterr(all="ignore")
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], COUNT)
            return (it["code"], b) if len(b) >= 300 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes, Bars = [x for x, _ in got], [b for _, b in got]
    secs = universe.kr_sectors(print, codes)
    names = sorted({v[0] for v in secs.values()})
    sid0 = np.array([names.index(secs[x][0]) if x in secs else -1 for x in codes])
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    top = max(cnt.values())
    D = sorted(d for d, n in cnt.items() if n >= top * .3)
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(Bars), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan, np.float32) for _ in range(5))
    for k, b in enumerate(Bars):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    del Bars, got
    cl = c.copy()
    for i in range(1, T):
        cl[:, i] = np.where(np.isfinite(cl[:, i]), cl[:, i], cl[:, i - 1])
    say("종목", N, "날", T, D[0], D[-1], "업종", len(names))
    val = np.nan_to_num(c * v)
    rank = (-val).argsort(0).argsort(0)
    prev = lag(c)
    chg = np.nan_to_num(c / prev - 1)
    hs = np.nan_to_num(h, nan=0)
    hi = {n: roll(hs, n, np.max) for n in (20, 60, 250)}
    m = {n: ma(c, n) for n in (10, 20, 60, 120)}
    v20 = np.nan_to_num(ma(val, 20))
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    wick, up = (h - c) / c, c > o
    act = (rank < 100) & (chg >= .05)
    jump = (l < prev * .69) | (h > prev * 1.31)
    cj = np.cumsum(jump, 1)
    taint = np.zeros((N, T), bool)
    taint[:, 120:] = (cj[:, 120:] - cj[:, :-120]) > 0
    taint[:, :120] = cj[:, :120] > 0
    base_ok = ~taint & (v20 >= L.MINVAL) & (chg < .29) & np.isfinite(c)
    fri = np.array([time.strptime(d, "%Y%m%d").tm_wday == 4 for d in D])[None, :]
    day_range = np.nan_to_num(ma((h - l) / c, 20), nan=.05)
    old0 = next(i for i, d in enumerate(D) if d >= OLD0 and i >= 260)
    cut = next(i for i, d in enumerate(D) if d >= CUT)
    W = {"옛날": (old0, cut - 1), "최근": (cut, T - 1)}

    # 함께 움직이는 친구 종목: 시장 전체 움직임을 뺀 수익률이 지난 120일 동안 가장 비슷했던 15종목 (그때까지의 자료만)
    R = np.nan_to_num(np.clip(chg, -.3, .3))
    R = R - R.mean(0, keepdims=True)
    peer = np.zeros((N, T), np.int16)
    for s in range(140, T, 20):
        live = np.where(v20[:, s - 1] >= L.MINVAL)[0]
        x = R[live, s - 120:s].astype(np.float32)
        x = (x - x.mean(1, keepdims=True)) / (x.std(1, keepdims=True) + 1e-9)
        C = x @ x.T / 120
        np.fill_diagonal(C, -1)
        n = min(15, len(live) - 1)
        idx = np.argpartition(-C, n, axis=1)[:, :n]
        good = np.take_along_axis(C, idx, 1) >= .3
        e = min(T, s + 20)
        block = act[live][:, s:e]
        peer[live, s:e] = np.stack([(block[idx[:, q]] & good[:, q:q + 1]) for q in range(n)]).sum(0) + block
    say("친구 종목 계산 끝")

    def nsec_of(sid):
        A = np.zeros((max(1, len(names)), T))
        for s in range(len(names)):
            A[s] = act[sid == s].sum(0)
        return np.where(sid[:, None] >= 0, A[sid], 0)
    nsec0 = nsec_of(sid0)
    near = c / hi[250]
    rest = hi[20] < hi[250] * .999

    def ab(ns, r=50, n1=.95, n2=.93, x1=2., x2=1.5, s1=3, s2=2):
        a = (near >= n1) & rest & up & (wick <= .01) & (vr >= x1) & (rank < r) & (chg >= .02) & (ns >= s1)
        b = (near >= n2) & rest & up & (wick <= .02) & (vr >= x2) & (rank < r) & (chg >= .02) & (ns >= s2)
        return a | b

    def fr(ns, r=50, up5=.05, s=3):
        return (c > hi[60]) & (chg >= up5) & (rank < r) & (ns >= s) & fri

    SW = dict(sl=10, tp=20, hold=20)
    MO = dict(morning=True, hold=1)

    def trade(k, i, ex):
        """한 건의 (판 날, 수익%). 손절 → 익절 → 종가 기준 순서로 보고, 시가가 더 나쁘면 시가로"""
        e = float(c[k, i])
        stop = e * (1 - ex["sl"] / 100) if ex.get("sl") else 0
        tp = e * (1 + ex["tp"] / 100) if ex.get("tp") else 0
        last, best, part, j = e, e, None, 0
        for j in range(1, ex["hold"] + 1):
            t = i + j
            if t >= T:
                return T - 1, last, part, True
            if cj[k, t] > cj[k, i]:
                return None
            O, H_, L_, C_ = (float(a[k, t]) if np.isfinite(a[k, t]) else last for a in (o, h, l, c))
            if ex.get("morning"):
                return t, O, part, False
            if ex.get("trail"):
                stop = max(stop, best * (1 - ex["trail"] / 100))
            if stop and L_ <= stop:
                return t, min(O, stop), part, False
            if ex.get("half") and part is None and H_ >= e * (1 + ex["half"] / 100):
                part = max(O, e * (1 + ex["half"] / 100))
                stop = max(stop, e)
            if tp and H_ >= tp:
                return t, max(O, tp), part, False
            if ex.get("ma20") and C_ < m[20][k, t]:
                return t, C_, part, False
            best = max(best, C_)
            if ex.get("even") and best >= e * (1 + ex["even"] / 100):
                stop = max(stop, e)
            last = C_
        return i + j, last, part, False

    def collect(sig, ex):
        out = []
        for k, i in zip(*np.where(sig & base_ok)):
            if i < old0:
                continue
            z = trade(k, i, ex)
            if z is None:
                continue
            x, px, part, op = z
            e = float(c[k, i])
            px = (px + part) / 2 if part else px
            out.append((int(i), int(k), int(x), e, (px / e - 1) * 100 - COST, float(val[k, i]), op))
        return out

    def sim(trs, a, b, slots=5, frac=.2, size=None, block=None):
        """a~b 사이에 산 거래를 계좌 하나로. size(k, i)=비중 배수, block[i]=그날 새로 살 때의 배수(0이면 쉼)"""
        by = {}
        for t in trs:
            if a <= t[0] <= b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets, last = 1., [], [], [], 1.
        for i in range(a, b + 1):
            g = 1. if block is None else float(block[i])
            if g > 0:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= slots or any(p[0][1] == t[1] for p in hold):
                        continue
                    amt = min(last * frac * g * (size(t[1], i) if size else 1), cash)
                    if amt > 1e-9:
                        cash -= amt
                        hold.append((t, amt))
            keep, mark = [], 0.
            for t, amt in hold:
                if t[2] <= i and not t[6]:
                    cash += amt * (1 + t[4] / 100)
                    rets.append(t[4])
                    continue
                w = amt * float(cl[t[1], i]) / t[3]
                if i == b:
                    w *= 1 - COST / 100
                    rets.append((w / amt - 1) * 100)
                mark += w
                keep.append((t, amt))
            hold = keep
            last = cash + mark
            eq.append(last)
        return np.array(eq), rets

    def stat(trs, a, b, **kw):
        eq, rets = sim(trs, a, b, **kw)
        return L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}

    def both(trs, **kw):
        return {w: stat(trs, *W[w], **kw) for w in W}
    slim = lambda s: {n: s.get(n) for n in ("n", "win", "avg", "total", "mdd", "sharpe", "month_avg", "month_pos", "month_worst")}  # noqa: E731

    Fr, Ab = collect(fr(nsec0), MO), collect(ab(nsec0), SW)
    base = both(Fr + Ab)
    say("원래", {w: (s["n"], s["avg"], s["total"], s["mdd"], s["sharpe"]) for w, s in base.items()})
    return SimpleNamespace(**{k: v for k, v in locals().items() if k not in ("items", "one", "Bars", "got")})
