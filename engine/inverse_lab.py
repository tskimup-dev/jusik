"""시장이 나쁠 때 인버스 ETF(1배)를 단타·스윙으로 사면 벌었는지 (통계만)

대상: 코스피200 인버스(114800)와 코스닥150 인버스(251340). 2배 인버스는 예탁금 조건이 있어 뺌. 신호는 그 지수를 따르는 ETF(069500·229200)의 종가로만, 종가에 삼. 왕복 비용 0.2%, 0.4%도 확인. 한 번에 하나만 들고 전액
받아들이는 기준 (결과 보기 전에 정함) — 코스피200 인버스에서 두 기간 모두
 ① 거래 15번↑ ② 한 번 평균 > 0, 비용 0.4%로도 > 0 ③ 샤프 > 0, 네 토막 가운데 셋 이상 > 0 ④ 같은 인버스를 아무 날에나 산 것 500번과 견줘 각각 70%↑, 평균 90%↑ ⑤ 최대 낙폭 −25%보다 얕음
 ⑥ 코스닥150 인버스에서도 두 기간 합친 한 번 평균 > 0
아무 규칙도 못 넘으면 사이트에는 '시장이 나쁜 날' 표시와 함께 참고로만 보여 줌. 그때 쓸 조건도 미리 정함: 지수가 20일선 아래이고 20일선이 60일선 아래로 들어선 첫날 → 20일선을 되찾으면 팔기
"""
import json
import time
from pathlib import Path

import numpy as np

import data
import overhaul_lab as L
from improve_lab import CUT, OLD0
from quality_lab import say

OUT = Path(__file__).resolve().parent.parent / "lab" / "inverse_result.json"
PAIRS = {"코스피200": ("069500", "114800"), "코스닥150": ("229200", "251340")}
COST = .2


def avg(x, n):
    y = np.full(len(x), np.nan)
    s = np.cumsum(np.insert(x, 0, 0.))
    y[n - 1:] = (s[n:] - s[:-n]) / n
    return y


def first(s):
    return s & ~np.concatenate([[False], s[:-1]])


def load(name):
    a, b = ({x["d"]: x for x in data.naver_daily(k, 2700)} for k in PAIRS[name])
    D = sorted(set(a) & set(b))
    f = lambda m: {k: np.array([float(m[d][k]) for d in D]) for k in "ohlc"}  # noqa: E731
    return D, f(a), f(b)


