"""해외 시장 의견서의 '해외 위험 점수'가 국내 규칙의 손실을 줄이는지 (통계만)

점수(의견서 배점 그대로): 미국 주가 하락·미국 반도체 하락·유가 상승·VIX 상승·원화 약세 각 15, 미 국채금리 상승·지정학 충격 각 10, 아시아 동반 하락 5.
  의견서가 비워 둔 기준은 결과 보기 전에 이렇게 정함: 최근 5거래일 변화가 지난 250일 가운데 가장 나쁜 20% 안이면 그 배점을 모두 더함.
  지정학 충격은 과거 자료가 없어 빼고 90점을 100점으로 늘림. 미국·유가·금리·VIX 는 한국 시간으로 전날 밤 값(하루 전)만, 아시아와 환율도 하루 전 값만 씀
비중(의견서 그대로): 0~19 100%, 20~39 75%, 40~59 50%, 60~79 25%, 80↑ 0%
세 가지 비교: 기존 / 점수로 줄이기 / 평균 투자금이 같도록 늘 똑같이 줄이기. 왕복 비용 0.5%와 0.8%
받아들이는 기준(의견서 그대로 + 두 기간): 두 기간 모두 '똑같이 줄이기'보다 최대 낙폭과 하위 5% 손실이 개선되고, 비용을 빼고도 한 건 평균이 플러스. 같은 비중을 열흘씩 섞은 200번과 견줘 샤프 90%↑
"""
import json
import time
from pathlib import Path

import numpy as np

import bench
from improve_lab import chg_n, series

