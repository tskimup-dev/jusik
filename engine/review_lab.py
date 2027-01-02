"""다른 AI(2027-01-02 심사 답변)가 지적하고 제안한 것을 같은 자료로 확인 (통계만, 종목 이름 없음)

받아들이는 기준 (결과를 보기 전에 정함. improve_lab 의 '가'와 같음)
- 두 기간(2016-07~2021-12-02, 2021-12-03~지금) 모두 ① 최대 낙폭이 원래의 90% 이하로 얕아짐 ② 샤프가 원래보다 낮지 않음
- 사는 양을 날에 따라 줄이는 제안은 ③ 같은 크기로 아무 날이나(열흘씩 묶어) 줄인 것 200번 중 90%보다 샤프가 높아야 함
진단(통과·탈락이 없음): 최근 1년 손실이 정상 범위인지, 이긴 거래 5건을 빼거나 비용을 올려도 버티는지, 여러 규칙 중 골랐다는 점을 감안한 샤프(DSR), 실전 크기로 사면 얼마인지
- 유가·환율은 한국 날짜보다 앞선 날의 값, 지수는 그날 종가(실제 15:16 과 조금 다를 수 있음)
"""
import json
import math
import time
from pathlib import Path

import numpy as np

import bench
from improve_lab import chg_n, series, sma

OUT = Path(__file__).resolve().parent.parent / "lab" / "review_result.json"
RANK = Path(__file__).resolve().parent.parent / "lab" / "rank_result.json"


