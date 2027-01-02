"""시장이 빠지는 동안 인버스(1배)를 산다면 언제 사고 언제 파는 것이 가장 나은지 (통계만)

사용자가 '빠지면 인버스를 추천해 달라'고 정함. 앞 시험(inverse_lab) 25가지는 모두 기준을 못 넘었으므로, 여기서는 통과 여부가 아니라 '가장 덜 나쁜 것' 하나를 고름.
고르는 법 (결과 보기 전에 정함): 코스피200 인버스에서 두 기간 모두 30번 이상 산 것 가운데, 두 기간 중 나쁜 쪽의 한 번 평균(비용 0.2% 뺀 뒤)이 가장 높은 것.
  하루짜리 말고 며칠 들고 가는 것 중에서도 같은 방법으로 하나를 더 적어 둠. 아무 날에나 사는 가짜 조건 66가지에서 같은 방법으로 고른 값도 함께 적음(운으로 나올 수 있는 정도)
"""
import json
import time
from pathlib import Path

import numpy as np

import overhaul_lab as L
from improve_lab import CUT, OLD0, chg_n, series
from inverse_lab import COST, PAIRS, avg, load
from quality_lab import say

OUT = Path(__file__).resolve().parent.parent / "lab" / "inverse2_result.json"
EXITS = {"다음 날 아침": dict(morning=True, hold=1), "다음 날 종가": dict(hold=1), "3일": dict(hold=3, sl=.05), "5일": dict(hold=5, sl=.05), "5일선 되찾을 때": dict(back=5, hold=20, sl=.05), "20일선 되찾을 때": dict(back=20, hold=40, sl=.05)}


def main():
    np.seterr(all="ignore")
    rg, res = np.random.default_rng(11), {}
    for nm in PAIRS:
        D, X, I = load(nm)
        T, c = len(D), X["c"]
        r = lambda n: np.concatenate([np.full(n, np.nan), c[n:] / c[:-n] - 1])  # noqa: E731,B023
        m = {n: avg(c, n) for n in (5, 20, 60)}
        low20 = np.array([np.nan] * 20 + [X["l"][i - 20:i].min() for i in range(20, T)])
        r1, r5 = r(1), r(5)
        down = (c < m[20]) & (m[20] < m[60])
        us, sox = (chg_n(np.asarray(series(k, D, True), float), 1) for k in ("^GSPC", "^SOX"))
        S = {"하락 추세": down, "20일선 아래": c < m[20], "하락 추세 + 오늘 내림": down & (r1 < 0), "하락 추세 + 오늘 −1% 이하": down & (r1 <= -.01), "하락 추세 + 오늘 오름": down & (r1 > 0), "20일선 아래 + 오늘 −1% 이하": (c < m[20]) & (r1 <= -.01),
             "5일선<20일선, 둘 다 아래": (c < m[5]) & (m[5] < m[20]), "하락 추세 + 20일 저점 깸": down & (c < low20), "하락 추세 + 어젯밤 미국 −1% 이하": down & (us <= -.01), "하락 추세 + 어젯밤 미국 반도체 −2% 이하": down & (sox <= -.02), "하락 추세 + 5일 −3% 이하": down & (r5 <= -.03)}
        a0, cut = (next(i for i, d in enumerate(D) if d >= q and i >= 130) for q in (OLD0, CUT))
        W = {"옛날": (a0, cut - 1), "최근": (cut, T - 1), "2026년": (next(i for i, d in enumerate(D) if d >= "20260101"), T - 1)}

        def one(i, e, b):
            p, stop = I["c"][i], I["c"][i] * (1 - e["sl"]) if e.get("sl") else 0
            for t in range(i + 1, min(b, i + e["hold"]) + 1):
                if e.get("morning"):
                    return t, I["o"][t]
                if I["l"][t] <= stop:
                    return t, min(I["o"][t], stop)
                if e.get("tp") and I["h"][t] >= I["c"][i] * (1 + e["tp"]):
                    return t, max(I["o"][t], I["c"][i] * (1 + e["tp"]))
                if e.get("back") and c[t] > m[e["back"]][t]:
                    return t, I["c"][t]
            t = min(b, i + e["hold"])
            return t, I["c"][t]

        def run(sig, e, a, b):
            eq, cash, i, rets = np.ones(b - a + 1), 1., a, []
            while i < b:
                if not sig[i]:
                    eq[i - a] = cash
                    i += 1
                    continue
                t, px = one(i, e, b)
                for q in range(i, t):
                    eq[q - a] = cash * I["c"][q] / I["c"][i]
                x = (px / I["c"][i] - 1) * 100 - COST
                rets.append(x)
                cash *= 1 + x / 100
                i = t
                eq[i - a] = cash
            eq[-1] = cash
            s = L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": 0., "win": 0}
            return {k: s.get(k) for k in ("n", "win", "avg", "total", "mdd", "sharpe")}
        rows = [{"사는 때": sn, "파는 때": en, **{w: run(np.nan_to_num(sig).astype(bool), e, a, b) for w, (a, b) in W.items()}} for sn, sig in S.items() for en, e in EXITS.items()]
        fake = [{w: run(rg.random(T) < np.nanmean(sig), e, *W[w]) for w in ("옛날", "최근")} for sig in S.values() for e in EXITS.values()]
        worst = lambda x: min(x["옛날"]["avg"], x["최근"]["avg"]) if min(x["옛날"]["n"], x["최근"]["n"]) >= 30 else -99.  # noqa: E731
        rows.sort(key=lambda x: -worst(x))
        k = "하락 추세 + 어젯밤 미국 −1% 이하"      # 고른 뒤 덧붙임: 실제 주문은 익절도 함께 걸리므로 +10·15·20% 일 때의 결과 (익절이 좁으면 드문 폭락의 이익이 잘림)
        for q in (.10, .15, .20):
            res[f"{nm} 실제 주문 방식(3일·−5%·+{q * 100:.0f}%)"] = {w: run(np.nan_to_num(S[k]).astype(bool), dict(hold=3, sl=.05, tp=q), a, b) for w, (a, b) in W.items()}
        res[nm] = {"표": rows, "가짜에서 고른 값": round(max(map(worst, fake)), 2), "지금": {"날": D[-1], **{k: bool(v[-1]) for k, v in S.items()}}}
        for x in rows[:8]:
            say(nm, x["사는 때"], "→", x["파는 때"], [(x[w]["n"], x[w]["win"], x[w]["avg"], x[w]["total"], x[w]["mdd"]) for w in W])
        say(nm, "가짜", res[nm]["가짜에서 고른 값"])
    A = res["코스피200"]["표"]
    pick = lambda R: {k: R[0][k] for k in ("사는 때", "파는 때")}  # noqa: E731
    res["고른 것"], res["며칠 들고 갈 때"] = pick(A), pick([x for x in A if "다음 날" not in x["파는 때"]])
    OUT.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), **res}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["고른 것"], res["며칠 들고 갈 때"])


if __name__ == "__main__":
    main()
