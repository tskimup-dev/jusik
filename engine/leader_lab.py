"""'주도주 바구니 + 많이 빠진 종목 바구니 + 브레이크' 방식(공개 방송에서 알려 준 큰 틀)을 5년 자료로 시험 (통계만, 종목 이름 없음)

- 주도주: 한 달 상승률 상위 30 → 기관이 1~2주째 사는 종목 → 급하게 오른 날 말고 쉬어 가는 날 종가에 삼 → 종가가 20일선 아래면 팜
- 많이 빠진 종목: 큰 종목 가운데 한 달 하락률 상위 30 → 기관이 사는 종목, 매주 마지막 거래일에 다시 뽑고 목록에서 빠지면 팜
- 브레이크: 코스닥이 20일선 아래면 전체를 30%로 줄임. 동시에 10종목, 한 종목 10%, 왕복 비용 0.5%
- 기관 수급은 저녁에 확정되므로 전날까지의 값만 씀. 방송이 감춘 세부 숫자는 알 수 없어 여러 값으로 흔들어 봄
- 통과 기준(결과 보기 전에 정함): 앞·뒤 절반 모두 수익 + 나쁜 쪽 점수 0보다 큼 + 세부 숫자를 바꾼 12가지 중 9가지 이상에서도 점수 0보다 큼
- 한계: 상장폐지 종목 없음(실제보다 좋게 나옴), '큰 종목'은 60일 평균 거래대금 300위 안으로 대신함(그때의 시가총액 자료가 없음)
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import data
import overhaul_lab as L
from audit_lab import pool
from close_lab import ma
from quality_lab import flows, lag, say, total
from rank_lab import COST, START

OUT = Path(__file__).resolve().parent.parent / "lab" / "leader_result.json"
SLOTS = 10


def main():
    np.seterr(all="ignore")
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 1500)
            return (it["code"], b) if len(b) >= 300 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes, Bars = [x for x, _ in got], [b for _, b in got]
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(Bars) * 0.3)
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(Bars), len(D)
    h, l, c, v = (np.full((N, T), np.nan) for _ in range(4))
    for k, b in enumerate(Bars):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                h[k, i], l[k, i], c[k, i], v[k, i] = x["h"], x["l"], x["c"], x["v"]
    cl = c.copy()
    for i in range(1, T):
        cl[:, i] = np.where(np.isfinite(cl[:, i]), cl[:, i], cl[:, i - 1])
    _, _, idx = L.index_gates(D)
    kq = [idx["^KQ11"].get(d, np.nan) for d in D]
    for i in range(1, T):
        kq[i] = kq[i] if np.isfinite(kq[i]) else kq[i - 1]
    kq = np.array(kq)
    kma = np.array([np.mean(kq[max(0, i - 19):i + 1]) for i in range(T)])
    weak = kq < kma                                              # 그날 종가 기준 (장 마감 직전에 사는 방식이라 그날 값을 씀)
    val = np.nan_to_num(c * v)
    v20, v60 = np.nan_to_num(ma(val, 20)), np.nan_to_num(ma(val, 60))
    big = (-v60).argsort(0).argsort(0) < 300
    m20 = ma(c, 20)
    prev = lag(c)
    chg = np.nan_to_num(c / prev - 1)
    jump = (l < prev * 0.69) | (h > prev * 1.31)
    cj = np.cumsum(jump, 1)
    bad = np.zeros((N, T), bool)
    bad[:, 60:] = (cj[:, 60:] - cj[:, :-60]) > 0
    r20 = c / lag(c, 20) - 1
    okU = ~bad & np.isfinite(c) & np.isfinite(r20) & np.isfinite(m20)
    U1, U2 = okU & (v20 >= 3e9), okU & big

    def order(x, u, hi):
        s = np.where(u, -x if hi else x, np.inf)
        return s.argsort(0).argsort(0)
    up_rank, dn_rank = order(r20, U1, True), order(r20, U2, False)
    week_end = np.array([i + 1 == T or time.strptime(D[i + 1], "%Y%m%d").tm_wday <= time.strptime(D[i], "%Y%m%d").tm_wday for i in range(T)])
    need = [set() for _ in range(N)]
    for k, i in zip(*np.where((up_rank < 50) | ((dn_rank < 50) & week_end[None, :]))):
        if i >= START - 1:
            need[k].add(int(i))
    say("종목", N, "날", T, "수급이 필요한 종목", sum(bool(x) for x in need), "종목·날", sum(map(len, need)))
    FL, calls = flows(codes, D, need)
    say("수급 끝", calls)
    vq = np.nan_to_num(v)
    org = {n: lag(total(FL["o"], n)) for n in (5, 10)}
    have = np.isfinite(lag(FL["o"]))
    ratio = {n: org[n] / np.maximum(lag(total(vq, n)), 1) for n in (5, 10)}
    mid = START + (T - START) // 2

    def run(lead=10, drop=0, top=30, rest=(-.05, .02), days=(5, 10), inst=True, brake=True, cost=COST, cut=.3, skip=0, rng=None, a=START, z=T - 1):
        """날마다 종가에: 팔기 → 브레이크로 비중 맞추기 → 빈자리 채우기"""
        cash, hold, eq, rets, prev_w = 1.0, {}, [], [], 1.0
        n1, n2 = days
        for i in range(a, z + 1):
            px = cl[:, i]
            ind = org[n1][:, i] > 0
            if n2:
                ind = ind & (org[n2][:, i] > 0)
            ind = ind & have[:, i] if inst else np.ones(N, bool)
            fee = cost / 200
            for k in list(hold):                                  # 팔 것
                p = hold[k]
                if cj[k, i] - cj[k, i - 1] > 0:                   # 액면분할·감자로 값이 튄 날: 들어간 값 그대로 빼고 끝냄
                    cash += p["q"] * p["last"]
                    del hold[k]
                    continue
                p["last"] = px[k]
                out = (px[k] < m20[k, i]) if p["kind"] == "L" else (week_end[i] and i > p["i"] and not (dn_rank[k, i] < top and ind[k]))
                if out and np.isfinite(c[k, i]) or i == z:
                    cash += p["q"] * px[k] * (1 - fee)
                    rets.append((px[k] * (1 - fee) / (p["e"] * (1 + fee)) - 1) * 100)
                    del hold[k]
            tot = cash + sum(p["q"] * px[k] for k, p in hold.items())
            w = cut if brake and weak[i] else 1.0
            if w != prev_w and i < z:                             # 브레이크가 바뀐 날: 들고 있는 것도 비율대로 줄이거나 늘림
                for k, p in hold.items():
                    diff = p["full"] * w - p["q"]
                    pay = diff * px[k]
                    if pay > 0:
                        pay = min(pay, cash / (1 + fee))
                        diff = pay / px[k]
                    cash -= pay + abs(pay) * fee
                    p["q"] += diff
                prev_w = w
            if i < z:
                for kind, slots in (("L", lead), ("R", drop)):
                    free = slots - sum(p["kind"] == kind for p in hold.values())
                    if free <= 0 or (kind == "R" and not week_end[i]):
                        continue
                    if kind == "L":
                        q = (up_rank[:, i] < top) & ind & (chg[:, i] >= rest[0]) & (chg[:, i] <= rest[1]) & (px >= m20[:, i]) & U1[:, i]
                        key = -ratio[n1][:, i] if inst else up_rank[:, i].astype(float)
                    else:
                        q = (dn_rank[:, i] < top) & ind & U2[:, i]
                        key = dn_rank[:, i].astype(float)
                    q = np.where(q)[0]
                    for k in q[np.argsort(key[q])]:
                        if free <= 0:
                            break
                        if k in hold or (skip and rng.random() < skip):
                            continue
                        full = tot / SLOTS / px[k]
                        pay = min(full * w * px[k], cash / (1 + fee))
                        if pay <= tot * .005:
                            break
                        cash -= pay * (1 + fee)
                        hold[k] = dict(q=pay / px[k], full=full, e=px[k], i=i, kind=kind, last=px[k])
                        free -= 1
            eq.append(cash + sum(p["q"] * px[k] for k, p in hold.items()))
        return np.array(eq), rets

    def stat(a, z, **kw):
        eq, rets = run(a=a, z=z, **kw)
        s = L.score(eq, D[a:z + 1], rets)
        return {n: s.get(n) for n in ("n", "win", "avg", "total", "mdd", "sharpe", "month_avg", "month_worst")}
    base = {"주도주 10": dict(lead=10, drop=0), "많이 빠진 10": dict(lead=0, drop=10), "반반 5+5": dict(lead=5, drop=5)}
    table = []
    yrs = sorted({d[:4] for d in D[START:]})
    for name, b in base.items():
        for inst in (True, False):
            for brake in (True, False):
                kw = dict(b, inst=inst, brake=brake)
                al, f, s = stat(START, T - 1, **kw), stat(START, mid, **kw), stat(mid + 1, T - 1, **kw)
                sc = min(f["sharpe"], s["sharpe"]) if f["n"] >= 15 and s["n"] >= 15 else None
                by = {}
                for y in yrs:
                    w = [i for i in range(START, T) if D[i][:4] == y]
                    by[y] = stat(w[0], w[-1], **kw)["total"] if len(w) > 20 else None
                x = {"방식": name, "기관 조건": inst, "브레이크": brake, "점수": sc, "전체": al, "앞": f, "뒤": s, "해마다": by, "최근1년": stat(T - 250, T - 1, **kw)}
                rg = np.random.default_rng(5)
                var = [dict(top=20), dict(top=50), dict(rest=(-.03, .01)), dict(rest=(-.10, .05)), dict(rest=(-.3, .3)), dict(days=(5, 0)), dict(days=(10, 0)), dict(cost=.3), dict(cost=.7),
                       dict(skip=.2, rng=rg), dict(skip=.3, rng=rg), dict(cut=.5)]
                shake = []
                for q in var:
                    a1, a2 = stat(START, mid, **{**kw, **q}), stat(mid + 1, T - 1, **{**kw, **q})
                    shake.append(round(float(min(a1["sharpe"], a2["sharpe"])), 2))
                x["흔들기"] = shake
                x["통과"] = bool(sc is not None and sc > 0 and f["total"] > 0 and s["total"] > 0 and sum(z > 0 for z in shake) >= 9)
                table.append(x)
                say(name, "기관" if inst else "-", "브레이크" if brake else "-", al, by, "흔들기", sum(z > 0 for z in shake), "통과" if x["통과"] else "")
    near = lambda q, d: q[max(x for x in q if x <= d)]  # noqa: E731
    ix = {n: round((near(q, D[-1]) / near(q, D[START]) - 1) * 100, 1) for n, q in idx.items()}
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[START], "to": D[-1], "split": D[mid], "cost": COST, "지수": ix, "수급 받은 횟수·실패": calls, "table": table}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", [(x["방식"], x["기관 조건"], x["브레이크"]) for x in table if x["통과"]])


if __name__ == "__main__":
    main()
