"""전면 개편 검증 (통계만, 종목 이름 없음): 규칙 하나하나 × 장세 필터를 '계좌 단위'로 돌리고,
과거 구간에서만 고른 규칙이 그다음 6개월(고를 때 안 본 구간)에도 벌었는지 이어 붙여 확인.

- 약 6년 일봉, 코스피·코스닥 보통주 전체, 신호 날 20일 평균 거래대금 10억 이상만 (그 시점 기준)
- 비용(세금·수수료·미끄러짐) 왕복 0.5%, 동시 5종목 · 종목당 계좌의 20%, 손절폭 15% 초과 제외
- 한계: 상장폐지 종목이 빠져 있어 실제보다 좋게 나올 수 있음. 1주 단위 제약은 넣지 않음. lead1은 업종 순위 이력이 없어 제외
"""
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import backtest  # noqa: E402
import data  # noqa: E402
import strategies as S  # noqa: E402
from audit_lab import pool  # noqa: E402
from ind import prepare  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "overhaul_result.json"
COUNT, COST, SLOTS, MINVAL, MAXRISK = 1500, 0.5, 5, 1e9, 15
RULES = [m for m in S.MEMBERS if m.key != "lead1"]
GATE_NAMES = ("없음", "방어 제외", "지수 200일선 위", "종목 절반 이상 50일선 위")
GATES = {}


class Gated:
    """entry 결과를 기억해 두고 장세 필터만 바꿔 가며 다시 씀"""

    def __init__(self, st, memo, ok):
        self.st, self.memo, self.ok = st, memo, ok
        self.entry_close = st.entry_close

    def entry(self, B, i):
        if self.ok is not None and B["bars"][i]["d"] not in self.ok:
            return None
        if i not in self.memo:
            v = B["val20"][i]
            self.memo[i] = self.st.entry(B, i) if v and v >= MINVAL else None
        return self.memo[i]

    def update(self, B, j, tr):
        return self.st.update(B, j, tr)


def work(arg):
    k, bars = arg
    out, errs = [], {}
    B = prepare(bars)
    B["mkt"] = "KR"
    c = B["c"]
    val = np.array([b["c"] * b["v"] for b in bars])
    cs = np.concatenate([[0], np.cumsum(val)])
    B["val20"] = [None if i < 19 else (cs[i + 1] - cs[i - 19]) / 20 for i in range(len(bars))]
    taint = set()
    for i in range(1, len(c)):
        if bars[i]["l"] < c[i - 1] * 0.69 or bars[i]["h"] > c[i - 1] * 1.31:
            taint.update(range(i, i + 120))
    pos = {b["d"]: i for i, b in enumerate(bars)}
    for r, st in enumerate(RULES):
        memo = {}
        for g, name in enumerate(GATE_NAMES):
            try:
                trs = backtest.run(B, Gated(st, memo, GATES[name]), COST)
            except Exception as e:  # noqa: BLE001
                errs[st.key] = type(e).__name__
                break
            for t in trs:
                i = pos[t["sig_d"]]
                if i in taint or t["risk"] > MAXRISK or t["entry"] > c[i] * 1.25:
                    continue
                out.append((r, g, k, t["in"], t["out"], t["entry"], t["ret"], float(B["val20"][i]), t["why"] == "보유중"))
    return out, errs


def simulate(trs, days, closes, d0, d1):
    """d0~d1 사이에 진입한 거래를 5칸 계좌로. 같은 날 여러 개면 거래대금 큰 순. 날마다 종가로 평가. 끝나는 날 남은 건 종가로 정리"""
    byday = {}
    for t in trs:
        if d0 <= t[3] <= d1:
            byday.setdefault(t[3], []).append(t)
    cash, hold, eq, n, rets = 1.0, [], [], 0, []
    last = 1.0
    for di in range(days["i"][d0], days["i"][d1] + 1):
        d = days["d"][di]
        for t in sorted(byday.get(d, []), key=lambda x: -x[7]):
            if len(hold) >= SLOTS or any(h[0][2] == t[2] for h in hold):
                continue
            amt = min(last / SLOTS, cash)
            if amt <= 0:
                continue
            cash -= amt
            hold.append((t, amt))
            n += 1
        keep, mark = [], 0.0
        for t, amt in hold:
            if t[4] <= d:
                cash += amt * (1 + t[6] / 100)
                rets.append(t[6])
                continue
            px = closes[t[2]][di]
            v = amt * (px / t[5] if px == px else 1)
            if di == days["i"][d1]:
                v *= 1 - COST / 100
                rets.append((v / amt - 1) * 100)
            mark += v
            keep.append((t, amt))
        hold = keep
        last = cash + mark
        eq.append(last)
    return np.array(eq), rets, n


