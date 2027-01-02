"""직장인용: 저녁에 확정된 결과를 보고 정해서 다음 날 아침 시가에 사면 ETF 규칙이 그대로 통하는지 (통계만)

규칙은 ETF 새 고점 그대로(60일 최고가 넘음 + 거래대금 1.5배 + 1%↑, −7%/+14%/5거래일, 동시 3개, 왕복 0.2%). 사는 때만 바꿈.
대안으로 인정하는 기준 (결과 보기 전에 정함): 두 기간 모두 ① 비용 0.4%로도 한 번 평균 > 0 ② 샤프가 그날 종가에 살 때의 70% 이상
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

OUT = Path(__file__).resolve().parent.parent / "lab" / "evening_result.json"


def main():
    np.seterr(all="ignore")
    items = etf.etf_list()

    def one(x):
        try:
            b = data.naver_daily(x["code"], 2700)
            return (x, b) if len(b) >= 120 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [g for g in ex.map(one, items) if g]
    k0 = next(i for i, (x, _) in enumerate(got) if x["code"] == "069500")
    D = [b["d"] for b in got[k0][1]]
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(got), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, (_, b) in enumerate(got):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    cl = c.copy()
    for i in range(1, T):
        cl[:, i] = np.where(np.isfinite(cl[:, i]), cl[:, i], cl[:, i - 1])
    prev = lag(cl)
    chg, val = np.nan_to_num(c / prev - 1), np.nan_to_num(c * v)
    X = np.where(np.isfinite(c) & np.isfinite(prev), chg, np.nan)[:, -250:]
    grp, order = -np.ones(N, int), np.argsort(-val[:, -60:].sum(1))
    for k in order:
        if grp[k] < 0:
            grp[k] = k
            for q in order:
                if grp[q] < 0:
                    w = np.isfinite(X[k]) & np.isfinite(X[q])
                    if w.sum() >= 100 and np.corrcoef(X[k, w], X[q, w])[0, 1] >= .97:
                        grp[q] = k
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    ok = (np.nan_to_num(ma(val, 20)) >= 1e9) & np.isfinite(c) & (np.cumsum(np.isfinite(c), 1) > 70) & (np.abs(chg) < .29)
    sig = ok & (c > roll(np.nan_to_num(h), 60, np.max)) & (vr >= 1.5) & (chg >= .01)
    a0, cut = (next(i for i, d in enumerate(D) if d >= q and i >= 260) for q in (OLD0, CUT))
    W = {"옛날": (a0, cut - 1), "최근": (cut, T - 1), "2026년": (next(i for i, d in enumerate(D) if d >= "20260101"), T - 1)}

    def run(how, a, b, cost=.2):
        """how: 종가 / 시가 / 시가±2% / 눌림(전날 종가에 걸어 둔 지정가)"""
        cash, hold, eq, rets, wait, gaps = 1., [], [], [], [], []

        def put(k, i, px, now, fresh):
            nonlocal cash
            if len(hold) >= 3 or any(grp[q[0]] == grp[k] for q in hold):
                return
            amt = min(now / 3, cash)
            if amt > 1e-9:
                cash -= amt
                hold.append([k, px, amt, i, fresh])
        last = 1.
        for i in range(a, b + 1):
            for k, p0 in wait:                                     # 어제 저녁에 정한 것
                O = o[k, i]
                if not np.isfinite(O):
                    continue
                gaps.append(O / p0 - 1)
                if how == "시가" or how == "시가±2%" and abs(O / p0 - 1) <= .02:
                    put(k, i - 1, float(O), last, True)
                elif how == "눌림" and l[k, i] <= p0:
                    put(k, i - 1, float(min(O, p0)), last, True)
            wait, keep = [], []
            for k, e, amt, day, fresh in hold:
                px = None
                if np.isfinite(c[k, i]) and i > day:
                    O = e if fresh else o[k, i]                     # 오늘 산 것은 산 값부터 봄
                    if l[k, i] <= e * .93:
                        px = min(O, e * .93)
                    elif h[k, i] >= e * 1.14:
                        px = max(O, e * 1.14)
                if px is None and i - day >= 5:
                    px = cl[k, i]
                if px or i == b:
                    r = ((px or cl[k, i]) / e - 1) * 100 - cost
                    cash += amt * (1 + r / 100)
                    rets.append(r)
                else:
                    keep.append([k, e, amt, day, False])
            hold[:] = keep
            last = cash + sum(x[2] * cl[x[0], i] / x[1] for x in hold)
            if i < b:
                s = sorted(np.where(sig[:, i])[0], key=lambda k: -val[k, i])
                if how == "종가":
                    for k in s:
                        put(k, i, float(c[k, i]), last, False)
                else:
                    wait = [(k, float(c[k, i])) for k in s]
            eq.append(last)
        z = L.score(np.array(eq), D[a:b + 1], rets) if rets else {}
        return {**{n: z.get(n) for n in ("n", "win", "avg", "total", "mdd", "sharpe", "month_avg")}, **({"다음 날 시가 차이%": round(100 * float(np.mean(gaps)), 2)} if gaps else {})}
    rows = []
    for how, nm in (("종가", "그날 종가에 사기 (지금)"), ("시가", "저녁에 정하고 다음 날 시가에 사기"), ("시가±2%", "다음 날 시가가 ±2% 안일 때만"), ("눌림", "전날 종가에 지정가로 걸어 두기 (내려오면 사짐)")):
        x = {"이름": nm, **{w: run(how, a, b) for w, (a, b) in W.items()}, "비용 0.4%": {w: run(how, *W[w], .4)["avg"] for w in ("옛날", "최근")}}
        base = rows[0] if rows else x
        x["인정"] = all(x["비용 0.4%"][w] > 0 and x[w]["sharpe"] >= base[w]["sharpe"] * .7 for w in ("옛날", "최근"))
        rows.append(x)
        say(nm, [(x[w]["n"], x[w]["avg"], x[w]["total"], x[w]["mdd"], x[w]["sharpe"]) for w in W], x["인정"])
    OUT.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "표": rows}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
