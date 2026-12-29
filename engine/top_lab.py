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


for name, u in {"종합": "https://m.stock.naver.com/api/stock/005930/integration", "기본": "https://m.stock.naver.com/api/stock/005930/basic", "연간": "https://m.stock.naver.com/api/stock/005930/finance/annual",
                "공시": "https://m.stock.naver.com/api/stock/005930/disclosure?page=1&pageSize=50", "공시2": "https://m.stock.naver.com/api/news/disclosure/005930?pageSize=50&page=1", "배당": "https://m.stock.naver.com/api/stock/005930/dividend",
                "배당표": "https://finance.naver.com/sise/dividend_list.naver", "공시PC": "https://finance.naver.com/item/news_notice.naver?code=005930&page=1",
                "KIND": "https://kind.krx.co.kr/disclosure/todaydisclosure.do?method=searchTodayDisclosureMain", "배당락일정": "https://finance.naver.com/sise/sise_dividend.naver"}.items():
    t0 = time.time()
    try:
        r = data._get(u)
        x = {"초": round(time.time() - t0, 2), "길이": len(r.text)}
        try:
            js = r.json()
            hits = []
            walk(js, hits)
            x["배당 관련"] = hits[:6]
            x["모양"] = [type(js).__name__, len(js), list(js)[:14] if isinstance(js, dict) else (list(js[0]) if js and isinstance(js[0], dict) else None)]
            if name.startswith("공시"):
                L = js if isinstance(js, list) else next((v for v in js.values() if isinstance(v, list)), [])
                x["제목"] = [[str(z.get("title"))[:60], z.get("datetime") or z.get("date")] for z in L[:8] if isinstance(z, dict)]
        except ValueError:
            r.encoding = "euc-kr" if "euc-kr" in r.text[:600].lower() else r.encoding
            txt = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", r.text))
            i = txt.find("배당")
            x["글"] = txt[max(0, i - 40):i + 500] if i >= 0 else txt[:200]
        out[name] = x
    except Exception as e:  # noqa: BLE001
        out[name] = str(type(e).__name__) + " " + str(e)[:90]
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1)[:3000])
