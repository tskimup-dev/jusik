"""improve_lab 에서 두 기간 모두 통과한 것들을 함께 썼을 때도 버티는지 (통계만, 종목 이름 없음)

통과했던 것: ① 업종 대신 '친구 종목'(지난 120일 동안 시장과 따로 비슷하게 움직인 15종목)으로 함께 오르는지 보기 ② 오늘 +10% 넘게 오른 종목 빼기 ③ 손절 −8% ④ 8~10종목으로 나누기
고르는 기준 (결과를 보기 전에 정함)
- 두 기간(2016-07~2021-12-02, 2021-12-03~지금) 모두 샤프·한 건 평균이 원래보다 높고 최대 낙폭이 원래보다 얕고, 거래가 원래의 절반 이상
- 네 토막(두 기간의 앞·뒤 절반) 모두 샤프가 0보다 큼, 흔들기 12번 중 10번 이상 두 기간 모두 샤프가 0보다 큼
- 여러 개가 채우면 바꾸는 것이 적은 쪽을 고름. 더 많이 바꾼 것은 두 기간 샤프 가운데 낮은 쪽이 0.05 넘게 좋아질 때만 고름
- 친구 종목은 만드는 숫자(기간·수·비슷한 정도)를 바꾼 6가지 중 5가지 이상이 원래보다 좋아야 인정
- 계좌는 실제처럼 '판 것 먼저, 그다음 삼' 순서. 두 기간을 이미 여러 번 봤으므로 진짜 확인은 앞으로의 모의 기록으로 함
"""
import json
import time
from pathlib import Path

import numpy as np

import bench

