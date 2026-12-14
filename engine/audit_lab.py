"""국장 점검 실험: jusik 규칙이 최근 시장에서 왜 안 맞는지 숫자로 확인 (통계만, 종목 이름 없음).

1) 데이터 이상: 하루 ±30% 제한을 넘는 '불가능한' 일봉 (수정주가 누락·오류) 비율
2) 전략 묶음별 성적: 3년 전체 / 최근 6개월 / 최근 3개월, 그리고 신호 날의 시장 단계(방어·보통·공격·과열)별
3) 손절폭 구간별 성적 (손절이 20% 넘게 먼 신호가 섞였는지)
4) 신호가 '다음 5일' 수익을 실제로 맞히는지: 같은 날 전체 종목 평균 대비 초과수익
   - 규칙 겹침 수(1·2·3개 이상), 묶음별, 과매도 vs 나머지 × 시장 단계, 상대강도 상·하위
"""
import json
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import backtest  # noqa: E402
import data  # noqa: E402
import strategies as S  # noqa: E402
import universe  # noqa: E402
from ind import prepare  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COST = 0.3
OVERSOLD = {"rsi2", "stoch", "bnf", "bbw", "rsimfi"}


def pool(pages=8):
    out, seen = [], set()
    for m in ("KOSPI", "KOSDAQ"):
        for p in range(1, pages + 1):
            try:
                got = universe._one(f"https://m.stock.naver.com/api/stocks/marketValue/{m}?page={p}&pageSize=100", "KR")
            except Exception:  # noqa: BLE001
                continue
            for it in got:
                if it["code"] not in seen and universe.is_common_kr(it["name"]):
                    seen.add(it["code"])
                    out.append(it)
    return out


def load(items, count=800):
    def one(it):
        try:
            bars = data.naver_daily(it["code"], count)
            if len(bars) < 300:
                return None
            B = prepare(bars)
            B["mkt"] = "KR"
            return B
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(8) as ex:
        return [b for b in ex.map(one, items) if b]


def phases():
    """날짜 → 시장 단계 (jusik market_overview와 같은 규칙, 코스피·코스닥 중 약한 쪽)"""
    order = {"방어": 0, "보통": 1, "과열": 2, "공격": 3}
    per = []
    for code in ("^KS11", "^KQ11"):
        bars = data.yahoo_daily(code, 900)
        B = prepare(bars)
        d = {}
        for i in range(70, len(bars)):
            c, s50, s60 = B["c"][i], B["sma50"][i], B["sma60"][i]
            above50 = s50 is not None and c > s50
            up50 = s50 is not None and B["sma50"][i - 5] is not None and s50 > B["sma50"][i - 5]
            ext = (c / s60 - 1) * 100 if s60 else 0
            if s60 and c < s60:
                ph = "방어"
            elif above50 and up50:
                ph = "과열" if ext > 8 else "공격"
            else:
                ph = "보통"
            d[bars[i]["d"]] = ph
        per.append(d)
    days = sorted(set(per[0]) & set(per[1]))
    return {x: min(per[0][x], per[1][x], key=lambda p: order[p]) for x in days}


def summ(trs):
    if not trs:
        return {"n": 0}
    rs = [t["R"] for t in trs]
    rets = [t["ret"] for t in trs]
    win = sum(1 for r in rets if r > 0) / len(rets) * 100
    gp, gl = sum(r for r in rets if r > 0), -sum(r for r in rets if r < 0)
    return {"n": len(trs), "win": round(win, 1), "avgR": round(sum(rs) / len(rs), 2), "ret": round(sum(rets) / len(rets), 2),
            "med": round(st.median(rets), 2), "pf": round(gp / gl, 2) if gl else None}


def fwd_summ(xs):
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "ex": round(sum(xs) / len(xs), 2), "hit": round(sum(1 for x in xs if x > 0) / len(xs) * 100, 1)}


