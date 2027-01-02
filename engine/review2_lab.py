"""2차 심사(2027-01-02)의 지적과 제안을 같은 자료로 확인 (통계만, 종목 이름 없음). 지금 규칙을 바꾸려는 시험이 아니라, 지적이 맞는지와 제안이 효과가 있는지 보는 것.

받아들이는 기준은 심사 문서에 적힌 것을 그대로 씀 (결과 보기 전에 정해진 것)
- 낙폭 줄이기 3가지: 두 기간 모두 최대 낙폭 15% 이상 감소, 샤프 유지 이상, 복리수익 80% 이상·거래 70% 이상 유지, 평균 투자금이 같은 '똑같이 줄이기'보다 낙폭이 얕음
- 함께 움직이는 종목 계산: 두 기간 모두 샤프가 지금 이상이고 낙폭이 지금보다 깊지 않음
- ETF 규칙(C)을 섞기: 두 기간 모두 샤프·최대 낙폭·나쁜 5% 날의 평균 손실이 모두 나아짐 (같은 비중을 현금으로 둔 것과 비교)
- 인버스(D): 갖고 있는 것을 10%·20% 줄여 현금으로 둔 것과 견줘 나쁜 5% 날의 손실이 5% 이상 더 줄어듦
- 인버스 고르기를 우연히 했을 때: 신호 날짜를 통째로 밀어 66가지 가운데 고르기를 1,000번 되풀이. 실제 값이 위 5% 안
"""
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import NormalDist

import numpy as np

import bench
import data
import etf
from early_lab import roll
from improve_lab import chg_n, series
from inverse_lab import avg, load

LAB = Path(__file__).resolve().parent.parent / "lab"
OUT = LAB / "review2_result.json"


