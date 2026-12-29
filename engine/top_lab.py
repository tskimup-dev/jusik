"""배당·권리락 정보를 무료로 받을 수 있는 곳 확인 (항목 이름과 개수만 남김)"""
import json
import re
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import data  # noqa: E402

out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}


def walk(o, hits, path=""):
    if isinstance(o, dict):
        t = json.dumps(o, ensure_ascii=False)
        if len(t) < 400 and re.search("배당|dividend|권리락|무상증자", t, re.I):
            hits.append(path + " " + t[:260])
            return
        for k, v in o.items():
            walk(v, hits, path + "/" + str(k))
    elif isinstance(o, list):
        for i, v in enumerate(o[:60]):
            walk(v, hits, f"{path}[{i}]")


KEY = ("배당", "권리락", "무상증자", "유상증자", "주식분할", "액면", "감자", "주식병합", "매매거래정지")
for code in ("005930", "105560", "035720", "086520", "247540"):
    L = data._get(f"https://m.stock.naver.com/api/stock/{code}/disclosure?page=1&pageSize=60").json()
    pick = [z for z in L if any(k in z["title"] for k in KEY)]
    out[code[-2:]] = {"개수": len(L), "기간": [L[-1]["datetime"][:10], L[0]["datetime"][:10]] if L else None, "제목": [[re.sub(r"^.*?\(주\)\s*|^\S+\s", "", z["title"])[:50], z["datetime"][:10]] for z in pick[:10]]}
    for z in [x for x in pick if "배당" in x["title"]][:2]:
        for u in (f"https://m.stock.naver.com/api/stock/{code}/disclosure/{z['disclosureId']}", f"https://m.stock.naver.com/domestic/stock/{code}/notice/{z['disclosureId']}"):
            try:
                r = data._get(u)
                t = re.sub(r"\\[nrt]|\s+", " ", re.sub("<[^>]+>|\\\\u003[ce]", " ", r.text))
                m = [t[max(0, q.start() - 5):q.start() + 60] for q in re.finditer("배당기준일|배당락|기준일", t)]
                out[code[-2:]]["상세 " + u.split("/")[3] + " " + str(z["disclosureId"])[-3:]] = {"길이": len(r.text), "찾음": m[:4], "글": "" if m else t[:200]}
                if m:
                    break
            except Exception as e:  # noqa: BLE001
                out[code[-2:]]["상세 " + u.split("/")[3]] = str(e)[:80]
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])
