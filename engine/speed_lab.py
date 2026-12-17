"""업데이트 속도 실험 (통계만): 예전 방식(종목마다 새 접속 + 0.1초 쉼, 한 번에 하나) vs 새 방식(연결 재사용 + 3개 동시)

사이트 갱신과 무관. 종목 이름·코드 없이 숫자만 lab/speed_result.json 에 남겨요."""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest  # noqa: E402
import build  # noqa: E402
import data  # noqa: E402
import universe  # noqa: E402
from analyze import analyze  # noqa: E402
from ind import prepare  # noqa: E402
from strategies import ALL  # noqa: E402

COUNT = 750 + 260
OUT = Path(__file__).resolve().parent.parent / "lab" / "speed_result.json"


def kr_codes(pages=4):
    out = []
    for mk in ("KOSPI", "KOSDAQ"):
        for pg in range(1, pages + 1):
            got = universe._one(f"https://m.stock.naver.com/api/stocks/marketValue/{mk}?page={pg}&pageSize=100", "KR")
            out += [x["code"] for x in got if universe.is_common_kr(x["name"])]
    return out


def old_fetch(code):
    """예전 방식: 매번 새로 접속"""
    t = time.time()
    try:
        r = requests.get(f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={COUNT}&requestType=0",
                         headers=data.UA, timeout=15)
        ok = r.status_code == 200 and r.text.count('data="') >= 20
        st = r.status_code
    except Exception:  # noqa: BLE001
        ok, st = False, "err"
    return time.time() - t, ok, st


def new_fetch(code):
    t = time.time()
    try:
        bars = data.naver_daily(code, COUNT)
        ok, st = len(bars) >= 20, 200
    except Exception as e:  # noqa: BLE001
        ok, st = False, type(e).__name__
    return time.time() - t, ok, st


def summ(rows, wall, n):
    from collections import Counter
    return {"n": n, "wall_sec": round(wall, 1), "per_stock_sec": round(wall / n, 3),
            "avg_request_sec": round(sum(r[0] for r in rows) / len(rows), 3), "ok": sum(r[1] for r in rows),
            "status": dict(Counter(str(r[2]) for r in rows)),
            "2574종목_예상_분": round(wall / n * 2574 / 60, 1)}


def main():
    codes = kr_codes()
    print(f"검사 종목 {len(codes)}개")
    a, b = codes[:150], codes[150:600]
    res = {"when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}

    t = time.time()
    rows = []
    for c in a:
        rows.append(old_fetch(c))
        time.sleep(0.1)
    res["old_seq_newconn_sleep0.1"] = summ(rows, time.time() - t, len(a))
    print("예전 방식", res["old_seq_newconn_sleep0.1"])
    time.sleep(5)

    t = time.time()
    with ThreadPoolExecutor(build.FETCH_WORKERS) as ex:
        rows = list(ex.map(new_fetch, b))
    res[f"new_session_x{build.FETCH_WORKERS}"] = summ(rows, time.time() - t, len(b))
    print("새 방식", res[f"new_session_x{build.FETCH_WORKERS}"])

    # 종목 1개 분석(규칙·백테스트) 계산 시간 — 실제 데이터 40개
    pf = build.load_portfolio(True)
    cpu, n = 0.0, 0
    for c in b[:40]:
        try:
            bars = data.naver_daily(c, COUNT)
        except Exception:  # noqa: BLE001
            continue
        t = time.time()
        B = prepare(bars)
        B["mkt"] = "KR"
        build.money_raw(B)
        analyze({"code": c, "name": "x", "market": "KR", "_u": True}, B, pf, None, True, [])
        for s in ALL:
            backtest.run(B, s, 0.25)
        cpu += time.time() - t
        n += 1
    res["cpu_per_stock_sec"] = round(cpu / max(1, n), 3)
    res["cpu_2574종목_분"] = round(cpu / max(1, n) * 2574 / 60, 1)
    print("계산", res["cpu_per_stock_sec"], "초/종목")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