def months(eq, ds):
    out, prev, cur = [], 1.0, None
    for i, d in enumerate(ds):
        if i + 1 == len(ds) or ds[i + 1][:6] != d[:6]:
            out.append(eq[i] / prev - 1)
            prev = eq[i]
    return out


def score(eq, ds, rets):
    m = months(eq, ds)
    gp, gl = sum(x for x in rets if x > 0), -sum(x for x in rets if x < 0)
    pk = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    sd = np.std(m, ddof=1) if len(m) > 2 else 0
    return {"n": len(rets), "win": round(100 * sum(x > 0 for x in rets) / len(rets), 1) if rets else None,
            "avg": round(float(np.mean(rets)), 2) if rets else None, "pf": round(gp / gl, 2) if gl else None,
            "total": round((eq[-1] - 1) * 100, 1), "month_avg": round(float(np.mean(m)) * 100, 2), "month_med": round(float(np.median(m)) * 100, 2),
            "month_pos": round(100 * sum(x > 0 for x in m) / len(m)), "month_worst": round(min(m) * 100, 1),
            "mdd": round(float((eq / pk - 1).min()) * 100, 1), "sharpe": round(float(np.mean(m) / sd * math.sqrt(12)), 2) if sd else 0,
            "months": len(m)}


def index_gates(all_days):
    per, order = [], {"방어": 0, "보통": 1, "과열": 2, "공격": 3}
    above, idx = [], {}
    for code in ("^KS11", "^KQ11"):
        bars = data.yahoo_daily(code, 2200)
        B = prepare(bars)
        ph, ab = {}, set()
        for i in range(200, len(bars)):
            c, s50, s60, s200 = B["c"][i], B["sma50"][i], B["sma60"][i], B["sma200"][i]
            up = s50 is not None and B["sma50"][i - 5] is not None and s50 > B["sma50"][i - 5]
            ph[bars[i]["d"]] = "방어" if s60 and c < s60 else (("과열" if s60 and c / s60 > 1.08 else "공격") if c > s50 and up else "보통")
            if s200 and c > s200:
                ab.add(bars[i]["d"])
        per.append(ph)
        above.append(ab)
        idx[code] = {b["d"]: b["c"] for b in bars}
    both = set(per[0]) & set(per[1])
    phase = {d: min(per[0][d], per[1][d], key=order.get) for d in both}
    return {d for d, p in phase.items() if p != "방어"}, above[0] & above[1], idx


def goal(m):
    """월 30만원: 원금별로, 검증 구간에서 그달 수익이 30만원 이상이었던 달의 비율"""
    return {f"{w}만원": round(100 * sum(x * w >= 30 for x in m) / len(m)) for w in (32, 300, 500, 1000, 2000, 3000, 5000)}


