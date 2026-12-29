"""거래량·수급·차트 기초 기준이 실제로 도움이 되는지 5년 자료로 시험 (통계만, 종목 이름 없음)

통과 기준은 결과를 보기 전에 정해 둠. 계좌는 rank_lab 과 같음(동시 5종목, 종목당 20%, 왕복 비용 0.5%)
가. 지금 쓰는 규칙(friday, close_ab)에 기준 하나를 더하기 → 아래를 모두 채우면 '더함'
   ① 나쁜 쪽 절반의 점수가 원래보다 높음 ② 앞·뒤 절반 모두 한 건 평균이 원래보다 높음 ③ 신호가 절반 이상 남음
   ④ 같은 수만큼 아무렇게나 고른 것 500번 중 95%보다 한 건 평균이 높음 ⑤ 흔들기 12번 중 9번 이상 점수가 0보다 큼
나. 새 단타(월~목 종가에 사기) → ① 점수 0보다 큼(앞·뒤 각각 15건 이상, 둘 다 수익) ② 기준을 더한 경우 위 ④ ③ 흔들기 9번 이상
   ④ 파는 방법을 바꿔도(다음 날 아침 / 3일) 전체가 손해가 아님
다. 가짜 기준(동전 던지기)도 똑같이 시험해 '우연히 통과하는 비율'을 함께 적음
- 외국인·기관은 그날 저녁에야 확정되므로 전날까지의 값만 씀. 상장폐지 종목 없음, 업종은 현재 분류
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
from rank_lab import COST, START, walk  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "quality_result.json"
T0 = time.time()


def say(*a):
    print(f"[{(time.time() - T0) / 60:.1f}분]", *a, flush=True)


def lag(a, n=1):
    a = np.asarray(a, float)
    return np.concatenate([np.full((a.shape[0], n), np.nan), a[:, :-n]], 1)


def total(a, n):
    s = np.cumsum(np.concatenate([np.zeros((a.shape[0], 1)), np.nan_to_num(a)], 1), 1)
    out = np.full(a.shape, np.nan)
    out[:, n - 1:] = s[:, n:] - s[:, :-n]
    return out


def flows(codes, D, need):
    """need[k] = 필요한 날 번호들. 그 날 바로 앞 20거래일의 (외국인, 기관, 개인) 순매수 수량. 60일씩 받아 겹치는 날은 다시 안 받음"""
    pos = {d: i for i, d in enumerate(D)}
    F = {n: np.full((len(codes), len(D)), np.nan, dtype=np.float32) for n in "foi"}
    calls = [0, 0]

    def one(k):
        left = sorted(need[k], reverse=True)
        while left:
            t = left[0]
            calls[0] += 1
            for wait in (0, 1, 4):
                time.sleep(wait)
                try:
                    js = data._get(f"https://m.stock.naver.com/api/stock/{codes[k]}/trend?pageSize=60&bizdate={D[t]}").json()
                    break
                except Exception:  # noqa: BLE001
                    js = None
            if not isinstance(js, list) or not js:
                calls[1] += 1
                left = [x for x in left if x < t]
                continue
            lo = t
            for x in js:
                i = pos.get(str(x.get("bizdate")))
                if i is not None:
                    F["f"][k, i], F["o"][k, i], F["i"][k, i] = (data._n(x.get(n)) for n in ("foreignerPureBuyQuant", "organPureBuyQuant", "individualPureBuyQuant"))
                    lo = min(lo, i)
            left = [x for x in left if x < t and x - 20 < lo]
    with ThreadPoolExecutor(6) as ex:
        for n, _ in enumerate(ex.map(one, [k for k in range(len(codes)) if need[k]])):
            if (n + 1) % 200 == 0:
                say("수급", n + 1, "종목", calls)
    return F, calls


def main(count=1500, since="", until="", out=None, only=None):
    """since~until: 자료를 이 기간으로 자름. only(기준 이름) 가 참인 기준만 시험"""
    np.seterr(all="ignore")
    items = pool(20)

    def one(it):
        try:
            b = [x for x in data.naver_daily(it["code"], count) if (not since or x["d"] >= since) and (not until or x["d"] <= until)]
            return (it["code"], b) if len(b) >= 300 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes, Bars = [x for x, _ in got], [b for _, b in got]
    sec = universe.kr_sectors(print, codes)
    names = sorted({v[0] for v in sec.values()})
    sid0 = np.array([names.index(sec[x][0]) if x in sec else -1 for x in codes])
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(Bars) * 0.3)
    days = {"d": D, "i": {d: i for i, d in enumerate(D)}}
    N, T = len(Bars), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, b in enumerate(Bars):
        for x in b:
            i = days["i"].get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    closes = c.copy()
    for i in range(1, T):
        closes[:, i] = np.where(np.isfinite(closes[:, i]), closes[:, i], closes[:, i - 1])
    say("종목", N, "날", T, "업종", len(names))
    val = np.nan_to_num(c * v)
    rank = (-val).argsort(0).argsort(0)
    prev = lag(c)
    chg = np.nan_to_num(c / prev - 1)
    hs, ls = np.nan_to_num(h, nan=0), np.nan_to_num(l, nan=1e12)
    hi = {n: roll(hs, n, np.max) for n in (10, 20, 60, 250)}
    m = {n: ma(c, n) for n in (5, 10, 20, 60, 120)}
    v20 = np.nan_to_num(ma(val, 20))
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    wick, up = (h - c) / c, c > o
    act = (rank < 100) & (chg >= .05)
    jump = (l < prev * 0.69) | (h > prev * 1.31)
    cj = np.cumsum(jump, 1)
    taint = np.zeros((N, T), bool)
    taint[:, 120:] = (cj[:, 120:] - cj[:, :-120]) > 0
    taint[:, :120] = cj[:, :120] > 0
    base_ok = ~taint & (v20 >= L.MINVAL) & (chg < .29) & np.isfinite(c)
    wd = np.array([time.strptime(d, "%Y%m%d").tm_wday for d in D])
    fri, mt = (wd == 4)[None, :], (wd < 4)[None, :]

    def near(s, a, b):
        return np.any([lag(s, p) == 1 for p in range(a, b + 1)], axis=0)

    def bases(sid):
        A = np.zeros((max(1, len(names)), T))
        for s in range(len(names)):
            A[s] = act[sid == s].sum(0)
        nsec = np.where(sid[:, None] >= 0, A[sid], 0)
        lead = np.zeros((N, T), bool)                       # 주도 업종(5%↑ 3종목 이상)에서 거래대금 1위
        for s in range(len(names)):
            z = np.where(sid == s)[0]
            if not len(z):
                continue
            q = np.where(act[z], val[z], -1)
            lead[z[q.argmax(0)], np.arange(T)] |= (A[s] >= 3) & (q.max(0) > 0)
        A1 = (c >= hi[250] * .95) & (hi[20] < hi[250] * .999) & up & (wick <= .01) & (vr >= 2) & (rank < 50) & (chg >= .02) & (nsec >= 3)
        B1 = (c >= hi[250] * .93) & (hi[20] < hi[250] * .999) & up & (wick <= .02) & (vr >= 1.5) & (rank < 50) & (chg >= .02) & (nsec >= 2)
        hot = (chg >= .10) & (rank < 50)
        peak = roll(val, 7, np.max)
        nsl = dict(tp=20, sl=10, hold=20)
        F = {"friday": ("금요일 주도주", (c > hi[60]) & (chg >= .05) & (rank < 50) & (nsec >= 3) & fri, dict(nextopen=True, hold=1)),
             "close_ab": ("종가 신호", A1 | B1, nsl)}
        new = {"주도주 신고가": (c > hi[60]) & (chg >= .05) & (rank < 50) & (nsec >= 3), "종가 신호 모양": A1 | B1,
               "신고가 근처 종가": (c >= hi[250] * .97) & (c >= m[5]) & (wick <= .01) & up & (chg >= .03) & (rank < 50) & (nsec >= 2),
               "업종 대장": lead & up, "주도주 5일선 눌림": near(hot, 2, 7) & (l <= m[5] * 1.01) & (c >= m[5]) & up & (val <= .5 * peak) & (rank < 200),
               "주도주 20일선 눌림": near(hot, 3, 15) & (l <= m[20] * 1.01) & (c >= m[20]) & up & (rank < 300), "거래대금 50위 상승": (rank < 50) & up & (chg >= .02) & (chg < .10) & (c > m[20])}
        for n, s in new.items():
            F["아침 " + n] = (n + " → 다음 날 아침", s & mt, dict(nextopen=True, hold=1))
            F["3일 " + n] = (n + " → +7/−4, 최대 3일", s & mt, dict(tp=7, sl=4, hold=3))
        return F
    F0 = bases(sid0)

    def points(sig):
        k, i = np.where(sig & base_ok)
        q = (i >= START) & (i < T - 1)
        return k[q], i[q]

    def collect(sig, ex):
        k, i = points(sig)
        px = c[k, i].astype(float)
        r, x, op = walk(k, i, px, ex, o, h, l, c)
        bad = (cj[k, x] - cj[k, i]) > 0
        return [(0, 0, int(a), D[b], D[z], float(p), float(rr * 100 - COST), float(val[a, b]), bool(w), int(b)) for a, b, z, p, rr, w, y in zip(k, i, x, px, r, op, bad) if not y]

    # 수급: 신호가 난 종목·날짜만
    need = [set() for _ in range(N)]
    for _, sig, _ in F0.values():
        for k, i in zip(*points(sig)):
            need[k].add(int(i))
    say("수급이 필요한 종목", sum(bool(x) for x in need), "종목·날", sum(map(len, need)))
    FL, calls = flows(codes, D, need)
    say("수급 끝", calls)
    fl = {}
    volq = np.nan_to_num(v)
    for n in (5, 20):
        fl[n] = {a: lag(total(FL[a], n)) for a in "foi"}
        fl[n]["v"] = lag(total(volq, n))
    have = np.isfinite(lag(FL["f"]))
    f5, o5, i5, f20, o20 = fl[5]["f"], fl[5]["o"], fl[5]["i"], fl[20]["f"], fl[20]["o"]
    pf, po = FL["f"] > 0, FL["o"] > 0
    share5 = (f5 + o5) / np.maximum(fl[5]["v"], 1)
    rng = np.maximum(h - l, 1e-9)
    big = vr >= 3
    big20, bad20 = lag(total(big, 20)), lag(total(big & ((c < o) | ((h - np.maximum(o, c)) > np.abs(c - o))), 20))
    upv, dnv = total(np.where(c > prev, val, 0), 20), total(np.where(c < prev, val, 0), 20)
    lo120, lo10 = roll(ls, 120, np.min), roll(ls, 10, np.min)
    over = np.zeros((N, T))
    tot = np.zeros((N, T))
    for p in range(1, 121):
        a, b = np.nan_to_num(lag(val, p)), lag(c, p)
        over += np.where(b > c, a, 0)
        tot += a
    x = np.arange(60) - 29.5                                 # 60일 추세선(직선) 기울기와 맞는 정도
    lc = np.nan_to_num(np.log(closes))
    sx = np.zeros((N, T))
    for p in range(60):
        sx += np.nan_to_num(lag(lc, 59 - p) if p < 59 else lc) * x[p]
    slope = sx / (x ** 2).sum()
    m60l = ma(lc, 60)
    var60 = np.maximum(ma(lc ** 2, 60) - m60l ** 2, 1e-12)
    r2 = slope ** 2 * (x ** 2).mean() / var60
    qok = (lambda s: s & have)  # noqa: E731
    G = {
        "거래량|평소 1.5배 이상": vr >= 1.5, "거래량|평소 3배 이상(터짐)": vr >= 3, "거래량|평소 5배 이상": vr >= 5, "거래량|10배 미만(과열 아님)": vr < 10,
        "거래량|거래대금 500억 이상": val >= 5e10, "거래량|거래대금 1000억 이상": val >= 1e11, "거래량|거래대금 3000억 이상": val >= 3e11,
        "거래량|최근 20일 대량거래 처음": big20 == 0, "거래량|최근 20일 대량거래 3번 이하": big20 <= 3, "거래량|최근 대량거래에 윗꼬리·음봉 없음": bad20 == 0,
        "거래량|오른 날 거래대금이 내린 날의 1.5배": upv >= 1.5 * dnv, "거래량|전날은 조용했음": lag(vr) < 1, "거래량|120일 저점의 2배 안쪽": c <= lo120 * 2, "거래량|종가가 그날 위쪽 20%": (c - l) / rng >= .8,
        "수급|외국인 5일 순매수": qok(f5 > 0), "수급|기관 5일 순매수": qok(o5 > 0), "수급|둘 다 5일 순매수": qok((f5 > 0) & (o5 > 0)), "수급|둘 중 하나라도 5일 순매수": qok((f5 > 0) | (o5 > 0)),
        "수급|개인 5일 순매도": qok(i5 < 0), "수급|외국인 20일 순매수": qok(f20 > 0), "수급|기관 20일 순매수": qok(o20 > 0), "수급|둘 다 20일 순매수": qok((f20 > 0) & (o20 > 0)),
        "수급|외국인 3일 연속": qok(lag(total(pf, 3)) == 3), "수급|기관 3일 연속": qok(lag(total(po, 3)) == 3), "수급|순매수가 거래량의 5% 이상": qok(share5 >= .05), "수급|둘 다 파는 중은 아님": qok(~((f5 < 0) & (o5 < 0))),
        "차트|5·20·60일선 정배열": (m[5] > m[20]) & (m[20] > m[60]), "차트|20·60·120일선 정배열": (m[20] > m[60]) & (m[60] > m[120]), "차트|20일선 오르는 중": m[20] > lag(m[20], 5), "차트|60일선 오르는 중": m[60] > lag(m[60], 10),
        "차트|20일선에서 15% 안쪽": c <= m[20] * 1.15, "차트|20일선에서 25% 안쪽": c <= m[20] * 1.25, "차트|몸통이 하루 폭의 60% 이상": (c - o) / rng >= .6, "차트|고점·저점이 함께 높아짐": (hs > 0) & (roll(hs, 10, np.max) > lag(hi[10], 10)) & (lo10 > lag(lo10, 10)),
        "차트|60일 추세선이 오름(맞는 정도 0.5↑)": (slope > 0) & (r2 >= .5), "차트|머리 위 매물 10% 이하": over <= .1 * tot, "차트|시가 갭 3% 이하": o <= prev * 1.03, "차트|시가 갭 3% 이상": o >= prev * 1.03}
    G = {n: np.asarray(g, bool) for n, g in G.items() if only is None or only(n)}
    mid = START + (T - START) // 2

    def ev(trs, a, b):
        eq, rets, _ = L.simulate([t for t in trs if t[3] >= D[a]], days, closes, D[a], D[b])
        return L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9, "total": 0, "avg": None}

    def rate(trs):
        a, b = ev(trs, START, mid), ev(trs, mid + 1, T - 1)
        return (min(a["sharpe"], b["sharpe"]) if a["n"] >= 15 and b["n"] >= 15 else None), a, b
    R0 = {k: collect(s, ex) for k, (_, s, ex) in F0.items()}
    say({k: len(x) for k, x in R0.items()})
    rg = np.random.default_rng(31)

    def lucky(trs, sub):                                     # 같은 수만큼 아무거나 고른 것보다 나은 비율(%)
        r, n = np.array([t[6] for t in trs]), len(sub)
        if n < 10 or n >= len(r):
            return None
        a = np.mean([t[6] for t in sub])
        return round(100 * float(np.mean([rg.choice(r, n, replace=False).mean() < a for _ in range(500)])), 1)
    shaken_sig = []
    for _ in range(6):
        shaken_sig.append({k: collect(s, ex) for k, (_, s, ex) in bases(np.where(rg.random(N) < .1, -1, sid0)).items()})
    say("흔들기 자료 준비")

    def keep(trs, g):
        return trs if g is None else [t for t in trs if g[t[2], t[9]]]

    def shake(key, g):
        out = [rate(keep(S[key], g))[0] for S in shaken_sig]
        full = keep(R0[key], g)
        out += [rate([t for t in full if rg.random() >= .2])[0] for _ in range(4)]
        out += [rate([(*t[:6], t[6] + d, *t[7:]) for t in full])[0] for d in (.2, -.2)]
        return sum((a if a is not None else -1) > 0 for a in out)
    half = lambda trs: [np.mean([t[6] for t in trs if (t[9] <= mid) == w] or [np.nan]) for w in (True, False)]  # noqa: E731

    def row(key, gname, g, base):
        trs = keep(R0[key], g)
        if len(trs) < 30:
            return None
        sc, a, b = rate(trs)
        al, yr = ev(trs, START, T - 1), ev(trs, T - 250, T - 1)
        pick = lambda s: {n: s.get(n) for n in ("n", "win", "avg", "total", "mdd", "sharpe", "month_avg")}  # noqa: E731
        x = {"규칙": key, "기준": gname, "신호": len(trs), "남음": round(100 * len(trs) / max(1, len(R0[key]))), "점수": sc, "전체": pick(al), "앞": pick(a), "뒤": pick(b), "최근1년": pick(yr), "한 건 앞·뒤": [round(float(z), 2) for z in half(trs)],
             "화~목": round(float(np.mean([t[6] for t in trs if wd[t[9]] in (1, 2, 3)] or [np.nan])), 2)}
        if g is not None:
            x["아무거나보다"] = lucky(R0[key], trs)
        if key in ("friday", "close_ab") and g is not None:
            b0 = half(R0[key])
            x["통과"] = bool(sc is not None and sc > base and all(p > q for p, q in zip(half(trs), b0)) and x["남음"] >= 50 and (x["아무거나보다"] or 0) >= 95)
        else:
            x["통과"] = bool(sc is not None and sc > 0 and a["total"] > 0 and b["total"] > 0 and (g is None or (x["아무거나보다"] or 0) >= 95))
        if x["통과"] or (key in ("friday", "close_ab") and g is None):
            x["흔들기"] = shake(key, g)
            x["통과"] = x["통과"] and x["흔들기"] >= 9
        return x
    table = []
    for key in R0:
        b = row(key, "그대로", None, None)
        if not b:
            continue
        table.append(b)
        for gn, g in G.items():
            r = row(key, gn, g, b["점수"] if b["점수"] is not None else 9)
            if r:
                table.append(r)
        say(key, b["전체"], "통과", [x["기준"] for x in table if x["규칙"] == key and x["통과"]])
    total_of = {(x["규칙"], x["기준"]): x["전체"]["total"] for x in table}
    for x in table:                                          # 파는 방법을 바꿔도 손해가 아닌지
        if x["규칙"][:2] in ("아침", "3일"):
            twin = ("3일 " + x["규칙"][3:]) if x["규칙"].startswith("아침") else ("아침 " + x["규칙"][3:])
            x["다른 매도"] = total_of.get((twin, x["기준"]))
            x["통과"] = x["통과"] and (x["다른 매도"] or -1) > 0
    # 가짜 기준: 동전 던지기로 절반을 고름 (통과가 많으면 이 시험 자체를 믿기 어려움)
    fake = {"쓰는 규칙": [0, 0], "새 단타": [0, 0]}
    bs = {x["규칙"]: x["점수"] for x in table if x["기준"] == "그대로"}
    for _ in range(30):
        g = rg.random((N, T)) < .6
        for key in R0:
            r = row(key, "가짜", g, bs.get(key) if bs.get(key) is not None else 9)
            q = fake["쓰는 규칙" if key in ("friday", "close_ab") else "새 단타"]
            q[1] += 1
            q[0] += bool(r and r["통과"])
    say("가짜 기준", fake)
    ok = [x for x in table if x["통과"]]
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[START], "to": D[-1], "split": D[mid], "cost": COST, "수급 받은 횟수·실패": calls,
           "시험한 조합": len(table), "가짜 기준 통과": fake, "통과": ok, "table": table}
    (out or OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", len(table), "조합", "통과", [(x["규칙"], x["기준"], x["전체"]["total"]) for x in ok])


if __name__ == "__main__":
    main()
