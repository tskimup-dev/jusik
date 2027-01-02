"""종가 신호를 '저녁에 확정하고 다음 날 사는' 방식 시험 (두 번째 AI 제안, 직장인용) · 통계만, 종목 이름 없음

규칙은 2027-01-02에 보강한 것(함께 움직이는 종목, 스윙은 오늘 +10% 미만). 금요일 단타는 그대로 두고 스윙을 사는 때만 바꿈
- 그날 종가에 사기(지금) / 다음 날 시가에 사기 / 시가가 전날 종가의 ±2%(±3%) 안일 때만 시가에 사기 / 전날 종가에 지정가를 걸어 두고 내려오면 사기(하루만)
- 제안은 '개장 10분 뒤'지만 분봉 자료가 없어 시가로 대신함. 손절·익절은 실제 산 가격 기준
받아들이는 기준 (결과를 보기 전에 정함)
- 두 기간 모두 샤프가 지금 방식 −0.05 안쪽이고 한 건 평균이 0보다 큼, 네 토막 모두 샤프가 0보다 큼, 흔들기 12번 중 9번 이상 두 기간 샤프가 0보다 큼
덧붙여: 코드에 영문이 섞인 새 종목(예전에는 빠져 있던 것)이 몇 개이고 그중 크게 오른 일이 얼마나 있었는지 셈
"""
import json
import re
import time
from pathlib import Path

import numpy as np

import bench

OUT = Path(__file__).resolve().parent.parent / "lab" / "nextday_result.json"


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, N, W, c, o, h, l, cl, cj, L, say, slim, COST = M.D, M.T, M.N, M.W, M.c, M.o, M.h, M.l, M.cl, M.cj, bench.L, bench.say, M.slim, bench.COST
    rg = np.random.default_rng(5)
    P, cap = M.peer.astype(float), M.chg < .10

    def sim(trs, a, b, slots=5):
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
            if i < b:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= slots or any(p[0][1] == t[1] for p in hold):
                        continue
                    amt = min(now / slots, cash)
                    if amt > 1e-9:
                        cash -= amt
                        hold.append((t, amt))
            eq.append(now)
        return np.array(eq), rets

    def stat(trs, a, b):
        eq, rets = sim(trs, a, b)
        return L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}
    both = lambda trs: {w: stat(trs, *W[w]) for w in W}  # noqa: E731

    def later(sig, way):
        """신호 다음 날 산 거래. 산 날(i+1)의 나머지 시간도 손절·익절을 봄"""
        out, seen, miss = [], 0, []
        for k, i in zip(*np.where(sig & M.base_ok)):
            if i < M.old0 or i + 1 >= T:
                continue
            j, e0 = i + 1, float(c[k, i])
            if cj[k, j] > cj[k, i] or not np.isfinite(o[k, j]):
                continue
            seen += 1
            op, lo = float(o[k, j]), float(l[k, j])
            gap = op / e0 - 1
            if way == "시가" or way == "±2%" and abs(gap) <= .02 or way == "±3%" and abs(gap) <= .03:
                e = op
            elif way == "지정가" and lo <= e0:
                e = min(op, e0)
            else:
                miss.append(float(np.nanmax(h[k, j:min(T, j + 20)])) / e0 - 1)
                continue
            stop, tp, last, res = e * .9, e * 1.2, e, None
            for q in range(0, 21):
                t = j + q
                if t >= T:
                    res = (T - 1, last, True)
                    break
                if cj[k, t] > cj[k, i]:
                    break
                O, H_, L_, C_ = (float(z[k, t]) if np.isfinite(z[k, t]) else last for z in (o, h, l, c))
                if q == 0:
                    O = e
                if L_ <= stop:
                    res = (t, min(O, stop), False)
                    break
                if H_ >= tp and not (q == 0 and way == "지정가"):
                    res = (t, max(O, tp), False)
                    break
                last = C_
                if q == 20:
                    res = (t, C_, False)
            if res:
                out.append((int(j), int(k), int(res[0]), e, (res[1] / e - 1) * 100 - COST, float(M.val[k, i]), res[2]))
        return out, seen, miss

    def plan(ns, p, way):
        fr, ab = M.collect(M.fr(p), M.MO), M.ab(p) & cap
        return fr + (M.collect(ab, M.SW) if way == "그날" else later(ab, way)[0])
    rows, base = [], None
    for way, nm in (("그날", "그날 종가에 사기 (지금)"), ("시가", "다음 날 시가에 사기"), ("±2%", "다음 날 시가가 ±2% 안일 때만"), ("±3%", "다음 날 시가가 ±3% 안일 때만"), ("지정가", "다음 날 전날 종가에 지정가 걸기")):
        trs = plan(M.nsec0, P, way)
        st = both(trs)
        four = []
        for a, b in W.values():
            m = (a + b) // 2
            four += [stat(trs, a, m)["sharpe"], stat(trs, m + 1, b)["sharpe"]]
        only = M.collect(M.ab(P) & cap, M.SW) if way == "그날" else later(M.ab(P) & cap, way)[0]
        x = {"이름": nm, **{w: slim(s) for w, s in st.items()}, "네 토막 샤프": four, "스윙만": {w: slim(s) for w, s in both(only).items()}, "최근 1년": slim(stat(trs, T - 250, T - 1))}
        if way != "그날":
            _, seen, miss = later(M.ab(P) & cap, way)
            x["신호"], x["못 산 것"], x["못 산 것이 그 뒤 20일 안에 오른 폭(가운데)"] = seen, len(miss), round(100 * float(np.median(miss)), 1) if miss else None
        if base is None:
            base = st
        else:
            x["1차"] = all(st[w]["sharpe"] >= base[w]["sharpe"] - .05 and st[w]["avg"] > 0 for w in W) and min(four) > 0
            good, pos = 0, lambda ts: all(s["sharpe"] > 0 for s in both(ts).values())  # noqa: E731
            if x["1차"]:
                for _ in range(6):
                    good += pos(plan(M.nsec0, np.where(rg.random((N, 1)) < .1, 0, P), way))
                for _ in range(4):
                    good += pos([t for t in trs if rg.random() >= .2])
                for d in (.3, -.2):
                    good += pos([(*t[:4], t[4] - d, *t[5:]) for t in trs])
                x["흔들기"] = int(good)
            x["통과"] = bool(x["1차"] and good >= 9)
        rows.append(x)
        say(nm, {w: (s["n"], s["avg"], s["total"], s["mdd"], s["sharpe"]) for w, s in st.items()}, x.get("못 산 것"), x.get("통과"))
    new = np.array([bool(re.search("[A-Z]", k)) for k in M.codes])
    big = 0
    for k in np.where(new)[0]:
        i = max(0, T - 250)
        while i < T - 1:
            e = min(T, i + 11)
            if M.v20[k, i] >= 5e9 and np.isfinite(c[k, i]) and np.nanmax(np.nan_to_num(c[k, i + 1:e])) >= c[k, i] * 1.3:
                big += 1
                i += 20
            else:
                i += 1
    top = int((new[:, None] & (M.rank < 50))[:, T - 250:].sum())
    letters = {"종목 수(300일 넘은 것만)": int(new.sum()), "최근 1년 열흘 안에 30% 넘게 오른 일": big, "최근 1년 거래대금 50위 안에 든 날 합계": top}
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, "표": rows, "통과": [x["이름"] for x in rows if x.get("통과")], "영문 코드 종목": letters}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["통과"], letters)


if __name__ == "__main__":
    main()
