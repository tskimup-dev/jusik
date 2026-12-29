"""거래대금 순위를 네이버 목록으로 만들 수 있는지 확인 (항목 이름과 개수만 남김, 종목 이름 없음)"""
import json
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import universe  # noqa: E402


def items(u):
    js = universe._get(u).json()
    best = max((l for l in universe._walk(js)), key=len, default=[])
    return best, (sorted(js) if isinstance(js, dict) else "list")


num = lambda x: float(str(x).replace(",", "")) if x not in (None, "", "-") else 0.0  # noqa: E731
out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
full, top = {}, {}
for mk, pages in (("KOSPI", 15), ("KOSDAQ", 25)):
    for kind, box, n in (("priceTop", top, 3), ("marketValue", full, pages)):
        t0, got, err = time.time(), 0, None
        for p in range(1, n + 1):
            try:
                L, head = items(f"https://m.stock.naver.com/api/stocks/{kind}/{mk}?page={p}&pageSize=100")
            except Exception as e:  # noqa: BLE001
                err = type(e).__name__
                break
            if not L:
                break
            got += len(L)
            if p == 1:
                out[f"{kind} {mk} 항목"] = {k: (type(v).__name__ if isinstance(v, (dict, list)) or k in ("stockName", "itemCode", "reutersCode", "endUrl", "stockNameEng") else str(v)[:30]) for k, v in L[0].items()}
                out[f"{kind} {mk} 머리"] = head
            for x in L:
                code, name = str(x.get("itemCode") or ""), str(x.get("stockName") or "")
                if len(code) == 6 and code.isdigit() and universe.is_common_kr(name):
                    box[code] = dict(v=num(x.get("closePrice")) * num(x.get("accumulatedTradingVolume")), a=num(x.get("accumulatedTradingValue")), r=num(x.get("fluctuationsRatio")))
        out[f"{kind} {mk}"] = dict(개수=got, 초=round(time.time() - t0, 1), 오류=err)
out["보통주"] = dict(priceTop=len(top), marketValue=len(full))
for key in ("v", "a"):
    A = sorted(full, key=lambda c: -full[c][key])[:100]
    B = sorted(top, key=lambda c: -top[c][key])[:100]
    out["100위 겹침 " + key] = len(set(A) & set(B))
    out["값이 있는 종목 " + key] = sum(x[key] > 0 for x in full.values())
A = sorted(full, key=lambda c: -full[c]["v"])[:100]
out["100위 안 5% 이상"] = sum(full[c]["r"] >= 5 for c in A)
out["67위 안 5% 이상"] = sum(full[c]["r"] >= 5 for c in A[:67])
sec = json.loads((root / "lab/sector_map.json").read_text(encoding="utf-8"))["map"]
for n in (67, 100):
    cnt = {}
    for c in A[:n]:
        if full[c]["r"] >= 5 and sec.get(c):
            cnt[sec[c]] = cnt.get(sec[c], 0) + 1
    out[f"{n}위까지 업종 동반"] = dict(sorted(((k, v) for k, v in cnt.items() if v >= 2), key=lambda x: -x[1]))
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
