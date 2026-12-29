"""차트 읽기·배당락 표시가 진짜 자료에서 오류 없이 도는지 확인 (개수와 시간만 남김, 종목 이름 없음)"""
import json
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "engine"))
import data  # noqa: E402
import events  # noqa: E402
import reading  # noqa: E402
from audit_lab import pool  # noqa: E402
from ind import prepare  # noqa: E402

items, bad, words, lines, n = pool(2)[::3][:100], Counter(), {}, Counter(), 0
t0 = time.time()
for it in items:
    try:
        r, ln = reading.read(prepare(data.naver_daily(it["code"], 400)), data.kr_flow(it["code"], 20))
        n += bool(r)
        for x in r:
            words.setdefault(x["k"], Counter())[x["v"].split(" (")[0]] += 1
        for k in ln or {}:
            lines[k] += bool(ln[k])
    except Exception as e:  # noqa: BLE001
        bad[type(e).__name__ + " " + str(e)[:60]] += 1
t1 = time.time()
none = sum(events.events(it["code"]) is None for it in items[:60])
got = events.tag([it["code"] for it in items[:60]], date.today())
sup = Counter(str((events.supply(it["code"], date.today()) or ["못 받음"])[0]) for it in items[:40])
out = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "종목": len(items), "읽음": n, "오류": bad, "말": words, "선": lines, "읽기 초": round(t1 - t0, 1),
       "공시 못 받음": none, "앞으로 표시": len(got), "표시 예": sorted({v[0] for v in got.values()})[:8], "공시 초": round(time.time() - t1, 1), "수급": sup}
(root / "lab/top_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False))