def main():
    t0 = time.time()
    items = pool()
    Bs = load(items)
    PH = phases()
    pd = sorted(PH)
    print(f"종목 {len(Bs)} / 후보 {len(items)} · 지수 {len(pd)}일 · {time.time() - t0:.0f}s")
    last = pd[-1]
    cut3 = pd[-63] if len(pd) > 63 else pd[0]
    cut6 = pd[-126] if len(pd) > 126 else pd[0]
    recent_ph = {k: sum(1 for d in pd[-63:] if PH[d] == k) for k in ("방어", "보통", "공격", "과열")}

    def ph_of(d):
        k = next((x for x in reversed(pd) if x <= d), None)
        return PH.get(k, "?")

    # 1) 데이터 이상
    bad_any, bad_recent = 0, 0
    for B in Bs:
        c, h, l = B["c"], B["h"], B["l"]
        bad = [i for i in range(1, len(c)) if c[i - 1] and (l[i] < c[i - 1] * 0.69 or h[i] > c[i - 1] * 1.31)]
        bad_any += bool(bad)
        bad_recent += any(i >= len(c) - 60 for i in bad)
    integrity = {"stocks": len(Bs), "bad_ever": bad_any, "bad_last60": bad_recent}

    # 2·3) 전략 묶음 백테스트
    groups = {}
    for g in S.ALL:
        trs = []
        for B in Bs:
            trs += [t for t in backtest.run(B, g, COST) if t["why"] != "보유중"]
        for t in trs:
            t["ph"] = ph_of(t["sig_d"])
        row = {"all": summ(trs), "last6m": summ([t for t in trs if t["sig_d"] >= cut6]),
               "last3m": summ([t for t in trs if t["sig_d"] >= cut3])}
        row["by_phase"] = {p: summ([t for t in trs if t["ph"] == p]) for p in ("방어", "보통", "공격", "과열")}
        row["by_phase_3m"] = {p: summ([t for t in trs if t["ph"] == p and t["sig_d"] >= cut3]) for p in ("방어", "보통", "공격", "과열")}
        row["by_risk"] = {k: summ([t for t in trs if lo <= t["risk"] < hi]) for k, lo, hi in
                          (("<5%", 0, 5), ("5-10%", 5, 10), ("10-20%", 10, 20), (">=20%", 20, 999))}
        subs = {}
        for t in trs:
            subs.setdefault(t.get("sub") or "?", []).append(t)
        row["by_sub_3m"] = {k: summ([t for t in v if t["sig_d"] >= cut3]) for k, v in subs.items()}
        row["by_sub_def"] = {k: summ([t for t in v if t["ph"] == "방어"]) for k, v in subs.items()}
        groups[g.key] = row
        a = row["all"]
        print(g.key, a.get("n"), a.get("avgR"), "| 3m", row["last3m"].get("n"), row["last3m"].get("avgR"), f"{time.time() - t0:.0f}s")

    # 4) 다음 5일 초과수익 (최근 250거래일)
    fw = {"nfam": {}, "group": {}, "os_phase": {}, "rs": {}, "nfam_3m": {}, "group_3m": {}}
    date_ret = {}
    rows = []
    for B in Bs:
        bars, c = B["bars"], B["c"]
        n = len(bars)
        for i in range(max(260, n - 250), n - 6):
            o1 = bars[i + 1]["o"]
            if not o1:
                continue
            f5 = (c[i + 5] / o1 - 1) * 100
            d = bars[i]["d"]
            date_ret.setdefault(d, []).append(f5)
            fams, os_ = set(), None
            for g in S.ALL:
                x = g.entry(B, i)
                if x:
                    fams.add(g.key)
                    os_ = os_ or (x.get("sub") in OVERSOLD)
            r63 = (c[i] / c[i - 63] - 1) * 100 if c[i - 63] else None
            r126 = (c[i] / c[i - 126] - 1) * 100 if c[i - 126] else None
            rows.append((d, f5, fams, os_, None if r63 is None or r126 is None else r63 * 2 + r126))
    base = {d: sum(v) / len(v) for d, v in date_ret.items()}
    rs_by_date = {}
    for d, f5, fams, os_, rs in rows:
        if rs is not None:
            rs_by_date.setdefault(d, []).append(rs)
    for v in rs_by_date.values():
        v.sort()
    import bisect
    acc = {k: {} for k in fw}
    for d, f5, fams, os_, rs in rows:
        ex = f5 - base[d]
        recent = d >= cut3
        k = str(min(len(fams), 3))
        acc["nfam"].setdefault(k, []).append(ex)
        if recent:
            acc["nfam_3m"].setdefault(k, []).append(ex)
        for g in fams:
            acc["group"].setdefault(g, []).append(ex)
            if recent:
                acc["group_3m"].setdefault(g, []).append(ex)
        if fams:
            key = ("과매도" if os_ else "그외") + "·" + ph_of(d)
            acc["os_phase"].setdefault(key, []).append(ex)
        if rs is not None:
            L = rs_by_date[d]
            pct = bisect.bisect_left(L, rs) / max(1, len(L)) * 100
            b = "상위20%" if pct >= 80 else ("하위20%" if pct < 20 else "중간")
            acc["rs"].setdefault(b + ("·최근3개월" if recent else "·그전"), []).append(ex)
    fw = {k: {kk: fwd_summ(vv) for kk, vv in v.items()} for k, v in acc.items()}
    mkt5 = {"last3m": round(sum(base[d] for d in base if d >= cut3) / max(1, sum(1 for d in base if d >= cut3)), 2)}

    out = {"at": time.strftime("%Y-%m-%d %H:%M"), "last_day": last, "cut3m": cut3, "cut6m": cut6, "phase_today": PH[last],
           "phase_days_3m": recent_ph, "integrity": integrity, "groups": groups, "fwd5": fw, "mkt_fwd5": mkt5, "cost": COST}
    (ROOT / "lab").mkdir(exist_ok=True)
    (ROOT / "lab" / "audit_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("끝", f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
