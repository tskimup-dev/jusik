"""수급 검증: 외국인+기관 순매수(네이버 종목별 투자자 동향)가 다음 5일 수익을 맞히는지 (시총 상위 300종목·최근 약 80거래일, 통계만)"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import universe  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def frgn(code, pages=4):
    from bs4 import BeautifulSoup
    out = []
    for page in range(1, pages + 1):
        try:
            r = data._get(f"https://finance.naver.com/item/frgn.naver?code={code}&page={page}")
            r.encoding = "euc-kr"
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table.type2 tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) >= 9 and re.match(r"\d{4}\.\d{2}\.\d{2}", tds[0]):
                    num = lambda x: float(x.replace(",", "").replace("+", "") or 0)  # noqa: E731
                    out.append((tds[0].replace(".", ""), num(tds[5]), num(tds[6])))
        except Exception:  # noqa: BLE001
            break
        time.sleep(0.15)
    return sorted(set(out))


def summ(xs):
    return {"n": len(xs), "ex": round(sum(xs) / len(xs), 2), "hit": round(sum(1 for x in xs if x > 0) / len(xs) * 100, 1)} if xs else {"n": 0}


def main():
    t0 = time.time()
    items = []
    for m, pages in (("KOSPI", 2), ("KOSDAQ", 1)):
        for p in range(1, pages + 1):
            items += [x for x in universe._one(f"https://m.stock.naver.com/api/stocks/marketValue/{m}?page={p}&pageSize=100", "KR")
                      if universe.is_common_kr(x["name"])]

    def one(it):
        try:
            bars = data.naver_daily(it["code"], 120)
            fl = frgn(it["code"])
            return bars, fl
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(6) as ex:
        got = [g for g in ex.map(one, items) if g and g[1]]
    print(f"종목 {len(got)}/{len(items)} · {time.time() - t0:.0f}s")
    fwd, rows = {}, []
    for bars, fl in got:
        idx = {b["d"]: k for k, b in enumerate(bars)}
        f5 = {}
        for d, k in idx.items():
            if k + 5 < len(bars) and bars[k + 1]["o"]:
                f5[d] = (bars[k + 5]["c"] / bars[k + 1]["o"] - 1) * 100
                fwd.setdefault(d, []).append(f5[d])
        fm = {d: (inst, frg) for d, inst, frg in fl}
        days = sorted(fm)
        for j in range(4, len(days)):
            d = days[j]
            if d not in f5:
                continue
            w = [fm[x] for x in days[j - 4:j + 1]]
            net = [a + b for a, b in w]
            frg_only = [b for a, b in w]
            inst_only = [a for a, b in w]
            rows.append((d, f5[d], net, frg_only, inst_only, fm[d]))
    base = {d: sum(v) / len(v) for d, v in fwd.items()}
    acc = {}

    def add(k, x):
        acc.setdefault(k, []).append(x)
    for d, r, net, fo, io, today in rows:
        ex = r - base[d]
        pos, neg = sum(1 for x in net if x > 0), sum(1 for x in net if x < 0)
        if sum(net) > 0 and pos >= 3:
            add("외인+기관 5일 순매수 우위", ex)
        elif sum(net) < 0 and neg >= 3:
            add("외인+기관 5일 순매도 우위", ex)
        else:
            add("외인+기관 섞임", ex)
        if all(x > 0 for x in net):
            add("외인+기관 5일 연속 순매수", ex)
        if all(x < 0 for x in net):
            add("외인+기관 5일 연속 순매도", ex)
        if sum(fo) > 0 and sum(io) > 0:
            add("외인·기관 둘 다 5일 순매수", ex)
        if sum(fo) < 0 and sum(io) < 0:
            add("외인·기관 둘 다 5일 순매도", ex)
        if today[0] + today[1] > 0:
            add("오늘 외인+기관 순매수", ex)
        else:
            add("오늘 외인+기관 순매도", ex)
    out = {"at": time.strftime("%Y-%m-%d %H:%M"), "stocks": len(got), "days": len(base), "res": {k: summ(v) for k, v in acc.items()}}
    print(json.dumps(out, ensure_ascii=False))
    (ROOT / "lab").mkdir(exist_ok=True)
    (ROOT / "lab" / "flow_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
