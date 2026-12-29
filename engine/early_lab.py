"""돈이 '몰리기 시작하는' 순간을 잡을 수 있는가 (통계만, 종목 이름 없음).
신호는 그날 종가까지의 값만 사용. 종가 매수와 다음 날 시가 매수를 모두 시험. 비용 왕복 0.5%, 같은 날 익절·손절이 모두 닿으면 손절로 봄.
앞 4년(만들 때 보는 구간)과 그 뒤(확인 구간)를 나눠 둘 다 버는지 확인. 한계: 일봉, 상장폐지 종목 없음, 업종 분류는 현재 기준."""
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from overhaul_lab import index_gates  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "early_result.json"
COST = 0.5
PLANS = {"익절3 손절3 5일": (3, 3, 5), "익절5 손절3 5일": (5, 3, 5), "익절10 손절3 10일": (10, 3, 10), "익절10 손절5 10일": (10, 5, 10),
         "손절5 10일보유": (None, 5, 10), "익절20 손절10 20일": (20, 10, 20)}
H = 20


def summ(x, day):
    if len(x) < 30:
        return {"n": int(len(x))}
    _, inv = np.unique(day, return_inverse=True)
    m = np.bincount(inv, x) / np.bincount(inv)
    gp, gl = x[x > 0].sum(), -x[x < 0].sum()
    return {"n": int(len(x)), "days": int(len(m)), "win": round(float((x > 0).mean()) * 100, 1), "avg": round(float(x.mean()), 2),
            "pf": round(float(gp / gl), 2) if gl else None, "day_avg": round(float(m.mean()), 2),
            "t": round(float(m.mean() / m.std(ddof=1) * math.sqrt(len(m))), 1) if len(m) > 2 else 0}


def roll(a, n, f):
    """오늘 뺀 앞 n일의 f(최대·최소)"""
    out = np.full(a.shape, np.nan)
    w = np.lib.stride_tricks.sliding_window_view(a, n, axis=1)
    for s in range(0, a.shape[0], 200):
        out[s:s + 200, n:] = f(w[s:s + 200, :-1], axis=2)
    return out


