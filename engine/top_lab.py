"""뉴스 제목이 한글로 제대로 읽히는지 확인 (개수만 남김)"""
import json
import re
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import news  # noqa: E402

d = news.collect(print)
bad = re.compile("[\u00c2-\u00f4][\u0080-\u00bf]")
out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "errors": d.get("errors")}
for sec in ("flash", "market", "gov"):
    for x in d[sec]:
        o = out.setdefault(sec, {}).setdefault(x["src"], {"건": 0, "깨짐": 0, "한글": 0, "시각 있음": 0})
        t = x["t"] + x["o"]
        o["건"] += 1
        o["깨짐"] += bool(bad.search(t))
        o["한글"] += bool(re.search("[가-힣]", t))
        o["시각 있음"] += bool(re.match(r"\d{4}-\d\d-\d\d", x["dt"] or ""))
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False))
