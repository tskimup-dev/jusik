"""어젯밤 미국(S&P 500) 종가 — 인버스 조건에만 씀. 네이버 → 야후 순서, 무료"""
import json
import time

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def naver():
    r = requests.get("https://api.stock.naver.com/index/.INX/price?page=1&pageSize=20", timeout=8, headers=UA)
    r.raise_for_status()
    return {str(x["localTradedAt"])[:10]: float(str(x["closePrice"]).replace(",", "")) for x in r.json()}


def yahoo():
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=1mo&interval=1d", timeout=8, headers=UA)
    r.raise_for_status()
    x = r.json()["chart"]["result"][0]
    gap = int(x["meta"].get("gmtoffset") or -18000)
    return {time.strftime("%Y-%m-%d", time.gmtime(t + gap)): float(c) for t, c in zip(x["timestamp"], x["indicators"]["quote"][0]["close"]) if c}


def closes():
    """{'2026-12-31': 종가} 최근 한 달. 둘 다 안 되면 빈 값"""
    for f in (naver, yahoo):
        try:
            out = f()
            if len(out) >= 8 and all(v > 500 for v in out.values()):
                return out
        except Exception:  # noqa: BLE001
            continue
    return {}


def move(C, day, prev):
    """한국의 prev(직전 거래일)부터 day(오늘)까지 그 사이 밤에 미국이 움직인 폭. 날짜는 'YYYY-MM-DD'. 모르면 None
    시험(inverse2_lab)과 같은 식: 오늘보다 앞선 마지막 미국 종가 ÷ 직전 거래일보다 앞선 마지막 미국 종가 − 1"""
    a, b = [d for d in C if d < day], [d for d in C if d < prev]
    return C[max(a)] / C[max(b)] - 1 if a and b else None


if __name__ == "__main__":
    from pathlib import Path
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    for f in (naver, yahoo):
        try:
            z = f()
            res[f.__name__] = {"개수": len(z), "마지막": sorted(z.items())[-4:]}
        except Exception as e:  # noqa: BLE001
            res[f.__name__] = f"{type(e).__name__} {str(e)[:120]}"
    print(json.dumps(res, ensure_ascii=False))
    (Path(__file__).resolve().parent.parent / "lab" / "us_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