def main():
    t0 = time.time()
    say = lambda *a: print(f"[{(time.time() - t0) / 60:.1f}분]", *a, flush=True)  # noqa: E731
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], COUNT)
            return b if len(b) >= 300 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        Bars = [b for b in ex.map(one, items) if b]
    say("종목", len(Bars), "/", len(items))
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(Bars) * 0.3)
    days = {"d": D, "i": {d: i for i, d in enumerate(D)}}
    closes = np.full((len(Bars), len(D)), np.nan)
    for k, b in enumerate(Bars):
        for x in b:
            i = days["i"].get(x["d"])
            if i is not None:
                closes[k, i] = x["c"]
        # 거래정지로 빈 날은 앞 종가
        r = closes[k]
        for i in range(1, len(r)):
            if r[i] != r[i]:
                r[i] = r[i - 1]
    nd, ab, idx = index_gates(D)
    cs = np.nancumsum(closes, axis=1)
    sma = np.full_like(closes, np.nan)
    sma[:, 50:] = (cs[:, 50:] - cs[:, :-50]) / 50
    ok = np.isfinite(closes) & np.isfinite(sma)
    ok[:, 50:] &= np.isfinite(closes[:, :-50])
    br = np.where(ok, closes > sma, False).sum(0) / np.maximum(1, ok.sum(0))
    GATES.update({"없음": None, "방어 제외": nd, "지수 200일선 위": ab, "종목 절반 이상 50일선 위": {D[i] for i in range(len(D)) if br[i] > 0.5}})
    say("거래일", len(D), D[0], D[-1], "필터 켜진 날", {k: (len(D) if v is None else len(v & set(D))) for k, v in GATES.items()})
    T, errs = {}, {}
    with Pool() as p:
        for n, (out, e) in enumerate(p.imap_unordered(work, list(enumerate(Bars)), chunksize=4)):
            errs.update(e)
            for t in out:
                T.setdefault((RULES[t[0]].key, GATE_NAMES[t[1]]), []).append(t)
            if (n + 1) % 400 == 0:
                say("백테스트", n + 1, "거래", sum(map(len, T.values())))
    say("백테스트 끝", errs)
    start = D[220]
    # 6개월씩 이어 붙이기: 앞 구간만 보고 규칙 고르기 → 다음 126거래일에 적용
    test0 = 220 + 504
    folds, oos, oosr, ds, fixed = [], [], [], [], []
    lvl = 1.0
    cut = test0
    while cut + 40 < len(D):
        end = min(cut + 125, len(D) - 1)
        cand = []
        for key, trs in T.items():
            known = [t for t in trs if t[4] < D[cut]]  # 고르는 날 이미 끝난 거래만
            eq, rets, n = simulate(known, days, closes, start, D[cut - 1])
            if len(rets) < 60:
                continue
            s = score(eq, D[220:cut], rets)
            h = len(eq) // 2
            if s["sharpe"] >= 0.5 and (s["pf"] or 0) >= 1.15 and eq[h] > 1 and eq[-1] > eq[h]:  # 앞뒤 절반 모두 번 것만
                cand.append((s["sharpe"], key, s))
        cand.sort(key=lambda x: -x[0])
        pick, seen = [], set()
        for sc, key, s in cand:
            if key[0] not in seen:
                seen.add(key[0])
                pick.append(key)
            if len(pick) == 3:
                break
        merged = [t for key in pick for t in T[key]]
        if merged:
            eq, rets, n = simulate(merged, days, closes, D[cut], D[end])
        else:
            eq, rets = np.ones(end - cut + 1), []
        k0, k1 = D[cut - 1], D[end]
        near = lambda q, d: q[max(x for x in q if x <= d)]  # noqa: E731
        folds.append({"from": D[cut], "to": D[end], "passed": len(cand), "pick": pick, "ret": round((eq[-1] - 1) * 100, 1), "n": len(rets),
                      "kospi": round((near(idx["^KS11"], k1) / near(idx["^KS11"], k0) - 1) * 100, 1),
                      "kosdaq": round((near(idx["^KQ11"], k1) / near(idx["^KQ11"], k0) - 1) * 100, 1)})
        say(folds[-1])
        oos += list(eq * lvl)
        lvl = oos[-1]
        oosr += rets
        ds += D[cut:end + 1]
        cut = end + 1
    m = months(np.array(oos), ds)
    table = []
    for key, trs in T.items():
        eq, rets, n = simulate(trs, days, closes, start, D[-1])
        eq2, r2, _ = simulate(trs, days, closes, D[-252], D[-1])
        if rets:
            table.append({"rule": key[0], "gate": key[1], "all": score(eq, D[220:], rets), "last1y": score(eq2, D[-252:], r2) if r2 else {"n": 0}})
    table.sort(key=lambda x: -x["all"]["sharpe"])
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": len(Bars), "listed": len(items), "from": start, "to": D[-1], "cost": COST,
           "slots": SLOTS, "errors": errs, "oos": score(np.array(oos), ds, oosr), "oos_from": ds[0], "oos_months": [round(x * 100, 1) for x in m],
           "goal_30": goal(m), "folds": folds, "table": table}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    say("OOS", res["oos"], res["goal_30"])


if __name__ == "__main__":
    main()