def main():
    np.seterr(all="ignore")
    rg, res = np.random.default_rng(9), {}
    names = []
    for nm in PAIRS:
        D, X, I = load(nm)
        T, c = len(D), X["c"]
        r = lambda n: np.concatenate([np.full(n, np.nan), c[n:] / c[:-n] - 1])  # noqa: E731,B023
        m5, m20, m60, m120 = (avg(c, n) for n in (5, 20, 60, 120))
        low = np.array([np.nan] * 60 + [X["l"][i - 60:i].min() for i in range(60, T)])
        r1, r5, r20 = r(1), r(5), r(20)
        down = (c < m20) & (m20 < m60)
        high60 = np.array([np.nan] * 60 + [I["h"][i - 60:i].max() for i in range(60, T)])
        wd = np.array([time.strptime(d, "%Y%m%d").tm_wday for d in D])
        vol = np.nan_to_num(avg(np.nan_to_num(np.abs(r1)), 20))
        BACK, n_ = lambda sl=None: dict(back=True, hold=60, sl=sl), lambda k, sl=None: dict(hold=k, sl=sl)  # noqa: E731
        rules = [("하락 추세(20일선 아래·20일선<60일선) 첫날 → 20일선 되찾을 때", first(down), BACK()), ("하락 추세 첫날 → 5일", first(down), n_(5)), ("하락 추세 첫날 → 10일", first(down), n_(10)),
                 ("20일선 깨진 첫날 → 20일선 되찾을 때", first(c < m20), BACK()), ("20일선 깨진 첫날 → 5일", first(c < m20), n_(5)), ("60일선 깨진 첫날 → 20일선 되찾을 때", first(c < m60) & (c < m20), BACK()),
                 ("60일 새 저점 → 5일", first(c < low), n_(5)), ("60일 새 저점 → 10일", first(c < low), n_(10)), ("60일 새 저점 → 20일선 되찾을 때", first(c < low), BACK()), ("60일 새 저점 → 다음 날 아침", c < low, dict(morning=True, hold=1)),
                 ("5일 −4% 이하 첫날 → 3일", first(r5 <= -.04), n_(3)), ("5일 −4% 이하 첫날 → 5일", first(r5 <= -.04), n_(5)), ("5일 −4% 이하 첫날 → 10일", first(r5 <= -.04), n_(10)),
                 ("하루 −3% 이하 → 다음 날 아침", r1 <= -.03, dict(morning=True, hold=1)), ("하루 −3% 이하 → 3일", r1 <= -.03, n_(3)), ("하루 −2% 이하 → 다음 날 아침", r1 <= -.02, dict(morning=True, hold=1)),
                 ("금요일 −1% 이하 → 월요일 아침", (wd == 4) & (r1 <= -.01), dict(morning=True, hold=1)), ("금요일 하락 추세 → 월요일 아침", (wd == 4) & down, dict(morning=True, hold=1)),
                 ("하락 추세에서 20일선까지 올랐다 꺾임 → 5일", (m20 < m60) & (X["h"] >= m20 * .995) & (c < m20) & (r1 < 0), n_(5)), ("하락 추세에서 반등 뒤 꺾임 → 10일", (m20 < m60) & (X["h"] >= m20 * .995) & (c < m20) & (r1 < 0), n_(10)),
                 ("인버스가 60일 새 고점 → 5일", first(I["c"] > high60), n_(5)), ("인버스가 60일 새 고점 → 20일선 되찾을 때, −5% 손절", first(I["c"] > high60), BACK(.05)),
                 ("120일선 아래·하락 추세 첫날 → 20일선 되찾을 때", first(down & (c < m120)), BACK()), ("흔들림이 커진 하락(20일 평균 1.5%↑, 20일선 아래) 첫날 → 10일", first((c < m20) & (vol >= .015)), n_(10)),
                 ("많이 빠진 달(20일 −8% 이하) 첫날 → 10일", first(r20 <= -.08), n_(10))]
        names = [x[0] for x in rules]
        a0, cut = (next((i for i, d in enumerate(D) if d >= q and i >= 130), None) for q in (OLD0, CUT))
        W = {"옛날": (a0, cut - 1), "최근": (cut, T - 1)}
        W4 = {f"{w}{q}": ((a, (a + b) // 2) if q == "앞" else ((a + b) // 2 + 1, b)) for w, (a, b) in W.items() for q in ("앞", "뒤")}
        y1 = next(i for i, d in enumerate(D) if d >= "20260101")

        def one(i, e, b):
            p, stop = I["c"][i], I["c"][i] * (1 - e["sl"]) if e.get("sl") else 0
            for t in range(i + 1, min(b, i + e["hold"]) + 1):
                if e.get("morning"):
                    return t, I["o"][t]
                if I["l"][t] <= stop:
                    return t, min(I["o"][t], stop)
                if e.get("back") and c[t] > m20[t]:
                    return t, I["c"][t]
            return min(b, i + e["hold"]), I["c"][min(b, i + e["hold"])]

        def run(sig, e, a, b, cost=COST):
            eq, cash, i, rets, took = np.ones(b - a + 1), 1., a, [], []
            while i < b:
                if not sig[i]:
                    eq[i - a] = cash
                    i += 1
                    continue
                t, px = one(i, e, b)
                for q in range(i, t):
                    eq[q - a] = cash * I["c"][q] / I["c"][i]
                x = (px / I["c"][i] - 1) * 100 - cost
                rets.append(x)
                took.append(i)
                cash *= 1 + x / 100
                i = t                          # 판 날 종가에 다시 신호면 또 살 수 있음
                eq[i - a] = cash
            eq[-1] = cash
            s = L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": 0., "win": 0}
            return {k: s.get(k) for k in ("n", "win", "avg", "total", "mdd", "sharpe")}, took
        rows = []
        for q in range(40):
            rules.append((f"가짜{q}", rg.random(T) < .02, [BACK(), n_(5), n_(10), dict(morning=True, hold=1)][q % 4]))
        for rn, sig, e in rules:
            sig = np.nan_to_num(sig).astype(bool)
            row, luck = {"이름": rn}, {}
            for w, (a, b) in W.items():
                row[w], took = run(sig, e, a, b)
                row[w]["비용 0.4%"] = run(sig, e, a, b, .4)[0]["avg"]
                pool_ = np.arange(a, b)
                if e.get("back"):
                    pool_ = pool_[c[pool_] < m20[pool_]]
                if took:
                    ref = [np.mean([(one(int(i), e, b)[1] / I["c"][int(i)] - 1) * 100 - COST for i in rg.choice(pool_, min(len(took), 60))]) for _ in range(500 if rn[:2] != "가짜" else 150)]
                    luck[w] = round(100 * float(np.mean(np.array(ref) < row[w]["avg"])), 1)
                    row[w]["아무 날"] = round(float(np.mean(ref)), 2)
            row["아무 날보다"], row["네 토막 샤프"] = luck, {q: run(sig, e, a, b)[0]["sharpe"] for q, (a, b) in W4.items()}
            row["2026년"] = run(sig, e, y1, T - 1)[0]
            row["지금 신호"] = bool(sig[-1])
            rows.append(row)
        res[nm] = {"기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, "그냥 보유(인버스)": {w: round(float(I["c"][b] / I["c"][a] - 1) * 100, 1) for w, (a, b) in W.items()}, "표": rows, "하락 추세인 날%": {w: round(100 * float(down[a:b + 1].mean())) for w, (a, b) in W.items()},
                   "지금": {"날": D[-1], "20일선 위": bool(c[-1] > m20[-1]), "하락 추세": bool(down[-1]), "60일 새 저점": bool(c[-1] < low[-1])}}
        say(nm, res[nm]["그냥 보유(인버스)"], res[nm]["지금"])
    A, B = ({r["이름"]: r for r in res[k]["표"]} for k in PAIRS)
    for rn, r in A.items():
        o, n, why = r["옛날"], r["최근"], []
        if min(o["n"], n["n"]) < 15:
            why.append("거래 적음")
        if min(o["avg"], n["avg"], o["비용 0.4%"], n["비용 0.4%"]) <= 0:
            why.append("한 번 평균")
        if min(o["sharpe"], n["sharpe"]) <= 0 or sum(v > 0 for v in r["네 토막 샤프"].values()) < 3:
            why.append("샤프·토막")
        lk = list(r["아무 날보다"].values())
        if len(lk) < 2 or min(lk) < 70 or np.mean(lk) < 90:
            why.append("아무 날과 비슷")
        if min(o["mdd"], n["mdd"]) < -25:
            why.append("낙폭")
        k = B[rn]
        t = k["옛날"]["n"] + k["최근"]["n"]
        if not t or (k["옛날"]["n"] * k["옛날"]["avg"] + k["최근"]["n"] * k["최근"]["avg"]) / t <= 0:
            why.append("코스닥150에서는 손해")
        r["못 넘은 기준"] = why
        if rn in names:
            say(rn, [(s["n"], s["avg"], s["mdd"], s["sharpe"]) for s in (o, n)], r["아무 날보다"], (r["2026년"]["n"], r["2026년"]["avg"]), why)
    fake = [r for r in A.values() if r["이름"][:2] == "가짜"]
    for k in PAIRS:
        res[k]["표"] = [r for r in res[k]["표"] if r["이름"] in names]
    out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "비용": COST, **res, "가짜 규칙 통과": [sum(not r["못 넘은 기준"] for r in fake), len(fake)], "통과": [n for n in names if not A[n]["못 넘은 기준"]]}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", out["가짜 규칙 통과"], out["통과"])


if __name__ == "__main__":
    main()
