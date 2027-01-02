"""세 번째 AI 의견 확인: '지수는 오르는데 대부분 종목은 내린 장'이 우리 손실을 키웠는지 (통계만, 종목 이름 없음)

규칙은 2027-01-02에 보강한 것. 그날(사는 날) 종가까지 알 수 있는 값으로만 나눔
- 오른 종목 비율(그날 전 종목 중 전날보다 오른 것), 20일선 위 종목 비율, 지수와 종목의 괴리(코스피 20일 수익률 − 전 종목 평균 20일 수익률), 거래대금 상위 10종목 쏠림(최근 250일 가운데 높은 쪽인지)
가. 진단: 구간별 한 건 평균 (두 기간 따로)
나. 나쁜 구간에는 새로 안 사기 / 절반만 사기. 받아들이는 기준(결과 보기 전에 정함): 두 기간 모두 ① 최대 낙폭이 원래의 90% 이하 ② 샤프가 원래보다 낮지 않음
   ③ 같은 크기로 아무 날이나(열흘씩 묶어) 줄인 것 200번 중 90%보다 샤프가 높음. 2026년에서만 좋아지는 것은 받아들이지 않음
"""
import json
import time
from pathlib import Path

import numpy as np

import bench
from improve_lab import chg_n, series

OUT = Path(__file__).resolve().parent.parent / "lab" / "breadth_result.json"


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, W, cl, L, say, slim, COST = M.D, M.T, M.W, M.cl, bench.L, bench.say, M.slim, bench.COST
    P, rg = M.peer.astype(float), np.random.default_rng(3)
    Fr, Ab = M.collect(M.fr(P), M.MO), M.collect(M.ab(P) & (M.chg < .10), M.SW)
    B0 = Fr + Ab

    def sim(trs, a, b, block=None, slots=5):
        by = {}
        for t in trs:
            if a <= t[0] <= b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets = 1., [], [], []
        for i in range(a, b + 1):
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
            hold, now = keep, cash + mark
            g = 1. if block is None else float(block[i])
            if i < b and g > 0:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= slots or any(p[0][1] == t[1] for p in hold):
                        continue
                    amt = min(now / slots * g, cash)
                    if amt > 1e-9:
                        cash -= amt
                        hold.append((t, amt))
            eq.append(now)
        return np.array(eq), rets

    def both(block=None):
        out = {}
        for w, (a, b) in W.items():
            eq, rets = sim(B0, a, b, block)
            out[w] = L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}
        return out
    base = both()
    live = np.isfinite(M.c) & (M.v20 > 0)
    up = np.where(live, M.chg > 0, False).sum(0) / np.maximum(1, live.sum(0))
    over = np.where(live, M.c > M.m[20], False).sum(0) / np.maximum(1, live.sum(0))
    eqw = np.array([np.nanmean(np.clip(np.where(live[:, i], M.chg[:, i], np.nan), -.3, .3)) for i in range(T)])
    eq20 = np.exp(np.convolve(np.log1p(np.nan_to_num(eqw)), np.ones(20), "full")[:T]) - 1
    ks = series("^KS11", D, False)
    gap = np.nan_to_num(chg_n(ks, 20) - eq20)
    srt = np.sort(M.val, 0)[::-1]
    top10 = srt[:10].sum(0) / np.maximum(1, M.val.sum(0))
    rel = np.array([np.mean(top10[max(0, i - 250):i + 1] <= top10[i]) for i in range(T)])
    marks = {"그날 오른 종목 비율": [("40% 아래", up < .4), ("40~60%", (up >= .4) & (up < .6)), ("60% 넘음", up >= .6)],
             "20일선 위 종목 비율": [("35% 아래", over < .35), ("35~60%", (over >= .35) & (over < .6)), ("60% 넘음", over >= .6)],
             "지수와 종목의 괴리(20일)": [("지수가 3%p 넘게 앞섬", gap >= .03), ("비슷함", np.abs(gap) < .03), ("종목이 3%p 넘게 앞섬", gap <= -.03)],
             "거래대금 상위 10종목 쏠림": [("최근 1년 중 높은 1/3", rel >= .667), ("중간", (rel >= .333) & (rel < .667)), ("낮은 1/3", rel < .333)]}
    table = {}
    span = {**W, "2026년": (next(i for i, d in enumerate(D) if d >= "20260101"), T - 1)}
    for nm, rows in marks.items():
        table[nm] = []
        for word, q in rows:
            x = {"구간": word}
            for w, (a, b) in span.items():
                x[w] = {"날 비율%": round(100 * float(q[a:b + 1].mean()))}
                for rn, trs in (("단타", Fr), ("스윙", Ab)):
                    r = np.array([t[4] for t in trs if a <= t[0] <= b and q[t[0]]])
                    x[w][rn] = [len(r), round(float(r.mean()), 2) if len(r) else None, round(100 * float((r > 0).mean())) if len(r) else None]
            table[nm].append(x)
    say("구간별", json.dumps(table, ensure_ascii=False)[:1500])
    gates = {"오른 종목 40% 아래면": up < .4, "오른 종목 50% 아래면": up < .5, "20일선 위 35% 아래면": over < .35, "20일선 위 50% 아래면": over < .5, "지수가 종목보다 3%p 앞서면": gap >= .03, "지수가 종목보다 6%p 앞서면": gap >= .06, "거래대금 쏠림이 높은 1/3이면": rel >= .667}
    rows = []
    for nm, bad in gates.items():
        for low, word in ((0., "새로 안 삼"), (.5, "절반만 삼")):
            g = np.where(bad, low, 1.)
            st = both(g)
            cells = [g[i:i + 10] for i in range(0, T, 10)]
            ref = [np.mean([s["sharpe"] for s in both(np.concatenate([cells[q] for q in rg.permutation(len(cells))])[:T]).values()]) for _ in range(200)]
            first = all(st[w]["mdd"] >= base[w]["mdd"] * .9 and st[w]["sharpe"] >= base[w]["sharpe"] for w in W)
            luck = round(100 * float(np.mean(np.array(ref) < np.mean([s["sharpe"] for s in st.values()]))), 1)
            rows.append({"이름": f"{nm} {word}", "해당 날%": {w: round(100 * float(bad[a:b + 1].mean())) for w, (a, b) in W.items()}, **{w: slim(s) for w, s in st.items()}, "아무 날보다": luck, "1차": first, "통과": bool(first and luck >= 90)})
    say([(r["이름"], r["옛날"]["sharpe"], r["최근"]["sharpe"], r["통과"]) for r in rows])
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": M.N, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, "원래": {w: slim(s) for w, s in base.items()}, "구간별": table, "쉬기": rows, "통과": [r["이름"] for r in rows if r["통과"]]}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["통과"])


if __name__ == "__main__":
    main()
