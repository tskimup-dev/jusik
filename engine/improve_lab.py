"""손실 줄이기 · 종목 찾기 보충 시험 (통계만, 종목 이름 없음)

지금 쓰는 두 규칙(friday + close_ab)을 한 계좌에 담은 것을 '원래'로 두고, 한 가지씩 바꿔 두 기간에서 함께 나아지는지 봄
- 옛날: 2016-07 ~ 2021-12-02, 최근: 2021-12-03 ~ 지금. 동시 5종목, 종목당 20%, 왕복 비용 0.5%

받아들이는 기준 (결과를 보기 전에 정함)
가. 손실 줄이기(쉬는 날, 파는 법, 나눠 담기): 두 기간 모두 ① 최대 낙폭이 원래의 90% 이하로 얕아짐 ② 샤프가 원래보다 낮지 않음
   ③ 쉬는 날 기준은 같은 비율만큼 아무 날이나(열흘씩 묶어) 쉰 것 200번 중 90%보다 샤프가 높음 ④ 같은 묶음의 다른 숫자 절반 이상도 두 기간 샤프가 원래 −0.05 안쪽
나. 종목 찾기(조건 바꾸기): 두 기간 모두 ① 샤프와 한 건 평균이 원래보다 높음 ② 거래가 원래의 절반 이상 ③ 흔들기 12번 중 9번 이상 두 기간 샤프가 모두 0보다 큼
다. 새 규칙(최근 영상에서 가져온 것): 두 기간의 앞·뒤 절반 네 토막 모두 샤프가 0보다 큼 + 흔들기 9번 이상
라. 가짜 쉬는 날 60개도 똑같이 시험해 우연히 통과하는 비율을 함께 적음
- 미국 자료(유가·VIX)와 환율은 한국 날짜보다 앞선 날의 값만 씀
- 한계: 상장폐지 종목 없음, 업종은 지금 분류. 그래서 '원래보다 나아지는지'를 봄
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import overhaul_lab as L  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from close_lab import ma  # noqa: E402
from early_lab import roll  # noqa: E402
from quality_lab import lag, say  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "improve_result.json"
COST, COUNT, OLD0, CUT = .5, 3000, "20160704", "20211203"


def series(ticker, D, before):
    """날짜별 값. before=True 면 그날보다 앞선 날의 마지막 값(미국·환율), False 면 그날 값"""
    got = [(b["d"], b["c"]) for b in data.yahoo_daily(ticker, 3300)]
    out, j, last = np.full(len(D), np.nan), 0, np.nan
    for i, d in enumerate(D):
        while j < len(got) and (got[j][0] < d or (not before and got[j][0] == d)):
            last = got[j][1]
            j += 1
        out[i] = last
    return out


def sma(x, n):
    return np.array([np.mean(x[max(0, i - n + 1):i + 1]) for i in range(len(x))])


def chg_n(x, n):
    return np.concatenate([np.full(n, np.nan), x[n:] / x[:-n] - 1])


def main():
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
    rg = np.random.default_rng(7)
    rows = []

    def add(group, fam, name, st, **more):
        rows.append({"묶음": group, "가족": fam, "이름": name, **{w: slim(s) for w, s in st.items()}, **more})
        return rows[-1]

    # ---------- 가. 쉬는 날 ----------
    ks, kq = series("^KS11", D, False), series("^KQ11", D, False)
    oil, vix, won = series("CL=F", D, True), series("^VIX", D, True), series("KRW=X", D, True)
    k20, q20 = sma(ks, 20), sma(kq, 20)
    sw = (sma(ks, 60) > sma(ks, 120)) & (ks > sma(ks, 60))
    o5, o20 = chg_n(oil, 5), chg_n(oil, 20)
    rv = np.array([np.std(np.diff(np.log(ks[max(0, i - 20):i + 1]))) if i > 20 else 0 for i in range(T)]) * np.sqrt(252)
    bads = {
        "지수 20일선": {"코스닥이 20일선 아래": kq < q20, "코스피가 20일선 아래": ks < k20, "둘 다 20일선 아래": (kq < q20) & (ks < k20), "코스닥이 60일선 아래": kq < sma(kq, 60)},
        "시장 스위치(영상)": {"코스피 60·120일선 스위치 꺼짐": ~sw, "코스닥 60·120일선 스위치 꺼짐": ~((sma(kq, 60) > sma(kq, 120)) & (kq > sma(kq, 60)))},
        "급락 뒤": {"코스피 5일 −4% 이하": chg_n(ks, 5) <= -.04, "코스피 5일 −6% 이하": chg_n(ks, 5) <= -.06, "최근 5일 안에 하루 −4%": np.array([np.nanmin(np.concatenate([[0], chg_n(ks, 1)[max(0, i - 4):i + 1]])) <= -.04 for i in range(T)])},
        "출렁임": {"코스피 출렁임 연 25% 이상": rv >= .25, "코스피 출렁임 연 35% 이상": rv >= .35, "VIX 25 이상": vix >= 25, "VIX 30 이상": vix >= 30},
        "유가": {"유가 5일 +8% 이상": o5 >= .08, "유가 5일 +12% 이상": o5 >= .12, "유가 20일 +15% 이상": o20 >= .15, "유가 20일 +25% 이상": o20 >= .25},
        "환율": {"환율 20일 +2% 이상": chg_n(won, 20) >= .02, "환율 20일 +3% 이상": chg_n(won, 20) >= .03}}
    B0 = Fr + Ab

    def shade(frac, low):
        g = np.ones(T)
        want = int(frac * T)
        while (g < 1).sum() < want:
            s = rg.integers(0, T)
            g[s:s + 10] = low
        return g

    def okA(st):
        return all(st[w]["mdd"] >= base[w]["mdd"] * .9 and st[w]["sharpe"] >= base[w]["sharpe"] for w in W)
    for fam, gs in bads.items():
        for nm, bad in gs.items():
            bad = np.nan_to_num(bad).astype(bool)
            for low, word in ((0., "새로 안 삼"), (.5, "절반만 삼")):
                st = both(B0, block=np.where(bad, low, 1.))
                share = {w: round(100 * float(bad[a:b + 1].mean()), 1) for w, (a, b) in W.items()}
                ref = [np.mean([s["sharpe"] for s in both(B0, block=shade(float(bad[old0:].mean()), low)).values()]) for _ in range(200)]
                mine = np.mean([s["sharpe"] for s in st.values()])
                add("쉬는 날", fam, f"{nm} → {word}", st, **{"쉬는 날 비율": share, "아무 날보다": round(100 * float(np.mean(np.array(ref) < mine)), 1), "1차": okA(st)})
        say("쉬는 날", fam, "끝")
    fake = 0
    for _ in range(60):
        st = both(B0, block=shade(rg.uniform(.1, .5), float(rg.choice([0., .5]))))
        fake += okA(st)

    # ---------- 가. 파는 법 ----------
    exits = {"손절 폭": {"−5% 손절": dict(SW, sl=5), "−7% 손절": dict(SW, sl=7), "−8% 손절": dict(SW, sl=8), "−13% 손절": dict(SW, sl=13)},
             "이익 지키기": {"+10% 가면 본전 손절": dict(SW, even=10), "+7% 가면 본전 손절": dict(SW, even=7), "+5% 가면 본전 손절": dict(SW, even=5)},
             "절반 익절": {"+7% 절반 익절 뒤 본전": dict(SW, half=7), "+10% 절반 익절 뒤 본전": dict(SW, half=10), "+13% 절반 익절 뒤 본전": dict(SW, half=13)},
             "따라 올리기": {"최고 종가 −8%": dict(sl=10, trail=8, hold=20), "최고 종가 −10%": dict(sl=10, trail=10, hold=20), "최고 종가 −12%": dict(sl=10, trail=12, hold=20)},
             "20일선 이탈(영상)": {"20일선 이탈 또는 10일": dict(ma20=True, hold=10), "20일선 이탈 또는 20일": dict(ma20=True, hold=20), "−10% 또는 20일선 이탈, 20일": dict(sl=10, ma20=True, hold=20)},
             "보유 기간": {"최대 5일": dict(SW, hold=5), "최대 10일": dict(SW, hold=10), "최대 15일": dict(SW, hold=15), "최대 30일": dict(SW, hold=30)},
             "익절 폭": {"+10% 익절": dict(SW, tp=10), "+15% 익절": dict(SW, tp=15), "+30% 익절": dict(SW, tp=30)}}
    for fam, es in exits.items():
        for nm, ex in es.items():
            st = both(Fr + collect(ab(nsec0), ex))
            add("파는 법", fam, nm, st, **{"1차": okA(st)})
    say("파는 법 끝")

    # ---------- 가. 나눠 담기 ----------
    vol = lambda goal: (lambda k, i: float(np.clip(goal / max(day_range[k, i], .005), .25, 1)))  # noqa: E731
    for fam, es in {"종목 수": {"3종목 33%씩": dict(slots=3, frac=1 / 3), "8종목 12.5%씩": dict(slots=8, frac=.125), "10종목 10%씩": dict(slots=10, frac=.1)},
                    "덜 담기": {"5종목 10%씩": dict(frac=.1), "5종목 15%씩": dict(frac=.15)},
                    "출렁임에 맞추기": {"하루 폭 4% 기준": dict(size=vol(.04)), "하루 폭 5% 기준": dict(size=vol(.05)), "하루 폭 6% 기준": dict(size=vol(.06))}}.items():
        for nm, kw in es.items():
            st = both(B0, **kw)
            add("나눠 담기", fam, nm, st, **{"1차": okA(st)})
    say("나눠 담기 끝")

    for r in rows:                                            # 가족의 다른 숫자도 버티는지
        kin = [x for x in rows if x["가족"] == r["가족"] and x is not r]
        good = sum(all(x[w]["sharpe"] >= base[w]["sharpe"] - .05 for w in W) for x in kin)
        r["가족 버팀"] = f"{good}/{len(kin)}"
        r["통과"] = bool(r["1차"] and good * 2 >= len(kin) and r.get("아무 날보다", 100) >= 90)

    # ---------- 나. 종목 찾기 ----------
    P = peer.astype(float)
    mix = np.maximum(nsec0, P)
    find = {
        "업종 대신 친구 종목": lambda ns, p: (fr(p), ab(p)), "업종 또는 친구 종목": lambda ns, p: (fr(np.maximum(ns, p)), ab(np.maximum(ns, p))),
        "업종 그리고 친구 종목": lambda ns, p: (fr(np.minimum(ns, p)), ab(np.minimum(ns, p))), "동반 조건 없이": lambda ns, p: (fr(ns + 9), ab(ns + 9)),
        "거래대금 30위 안": lambda ns, p: (fr(ns, r=30), ab(ns, r=30)), "거래대금 100위 안": lambda ns, p: (fr(ns, r=100), ab(ns, r=100)),
        "1년 최고가의 90%부터": lambda ns, p: (fr(ns), ab(ns, n1=.92, n2=.90)), "1년 최고가의 97%부터": lambda ns, p: (fr(ns), ab(ns, n1=.97, n2=.97)),
        "거래대금 1.2배부터": lambda ns, p: (fr(ns), ab(ns, x1=1.5, x2=1.2)), "거래대금 3배부터": lambda ns, p: (fr(ns), ab(ns, x1=3, x2=3)),
        "A등급만": lambda ns, p: (fr(ns), ab(ns, n2=.95, x2=2., s2=3) & (wick <= .01)), "금요일 +3%부터": lambda ns, p: (fr(ns, up5=.03), ab(ns)), "금요일 +8%부터": lambda ns, p: (fr(ns, up5=.08), ab(ns))}

    r20_, off_ = np.nan_to_num(c / lag(c, 20) - 1), np.nan_to_num(c / m[20] - 1)
    for nm, cap in {"오늘 +10% 넘게 오른 것 빼기": chg < .10, "오늘 +7% 넘게 오른 것 빼기": chg < .07, "20일 동안 +25% 넘게 오른 것 빼기": r20_ < .25, "20일 동안 +15% 넘게 오른 것 빼기": r20_ < .15,
                    "20일선 위 15% 넘게 뜬 것 빼기": off_ < .15, "20일선 위 10% 넘게 뜬 것 빼기": off_ < .10}.items():
        find[nm] = (lambda g: (lambda ns, p: (fr(ns) & g, ab(ns) & g)))(cap)

    def shake(make, exs, test):
        """업종 10% 지우기 6번, 거래 20% 빼기 4번, 비용 ±0.2%p"""
        ok, full = 0, [t for s, ex in zip(make(nsec0, P), exs) for t in collect(s, ex)]
        for _ in range(6):
            ns = nsec_of(np.where(rg.random(N) < .1, -1, sid0))
            p = np.where(rg.random((N, 1)) < .1, 0, P)
            ok += test([t for s, ex in zip(make(ns, p), exs) for t in collect(s, ex)])
        for _ in range(4):
            ok += test([t for t in full if rg.random() >= .2])
        for d in (.2, -.2):
            ok += test([(*t[:4], t[4] + d, *t[5:]) for t in full])
        return int(ok)
    plus = lambda trs: all(s["sharpe"] > 0 for s in both(trs).values())  # noqa: E731
    found = []
    for nm, make in find.items():
        a, b = make(nsec0, P)
        trs = collect(a, MO) + collect(b, SW)
        st = both(trs)
        x = {"묶음": "종목 찾기", "이름": nm, **{w: slim(s) for w, s in st.items()}}
        x["통과"] = all(st[w]["sharpe"] > base[w]["sharpe"] and st[w]["avg"] > base[w]["avg"] and st[w]["n"] >= base[w]["n"] * .5 for w in W)
        if x["통과"]:
            x["흔들기"] = shake(make, (MO, SW), plus)
            x["통과"] = x["흔들기"] >= 9
        found.append(x)
    say("종목 찾기 끝", [x["이름"] for x in found if x["통과"]])

    # ---------- 다. 최근 영상에서 가져온 규칙 ----------
    v60 = np.nan_to_num(ma(val, 60))
    big = (-v60).argsort(0).argsort(0) < 150                  # 시가총액 3조 대신(옛날 시총 자료 없음) 60일 거래대금 150위
    hot = (rank < 30) & (chg >= .05)
    hot10 = np.any([lag(hot, q) == 1 for q in range(1, 16)], axis=0)
    below = np.any([lag(c, q) < lag(m[10], q) for q in range(1, 4)], axis=0)
    dip = big & hot10 & below & (c > m[10]) & (c > m[20]) & (m[60] > m[120]) & up
    dipx = dict(ma20=True, hold=10)
    peerlead = (P >= 4) & (rank < 50) & (chg >= .03) & (c > hi[20]) & up & (wick <= .02)
    panic = (chg_n(ks, 5) <= -.06)[None, :] & (ks > lag(ks[None, :])[0])[None, :] & (rank < 30) & up & (c > m[60])
    new = {"주도주 10일선 되찾기(영상)": (lambda ns, p: (dip,), (dipx,)), "위 규칙 + 시장 스위치": (lambda ns, p: (dip & sw[None, :],), (dipx,)), "위 규칙 −10/+20/20일": (lambda ns, p: (dip,), (SW,)),
           "친구 종목 4개가 함께 터진 날": (lambda ns, p: ((p >= 4) & peerlead,), (SW,)), "친구 종목 4개 → 다음 날 아침": (lambda ns, p: ((p >= 4) & peerlead,), (MO,)),
           "급락 뒤 첫 반등 날 대장주": (lambda ns, p: (panic,), (SW,))}

    def four(trs):
        out = []
        for a, b in W.values():
            mid = (a + b) // 2
            out += [stat(trs, a, mid), stat(trs, mid + 1, b)]
        return out
    fresh = []
    for nm, (make, exs) in new.items():
        trs = [t for s, ex in zip(make(nsec0, P), exs) for t in collect(s, ex)]
        st, q = both(trs), four(trs)
        x = {"묶음": "새 규칙", "이름": nm, **{w: slim(s) for w, s in st.items()}, "네 토막 샤프": [s["sharpe"] for s in q], "통과": all(s["n"] >= 10 and s["sharpe"] > 0 for s in q)}
        if x["통과"]:
            x["흔들기"] = shake(make, exs, plus)
            x["통과"] = x["흔들기"] >= 9
            mixd = both(B0 + trs)
            x["원래와 합치면"] = {w: slim(s) for w, s in mixd.items()}
        fresh.append(x)
    say("새 규칙 끝", [x["이름"] for x in fresh if x["통과"]])

    # ---------- 라. 놓친 종목 진단 (최근 1년·2개월) ----------
    sig = (ab(nsec0) | fr(nsec0)) & base_ok
    any_day = (ab(nsec0) | fr(nsec0) | ((c > hi[60]) & (chg >= .05) & (rank < 50) & (nsec0 >= 3))) & base_ok

    def missed(a, b):
        """10거래일 안에 30% 넘게 오른 종목(하루 거래대금 50억 이상)을 오르기 시작한 날 앞뒤로 잡았는지, 못 잡았으면 가장 셌던 날 무엇이 모자랐는지"""
        ev, got_, fri_, why, lead = 0, 0, 0, {}, {}
        for k in range(N):
            i = a
            while i <= min(b, T - 2):
                e = min(T, i + 11)
                if base_ok[k, i] and v20[k, i] >= 5e9 and np.isfinite(c[k, i]) and not (cj[k, e - 1] > cj[k, i]) and np.nanmax(np.nan_to_num(c[k, i + 1:e])) >= c[k, i] * 1.3:
                    ev += 1
                    s, z = max(0, i - 1), e
                    if sid0[k] >= 0:
                        lead[names[sid0[k]]] = lead.get(names[sid0[k]], 0) + 1
                    if sig[k, s:z].any():
                        got_ += 1
                    else:
                        fri_ += bool(any_day[k, s:z].any())
                        peak = float(c[k, i]) * 1.15                    # 이미 15% 넘게 오른 뒤의 신호는 늦은 것으로 봄
                        days = [t for t in range(s, z) if chg[k, t] >= .02 and np.nan_to_num(c[k, t]) <= peak] or [i]
                        t = max(days, key=lambda q: vr[k, q])
                        for w, bad in (("거래대금 50위 밖", rank[k, t] >= 50), ("같은 업종 동반 부족", nsec0[k, t] < 2), ("1년 최고가의 93% 아래", not near[k, t] >= .93),
                                       ("이미 신고가 행진 중", not rest[k, t]), ("거래대금 1.5배 미만", vr[k, t] < 1.5), ("윗꼬리 2% 초과", not wick[k, t] <= .02), ("음봉·2% 미만", not (up[k, t] and chg[k, t] >= .02))):
                            if bad:
                                why[w] = why.get(w, 0) + 1
                    i += 20
                else:
                    i += 1
        n = max(1, ev - got_)
        return {"크게 오른 일": ev, "잡음": got_, "금요일이 아니라 못 삼": fri_, "못 잡은 까닭(%)": {w: round(100 * q / n) for w, q in sorted(why.items(), key=lambda x: -x[1])},
                "많이 나온 업종": sorted(lead.items(), key=lambda x: -x[1])[:10]}
    miss = {"최근 1년": missed(T - 250, T - 2), "최근 2개월": missed(T - 42, T - 2)}
    say("놓친 종목", miss)

    # ---------- 마. 충격 뒤에 벌어진 일 ----------
    k1, q1, oil1 = chg_n(ks, 1), chg_n(kq, 1), np.nan_to_num(chg_n(oil, 1))

    def after(mask, gap=5):
        days, lastd = [], -99
        for i in np.where(np.nan_to_num(mask).astype(bool))[0]:
            if i >= old0 and i - lastd > gap:
                days.append(int(i))
                lastd = i
        out = {"번": len(days), "날짜": [D[i] for i in days][-12:]}
        for n in (1, 5, 20):
            for nm, x in (("코스피", ks), ("코스닥", kq)):
                r = [(x[i + n] / x[i] - 1) * 100 for i in days if i + n < T]
                out[f"{nm} {n}일 뒤"] = [round(float(np.mean(r)), 2), round(float(np.median(r)), 2), round(100 * float(np.mean(np.array(r) > 0)))] if r else None
        zone = {d for i in days for d in range(i, i + 6)}
        for nm, trs in (("금요일 주도주", Fr), ("종가 신호", Ab)):
            r = [t[4] for t in trs if t[0] in zone]
            out[f"그 뒤 5일 안의 {nm}"] = [len(r), round(float(np.mean(r)), 2) if r else None, round(100 * float(np.mean(np.array(r) > 0))) if r else None]
        return out
    shock = {"코스피 하루 −4% 이하": after(k1 <= -.04), "코스피 이틀 −8% 이하": after(chg_n(ks, 2) <= -.08), "유가 하루 +6% 이상(다음 한국 날)": after(oil1 >= .06), "유가 5일 +12% 이상": after(o5 >= .12)}
    hit = [i for i in range(old0, T) if k1[i] <= -.04]
    eqs = {w: sim(B0, a, b)[0] for w, (a, b) in W.items()}
    loss = [100 * (eqs[w][i - a] / eqs[w][i - a - 1] - 1) for w, (a, b) in W.items() for i in hit if a < i <= b]
    shock["코스피가 −4% 넘게 빠진 날 우리 계좌"] = {"날": len(loss), "평균": round(float(np.mean(loss)), 2) if loss else None, "가장 나쁜 날": round(min(loss), 2) if loss else None}

    # ---------- 바. 차트는 똑같이 좋은데 돈이 쏠린 종목과 소외된 종목 (사용자 질문) ----------
    chart = (near >= .93) & rest & up & (wick <= .02) & (chg >= .02)
    days50 = np.zeros((N, T))                                 # 앞 10거래일 중 거래대금 50위 안에 든 날 수(오늘 빼고)
    for q in range(1, 11):
        days50 += np.nan_to_num(lag(rank < 50, q))
    money = {"거래대금 1~50위": rank < 50, "거래대금 51~200위": (rank >= 50) & (rank < 200), "거래대금 201위 밖(소외)": rank >= 200,
             "50위 안 + 업종 동반": (rank < 50) & (nsec0 >= 2), "50위 안 + 혼자 오름": (rank < 50) & (nsec0 < 2), "50위 밖 + 업종 동반": (rank >= 50) & (nsec0 >= 2), "50위 밖 + 혼자 오름": (rank >= 50) & (nsec0 < 2),
             "50위 안 + 오늘 처음 몰림": (rank < 50) & (days50 == 0), "50위 안 + 1~4일 몰림": (rank < 50) & (days50 >= 1) & (days50 <= 4), "50위 안 + 5일 넘게 몰림": (rank < 50) & (days50 >= 5),
             "평소 1.5배 미만": vr < 1.5, "평소 1.5~5배": (vr >= 1.5) & (vr < 5), "평소 5배 이상": vr >= 5}
    crowd = {}
    allc = collect(chart, SW)
    for nm, g in money.items():
        crowd[nm] = {}
        for w, (a, b) in W.items():
            r = np.array([t[4] for t in allc if a <= t[0] <= b and g[t[1], t[0]]])
            crowd[nm][w] = {"신호": len(r), "승률": round(100 * float((r > 0).mean()), 1), "한 건": round(float(r.mean()), 2), "+19% 넘게 번 비율": round(100 * float((r >= 19).mean()), 1)} if len(r) else {"신호": 0}
    r20, off = np.nan_to_num(c / lag(c, 20) - 1), np.nan_to_num(c / m[20] - 1)
    heat = {"오늘 +2~5%": chg < .05, "오늘 +5~10%": (chg >= .05) & (chg < .10), "오늘 +10% 넘음": chg >= .10, "20일 동안 +10% 아래": r20 < .10, "20일 동안 +10~25%": (r20 >= .10) & (r20 < .25), "20일 동안 +25% 넘음": r20 >= .25,
            "20일선에서 8% 안쪽": off < .08, "20일선에서 8~15%": (off >= .08) & (off < .15), "20일선에서 15% 넘게 위": off >= .15}
    late = {}
    for rn, trs in (("금요일 주도주", Fr), ("종가 신호", Ab)):
        for nm, g in heat.items():
            for w, (a, b) in W.items():
                r = np.array([t[4] for t in trs if a <= t[0] <= b and g[t[1], t[0]]])
                late.setdefault(rn, {}).setdefault(nm, {})[w] = {"신호": len(r), "승률": round(100 * float((r > 0).mean()), 1), "한 건": round(float(r.mean()), 2)} if len(r) else {"신호": 0}
    say("이미 많이 오른 정도", {k: {n: {w: (x.get("신호"), x.get("한 건")) for w, x in d.items()} for n, d in e.items()} for k, e in late.items()})
    say("쏠림과 소외", {k: {w: (x.get("신호"), x.get("한 건")) for w, x in d.items()} for k, d in crowd.items()})

    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "기간": {w: [D[a], D[b]] for w, (a, b) in W.items()}, "원래": {w: slim(s) for w, s in base.items()},
           "규칙마다": {n: {w: slim(s) for w, s in both(t).items()} for n, t in (("friday", Fr), ("close_ab", Ab))},
           "가짜 쉬는 날 통과": [int(fake), 60], "통과": [r["이름"] for r in rows + found + fresh if r["통과"]], "손실 줄이기": rows, "종목 찾기": found, "새 규칙": fresh, "놓친 종목": miss, "충격": shock, "쏠림과 소외": crowd, "이미 많이 오른 정도": late}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", "가짜", fake, "통과", res["통과"])


if __name__ == "__main__":
    main()
