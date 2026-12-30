"""수급판이 진짜 자료에서 맞게 계산되는지 확인 (합계와 개수만 남김, 종목 이름 없음)"""
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import data  # noqa: E402
import supply  # noqa: E402
from audit_lab import pool  # noqa: E402

items = pool(2)[:220]


def one(it):
    try:
        f, b = data.kr_integration(it["code"]), data.naver_daily(it["code"], 40)
        return {"code": it["code"], "name": it["name"], "market": "KR", "price": b[-1]["c"], "chg": round((b[-1]["c"] / b[-2]["c"] - 1) * 100, 2), "sector": "업종" + it["code"][0], "fund": f}, [(x["d"], x["c"], x["o"], x["h"], x["l"]) for x in b]
    except Exception as e:  # noqa: BLE001
        return type(e).__name__, None


with ThreadPoolExecutor(8) as ex:
    got = list(ex.map(one, items))
S, C = [a for a, b in got if b], {a["code"]: b for a, b in got if b}
B = supply.board(S, C)
top = S[0]                                                  # 한 종목은 다른 주소(투자자 동향)의 값과 맞는지 대조
tr = data.kr_trend(top["code"], 5)
same = [abs(d[1] - t["foreign"]) < 1 and abs(d[2] - t["organ"]) < 1 for d, t in zip(sorted(top["fund"]["deal"], key=lambda d: d[0], reverse=True), tr)]
out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "받음": len(S), "못 받음": dict(Counter(a for a, b in got if not b)), "기준일": B["day"], "셈한 종목": B["n"], "합계(억)": B["sum"],
       "목록 길이": {k: len(v) for k, v in B.items() if isinstance(v, list)}, "맨 위 금액(억)": {k: B[k][0][4] for k in ("f1", "f1s", "o1", "o1s", "f5", "f5s", "both", "bad") if B[k]}, "다른 주소와 같음": same, "거래일 수": dict(Counter(len(s["fund"]["deal"]) for s in S)),
       "맨 앞 날짜": dict(Counter(max(str(d[0]) for d in s["fund"]["deal"]) for s in S)), "맨 앞 날이 모두 0": sum(1 for s in S if not any(sorted(s["fund"]["deal"], key=lambda d: str(d[0]))[-1][1:4]))}
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False))