def etf_days(say):
    """ETF 규칙(60일 새 고점 + 거래대금 1.5배, −7%/+14%/5일, 동시 3개)의 날마다 수익률 {날짜: r}. etf_lab 과 같은 식"""
    from close_lab import ma
    from quality_lab import lag
    items = etf.etf_list()

    def one(x):
        try:
            b = data.naver_daily(x["code"], 2700)
            return (x, b) if len(b) >= 120 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [g for g in ex.map(one, items) if g]
    k0 = next(i for i, (x, _) in enumerate(got) if x["code"] == "069500")
    D = [b["d"] for b in got[k0][1]]
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(got), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, (_, b) in enumerate(got):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    cl = c.copy()
    for i in range(1, T):
        cl[:, i] = np.where(np.isfinite(cl[:, i]), cl[:, i], cl[:, i - 1])
    prev = lag(cl)
    chg = np.nan_to_num(c / prev - 1)
    val = np.nan_to_num(c * v)
    X = np.where(np.isfinite(c) & np.isfinite(prev), chg, np.nan)[:, -250:]
    grp = -np.ones(N, int)
    order = np.argsort(-val[:, -60:].sum(1))
    for k in order:
        if grp[k] >= 0:
            continue
        grp[k] = k
        for q in order:
            if grp[q] < 0:
                w = np.isfinite(X[k]) & np.isfinite(X[q])
                if w.sum() >= 100 and np.corrcoef(X[k, w], X[q, w])[0, 1] >= .97:
                    grp[q] = k
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    ok = (np.nan_to_num(ma(val, 20)) >= 1e9) & np.isfinite(c) & (np.cumsum(np.isfinite(c), 1) > 70) & (np.abs(chg) < .29)
    sig = ok & (c > roll(np.nan_to_num(h), 60, np.max)) & (vr >= 1.5) & (chg >= .01)
    cash, hold, last, out, n = 1., [], 1., {}, 0
    for i in range(260, T):
        keep = []
        for k, e, amt, day in hold:
            px = None
            if np.isfinite(c[k, i]):
                if l[k, i] <= e * .93:
                    px = min(o[k, i], e * .93)
                elif h[k, i] >= e * 1.14:
                    px = max(o[k, i], e * 1.14)
            if px is None and i - day >= 5:
                px = cl[k, i]
            if px:
                cash += amt * (px / e - .002)
                n += 1
            else:
                keep.append((k, e, amt, day))
        hold = keep
        now = cash + sum(a * cl[k, i] / e for k, e, a, _ in hold)
        for k in sorted(np.where(sig[:, i])[0], key=lambda k: -val[k, i]):
            if len(hold) >= 3:
                break
            if any(grp[q[0]] == grp[k] for q in hold):
                continue
            amt = min(now / 3, cash)
            if amt > 1e-9:
                cash -= amt
                hold.append((k, float(c[k, i]), amt, i))
        out[D[i]] = now / last - 1
        last = now
    say("ETF 거래", n, "누적", round(last, 2))
    return out


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, N, W, c, cl, o, L, say, slim, COST = M.D, M.T, M.N, M.W, M.c, M.cl, M.o, bench.L, bench.say, M.slim, bench.COST
    rg = np.random.default_rng(29)
    R0 = np.nan_to_num(np.clip(M.chg, -.3, .3))
    mk = R0.mean(0)
    dev = R0 - mk[None, :]

    # ---------- 계좌: 판 것 먼저, 그다음 삼 ----------
    def sim(trs, a, b, slots=5, size=None, corr=None, more=0., scale=1.):
        """size(k, i): 비중(계좌 비율), corr(k, 보유 목록, i): 비중 배수(0이면 안 삼), more: 비용 더하기(%), scale: 똑같이 줄이기"""
        by = {}
        for t in trs:
            if a <= t[0] <= b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets, inv = 1., [], [], [], []
        for i in range(a, b + 1):
            keep, mark = [], 0.
            for t, amt in hold:
                if t[2] <= i and not t[6]:
                    cash += amt * (1 + (t[4] - more) / 100)
                    rets.append(t[4] - more)
                    continue
                w = amt * float(cl[t[1], i]) / t[3]
                if i == b:
                    w *= 1 - (COST + more) / 100
                    rets.append((w / amt - 1) * 100)
                mark += w
                keep.append((t, amt))
            hold, now = keep, cash + mark
            if i < b:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= slots or any(p[0][1] == t[1] for p in hold):
                        continue
                    f = (size(t[1], i) if size else 1 / slots) * scale
                    if corr:
                        f *= corr(t[1], [p[0][1] for p in hold], i)
                    amt = min(now * f, cash)
                    if amt > 1e-9:
                        cash -= amt
                        mark += amt
                        hold.append((t, amt))
            inv.append(mark / now)
            eq.append(now)
        return np.array(eq), rets, float(np.mean(inv))

    def stat(trs, a, b, **kw):
        eq, rets, inv = sim(trs, a, b, **kw)
        s = L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}
        return {**slim(s), "투자 비중%": round(100 * inv, 1)}
    both = lambda trs, **kw: {w: stat(trs, *W[w], **kw) for w in W}  # noqa: E731
    daily = lambda trs, a, b, **kw: (lambda e: e / np.concatenate([[1.], e[:-1]]) - 1)(sim(trs, a, b, **kw)[0])  # noqa: E731
    P = M.peer.astype(float)
    A0, B0 = M.collect(M.fr(M.nsec0), M.MO), M.collect(M.ab(M.nsec0), M.SW)
    A, B = M.collect(M.fr(P), M.MO), M.collect(M.ab(P) & (M.chg < .10), M.SW)
    old, new = both(A0 + B0), both(A + B)
    say("원본", old, "지금", new)
    res = {"원본": old, "지금": new}

    # ---------- 01·02 지금 규칙의 비용, 원본과의 차이, 우연 ----------
    res["비용"] = {f"{COST + m:.1f}%": both(A + B, more=m) for m in (0., .3, .5, 1.)}
    gap = {}
    for w, (a, b) in {**W, "최근 1년": (T - 250, T - 1)}.items():
        x, y = daily(A + B, a, b), daily(A0 + B0, a, b)
        for blk in (20, 40, 60):
            n = math.ceil(len(x) / blk)
            s = rg.integers(0, len(x) - blk, (5000, n))
            idx = (s[:, :, None] + np.arange(blk)).reshape(5000, -1)[:, :len(x)]
            u, v = x[idx], y[idx]
            an = (u.mean(1) - v.mean(1)) * 250 * 100
            sh = (u.mean(1) / u.std(1) - v.mean(1) / v.std(1)) * math.sqrt(250)
            q = lambda z: [round(float(np.quantile(z, p)), 2) for p in (.025, .5, .975)]  # noqa: E731
            gap.setdefault(w, {})[f"{blk}일씩"] = {"연 수익 차이(%p)": q(an), "샤프 차이": q(sh), "지금이 나은 비율%": round(100 * float((sh > 0).mean()), 1)}
    res["지금−원본 차이"] = gap
    sh = []
    for nm, keys in (("improve", ("손실 줄이기", "종목 찾기", "새 규칙")), ("review", ("제안",)), ("combine", ("표",)), ("nextday", ("표",))):
        try:
            d = json.loads((LAB / f"{nm}_result.json").read_text(encoding="utf-8"))
            sh += [x["최근"]["sharpe"] for k in keys for x in d.get(k) or [] if (x.get("최근") or {}).get("sharpe") not in (None, -9, -9.)]
        except Exception as e:  # noqa: BLE001
            say(nm, type(e).__name__)
    first = [x["all"]["sharpe"] for x in json.loads((LAB / "rank_result.json").read_text(encoding="utf-8"))["table"] if (x.get("all") or {}).get("sharpe") not in (None, -9)]
    nd = NormalDist()
    a, b = W["최근"]
    mm = np.array(L.months(sim(A + B, a, b)[0], D[a:b + 1]))
    sr, z = mm.mean() / mm.std(ddof=1), (mm - mm.mean()) / mm.std(ddof=1)
    dsr = {}
    for nm, S in (("이번 변형만", sh), ("처음 76가지까지 모두", sh + first)):
        n = len(S)
        sr0 = np.std(np.array(S) / math.sqrt(12), ddof=1) * ((1 - .5772) * nd.inv_cdf(1 - 1 / n) + .5772 * nd.inv_cdf(1 - 1 / (n * math.e)))
        st = (sr - sr0) * math.sqrt(len(mm) - 1) / math.sqrt(max(1e-9, 1 - float((z ** 3).mean()) * sr + (float((z ** 4).mean()) - 1) / 4 * sr ** 2))
        dsr[nm] = {"가짓수": n, "우연 문턱(연 샤프)": round(float(sr0 * math.sqrt(12)), 2), "우리(연 샤프)": round(float(sr * math.sqrt(12)), 2), "DSR%": round(100 * nd.cdf(float(st)), 1)}
    res["DSR"] = dsr
    # 원본에서 같은 수만큼 아무 거래나 뺐을 때
    gain = lambda s: min(s[w]["sharpe"] - old[w]["sharpe"] for w in W)  # noqa: E731
    keepA, keepB = len(A) / len(A0), len(B) / len(B0)
    luck = [gain(both([t for t in A0 if rg.random() < keepA] + [t for t in B0 if rg.random() < keepB])) for _ in range(300)]
    res["아무 거래나 빼기"] = {"지금 규칙의 샤프 개선(두 기간 중 작은 쪽)": round(gain(new), 2), "아무거나 뺀 300번": [round(float(np.quantile(luck, q)), 2) for q in (.05, .5, .95, .99)], "지금보다 나은 비율%": round(100 * float(np.mean(np.array(luck) >= gain(new))), 1)}
    say("우연", dsr, res["아무 거래나 빼기"])

    # ---------- 03 함께 움직이는 종목 계산 ----------
    def peers(kind):
        out, self_ = np.zeros((N, T)), M.act.astype(float)
        for s in range(140, T, 20):
            live = np.where(M.v20[:, s - 1] >= L.MINVAL)[0]
            good_day = np.isfinite(c[live][:, s - 120:s]).sum(1) >= 100
            x = R0[live, s - 120:s] if kind == "회귀" else dev[live, s - 120:s]
            if kind == "회귀":
                g = mk[s - 120:s] - mk[s - 120:s].mean()
                x = x - x.mean(1, keepdims=True)
                x = x - ((x @ g) / (g @ g))[:, None] * g[None, :]
            x = (x - x.mean(1, keepdims=True)) / (x.std(1, keepdims=True) + 1e-9)
            C = x @ x.T / 120
            if kind == "회귀":
                C[:, ~good_day] = -1
            np.fill_diagonal(C, -1)
            n = min(15, len(live) - 1)
            idx = np.argpartition(-C, n, axis=1)[:, :n]
            good = np.take_along_axis(C, idx, 1) >= .3
            e = min(T, s + 20)
            act = M.act[live][:, s:e]
            cnt = np.stack([(act[idx[:, q]] & good[:, q:q + 1]) for q in range(n)]).sum(0)
            if kind == "비율":
                m = good.sum(1)[:, None]
                out[live, s:e] = np.where((m >= 5) & (cnt >= 2) & (cnt >= .2 * m), 9, 0)
            else:
                out[live, s:e] = cnt + (0 if kind == "자기 빼기" else act)
        return out
    alt = []
    for kind, nm in (("회귀", "시장 회귀를 뺀 나머지로 묶기"), ("비율", "자기 빼고 2개 이상이면서 20% 이상"), ("자기 빼기", "자기를 빼고 세기(단타 3개·스윙 2개)")):
        Q = peers(kind)
        st = both(M.collect(M.fr(Q), M.MO) + M.collect(M.ab(Q) & (M.chg < .10), M.SW))
        alt.append({"이름": nm, **st, "통과": all(st[w]["sharpe"] >= new[w]["sharpe"] and st[w]["mdd"] >= new[w]["mdd"] for w in W)})
        say(nm, {w: (s["n"], s["avg"], s["mdd"], s["sharpe"]) for w, s in st.items()})
    res["함께 움직이는 종목 계산"] = alt

    # ---------- 07 낙폭 줄이기 ----------
    sd = np.full((N, T), np.nan)
    w20 = np.lib.stride_tricks.sliding_window_view(R0, 20, axis=1)
    sd[:, 20:] = w20[:, :-1].std(2)
    size = lambda k, i: min(.2, .005 / max(1e-4, float(sd[k, i])))  # noqa: E731

    def near(k, held, i):
        best = -1.
        for q in held:
            x, y = R0[k, i - 60:i], R0[q, i - 60:i]
            w = np.isfinite(c[k, i - 60:i]) & np.isfinite(c[q, i - 60:i])
            if w.sum() >= 50:
                best = max(best, float(np.corrcoef(x[w], y[w])[0, 1]))
        return 0. if best >= .75 else .5 if best >= .6 else .75 if best >= .4 else 1.
    early, twice, half = [], 0, []
    for t in B:
        k, i = t[1], t[0]
        j = i + 5
        if j + 1 < T and t[2] > j:
            path = [float(cl[k, q]) / t[3] - 1 for q in range(i + 1, j + 1)]
            if max(path) < .03 and path[-1] <= -.02 and np.isfinite(o[k, j + 1]):
                early.append((t[0], k, j + 1, t[3], (float(o[k, j + 1]) / t[3] - 1) * 100 - COST, t[5], False))
                continue
        early.append(t)
    for t in B:      # 같은 날 손절과 익절에 모두 닿은 것
        k, x = t[1], t[2]
        both_hit = not t[6] and np.isfinite(M.l[k, x]) and M.l[k, x] <= t[3] * .9 and M.h[k, x] >= t[3] * 1.2
        twice += both_hit
        half.append((*t[:4], max(float(o[k, x]), t[3] * 1.2) / t[3] * 100 - 100 - COST, *t[5:]) if both_hit else t)
    cuts = []
    for nm, trs, kw in (("변동성만큼 작게(0.5%÷20일 흔들림)", A + B, dict(size=size)), ("비슷하게 움직이는 보유 종목이 있으면 줄이기", A + B, dict(corr=near)), ("스윙: 5일 동안 힘이 없으면 정리", A + early, {})):
        st = both(trs, **kw)
        flat = {w: stat(A + B, *W[w], scale=min(1., st[w]["투자 비중%"] / new[w]["투자 비중%"])) for w in W}
        ok = all(st[w]["mdd"] >= new[w]["mdd"] * .85 and st[w]["sharpe"] >= new[w]["sharpe"] and st[w]["total"] >= new[w]["total"] * .8 and st[w]["n"] >= new[w]["n"] * .7 and st[w]["mdd"] > flat[w]["mdd"] for w in W)
        cuts.append({"이름": nm, **st, "똑같이 줄이기": flat, "통과": ok})
        say(nm, {w: (s["n"], s["avg"], s["total"], s["mdd"], s["sharpe"]) for w, s in st.items()}, {w: (s["total"], s["mdd"], s["sharpe"]) for w, s in flat.items()}, ok)
    res["낙폭 줄이기"] = cuts
    res["하루에 손절·익절 모두 닿음"] = {"건수": int(twice), "스윙 전체": len(B), "익절 먼저로 보면": both(A + half)}

    # ---------- 04·08 비중 섞기 ----------
    def line(r):
        r = np.asarray(r)
        e = np.cumprod(1 + r)
        bad = np.sort(r)[:max(1, len(r) // 20)]
        return {"누적": round(100 * float(e[-1] - 1), 1), "낙폭": round(100 * float((e / np.maximum.accumulate(np.maximum(e, 1)) - 1).min()), 1), "샤프": round(float(r.mean() / r.std() * math.sqrt(250)), 2) if r.std() else 0., "나쁜 5% 날": round(100 * float(bad.mean()), 2)}
    E = etf_days(say)
    mix = {}
    for w, (a, b) in W.items():
        rA, rB = daily(A, a, b), daily(B, a, b)
        rC = np.array([E.get(d, 0.) for d in D[a:b + 1]])
        one = {"A만": line(rA), "B만": line(rB), "C만": line(rC), "A·B를 한 계좌": line(daily(A + B, a, b))}
        for p, q in ((.5, .5), (.6, .4), (.4, .6)):
            one[f"A {p:.0%}·B {q:.0%}"] = line(p * rA + q * rB)
        for p, q, s in ((.15, .15, .2), (.2, .2, .3), (.3, .3, .4)):
            one[f"A {p:.0%}·B {q:.0%}·C {s:.0%}"] = line(p * rA + q * rB + s * rC)
            one[f"A {p:.0%}·B {q:.0%}·C 자리 현금"] = line(p * rA + q * rB)
        AB = daily(A + B, a, b)
        for s in (.2, .3, .5):
            one[f"한 계좌(A·B) {1 - s:.0%} + C {s:.0%}"] = line((1 - s) * AB + s * rC)
            one[f"한 계좌(A·B) {1 - s:.0%} + 현금"] = line((1 - s) * AB)
        one["함께 움직인 정도"] = {"A-B": round(float(np.corrcoef(rA, rB)[0, 1]), 2), "AB-C": round(float(np.corrcoef(AB, rC)[0, 1]), 2)}
        mix[w] = one
        say("섞기", w, one)
    y = next(i for i, d in enumerate(D) if d >= "20260101")
    AB, rC = daily(A + B, y, T - 1), np.array([E.get(d, 0.) for d in D[y:]])
    mix["2026년"] = {"A·B를 한 계좌": line(AB), "C만": line(rC), **{f"한 계좌(A·B) {1 - s:.0%} + C {s:.0%}": line((1 - s) * AB + s * rC) for s in (.2, .3, .5)}}
    res["섞기"] = mix

    # ---------- 09 인버스: 현금으로 줄인 것과 견주기 ----------
    DI, X, I = load("코스피200")
    cI = X["c"]
    m20, m60 = avg(cI, 20), avg(cI, 60)
    us = chg_n(np.asarray(series("^GSPC", DI, True), float), 1)
    sig = np.nan_to_num((cI < m20) & (m20 < m60) & (us <= -.01)).astype(bool)
    pI, rD, onD, n_sig = {d: i for i, d in enumerate(DI)}, {}, set(), 0
    i = 130
    while i < len(DI) - 1:
        if not sig[i]:
            i += 1
            continue
        e, last, n_sig = I["c"][i], I["c"][i], n_sig + 1
        for t in range(i + 1, min(len(DI) - 1, i + 3) + 1):
            px = min(I["o"][t], e * .95) if I["l"][t] <= e * .95 else max(I["o"][t], e * 1.2) if I["h"][t] >= e * 1.2 else I["c"][t]
            end = I["l"][t] <= e * .95 or I["h"][t] >= e * 1.2 or t == i + 3
            rD[DI[t]] = px / last - 1 - (.002 if end else 0)
            onD.add(DI[t])
            last = px
            if end:
                break
        i = t
    hedge = {}
    for w, (a, b) in W.items():
        eq, _, _ = sim(A + B, a, b)
        r = eq / np.concatenate([[1.], eq[:-1]]) - 1
        on = np.array([d in onD for d in D[a:b + 1]]) & (r != 0)
        d_ = np.array([rD.get(d, 0.) for d in D[a:b + 1]])
        box = {"그대로": line(r), "인버스와 겹친 날": int(on.sum()), "그중 계좌가 잃은 날": int((on & (r < 0)).sum()), "잃은 날 인버스가 번 비율%": round(100 * float((d_[on & (r < 0)] > 0).mean()), 1) if (on & (r < 0)).any() else None}
        for s in (.1, .2):
            box[f"{s:.0%} 현금"] = line(np.where(on, (1 - s) * r, r))
            box[f"{s:.0%} 인버스"] = line(np.where(on, (1 - s) * r + s * d_, r))
        bad = lambda q: float(np.sort(q[on])[:max(1, int(on.sum()) // 20)].mean() * 100) if on.any() else 0.  # noqa: E731
        box["겹친 날만 나쁜 5%"] = {"그대로": round(bad(r), 2), "20% 현금": round(bad(.8 * r), 2), "20% 인버스": round(bad(.8 * r + .2 * d_), 2)}
        hedge[w] = box
        say("인버스 막기", w, box)
    res["인버스로 막기"] = {"신호": n_sig, **hedge}

    # ---------- 10 인버스를 우연히 골랐을 때 ----------
    from inverse2_lab import EXITS
    low20 = np.array([np.nan] * 20 + [X["l"][i - 20:i].min() for i in range(20, len(DI))])
    r1, r5, m5 = chg_n(cI, 1), chg_n(cI, 5), avg(cI, 5)
    sox = chg_n(np.asarray(series("^SOX", DI, True), float), 1)
    down = (cI < m20) & (m20 < m60)
    S = [np.nan_to_num(q).astype(bool) for q in (down, cI < m20, down & (r1 < 0), down & (r1 <= -.01), down & (r1 > 0), (cI < m20) & (r1 <= -.01), (cI < m5) & (m5 < m20), down & (cI < low20), down & (us <= -.01), down & (sox <= -.02), down & (r5 <= -.03))]
    TI = len(DI)
    a0, ct = (next(i for i, d in enumerate(DI) if d >= q and i >= 130) for q in (D[W["옛날"][0]], D[W["최근"][0]]))
    table = []
    for e in EXITS.values():
        end, ret = np.zeros(TI, int), np.zeros(TI)
        for i in range(a0, TI - 1):
            stop, px, t = I["c"][i] * (1 - e["sl"]) if e.get("sl") else 0, None, i
            for t in range(i + 1, min(TI - 1, i + e["hold"]) + 1):
                if e.get("morning"):
                    px = I["o"][t]
                elif I["l"][t] <= stop:
                    px = min(I["o"][t], stop)
                elif e.get("back") and cI[t] > {5: m5, 20: m20}[e["back"]][t]:
                    px = I["c"][t]
                if px:
                    break
            end[i], ret[i] = t, ((px or I["c"][t]) / I["c"][i] - 1) * 100 - .2
        table.append((end, ret))

    def best(shift):
        top = -99.
        for s in S:
            z_ = np.concatenate([np.zeros(a0, bool), np.roll(s[a0:], shift)])
            on = np.where(z_)[0]
            for end, ret in table:
                worst = 99.
                for x, y_ in ((a0, ct - 1), (ct, TI - 1)):
                    q, got = x, []
                    for i in on[(on >= x) & (on < y_)]:
                        if i >= q:
                            got.append(ret[i])
                            q = end[i]
                    worst = min(worst, np.mean(got) if len(got) >= 30 else -99.)
                top = max(top, worst)
        return top
    mine = best(0)
    ref = [best(int(q)) for q in rg.integers(60, TI - a0 - 60, 1000)]
    res["인버스 고르기를 우연히"] = {"실제": round(float(mine), 3), "민 것 1000번": [round(float(np.quantile(ref, q)), 3) for q in (.05, .5, .95)], "실제보다 나은 비율%": round(100 * float(np.mean(np.array(ref) >= mine)), 1)}
    say("인버스 우연", res["인버스 고르기를 우연히"])
    OUT.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, **res}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝")


if __name__ == "__main__":
    main()