OUT = Path(__file__).resolve().parent.parent / "lab" / "combine_result.json"


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, N, W, c, cl, L, say, slim, COST = M.D, M.T, M.N, M.W, M.c, M.cl, bench.L, bench.say, M.slim, bench.COST
    rg = np.random.default_rng(23)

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

    def stat(trs, a, b, slots=5):
        eq, rets = sim(trs, a, b, slots)
        return L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}
    both = lambda trs, s=5: {w: stat(trs, *W[w], s) for w in W}  # noqa: E731
    R = np.nan_to_num(np.clip(M.chg, -.3, .3))
    R = R - R.mean(0, keepdims=True)

    def peers(win=120, n=15, thr=.3):
        out = np.zeros((N, T), np.int16)
        for s in range(win + 20, T, 20):
            live = np.where(M.v20[:, s - 1] >= L.MINVAL)[0]
            x = R[live, s - win:s].astype(np.float32)
            x = (x - x.mean(1, keepdims=True)) / (x.std(1, keepdims=True) + 1e-9)
            C = x @ x.T / win
            np.fill_diagonal(C, -1)
            k = min(n, len(live) - 1)
            idx = np.argpartition(-C, k, axis=1)[:, :k]
            good = np.take_along_axis(C, idx, 1) >= thr
            e = min(T, s + 20)
            act = M.act[live][:, s:e]
            out[live, s:e] = np.stack([(act[idx[:, q]] & good[:, q:q + 1]) for q in range(k)]).sum(0) + act
        return out.astype(float)
    P0 = peers()
    hi120 = bench.roll(M.hs, 120, np.max)
    cap = M.chg < .10

    def ab120(ns):
        near, rest = c / hi120, M.hi[20] < hi120 * .999
        return rest & M.up & (M.rank < 50) & (M.chg >= .02) & (((near >= .95) & (M.wick <= .01) & (M.vr >= 2) & (ns >= 3)) | ((near >= .93) & (M.wick <= .02) & (M.vr >= 1.5) & (ns >= 2)))

    def make(ns, p, peer=False, capb=False, capf=False, sl=10, high120=False, friday=True):
        g = p if peer else ns
        f, b = M.fr(g), ab120(g) if high120 else M.ab(g)
        f, b = (f & cap if capf else f), (b & cap if capb else b)
        return (M.collect(f, M.MO) if friday else []) + M.collect(b, dict(M.SW, sl=sl))
    plans = {"원래": ({}, 5), "친구 종목": (dict(peer=True), 5), "+10% 빼기(둘 다)": (dict(capb=True, capf=True), 5), "+10% 빼기(스윙만)": (dict(capb=True), 5), "손절 −8%": (dict(sl=8), 5), "8종목": ({}, 8),
             "친구 + 스윙 +10% 빼기": (dict(peer=True, capb=True), 5), "친구 + 손절 −8%": (dict(peer=True, sl=8), 5), "친구 + 8종목": (dict(peer=True), 8), "스윙 +10% 빼기 + 손절 −8%": (dict(capb=True, sl=8), 5),
             "친구 + 스윙 +10% 빼기 + 손절 −8%": (dict(peer=True, capb=True, sl=8), 5), "친구 + 스윙 +10% 빼기 + 손절 −8% + 8종목": (dict(peer=True, capb=True, sl=8), 8),
             "반년 최고가로": (dict(high120=True), 5), "친구 + 반년 최고가": (dict(peer=True, high120=True), 5), "친구 + 반년 최고가 + 스윙 +10% 빼기": (dict(peer=True, high120=True, capb=True), 5), "친구 + 반년 최고가 + 스윙 +10% 빼기 + −8%": (dict(peer=True, high120=True, capb=True, sl=8), 5)}
    rows, base = [], None
    for nm, (kw, slots) in plans.items():
        trs = make(M.nsec0, P0, **kw)
        st = both(trs, slots)
        four = []
        for a, b in W.values():
            m = (a + b) // 2
            four += [stat(trs, a, m, slots), stat(trs, m + 1, b, slots)]
        x = {"이름": nm, "바꾼 수": len(kw) + (slots != 5), **{w: slim(s) for w, s in st.items()}, "네 토막 샤프": [s["sharpe"] for s in four], "최근 1년": slim(stat(trs, T - 250, T - 1, slots)), "최근 석 달": slim(stat(trs, T - 62, T - 1, slots))}
        if base is None:
            base = st
        else:
            x["1차"] = all(st[w]["sharpe"] > base[w]["sharpe"] and st[w]["avg"] > base[w]["avg"] and st[w]["mdd"] > base[w]["mdd"] and st[w]["n"] >= base[w]["n"] * .5 for w in W) and min(x["네 토막 샤프"]) > 0
            if x["1차"]:
                good = 0
                pos = lambda ts: all(s["sharpe"] > 0 for s in both(ts, slots).values())  # noqa: E731
                for _ in range(6):
                    good += pos(make(M.nsec_of(np.where(rg.random(N) < .1, -1, M.sid0)), np.where(rg.random((N, 1)) < .1, 0, P0), **kw))
                for _ in range(4):
                    good += pos([t for t in trs if rg.random() >= .2])
                for d in (.3, -.2):
                    good += pos([(*t[:4], t[4] - d, *t[5:]) for t in trs])
                x["흔들기"] = int(good)
            x["통과"] = bool(x["1차"] and x["흔들기"] >= 10)
        rows.append(x)
        say(nm, {w: (s["n"], s["avg"], s["total"], s["mdd"], s["sharpe"]) for w, s in st.items()}, x.get("통과"))
    grid = []
    for win, n, thr in ((60, 15, .3), (250, 15, .3), (120, 10, .3), (120, 25, .3), (120, 15, .2), (120, 15, .4)):
        st = both(make(M.nsec0, peers(win, n, thr), peer=True))
        grid.append({"기간": win, "수": n, "비슷한 정도": thr, **{w: slim(s) for w, s in st.items()}, "나음": all(st[w]["sharpe"] > base[w]["sharpe"] for w in W)})
    say("친구 종목 숫자 바꾸기", [(g["기간"], g["수"], g["비슷한 정도"], g["옛날"]["sharpe"], g["최근"]["sharpe"]) for g in grid])
    peer_ok = sum(g["나음"] for g in grid) >= 5
    ok = [x for x in rows if x.get("통과") and (peer_ok or "친구" not in x["이름"])]
    low = lambda x: min(x[w]["sharpe"] for w in W)  # noqa: E731
    pick = None
    for x in sorted(ok, key=lambda x: (x["바꾼 수"], -low(x))):
        if pick is None or (x["바꾼 수"] > pick["바꾼 수"] and low(x) > low(pick) + .05):
            pick = x
    extra = {}
    if pick:
        kw, slots = plans[pick["이름"]]
        for nm, (k2, s2) in (("원래", ({}, 5)), (pick["이름"], (kw, slots))):
            trs = make(M.nsec0, P0, **k2)
            line = []
            for w, (a, b) in W.items():
                eq, _ = sim(trs, a, b, s2)
                line.append((a, eq))
            year = {}
            for a, eq in line:
                prev = 1.
                for i in range(len(eq)):
                    y = D[a + i][:4]
                    last = i + 1 == len(eq) or D[a + i + 1][:4] != y
                    if last:
                        key = y + ("(12월 2일까지)" if y == "2021" and a == W["옛날"][0] else "(12월 3일부터)" if y == "2021" else "")
                        year[key] = round(100 * float(eq[i] / prev - 1), 1)
                        prev = eq[i]
            a, eq = line[1]
            curve = [[D[a + i][:6], round(100 * float(eq[i]), 1)] for i in range(len(eq)) if i + 1 == len(eq) or D[a + i + 1][:6] != D[a + i][:6]]
            extra[nm] = {"해마다": year, "선": curve, "규칙마다": {w: {"단타": slim(stat([t for t in trs if t[2] - t[0] == 1 and M.fri[0, t[0]]], a_, b_, s2)), "스윙": slim(stat(make(M.nsec0, P0, **{**k2, "friday": False}), a_, b_, s2))} for w, (a_, b_) in W.items()}}
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, "고른 것": pick["이름"] if pick else None, "친구 종목 숫자 바꿔도 나음": [sum(g["나음"] for g in grid), 6], "표": rows, "친구 종목 숫자": grid, "비교": extra}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["고른 것"], res["친구 종목 숫자 바꿔도 나음"])


if __name__ == "__main__":
    main()