def main():
    np.seterr(all="ignore")
    M = bench.build()
    D, T, N, W, cl, c, o, h, l, cj, val = M.D, M.T, M.N, M.W, M.cl, M.c, M.o, M.h, M.l, M.cj, M.val
    L, say, slim, COST = bench.L, bench.say, M.slim, bench.COST
    Fr, Ab, base = M.Fr, M.Ab, M.base
    B0 = Fr + Ab
    rg = np.random.default_rng(11)
    ks, kq = series("^KS11", D, False), series("^KQ11", D, False)
    oil, won = series("CL=F", D, True), series("KRW=X", D, True)
    k1, q1 = np.nan_to_num(chg_n(ks, 1)), np.nan_to_num(chg_n(kq, 1))
    o1, w1 = np.nan_to_num(chg_n(oil, 1)), np.nan_to_num(chg_n(won, 1))
    ks20, ks60 = sma(ks, 20), sma(ks, 60)

    def sim(trs, a, b, slots=5, frac=.2, block=None, sector=0, day_stop=0, dd=None, panic=False):
        """slots 는 수 또는 날짜별 배열. sector: 같은 업종 최대 수, day_stop: 계좌가 그날 이만큼 빠지면 새로 안 삼, dd: (절반, 중단) 낙폭, panic: 지수 급락 날 줄이기"""
        by = {}
        for t in trs:
            if a <= t[0] <= b:
                by.setdefault(t[0], []).append(t)
        cash, hold, eq, rets, last, peak = 1., [], [], [], 1., 1.
        cap = (lambda i: slots) if np.isscalar(slots) else (lambda i: int(slots[i]))
        for i in range(a, b + 1):
            g = 1. if block is None else float(block[i])
            keep, mark = [], 0.
            for t, amt, e in hold:                               # 파는 것 먼저 계산(그날 계좌가 얼마나 빠졌는지 알기 위해)
                px = float(cl[t[1], i])
                if t[2] <= i and not t[6]:
                    cash += amt * (1 + t[4] / 100)
                    rets.append(t[4])
                    continue
                if panic and i > t[0]:
                    worst, mine = min(k1[i], q1[i]), px / float(cl[t[1], i - 1]) - 1
                    part = 1. if worst <= -.05 and mine <= -.06 else .5 if worst <= -.03 and mine <= -.04 else 0
                    if part:
                        r = (px / t[3] - 1) * 100 - COST
                        cash += amt * part * (1 + r / 100)
                        if part == 1:
                            rets.append(r)
                            continue
                        amt *= 1 - part
                w = amt * px / t[3]
                if i == b:
                    w *= 1 - COST / 100
                    rets.append((w / amt - 1) * 100)
                mark += w
                keep.append((t, amt, e))
            hold, now = keep, cash + mark
            if day_stop and now / last - 1 <= -day_stop:
                g = 0
            if dd:
                peak = max(peak, now)
                fall = now / peak - 1
                g *= 0 if fall <= -dd[1] and not (ks[i] > ks20[i] and ks[i - 1] > ks20[i - 1]) else .5 if fall <= -dd[0] else 1
            if g > 0 and i < b:
                for t in sorted(by.get(i, ()), key=lambda x: -x[5]):
                    if len(hold) >= cap(i) or any(p[0][1] == t[1] for p in hold):
                        continue
                    s = M.sid0[t[1]]
                    if sector and s >= 0 and sum(M.sid0[p[0][1]] == s for p in hold) >= sector:
                        continue
                    amt = min(now * frac * g, cash)
                    if amt > 1e-9:
                        cash -= amt
                        hold.append((t, amt, i))
            last = now
            eq.append(last)
        return np.array(eq), rets

    def both(trs, **kw):
        out = {}
        for w, (a, b) in W.items():
            eq, rets = sim(trs, a, b, **kw)
            out[w] = L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9., "total": 0., "avg": -9., "mdd": -99., "win": 0}
        return out
    mine = both(B0)
    say("원래(새 계산)", {w: (s["n"], s["total"], s["mdd"], s["sharpe"]) for w, s in mine.items()}, "improve 계산", {w: (s["n"], s["total"], s["mdd"], s["sharpe"]) for w, s in base.items()})

    # ---------- 진단 ----------
    a, b = W["최근"]
    eq, _ = sim(B0, a, b)
    r = np.diff(np.log(np.concatenate([[1.], eq])))
    last_year, before = r[-250:], r[:-250]
    eq0, _ = sim(B0, *W["옛날"])
    r0 = np.diff(np.log(np.concatenate([[1.], eq0])))
    real = float(np.exp(last_year.sum()) - 1)
    boot = {}
    for nm, src in (("최근 5년에서 마지막 1년을 뺀 것", before), ("2016~2021 까지 합친 것", np.concatenate([r0, before]))):
        for blk in (5, 10, 20, 40):
            n = math.ceil(250 / blk)
            s = rg.integers(0, len(src) - blk, (10000, n))
            tot = np.exp(np.stack([src[s + q] for q in range(blk)], 2).reshape(10000, -1)[:, :250].sum(1)) - 1
            boot.setdefault(nm, {})[f"{blk}일씩"] = {"이만큼 이상 잃는 해(%)": round(100 * float((tot <= real).mean()), 1), "손해 나는 해(%)": round(100 * float((tot < 0).mean()), 1), "가운데": round(100 * float(np.median(tot)), 1), "나쁜 5%": round(100 * float(np.quantile(tot, .05)), 1)}
    cut = T - 250
    allr = [t for t in B0 if t[0] >= W["최근"][0]]
    week = lambda t: t[0] // 5  # noqa: E731
    new, old = [t for t in allr if t[0] >= cut], [t for t in allr if t[0] < cut]

    def cluster(ts):
        g = {}
        for t in ts:
            g.setdefault(week(t), []).append(t[4])
        return list(g.values())
    gn, go = cluster(new), cluster(old)
    mean = lambda gs, idx: np.mean(np.concatenate([gs[q] for q in idx]))  # noqa: E731
    diff = [mean(gn, rg.integers(0, len(gn), len(gn))) - mean(go, rg.integers(0, len(go), len(go))) for _ in range(4000)]
    ci = lambda x: [round(float(np.quantile(x, q)), 2) for q in (.025, .5, .975)]  # noqa: E731
    gall = cluster([t for t in B0])
    alls = [mean(gall, rg.integers(0, len(gall), len(gall))) for _ in range(4000)]

    def drop_best(trs, n=5):
        out = {}
        for w, (x, y) in W.items():
            ts = [t for t in trs if x <= t[0] <= y]
            best = {id(t) for t in sorted(ts, key=lambda t: -t[4])[:n]}
            eq_, rt = sim([t for t in ts if id(t) not in best], x, y)
            out[w] = slim(L.score(eq_, D[x:y + 1], rt))
        return out
    worse = lambda d: [(*t[:4], t[4] - d, *t[5:]) for t in B0]  # noqa: E731
    dsr = {}
    try:
        R = json.loads(RANK.read_text(encoding="utf-8"))
        sh = [x["all"]["sharpe"] / math.sqrt(12) for x in R["table"] if (x.get("all") or {}).get("sharpe") not in (None, -9)]
        mm = np.array(L.months(eq, D[a:b + 1]))
        sr = mm.mean() / mm.std(ddof=1)
        z = (mm - mm.mean()) / mm.std(ddof=1)
        from statistics import NormalDist
        nd, n = NormalDist(), len(sh)
        sr0 = np.std(sh, ddof=1) * ((1 - .5772) * nd.inv_cdf(1 - 1 / n) + .5772 * nd.inv_cdf(1 - 1 / (n * math.e)))
        stat = (sr - sr0) * math.sqrt(len(mm) - 1) / math.sqrt(max(1e-9, 1 - float((z ** 3).mean()) * sr + (float((z ** 4).mean()) - 1) / 4 * sr ** 2))
        dsr = {"시험한 규칙 수": n, "우연으로도 나올 만한 가장 좋은 연 샤프": round(float(sr0 * math.sqrt(12)), 2), "우리 연 샤프": round(float(sr * math.sqrt(12)), 2), "우연이 아닐 확률(DSR %)": round(100 * nd.cdf(float(stat)), 1)}
    except Exception as e:  # noqa: BLE001
        dsr = {"오류": type(e).__name__}
    tiny = {nm: {w: slim(s) for w, s in both(B0, frac=f).items()} for nm, f in (("종목당 20%(시험)", .2), ("종목당 10%", .1), ("종목당 5%(한 번에 0.5% 위험)", .05))}
    diag = {"최근 1년 실제": round(100 * real, 1), "다시 뽑은 1년": boot, "최근 1년과 그 전의 한 건 차이(95%)": ci(diff), "10년 전체 한 건 평균(95%)": ci(alls),
            "가장 많이 번 5건을 빼면": drop_best(B0), "비용 0.8%": {w: slim(s) for w, s in both(worse(.3)).items()}, "비용 1.0%": {w: slim(s) for w, s in both(worse(.5)).items()}, "DSR": dsr, "실전 크기": tiny}
    say("진단", json.dumps(diag, ensure_ascii=False, default=float)[:1500])

    # ---------- 제안 ----------
    rows = []

    def ok(st):
        return all(st[w]["mdd"] >= mine[w]["mdd"] * .9 and st[w]["sharpe"] >= mine[w]["sharpe"] for w in W)

    def put(fam, nm, st, gate=None, **more):
        x = {"제안": fam, "이름": nm, **{w: slim(s) for w, s in st.items()}, **more, "1차": ok(st)}
        if gate is not None:
            sc = np.mean([s["sharpe"] for s in st.values()])
            cells = [gate[i:i + 10] for i in range(0, T, 10)]
            ref = []
            for _ in range(200):
                g = np.concatenate([cells[q] for q in rg.permutation(len(cells))])[:T]
                ref.append(np.mean([s["sharpe"] for s in both(B0, block=g).values()]))
            x["아무 날보다"] = round(100 * float(np.mean(np.array(ref) < sc)), 1)
        x["통과"] = bool(x["1차"] and x.get("아무 날보다", 100) >= 90)
        rows.append(x)
        return x
    # ① 전일 지수 추세에 따른 위험 예산
    y = lambda s: np.concatenate([[np.nan], s[:-1]])  # noqa: E731
    for nm, ix in (("코스피", ks), ("코스닥", kq)):
        m20, m60 = sma(ix, 20), sma(ix, 60)
        hi, mid = (y(ix) > y(m20)) & (y(m20) > y(m60)), y(ix) > y(m60)
        g, s = np.where(hi, 1., np.where(mid, .7, .4)), np.where(hi, 5, np.where(mid, 3, 2))
        g = np.where(~mid & (y(m20) < y(y(m20))), 0., g)
        put("① 지수 추세별 비중", f"{nm} 추세로 100/70/40%·5/3/2종목", both(B0, block=g, slots=s), g)
    # ② 업종 집중 제한
    for n in (1, 2, 3):
        put("② 같은 업종 제한", f"같은 업종 {n}종목까지", both(B0, sector=n))
    put("② 같은 업종 제한", "2종목까지 + 계좌가 하루 −1.5%면 그날 안 삼", both(B0, sector=2, day_stop=.015))
    # ③ 변동성 손절과 수익 보호 (종가 신호만)
    tr = np.maximum(h - l, np.maximum(np.abs(h - bench.lag(cl)), np.abs(l - bench.lag(cl))))
    atr = np.nan_to_num(bench.ma(np.nan_to_num(tr), 14))

    def smart(k, i, lo=.04, hi=.10, mult=2., guard=.08, trail=(.12, .05), stall=True):
        e = float(c[k, i])
        cutp = float(np.clip(mult * atr[k, i - 1] / e, lo, hi))
        stop, best, last, t = e * (1 - cutp), e, e, i
        for j in range(1, 21):
            t = i + j
            if t >= T:
                return T - 1, last, True
            if cj[k, t] > cj[k, i]:
                return None
            O, H_, L_, C_ = (float(z[k, t]) if np.isfinite(z[k, t]) else last for z in (o, h, l, c))
            if stall and j == 6 and best < e * 1.03:
                return t, O, False
            if L_ <= stop:
                return t, min(O, stop), False
            best, last = max(best, H_), C_
            if guard and best >= e * (1 + guard):
                stop = max(stop, e * 1.005)
            if trail and best >= e * (1 + trail[0]):
                stop = max(stop, best * (1 - trail[1]))
        return t, last, False

    def redo(**kw):
        out = []
        for t in Ab:
            z = smart(t[1], t[0], **kw)
            if z:
                out.append((t[0], t[1], z[0], t[3], (z[1] / t[3] - 1) * 100 - COST, t[5], z[2]))
        return out
    for nm, kw in (("제안 그대로(ATR 2배, +8% 본전, +12% 뒤 −5%)", {}), ("ATR 손절만", dict(guard=0, trail=None, stall=False)), ("본전 올리기만 빼고", dict(guard=0)), ("5일 제자리면 정리만 빼고", dict(stall=False)), ("따라 올리기 −8%", dict(trail=(.12, .08)))):
        put("③ 변동성 손절·수익 보호", nm, both(Fr + redo(**kw)))
    # ④ 충격 단계
    low = np.minimum(k1, q1)
    day = np.where((low <= -.03) | (o1 >= .08) | (w1 >= .02), 0., np.where((low <= -.02) | (o1 >= .05), .5, 1.))
    above2 = (ks > ks20) & (y(ks) > y(ks20))
    after, left = day.copy(), 1.
    for i in range(1, T):                                       # 충격 뒤에는 지수가 이틀 연속 20일선 위로 올라올 때까지 절반만
        left = min(left, .5) if day[i] < 1 else 1. if above2[i] else left
        after[i] = min(day[i], left)
    put("④ 충격 단계", "충격이 온 그날만 줄이기·쉬기", both(B0, block=day), day)
    put("④ 충격 단계", "20일선을 이틀 회복할 때까지 절반", both(B0, block=after), after)
    put("④ 충격 단계", "지수 급락 날 많이 빠진 보유 종목 줄이기", both(B0, panic=True))
    only_oil = np.where(o1 >= .08, 0., np.where(o1 >= .05, .5, 1.))
    put("④ 충격 단계", "유가만 보고 줄이기", both(B0, block=only_oil), only_oil)
    # ⑤ 금요일 단타
    from datetime import date
    dd = [date(int(d[:4]), int(d[4:6]), int(d[6:])) for d in D]
    gap = np.array([(dd[i + 1] - dd[i]).days if i + 1 < T else 3 for i in range(T)])
    put("⑤ 금요일 단타", "다음 거래일까지 4일 이상이면 안 삼", both([t for t in Fr if gap[t[0]] < 4] + Ab))
    half = [(*t[:5], t[5], t[6]) for t in Fr]
    put("⑤ 금요일 단타", "금요일 단타 아예 빼기", both(Ab))
    put("⑤ 금요일 단타", "종가 신호 아예 빼기", both(half))
    late = []
    for t in Fr:
        i = t[0] + 1
        if i < T and np.isfinite(c[t[1], i]):
            late.append((t[0], t[1], i, t[3], (float(c[t[1], i]) / t[3] - 1) * 100 - COST, t[5], False))
    put("⑤ 금요일 단타", "아침에 못 팔고 그날 종가에 팔면", both(late + Ab))
    # ⑥ 운영 중단선
    put("⑥ 운영 중단선", "고점 대비 −5%면 절반, −8%면 중단", both(B0, dd=(.05, .08)))
    put("⑥ 운영 중단선", "고점 대비 −10%면 절반, −15%면 중단", both(B0, dd=(.10, .15)))
    say("제안", [(x["이름"], x["1차"], x.get("아무 날보다")) for x in rows])

    # ---------- 놓치는 조건: 넓혔을 때 '새로 생긴 거래'만의 성적 ----------
    wd = np.array([d.weekday() for d in dd])[None, :]
    lead = lambda up5=.05, rk=50, s=3: (c > M.hi[60]) & (M.chg >= up5) & (M.rank < rk) & (M.nsec0 >= s)  # noqa: E731
    f0, b0 = lead() & (wd == 4), M.ab(M.nsec0)
    extra = {"금요일 규칙을 월요일에": (lead() & (wd == 0), M.MO), "금요일 규칙을 화요일에": (lead() & (wd == 1), M.MO), "금요일 규칙을 수요일에": (lead() & (wd == 2), M.MO), "금요일 규칙을 목요일에": (lead() & (wd == 3), M.MO),
             "금요일: 거래대금 51~100위": (lead(rk=100) & (wd == 4) & ~f0, M.MO), "금요일: +3%부터, 동반 2종목부터": (lead(up5=.03, s=2) & (wd == 4) & ~f0, M.MO),
             "종가 신호: 거래대금 51~100위": (M.ab(M.nsec0, r=100) & ~b0, M.SW), "종가 신호: 동반 1종목도": (M.ab(M.nsec0, s1=1, s2=1) & ~b0, M.SW)}
    more = {}
    for nm, (sig, ex) in extra.items():
        ts = M.collect(sig, ex)
        more[nm] = {}
        for w, (x, z) in W.items():
            r_ = np.array([t[4] for t in ts if x <= t[0] <= z])
            more[nm][w] = {"거래": len(r_), "승률": round(100 * float((r_ > 0).mean()), 1), "한 건": round(float(r_.mean()), 2)} if len(r_) else {"거래": 0}
    say("넓히면", more)
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "기간": {w: [D[x], D[z]] for w, (x, z) in W.items()}, "원래": {w: slim(s) for w, s in mine.items()}, "진단": diag,
           "통과": [x["이름"] for x in rows if x["통과"]], "제안": rows, "넓혔을 때 새로 생긴 거래": more}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝 통과", res["통과"])


if __name__ == "__main__":
    main()
