"""국내 지수·업종 ETF 를 단타·스윙으로 살 때 어떤 규칙이 통하는지 (통계만)

대상: 지금 상장된 국내 지수·업종 ETF (해외·채권·레버리지·인버스·커버드콜 제외), 20일 평균 거래대금 10억↑. 사라진 ETF는 빠져 있어 결과가 조금 좋게 나올 수 있음
거의 같은 ETF(등락률 상관 0.97↑)는 한 묶음 — 같은 날엔 거래대금이 큰 하나만. 계좌: 동시 3개, 3분의 1씩, 왕복 비용 0.2%(ETF 는 증권거래세 없음), 0.4%도 확인. 종가에 삼
받아들이는 기준 (결과 보기 전에 정함) — 두 기간 모두
 ① 거래 40건↑ ② 한 건 평균 > 0, 비용 0.4%로도 > 0 ③ 샤프 > 0 이고 앞뒤 네 토막 모두 > 0
 ④ 같은 ETF 를 아무 날에나 산 것 300번과 견줘 두 기간 각각 70%↑, 평균 90%↑ ⑤ 최대 낙폭이 코스피200 ETF 를 그냥 들고 있을 때보다 얕음
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import data
import etf
import overhaul_lab as L
from close_lab import ma
from early_lab import roll
from improve_lab import CUT, OLD0
from quality_lab import lag, say

OUT = Path(__file__).resolve().parent.parent / "lab" / "etf_result.json"
COST, MINVAL, SLOTS = .2, 1e9, 3


def main():
    np.seterr(all="ignore")
    rg = np.random.default_rng(5)
    items = etf.etf_list()
    kinds = {k: sum(x["kind"] == k for x in items) for k in ("지수", "업종")}
    say("ETF", len(items), kinds)

    def one(x):
        try:
            b = data.naver_daily(x["code"], 2700)
            return (x, b) if len(b) >= 120 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [g for g in ex.map(one, items) if g]
    base_k = next(i for i, (x, _) in enumerate(got) if x["code"] == "069500")
    D = [b["d"] for b in got[base_k][1]]
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(got), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, (_, b) in enumerate(got):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    isidx = np.array([x["kind"] == "지수" for x, _ in got])
    cl = c.copy()
    for i in range(1, T):
        cl[:, i] = np.where(np.isfinite(cl[:, i]), cl[:, i], cl[:, i - 1])
    prev = lag(cl)
    chg = np.nan_to_num(c / prev - 1)
    R = np.where(np.isfinite(c) & np.isfinite(prev), chg, np.nan)
    # 거의 같은 ETF 묶기 (최근 250일, 겹치는 날 100일↑)
    X = R[:, -250:]
    grp = -np.ones(N, int)
    order = np.argsort(-np.nansum(np.nan_to_num(c * v)[:, -60:], 1))
    for k in order:
        if grp[k] >= 0:
            continue
        grp[k] = k
        for q in order:
            if grp[q] < 0:
                w = np.isfinite(X[k]) & np.isfinite(X[q])
                if w.sum() >= 100 and np.corrcoef(X[k, w], X[q, w])[0, 1] >= .97:
                    grp[q] = k
    val = np.nan_to_num(c * v)
    v20, v60 = np.nan_to_num(ma(val, 20)), np.nan_to_num(ma(val, 60))
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    hs = np.nan_to_num(h)
    hi = {n: roll(hs, n, np.max) for n in (20, 60, 250)}
    m = {n: ma(cl, n) for n in (20, 60)}
    age = np.cumsum(np.isfinite(c), 1)
    ok = (v20 >= MINVAL) & np.isfinite(c) & (age > 70) & (np.abs(chg) < .29)

    def ret(n):
        y = np.full((N, T), np.nan)
        y[:, n:] = cl[:, n:] / cl[:, :-n] - 1
        return y

    def pct(y):
        """그날 살 수 있는 ETF 가운데 순위 (1이 가장 셈)"""
        z = np.where(ok, y, np.nan)
        r = np.full((N, T), np.nan)
        for i in range(T):
            q = np.where(np.isfinite(z[:, i]))[0]
            if len(q) >= 5:
                r[q, i] = z[q, i].argsort().argsort() / (len(q) - 1)
        return r
    r5, r20, r60, r120 = ret(5), ret(20), ret(60), ret(120)
    p20, p60, p120 = pct(r20), pct(r60), pct(r120)
    near, rest = c / hi[250], hi[20] < hi[250] * .999
    up, wick = c > o, (h - c) / c
    wd = np.array([time.strptime(d, "%Y%m%d").tm_wday for d in D])
    last = np.array([i + 1 < T and wd[i + 1] < wd[i] for i in range(T)])[None, :]
    first = lambda s: s & ~np.concatenate([np.zeros((N, 1), bool), s[:, :-1]], 1)  # noqa: E731
    k200 = np.zeros((N, 1), bool)
    k200[base_k] = True
    month = np.array([i + 1 < T and D[i + 1][:6] != D[i][:6] for i in range(T)])[None, :]
    swing = (near >= .93) & rest & up & (wick <= .02) & (vr >= 1.5) & (chg >= .02) & (chg < .10)
    brk = (c > lag(hi[60])) & (vr >= 1.5) & (chg >= .01)
    flow = first((v20 >= v60 * 1.5) & (p20 >= .75) & (c > m[20]) & (chg > 0))
    dip = (c > m[60]) & (p60 >= .67) & (r5 <= -.03) & up & (chg > 0)
    crash = (r5 <= -.07) & up & (chg >= .01)
    cross = (c > m[20]) & (prev <= lag(m[20])) & (m[60] > lag(m[60])) & (vr >= 1.)
    top3 = lambda p: p >= np.sort(np.nan_to_num(p, nan=-1), 0)[-3][None, :]  # noqa: E731
    SW, TR = dict(sl=.10, tp=.20, hold=20), dict(sl=.07, ma=20, hold=40)
    rules = [("종목 스윙 규칙 그대로", swing, SW), ("종목 스윙 규칙, 5일 뒤 팔기", swing, dict(sl=.10, hold=5)), ("종목 스윙 규칙, +1%부터", (near >= .93) & rest & up & (vr >= 1.5) & (chg >= .01) & (chg < .10), SW),
             ("60일 새 고점+거래대금 1.5배 → 5일", brk, dict(sl=.07, hold=5)), ("60일 새 고점+거래대금 1.5배 → 10일", brk, dict(sl=.07, hold=10)), ("60일 새 고점+거래대금 1.5배 → 20일선 깨질 때", brk, TR),
             ("돈 몰림(거래대금 1.5배·20일 상위 25%) → 10일", flow, dict(sl=.07, hold=10)), ("돈 몰림 → 20일", flow, dict(sl=.10, hold=20)), ("돈 몰림 → 20일선 깨질 때", flow, TR),
             ("강한 업종 눌림 → 5일", dip, dict(sl=.07, hold=5)), ("강한 업종 눌림 → 10일", dip, dict(sl=.07, hold=10)), ("급락(5일 −7%) 뒤 첫 반등 → 5일", crash, dict(sl=.07, hold=5)), ("급락 뒤 첫 반등 → 10일", crash, dict(sl=.10, hold=10)),
             ("20일선 다시 넘음 → 20일선 깨질 때", cross, TR), ("20일선 다시 넘음 → 10일", cross, dict(sl=.07, hold=10)),
             ("매주 마지막 날 20일 상승 3등까지 → 5일", last & top3(p20) & (c > m[20]), dict(hold=5)), ("매주 마지막 날 60일 상승 3등까지 → 5일", last & top3(p60) & (c > m[20]), dict(hold=5)),
             ("매달 마지막 날 120일 상승 3등까지 → 20일", month & top3(p120) & (c > m[60]), dict(sl=.10, hold=20)), ("매달 마지막 날 60일 상승 3등까지 → 20일", month & top3(p60) & (c > m[60]), dict(sl=.10, hold=20)),
             ("금요일 60일 새 고점 +2% → 다음 날 아침", (wd == 4)[None, :] & (c > lag(hi[60])) & (chg >= .02), dict(morning=True, hold=1)), ("60일 새 고점 +2% → 다음 날 아침", (c > lag(hi[60])) & (chg >= .02), dict(morning=True, hold=1)),
             ("코스피200만: 5일 −4% 뒤 첫 상승 → 5일", k200 & (r5 <= -.04) & (chg > 0), dict(hold=5)), ("코스피200만: 20일선 위일 때", k200 & cross, TR)]

    def trade(k, i, e):
        p = c[k, i]
        stop, tp = p * (1 - e["sl"]) if e.get("sl") else 0, p * (1 + e["tp"]) if e.get("tp") else 1e18
        for j in range(1, e["hold"] + 1):
            t = i + j
            if t >= T:
                return T - 1, cl[k, T - 1], True
            if not np.isfinite(c[k, t]):
                continue
            if abs(chg[k, t]) > .31:
                return None
            if e.get("morning"):
                return t, o[k, t], False
            if l[k, t] <= stop:
                return t, min(o[k, t], stop), False
            if h[k, t] >= tp:
                return t, max(o[k, t], tp), False
            if e.get("ma") and c[k, t] < m[20][k, t]:
                return t, c[k, t], False
        return min(t, T - 1), cl[k, min(t, T - 1)], False

    def collect(sig, e):
        out = []
        for k, i in zip(*np.where(sig & ok)):
            if i >= a0 and i < T - 1:
                z = trade(k, i, e)
                if z:
                    out.append((int(i), int(k), int(z[0]), float(c[k, i]), (z[1] / c[k, i] - 1) * 100, float(val[k, i]), z[2]))
        best = {}
        for t in out:      # 거의 같은 ETF 는 그날 거래대금이 가장 큰 하나만
            q = (t[0], grp[t[1]])
            if q not in best or best[q][5] < t[5]:
                best[q] = t
        return sorted(best.values())

    def sim(trs, a, b, cost=COST):
        by = {}
        for t in trs:
            if a <= t[0] < b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets, took = 1., [], [], [], []
        for i in range(a, b + 1):
            keep, mark = [], 0.
            for t, amt in hold:
                if t[2] <= i or i == b:
                    r = t[4] if t[2] <= i else (cl[t[1], i] / t[3] - 1) * 100
                    cash += amt * (1 + (r - cost) / 100)
                    rets.append(r - cost)
                    continue
                mark += amt * cl[t[1], i] / t[3]
                keep.append((t, amt))
            hold, now = keep, cash + mark
            for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                if i == b or len(hold) >= SLOTS or any(grp[p[0][1]] == grp[t[1]] for p in hold):
                    continue
                amt = min(now / SLOTS, cash)
                if amt > 1e-9:
                    cash -= amt
                    hold.append((t, amt))
                    took.append(t)
            eq.append(now)
        return np.array(eq), rets, took
    a0 = next(i for i, d in enumerate(D) if d >= OLD0 and i >= 260)
    cut = next(i for i, d in enumerate(D) if d >= CUT)
    W = {"옛날": (a0, cut - 1), "최근": (cut, T - 1)}
    W4 = {f"{w}{q}": ((a, (a + b) // 2) if q == "앞" else ((a + b) // 2 + 1, b)) for w, (a, b) in W.items() for q in ("앞", "뒤")}
    slim = lambda s: {n: s.get(n) for n in ("n", "win", "avg", "total", "mdd", "sharpe", "month_avg", "month_pos")}  # noqa: E731

    def stat(trs, a, b, cost=COST):
        eq, rets, took = sim(trs, a, b, cost)
        return (L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}), took
    hold = {}
    for w, (a, b) in W.items():
        e = cl[base_k, a:b + 1] / cl[base_k, a]
        hold[w] = {n: s for n, s in slim(L.score(e, D[a:b + 1], [float((e[-1] - 1) * 100)])).items() if n in ("total", "mdd", "sharpe", "month_avg")}
    say("코스피200 그냥 보유", hold)
    y1 = next(i for i, d in enumerate(D) if d >= "20260101")
    table, allow = [], {k: np.where(ok[k])[0] for k in range(N)}
    # 우연히 통과하는 정도: 뜻 없는 규칙(20일선 위 아무 날) 30개도 똑같이 채점
    for q in range(30):
        rules.append((f"가짜{q}", (rg.random((N, T)) < .006) & (c > m[20]), [TR, SW, dict(sl=.07, hold=10)][q % 3]))
    for nm, sig, e in rules:
        trs = collect(np.broadcast_to(sig, (N, T)) & np.ones((N, T), bool), e)
        row, luck = {"이름": nm}, {}
        for w, (a, b) in W.items():
            s, took = stat(trs, a, b)
            row[w] = slim(s)
            hi_c = stat(trs, a, b, .4)[0]
            row[w]["비용 0.4% 한 건"] = hi_c["avg"]
            if len(took) >= 10:
                mine, ref = np.mean([t[4] for t in took]), []
                cand = {k: (lambda z: z[c[k, z] > m[20][k, z]] if e.get("ma") else z)(allow[k][(allow[k] >= a) & (allow[k] < b)]) for k in {t[1] for t in took}}   # 20일선 깨질 때 파는 규칙은 20일선 위인 날끼리 비교
                memo = {}
                for _ in range(300):
                    z = []
                    for t in took:
                        i = int(rg.choice(cand[t[1]]))
                        if (t[1], i) not in memo:
                            memo[t[1], i] = trade(t[1], i, e)
                        y = memo[t[1], i]
                        if y:
                            z.append((y[1] / c[t[1], i] - 1) * 100)
                    ref.append(np.mean(z))
                luck[w] = round(100 * float(np.mean(np.array(ref) < mine)), 1)
                row[w]["아무 날 한 건"] = round(float(np.mean(ref)) - COST, 2)
                row[w]["업종 ETF%"] = round(100 * float(np.mean([not isidx[t[1]] for t in took])))
        row["아무 날보다"] = luck
        row["네 토막 샤프"] = {q: stat(trs, a, b)[0]["sharpe"] for q, (a, b) in W4.items()}
        row["2026년"] = slim(stat(trs, y1, T - 1)[0])
        row["최근 20일 신호"] = sum(t[0] >= T - 20 for t in trs)
        why = []
        if min(row[w]["n"] for w in W) < 40:
            why.append("거래 적음")
        if min(row[w]["avg"] for w in W) <= 0 or min(row[w]["비용 0.4% 한 건"] for w in W) <= 0:
            why.append("한 건 평균")
        if min([row[w]["sharpe"] for w in W] + list(row["네 토막 샤프"].values())) <= 0:
            why.append("샤프·토막")
        if len(luck) < 2 or min(luck.values()) < 70 or np.mean(list(luck.values())) < 90:
            why.append("아무 날과 비슷")
        if any(row[w]["mdd"] < hold[w]["mdd"] for w in W):
            why.append("낙폭")
        row["못 넘은 기준"] = why
        table.append(row)
        if nm[:2] == "가짜":
            continue
        say(nm, [(row[w]["n"], row[w]["avg"], row[w]["mdd"], row[w]["sharpe"]) for w in W], luck, why)
    fake, table = [r for r in table if r["이름"][:2] == "가짜"], [r for r in table if r["이름"][:2] != "가짜"]
    live = [int((ok[:, i]).sum()) for i in (a0, cut, T - 1)]
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "ETF": N, "종류": kinds, "묶음": int(len(set(grp))), "살 수 있던 ETF(옛날 첫날·최근 첫날·지금)": live, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()},
           "비용": COST, "코스피200 그냥 보유": hold, "표": table, "가짜 규칙 통과": [sum(not r["못 넘은 기준"] for r in fake), len(fake)], "통과": [r["이름"] for r in table if not r["못 넘은 기준"]]}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["통과"])


if __name__ == "__main__":
    main()
