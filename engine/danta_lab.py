"""단타 규칙 실험실: 유튜브 23편에서 뽑은 3개 매매법을 여러 숫자 조합으로 과거 3년 국내 종목에 돌려 비교.

GitHub Actions(danta_lab.yml)에서만 돌고, 결과 요약(종목 이름 없이 통계만)을 lab/danta_result.json 에 남깁니다.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import backtest  # noqa: E402
import data  # noqa: E402
import strategies as S  # noqa: E402
import universe  # noqa: E402
from ind import prepare, sma  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COST = 0.3  # 왕복 수수료+세금+슬리피지 %


def pool(pages=4):
    out, seen = [], set()
    for m in ("KOSPI", "KOSDAQ"):
        for p in range(1, pages + 1):
            for it in universe._one(f"https://m.stock.naver.com/api/stocks/marketValue/{m}?page={p}&pageSize=100", "KR"):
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
        got = list(ex.map(one, items))
    return [(b, it["code"]) for b, it in zip(got, items) if b]


def market_filters():
    """코스닥 지수: 날짜 → {ma20: 지수>20일선, x1020: 10일선>20일선}"""
    try:
        bars = data.yahoo_daily("^KQ11", 900)
    except Exception:  # noqa: BLE001
        return {}
    c = [b["c"] for b in bars]
    m10, m20 = sma(c, 10), sma(c, 20)
    return {b["d"]: {"ma20": m20[k] is not None and c[k] > m20[k], "x1020": None not in (m10[k], m20[k]) and m10[k] > m20[k]}
            for k, b in enumerate(bars)}


def variant(base, name, **kw):
    cls = type(f"{base.__name__}_{name}", (base,), kw)
    return cls()


def variants():
    """2차: 1차에서 손절 1~2%는 전부 손실 → 3~5%로, 업종 대장(LEADN) 조건과 종가 오버나잇 방식 추가"""
    out = []
    for mode, stop, tgt, nh, ld in product(("limit", "close"), (0.03, 0.05), (0.05, 0.07, 0.10), (0, 120), (0, 2, 3)):
        kw = dict(MODE=mode, STOP=stop, TGT=tgt, HOLD=3, NEWHI=nh, LEADN=ld, GAPOUT=True)
        out.append(("lead1", kw, variant(S.LeadFirstBar, "v", **kw)))
    for stop, tr, hold, ld in product((0.05, 0.07), (1.5, 2.0), (5, 7), (0, 2)):
        kw = dict(STOP=stop, TR=tr, HOLD=hold, DRY=0.5, LEADN=ld)
        out.append(("highplay", kw, variant(S.HighPlay, "v", **kw)))
    for gap, vx, ex, ld in product((0.07, 0.10), (3.0, 5.0), ("sma10", "d5"), (0, 2)):
        kw = dict(GAP=gap, VX=vx, EXIT=ex, LEADN=ld)
        out.append(("ep", kw, variant(S.EpisodicPivot, "v", **kw)))
    return out


def mark_leaders(Bs, codes):
    """업종 대장: 그날 같은 업종에서 +5% 이상 오른 종목 수, 그중 상승률 1등인 종목의 그날 인덱스에 기록"""
    try:
        sec = universe.kr_sectors(print, codes)
    except Exception as e:  # noqa: BLE001
        print("업종 실패", e)
        return 0
    day = {}
    for B, code in zip(Bs, codes):
        sc = (sec.get(code) or (None,))[0]
        if not sc:
            continue
        c = B["c"]
        for k in range(1, len(c)):
            if c[k - 1] and c[k] / c[k - 1] >= 1.05:
                day.setdefault((sc, B["bars"][k]["d"]), []).append((c[k] / c[k - 1], id(B), k))
    by = {id(B): B for B in Bs}
    for lst in day.values():
        lst.sort(reverse=True)
        _, bid, k = lst[0]
        by[bid].setdefault("lead", {})[k] = len(lst)
    return len({c for c in codes if sec.get(c)})


def summarize(trs):
    st = backtest.stats(trs)
    if st.get("n"):
        st["ret"] = round(sum(t["ret"] for t in trs) / len(trs), 2)
        half = sorted(trs, key=lambda t: t["in"])
        a, b = half[: len(half) // 2], half[len(half) // 2:]
        st["avgR_1st"] = round(sum(t["R"] for t in a) / len(a), 2) if a else None
        st["avgR_2nd"] = round(sum(t["R"] for t in b) / len(b), 2) if b else None
        whys = {}
        for t in trs:
            whys[t["why"]] = whys.get(t["why"], 0) + 1
        st["why"] = whys
    return st


def main():
    t0 = time.time()
    items = pool()
    pairs = load(items)
    Bs = [b for b, _ in pairs]
    nsec = mark_leaders(Bs, [c for _, c in pairs])
    print(f"업종 매핑 {nsec}개")
    mf = market_filters()
    dates = sorted(mf)
    print(f"종목 {len(Bs)}개 / 후보 {len(items)}개, 지수 {len(mf)}일, {time.time() - t0:.0f}초")

    def prev_ok(d, key):
        k = next((x for x in reversed(dates) if x < d), None)
        return None if k is None else mf[k][key]

    res = []
    for fam, params, strat in variants():
        trs = []
        for B in Bs:
            trs += backtest.run(B, strat, COST)
        trs = [t for t in trs if t["why"] != "보유중"]
        row = {"fam": fam, "params": params, "all": summarize(trs)}
        for key in ("ma20", "x1020"):
            row[key] = summarize([t for t in trs if prev_ok(t["in"], key)])
        res.append(row)
        a = row["all"]
        print(fam, params, a.get("n"), a.get("win"), a.get("avgR"), a.get("ret"), f"{time.time() - t0:.0f}s")
    out = ROOT / "lab"
    out.mkdir(exist_ok=True)
    (out / "danta_result.json").write_text(json.dumps({"stocks": len(Bs), "cost": COST, "at": time.strftime("%Y-%m-%d %H:%M"),
                                                       "rows": res}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
