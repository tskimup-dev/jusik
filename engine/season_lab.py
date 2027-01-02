"""업종 지도 시험 (업종 통계만, 종목 이름 없음)

가. '1월(7월)에 먼저 치고 나간 종목·업종이 그 반기를 이끈다'는 말이 국내에서도 맞는지
    - 맞다고 보는 기준(결과 보기 전에 정함): 1월·7월에 상위 10%였던 종목(업종은 상위 5개)의 다음 다섯 달 수익이 전체 평균보다 높은 반기가 65% 이상이고, 평균 차이도 0보다 큼
    - 비교: 1월·7월이 아닌 달을 기준으로 해도 같은지(1월만 특별한지)
나. 지금 업종별 모습: 5·20·60일 수익률, 20일선 위 비율, 거래대금 비중이 늘었는지
다. 지난 충격 때 업종별로 어떻게 움직였는지: 이란 공습 시작(2026-02-27 종가 기준), 7월 공습, 8월 말 공습, 그리고 유가가 하루 6% 넘게 뛴 날들의 평균
- 한계: 상장폐지 종목 없음, 업종은 지금 분류
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from close_lab import ma  # noqa: E402
from improve_lab import chg_n, series  # noqa: E402
from quality_lab import say  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "season_result.json"
MARKS = {"공습 시작 (2026-02-27 종가부터)": "20260227", "7월 공습 (07-06 종가부터)": "20260706", "8월 말 공습 (08-28 종가부터)": "20260828"}


def main():
    np.seterr(all="ignore")
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 2800)
            return (it["code"], b) if len(b) >= 130 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes, Bars = [x for x, _ in got], [b for _, b in got]
    secs = universe.kr_sectors(print, codes)
    names = sorted({v[0] for v in secs.values()})
    sid = np.array([names.index(secs[x][0]) if x in secs else -1 for x in codes])
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= max(cnt.values()) * .3)
    pos = {d: i for i, d in enumerate(D)}
    N, T = len(Bars), len(D)
    c, val = np.full((N, T), np.nan), np.zeros((N, T))
    for k, b in enumerate(Bars):
        for x in b:
            i = pos.get(x["d"])
            if i is not None and x["v"] > 0:
                c[k, i], val[k, i] = x["c"], x["c"] * x["v"]
    for i in range(1, T):
        c[:, i] = np.where(np.isfinite(c[:, i]), c[:, i], c[:, i - 1])
    step = np.abs(c[:, 1:] / c[:, :-1] - 1) > .31              # 액면분할·감자로 값이 튄 날이 들어간 구간은 뺌
    cj = np.concatenate([np.zeros((N, 1)), np.cumsum(step, 1)], 1)
    v20 = np.nan_to_num(ma(val, 20))
    groups = [(names[s], np.where(sid == s)[0]) for s in range(len(names)) if (sid == s).sum() >= 4]
    say("종목", N, "날", T, D[0], D[-1], "업종", len(groups))

    def ret(a, b, minval=1e9):
        r = c[:, b] / c[:, a] - 1
        return np.where((cj[:, b] == cj[:, a]) & (v20[:, a] >= minval) & np.isfinite(r), r, np.nan)

    def by_sector(r, least=3):
        out = {}
        for n, z in groups:
            x = r[z]
            x = x[np.isfinite(x)]
            if len(x) >= least:
                out[n] = float(x.mean())
        return out

    # ---------- 가. 1월·7월 효과 ----------
    ends = [i for i in range(T - 1) if D[i][:6] != D[i + 1][:6]] + [T - 1]
    month = {D[i][:6]: i for i in ends}
    keys = sorted(month)

    def follow(at, ahead=5):
        """at 달에 강했던 것들의 다음 ahead 달"""
        rows = []
        for q in range(1, len(keys)):
            k = keys[q]
            if int(k[4:]) not in at or q + ahead >= len(keys):
                continue
            a, b, e = month[keys[q - 1]], month[k], month[keys[q + ahead]]
            first, later = ret(a, b), ret(b, e)
            ok = np.isfinite(first) & np.isfinite(later)
            if ok.sum() < 200:
                continue
            lim = np.quantile(first[ok], .9)
            s1, s2 = by_sector(np.where(ok, first, np.nan)), by_sector(np.where(ok, later, np.nan))
            best = sorted(s1, key=lambda n: -s1[n])[:5]
            rows.append({"달": k, "상위 10% 종목": round(100 * float(later[ok & (first >= lim)].mean()), 1), "전체": round(100 * float(later[ok].mean()), 1),
                         "상위 5개 업종": round(100 * float(np.mean([s2[n] for n in best if n in s2])), 1), "업종 평균": round(100 * float(np.mean(list(s2.values()))), 1), "업종": best})
        d1, d2 = np.array([r["상위 10% 종목"] - r["전체"] for r in rows]), np.array([r["상위 5개 업종"] - r["업종 평균"] for r in rows])
        sm = lambda d: {"번": len(d), "이긴 비율": round(100 * float((d > 0).mean())), "평균 차이": round(float(d.mean()), 1), "가운데 차이": round(float(np.median(d)), 1)} if len(d) else {}  # noqa: E731
        return {"종목": sm(d1), "업종": sm(d2)}, rows
    jan, rows = follow({1, 7})
    others = {f"{m}월·{m + 6}월": follow({m, m + 6})[0] for m in range(2, 7)}
    only1 = follow({1})[0]
    ok = {k: bool(jan[k] and jan[k]["이긴 비율"] >= 65 and jan[k]["평균 차이"] > 0) for k in ("종목", "업종")}
    say("1월 효과", jan, "1월만", only1, "다른 달", others)

    # ---------- 나. 지금 업종별 모습 ----------
    z = T - 1
    m20 = ma(c, 20)
    share = lambda a, b: np.array([val[g, a:b].sum() for _, g in groups]) / max(1., val[:, a:b].sum())  # noqa: E731
    s5, s60 = share(z - 4, z + 1), share(z - 64, z - 4)
    R = {n: by_sector(ret(z - n, z, 3e8)) for n in (5, 20, 60)}
    now = []
    for q, (n, g) in enumerate(groups):
        live = g[v20[g, z] >= 3e8]
        if len(live) < 3:
            continue
        top = np.sort(val[g, z - 4:z + 1].sum(1))[::-1]
        now.append({"업종": n, "종목 수": len(g), **{f"{k}일": round(100 * R[k].get(n, np.nan), 1) for k in R}, "20일선 위": round(100 * float((c[live, z] > m20[live, z]).mean())),
                    "거래대금 비중(최근 5일 %)": round(100 * float(s5[q]), 1), "앞 60일보다": round(float(s5[q] / max(s60[q], 1e-9)), 2), "한 종목 쏠림%": round(100 * float(top[0] / max(top.sum(), 1)))})
    now.sort(key=lambda x: -(x["20일"] if x["20일"] == x["20일"] else -99))
    say("지금", [(x["업종"], x["20일"], x["앞 60일보다"]) for x in now[:12]])

    # ---------- 다. 충격 때 업종별 ----------
    def shock(i):
        out = {}
        for n in (1, 2, 5, 20):
            if i + n < T:
                out[n] = by_sector(ret(i, i + n))
                out[n]["(전체 평균)"] = float(np.nanmean(ret(i, i + n)))
        return out

    def table(many):
        res = {}
        for n in (1, 2, 5, 20):
            box = {}
            for s in many:
                for k, x in s.get(n, {}).items():
                    box.setdefault(k, []).append(x)
            full = {k: 100 * float(np.mean(x)) for k, x in box.items() if len(x) >= max(1, len(many) * .7)}
            if not full:
                continue
            o = sorted(full.items(), key=lambda x: -x[1])
            res[f"{n}거래일 뒤"] = {"전체 평균": round(full.get("(전체 평균)", np.nan), 1), "많이 오른 업종": [[k, round(x, 1)] for k, x in o if k[0] != "("][:10], "많이 내린 업종": [[k, round(x, 1)] for k, x in o[::-1] if k[0] != "("][:10]}
        return res
    hits = {nm: table([shock(pos[d])]) for nm, d in MARKS.items() if d in pos}
    oil = np.nan_to_num(chg_n(series("CL=F", D, True), 1))
    jumps, last = [], -99
    for i in np.where(oil >= .06)[0]:
        if i - last > 5 and i >= 21:
            jumps.append(int(i) - 1)                          # 유가가 뛴 다음 한국 날의 바로 앞 종가부터
            last = i
    hits["유가가 하루 6% 넘게 뛴 뒤 평균"] = {"번": len(jumps), "날짜": [D[i + 1] for i in jumps][-15:], **table([shock(i) for i in jumps])}
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[0], "to": D[-1], "맞다고 봄": ok, "1월·7월": jan, "1월만": only1, "다른 달": others, "반기별": rows, "지금": now, "충격": hits}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", ok)


if __name__ == "__main__":
    main()
