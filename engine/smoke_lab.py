"""사이트 만들기 점검 (공개하지 않음): 실제 자료로 build.py 를 끝까지 돌려 보고 개수·걸린 시간·오류 종류만 남김. 종목 이름·개인 설정은 쓰지 않음"""
import contextlib
import io
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
os.environ["SITE_PASSWORD"] = secrets.token_hex(8)     # 한 번 쓰고 버리는 비밀번호
os.environ["PORTFOLIO_JSON"] = '{"holdings": [], "watchlist": []}'
import build  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "smoke_result.json"


def shorts(D):
    """오늘 1·2위 규칙에 어디까지 다가갔는지 (개수만)"""
    S = D.get("stocks", []) + D.get("lite", [])
    top = [s for s in S if s.get("val_rank") is not None and s["val_rank"] < 50]
    return {"거래대금 50위": len(top), "그중 2% 이상 상승": sum(s["chg"] >= 2 for s in top), "그중 함께 움직이는 종목 2개 동반": sum(s["chg"] >= 2 and s.get("npeer", 0) >= 2 for s in top),
            "그중 1년 고점 93% 이상": sum(s["chg"] >= 2 and s.get("npeer", 0) >= 2 and bool((s.get("fs") or {}).get("nh")) for s in top)}


def main():
    t0, log, got = time.time(), io.StringIO(), {}
    dumps = json.dumps

    def spy(o, *a, **k):
        if isinstance(o, dict) and "catalog" in o:
            got["D"] = o
        return dumps(o, *a, **k)
    build.json.dumps = spy
    fail = None
    try:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            build.main()
    except BaseException as e:  # noqa: BLE001
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        fail = f"{type(e).__name__} {Path(tb.filename).name}:{tb.lineno}"
    build.json.dumps = dumps
    D = got.get("D") or {}
    S = D.get("stocks", []) + D.get("lite", [])
    keys = ("friday", "close_ab", "mover10", "ob", "highsec", "bnf")
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "분": round((time.time() - t0) / 60, 1), "실패": fail, "종목": len(S), "자세히": len(D.get("stocks", [])),
           "신호": {k: sum(any(g["key"] == k for g in s["signals"]) for s in S) for k in keys}, "추천": sum(bool((s.get("combo") or {}).get("pass")) for s in S), "내일 볼": len(D.get("pre", [])), "기준일": D.get("day"), "조건 부족": shorts(D),
           "친구 종목": {"종목": len(D.get("peers") or {}), "평균 수": round(sum(len(v) for v in (D.get("peers") or {}).values()) / 6 / max(1, len(D.get("peers") or {})), 1), "날": D.get("peers_day"), "오늘 2개 이상 함께 오름": sum(s.get("npeer", 0) >= 2 for s in S)},
           "영문 코드 종목": sum(bool(re.search("[A-Z]", s["code"])) for s in S if s.get("market", "KR") == "KR"), "내일 볼 종목에 ETF": sum(s["name"].upper().startswith(build.ETF_WORDS) for s in D.get("pre", [])),
           "이달의 지도": bool(D.get("month")), "시장 참여": D.get("breadth"), "ETF": (lambda e: {"조회": e.get("seen"), "거래 되는 것": e.get("live"), "묶음": len(e.get("rows") or []), "갈래": sorted({r["th"] for r in e.get("rows") or []}), "신호": sum(bool(r["sig"]) for r in e.get("rows") or []), "방산": sum(r["th"] == "방산·우주" for r in e.get("rows") or []), "코스피200": sum(r["th"] == "코스피200" for r in e.get("rows") or []), "인버스": [[v["k"], v["bad"], v.get("us"), v.get("next"), v.get("usday"), v.get("sig")] for v in e.get("inv") or []]})(D.get("etf") or {}), "보강 비교": bool(D.get("better")), "충격 표": bool((D.get("season") or {}).get("충격")),
           "주도 업종": [[d["d"], [[x["s"], x["n"], x["again"]] for x in d["sectors"]]] for d in D.get("leaders") or []],
           "돈의 이동": [{k: r[k] for k in ("s", "now", "was", "x", "r5", "r20", "nh", "tag", "q")} for r in ((D.get("rotation") or {}).get("rows") or [])[:16]], "분기": (D.get("rotation") or {}).get("quarters"),
           "뉴스 분야": [[t["k"], t["n"], t["gov"]] for t in D.get("tally") or []], "수급": sum(bool(s.get("flow")) for s in S), "몫 합계": round(sum(r["now"] for r in ((D.get("rotation") or {}).get("rows") or [])), 1), "미분류": sum(s.get("sector") == "미분류" for s in S),
           "오류": sorted({re.sub(r"^.*?: ", "", str(e))[:60] for e in D.get("errors", [])})[:8], "오류 수": len(D.get("errors", [])),
           "단계": re.findall(r"\[시간\] ([^:]+): 시작 후 ([\d.]+)분", log.getvalue())}
    f = build.ROOT / "site" / "index.html"
    res["화면 크기 MB"] = round(f.stat().st_size / 1e6, 1) if f.exists() else None
    OUT.write_text(dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("끝", res["분"], "분 · 실패", fail)


if __name__ == "__main__":
    main()
