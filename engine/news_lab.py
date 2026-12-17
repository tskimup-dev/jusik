"""뉴스·정부 발표·종목 정보 파서 점검 (개수·채워진 비율만, 제목·본문 저장 안 함) → lab/news_result.json"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data  # noqa: E402
import news  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "news_result.json"


def fill(items):
    n = len(items)
    return {"n": n, **{k: round(sum(1 for x in items if x.get(k)) / n, 2) if n else 0 for k in ("t", "o", "dt", "u")},
            "dt_shape": sorted({__import__("re").sub(r"\d", "9", x.get("dt") or "") for x in items})[:4],
            "orgs_n": len({x.get("o") for x in items}), "econ": sum(1 for x in items if any(k in (x.get("o") or "") for k in news.ECON))}


def main():
    res = {"when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    for sec, srcs in news.SOURCES.items():
        for name, fn in srcs:
            try:
                res[name] = fill(fn())
            except Exception as e:  # noqa: BLE001
                res[name] = {"err": f"{type(e).__name__}: {str(e)[:80]}"}
    c = news.collect(lambda *_: None)
    res["collect"] = {k: len(v) for k, v in c.items() if isinstance(v, list)}
    for code in ("005930", "247540"):
        k = code[-2:]
        try:
            g = data.kr_integration(code)
            res[f"integ_{k}"] = {"tot_keys": [x[0] for x in g["tot"]], "cons": bool(g["cons"] and g["cons"]["target"]), "res": len(g["res"]),
                                 "peers": len(g["peers"]), "deal": len(g["deal"]), "deal_nonzero": sum(1 for d in g["deal"] if d[1] or d[2])}
        except Exception as e:  # noqa: BLE001
            res[f"integ_{k}"] = {"err": str(e)[:100]}
        try:
            t = data.kr_trend(code, 20)
            res[f"trend_{k}"] = {"n": len(t), "nonzero": sum(1 for x in t if x["organ"] or x["foreign"]), "d0_shape": t[0]["d"] if t else None}
            fl = data.kr_flow(code, 20)
            res[f"flow_{k}"] = {"n": len(fl), "tuple_len": len(fl[0]) if fl else 0}
        except Exception as e:  # noqa: BLE001
            res[f"trend_{k}"] = {"err": str(e)[:100]}
        for per in ("annual", "quarter"):
            try:
                f = data.kr_finance(code, per)
                res[f"fin_{per}_{k}"] = {"cols": [c["t"] for c in f["cols"]], "rows": [r[0] for r in f["rows"]],
                                         "filled": sum(1 for r in f["rows"] for v in r[1] if v not in (None, "", "-")), "summary": len(f["summary"])}
            except Exception as e:  # noqa: BLE001
                res[f"fin_{per}_{k}"] = {"err": str(e)[:100]}
        try:
            res[f"snews_{k}"] = fill(data.kr_stock_news(code, 6))
        except Exception as e:  # noqa: BLE001
            res[f"snews_{k}"] = {"err": str(e)[:100]}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
