"""종목별 투자자 동향을 과거 날짜로도 받을 수 있는지 확인 (날짜와 개수만 남김, 종목 이름 없음)"""
import json
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import data  # noqa: E402

out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
for code in ("005930", "042700"):
    for q in ("pageSize=20", "pageSize=60", "pageSize=20&bizdate=20230602", "pageSize=60&bizdate=20230602", "pageSize=60&bizdate=20220104", "pageSize=20&page=5"):
        t0 = time.time()
        try:
            r = data._get(f"https://m.stock.naver.com/api/stock/{code}/trend?{q}")
            js = r.json()
            L = js if isinstance(js, list) else js.get("items") or []
            out[f"{code[-2:]} {q}"] = {"개수": len(L), "처음": L[0].get("bizdate") if L else None, "끝": L[-1].get("bizdate") if L else None, "초": round(time.time() - t0, 2),
                                       "외인": bool(L and L[0].get("foreignerPureBuyQuant")), "기관": bool(L and L[0].get("organPureBuyQuant")), "개인": bool(L and L[0].get("individualPureBuyQuant"))}
        except Exception as e:  # noqa: BLE001
            out[f"{code[-2:]} {q}"] = type(e).__name__
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