OUT = Path(__file__).resolve().parent.parent / "lab" / "global_result.json"
SRC = {"미국 주가": ("^GSPC", 15, -1), "미국 반도체": ("^SOX", 15, -1), "유가": ("CL=F", 15, 1), "VIX": ("^VIX", 15, 1), "원화 약세": ("KRW=X", 15, 1), "미 국채금리": ("^TNX", 10, 1), "일본": ("^N225", 0, -1), "대만": ("^TWII", 0, -1)}


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, W, cl, L, say, slim, COST = M.D, M.T, M.W, M.cl, bench.L, bench.say, M.slim, bench.COST
    P, rg = M.peer.astype(float), np.random.default_rng(3)
    Fr, Ab = M.collect(M.fr(P), M.MO), M.collect(M.ab(P) & (M.chg < .10), M.SW)
    bad, got = {}, {}
    for nm, (tk, _, sign) in SRC.items():
        x = np.asarray(series(tk, D, True), float)
        y = chg_n(x, 5) * sign
        r = np.array([np.mean(y[max(0, i - 250):i + 1] <= y[i]) if np.isfinite(y[i]) else np.nan for i in range(T)])
        bad[nm] = np.nan_to_num(r) >= .8
        got[nm] = round(float(np.isfinite(y).mean()) * 100)
    score = sum(w * bad[nm] for nm, (_, w, _) in SRC.items() if w) + 5 * (bad["일본"] & bad["대만"])
    score = score * 100 / 90
    size = np.select([score < 20, score < 40, score < 60, score < 80], [1., .75, .5, .25], 0.)

    def sim(trs, a, b, g, cost=COST, slots=5):
        by = {}
        for t in trs:
            if a <= t[0] <= b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets, pnl, inv = 1., [], [], [], [], []
        for i in range(a, b + 1):
            keep, mark = [], 0.
            for t, amt, base in hold:
                r = t[4] + COST - cost
                if t[2] <= i and not t[6]:
                    cash += amt * (1 + r / 100)
                    rets.append(r)
                    pnl.append(amt / base * r)
                    continue
                w = amt * float(cl[t[1], i]) / t[3]
                if i == b:
                    w *= 1 - cost / 100
                    rets.append((w / amt - 1) * 100)
                    pnl.append((w - amt) / base * 100)
                mark += w
                keep.append((t, amt, base))
            hold, now = keep, cash + mark
            if i < b and g[i] > 0:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= slots or any(p[0][1] == t[1] for p in hold):
                        continue
                    amt = min(now / slots * g[i], cash)
                    if amt > 1e-9:
                        cash -= amt
                        hold.append((t, amt, now))
                        mark += amt
            inv.append(mark / now)
            eq.append(now)
        s = slim(L.score(np.array(eq), D[a:b + 1], rets))
        q = np.sort(pnl)[:max(1, len(pnl) // 20)]
        return {**s, "하위 5% 손실(계좌 %)": round(float(np.mean(q)), 2), "평균 투자 비중%": round(100 * float(np.mean(inv)), 1)}
    one, res = np.ones(T), {"비교": {}}
    for nm, trs in (("둘 다", Fr + Ab), ("금요일 단타", Fr), ("스윙", Ab)):
        box = {}
        for w, (a, b) in W.items():
            base, cut = sim(trs, a, b, one), sim(trs, a, b, size)
            k = cut["평균 투자 비중%"] / max(.1, base["평균 투자 비중%"])
            flat = sim(trs, a, b, one * k)
            cells = [size[i:i + 10] for i in range(a, b + 1, 10)]
            ref = []
            for _ in range(200):
                g = size.copy()
                g[a:b + 1] = np.concatenate([cells[q] for q in rg.permutation(len(cells))])[:b + 1 - a]
                ref.append(sim(trs, a, b, g)["sharpe"])
            box[w] = {"기존": base, "점수로 줄이기": cut, "똑같이 줄이기": flat, "섞은 것보다 샤프": round(100 * float(np.mean(np.array(ref) < cut["sharpe"])), 1),
                      "비용 0.8%": {"기존": sim(trs, a, b, one, .8)["avg"], "점수로 줄이기": sim(trs, a, b, size, .8)["avg"], "똑같이 줄이기": sim(trs, a, b, one * k, .8)["avg"]}}
            x = box[w]
            x["통과"] = bool(cut["mdd"] > flat["mdd"] and cut["하위 5% 손실(계좌 %)"] > flat["하위 5% 손실(계좌 %)"] and cut["avg"] > 0 and x["섞은 것보다 샤프"] >= 90)
            say(nm, w, {q: (x[q]["avg"], x[q]["total"], x[q]["mdd"], x[q]["sharpe"], x[q]["하위 5% 손실(계좌 %)"]) for q in ("기존", "점수로 줄이기", "똑같이 줄이기")}, x["섞은 것보다 샤프"], x["통과"])
        res["비교"][nm] = box
    lev = [("0~19", score < 20), ("20~39", (score >= 20) & (score < 40)), ("40~59", (score >= 40) & (score < 60)), ("60 이상", score >= 60)]
    res["점수 구간별 한 건 평균"] = [{"점수": n, **{w: {"날%": round(100 * float(q[a:b + 1].mean())), **{rn: (lambda r: [len(r), round(float(np.mean(r)), 2) if r else None])([t[4] for t in trs if a <= t[0] <= b and q[t[0]]]) for rn, trs in (("단타", Fr), ("스윙", Ab))}} for w, (a, b) in W.items()}} for n, q in lev]
    res["하나씩(나쁠 때 산 것의 한 건 평균)"] = {nm: {w: {rn: (lambda r: [len(r), round(float(np.mean(r)), 2) if r else None])([t[4] for t in trs if a <= t[0] <= b and bad[nm][t[0]]]) for rn, trs in (("단타", Fr), ("스윙", Ab))} for w, (a, b) in W.items()} for nm in SRC}
    res["지금 점수"] = {"날": D[-1], "점수": round(float(score[-1])), "나쁨": [nm for nm in SRC if bad[nm][-1]]}
    res["통과"] = [nm for nm, b in res["비교"].items() if all(x["통과"] for x in b.values())]
    OUT.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "자료 있는 날%": got, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, **res}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["통과"], res["지금 점수"])


if __name__ == "__main__":
    main()