def main():
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 1500)
            return (it["code"], b) if len(b) >= 200 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    sec = universe.kr_sectors(print, [c for c, _ in got])
    names = sorted({v[0] for v in sec.values()})
    sid = np.array([names.index(sec[c][0]) if c in sec else -1 for c, _ in got])
    cnt = {}
    for _, b in got:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(got) * 0.3)
    ix = {d: i for i, d in enumerate(D)}
    N, T = len(got), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, (_, b) in enumerate(got):
        for x in b:
            i = ix.get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    val = np.nan_to_num(c * v)
    cs = np.concatenate([np.zeros((N, 1)), np.cumsum(val, 1)], 1)
    a20 = np.full((N, T), np.nan)
    a20[:, 20:] = (cs[:, 20:-1] - cs[:, :-21]) / 20
    lag = lambda a, n: np.concatenate([np.full((N, n), np.nan), a[:, :-n]], 1)  # noqa: E731
    np.seterr(all="ignore")
    prev = lag(c, 1)
    chg = c / prev - 1
    sg = val / np.where(a20 > 0, a20, np.nan)
    pos = np.where(h > l, (c - l) / (h - l), 0.5)
    bad = (l < prev * 0.69) | (h > prev * 1.31)
    rank = (-val).argsort(0).argsort(0)
    hs = np.nan_to_num(h, nan=0)
    ls = np.nan_to_num(l, nan=1e12)
    hi120, lo120, hi250 = roll(hs, 120, np.max), roll(ls, 120, np.min), roll(hs, 250, np.max)
    quiet = roll(np.nan_to_num(sg), 20, np.max) < 3          # 앞 20일에 3배 급증 없음 = 처음
    quiet60 = roll(np.nan_to_num(sg), 60, np.max) < 3
    liq = a20 >= 1e9
    strong = pos >= 0.7
    # 업종: 그날 거래대금 100위 안에서 5% 이상 오른 종목 3개 이상 (PDF '압도적인 날'), 앞 10일엔 없었음 = 시작
    A = (rank < 100) & (chg >= 0.05)
    B3 = np.zeros((max(1, len(names)), T))
    for s in range(len(names)):
        B3[s] = A[sid == s].sum(0)
    on = B3 >= 3
    first = on.copy()
    for t in range(T):
        first[:, t] &= ~on[:, max(0, t - 10):t].any(1)
    secon = np.where(sid[:, None] >= 0, on[sid], False)
    sec1st = np.where(sid[:, None] >= 0, first[sid], False)
    lead = np.zeros((N, T), bool)
    for s in range(len(names)):
        m = np.where(sid == s)[0]
        lead[m[val[m].argmax(0)], np.arange(T)] = True
    box = (hi120 / lo120 < 1.5) & (c > hi120) & (prev <= hi120)
    new250 = (c > hi250) & (prev <= hi250)
    up3 = (val > lag(val, 1)) & (lag(val, 1) > lag(val, 2))
    SETS = {
        "비교: 거래되는 종목 아무거나": liq,
        "이미 몰린 뒤: 상위 30위 + 5% 이상": (rank < 30) & (chg >= 0.05),
        "이미 몰린 뒤: 5배 급증 + 10% 이상": liq & (sg >= 5) & (chg >= 0.10),
        "시작1: 조용히 늘기(1.5~3배, 0~4% 상승)": liq & (sg >= 1.5) & (sg < 3) & (chg >= 0) & (chg <= 0.04) & quiet,
        "시작2: 대금 3일 연속 증가, 3일 상승 0~8%": liq & up3 & (sg >= 1.5) & (c / lag(c, 3) - 1 <= 0.08) & (c > lag(c, 3)) & quiet,
        "시작3: 60일 만의 첫 급증(3배, 3~12%, 고가권)": liq & (sg >= 3) & (chg >= 0.03) & (chg <= 0.12) & strong & quiet60,
        "시작4: 첫 급증 + 반년 횡보 돌파": liq & (sg >= 3) & (chg >= 0.03) & (chg <= 0.2) & strong & quiet & box,
        "시작5: 첫 급증 + 1년 신고가 돌파": liq & (sg >= 3) & (chg >= 0.03) & (chg <= 0.2) & strong & quiet & new250,
        "업종1: 업종 동반 상승 첫날의 1등주": sec1st & lead & (chg >= 0.03) & (chg < 0.25),
        "업종2: 첫날 1등주 + 1년 신고가": sec1st & lead & (chg >= 0.03) & (chg < 0.25) & (c > hi250),
        "업종3: 첫날, 아직 덜 오른 같은 업종(0~3%)": sec1st & liq & (sg >= 1.2) & (chg >= 0) & (chg < 0.03),
        "업종4: 동반 상승 중인 업종의 신고가 종목": secon & liq & (sg >= 2) & new250 & (chg < 0.25),
    }
    nd, ab, _ = index_gates(D)
    G1 = np.array([d in nd for d in D])
    G2 = np.array([d in nd and d in ab for d in D])
    split = T - 420   # 마지막 약 1년 8개월 = 확인 구간
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[250], "to": D[-1], "split": D[split],
           "sector_mapped": int((sid >= 0).sum()), "sets": {}}
    okF = np.ones((N, T), bool)
    for j in range(1, H + 1):
        s = np.zeros((N, T), bool)
        s[:, :-j] = ~bad[:, j:]
        okF &= s
    base = okF & ~bad & np.isfinite(chg)
    base[:, :250] = False
    for name, S in SETS.items():
        kk, ii = np.where(S & base)
        row = {"per_day": round(len(ii) / max(1, T - 250), 2)}
        for mode in ("종가", "다음날 시가"):
            ent = c[kk, ii] if mode == "종가" else o[kk, ii + 1]
            good = np.isfinite(ent) & (ent > 0) & (ent < c[kk, ii] * 1.15)
            k2, i2, e = kk[good], ii[good], ent[good]
            R = {p: np.full(len(e), np.nan) for p in PLANS}
            hit3 = np.zeros(len(e), bool)
            dead = np.zeros(len(e), bool)
            last = c[k2, i2].copy()
            for j in range(1, H + 1):
                O, Hh, L, C = (a[k2, i2 + j] for a in (o, h, l, c))
                C = np.where(np.isfinite(C), C, last)   # 거래정지면 마지막 종가로
                dead |= L <= e * 0.97
                hit3 |= ~dead & (Hh >= e * 1.05) & (j <= 5)
                for p, (tp, sl, hold) in PLANS.items():
                    r = R[p]
                    q = np.isnan(r) & (L <= e * (1 - sl / 100))
                    r[q] = (np.minimum(O, e * (1 - sl / 100)) / e - 1)[q]
                    if tp:
                        q = np.isnan(r) & (Hh >= e * (1 + tp / 100))
                        r[q] = (np.maximum(O, e * (1 + tp / 100)) / e - 1)[q]
                    if j == hold:
                        q = np.isnan(r)
                        r[q] = (C / e - 1)[q]
                last = C
            out = {"손절3% 전에 +5% 기회(5일)": round(float(hit3.mean()) * 100, 1) if len(e) else None}
            for lab, Q in (("전체", np.ones(len(e), bool)), ("방어 제외", G1[i2]), ("방어 제외·200일선 위", G2[i2]),
                           ("앞구간·방어 제외", G1[i2] & (i2 < split - H)), ("확인구간·방어 제외", G1[i2] & (i2 >= split)), ("확인구간", i2 >= split)):
                out[lab] = {p: summ(R[p][Q] * 100 - COST, i2[Q]) for p in PLANS}
            row[mode] = out
        res["sets"][name] = row
        print(name, len(ii), flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
