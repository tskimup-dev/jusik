"""content/outlook.json ('2027 흐름')과 content/month.json ('이달의 지도·정책') 검사. 매주 조사 뒤 올리기 전에 실행:  python engine/check_outlook.py
틀린 곳이 하나라도 있으면 1로 끝남 → 그때는 올리지 않음."""
import json
import re
import sys
from datetime import date
from pathlib import Path

root = Path(__file__).resolve().parent.parent


def check(O, sectors, today=None):
    bad, today = [], today or date.today().isoformat()

    def need(ok, msg):
        if not ok:
            bad.append(msg)
        return ok

    def text(x, where, n=260):
        need(isinstance(x, str) and 0 < len(x.strip()) <= n, f"{where}: 글이 비었거나 {n}자를 넘음")
        need(not re.search(r"<\s*/?\s*[a-zA-Z]|javascript:", str(x)), f"{where}: 태그가 들어 있음")

    keys = {"checked", "about", "world", "fx", "ind", "brokers", "cal", "src"}
    if not need(isinstance(O, dict) and set(O) == keys, f"맨 바깥 항목은 {sorted(keys)} 여야 함"):
        return bad
    need(bool(re.fullmatch(r"\d{4}-\d\d-\d\d", str(O["checked"]))) and O["checked"] <= today, "checked: 날짜가 아니거나 미래")
    text(O["about"], "about")
    S = O["src"]
    need(isinstance(S, list) and 5 <= len(S) <= 60, "src: 5~60개여야 함")
    for i, x in enumerate(S):
        text(x.get("t"), f"src[{i}].t", 120), text(x.get("o"), f"src[{i}].o", 60)
        need(bool(re.match(r"https?://[^\s\"'<>]+$", str(x.get("u")))), f"src[{i}].u: 주소가 아님")

    def src(L, where):
        need(isinstance(L, list) and L and all(type(i) is int and 0 <= i < len(S) for i in L), f"{where}.src: 출처 번호가 없거나 범위를 벗어남")

    need(4 <= len(O["world"]) <= 9, "world: 4~9개")
    for w in O["world"]:
        for k in ("k", "now", "watch", "eff"):
            text(w.get(k), f"world {w.get('k')}.{k}")
        src(w.get("src"), f"world {w.get('k')}")
    F = O["fx"]
    text(F.get("now"), "fx.now")
    for k in ("why", "eff"):
        need(isinstance(F.get(k), list) and F[k], f"fx.{k}: 비어 있음")
        for x in F.get(k) or []:
            text(x, f"fx.{k}")
    need(isinstance(F.get("view"), list) and len(F["view"]) >= 2 and all(len(v) == 2 for v in F["view"]), "fx.view: 서로 다른 전망이 2개 이상이어야 함")
    src(F.get("src"), "fx")
    need(6 <= len(O["ind"]) <= 14, "ind: 6~14개")
    for x in O["ind"]:
        text(x.get("k"), "ind.k", 30), text(x.get("why"), f"ind {x.get('k')}.why")
        need(type(x.get("say")) is int and x["say"] >= 1, f"ind {x.get('k')}.say: 1 이상의 수")
        need(bool(x.get("sec")) and all(s in sectors for s in x["sec"]), f"ind {x.get('k')}.sec: 없는 업종 이름 {[s for s in x.get('sec') or [] if s not in sectors]}")
        src(x.get("src"), f"ind {x.get('k')}")
    text(O["brokers"].get("t"), "brokers.t"), text(O["brokers"].get("risk"), "brokers.risk"), src(O["brokers"].get("src"), "brokers")
    C = O["cal"]
    need(5 <= len(C) <= 40 and [c[0] for c in C] == sorted(c[0] for c in C), "cal: 5~40개, 날짜 순서")
    need(sum(c[0] >= today for c in C) >= 3, "cal: 앞으로의 일정이 3개도 안 됨")
    for c in C:
        need(len(c) == 5 and bool(re.fullmatch(r"\d{4}-\d\d-\d\d", c[0])), f"cal {c}: 형식")
        text(c[1], "cal 날짜 글", 20), text(c[2], "cal 내용", 120), text(c[3], "cal 분야", 30)
        need(c[4] is None or type(c[4]) is int and 0 <= c[4] < len(S), f"cal {c[2]}: 출처 번호")
    return bad


def check_month(M, sectors, today=None):
    """content/month.json ('이달의 지도·정책' 화면 자료) 검사"""
    bad, today = [], today or date.today().isoformat()

    def need(ok, msg):
        if not ok:
            bad.append("이달의 지도 " + msg)

    def text(x, where, n=300):
        need(isinstance(x, str) and 0 < len(x.strip()) <= n and not re.search(r"<\s*/?\s*[a-zA-Z]|javascript:", x), f"{where}: 글이 비었거나 너무 길거나 태그가 있음")
    day = lambda d: bool(re.fullmatch(r"\d{4}-\d\d-\d\d", str(d)))  # noqa: E731
    need(set(M) == {"checked", "until", "title", "alert", "war", "sobo", "policy", "days", "view", "src"}, "항목 이름이 다름")
    if bad:
        return bad
    S = M["src"]
    ref = lambda L, w: need(bool(L) and all(type(i) is int and 0 <= i < len(S) for i in L), f"{w}: 출처 번호")  # noqa: E731
    need(day(M["checked"]) and M["checked"] <= today and day(M["until"]) and M["until"] >= M["checked"], "날짜")
    need(M["alert"] is None or day(M["alert"]["until"]), "alert 날짜 (알릴 것이 없으면 null)")
    if M["alert"]:
        text(M["alert"]["t"], "alert.t"), text(M["alert"]["s"], "alert.s")
    for x in M["war"]["now"]:
        text(x, "war.now")
    for a, b in M["war"]["ifs"]:
        text(a, "war.ifs"), text(b, "war.ifs")
    ref(M["war"]["src"], "war")
    for k, keys in (("sobo", ("k", "why", "bad")), ("policy", ("k", "st", "when", "say"))):
        need(3 <= len(M[k]) <= 12, f"{k}: 3~12개")
        for x in M[k]:
            for q in keys:
                text(x.get(q), f"{k} {x.get('k')}.{q}")
            need(bool(x.get("sec")) and all(s in sectors for s in x["sec"]), f"{k} {x.get('k')}: 없는 업종 이름 {[s for s in x.get('sec') or [] if s not in sectors]}")
            ref(x.get("src"), f"{k} {x.get('k')}")
    need([c[0] for c in M["days"]] == sorted(c[0] for c in M["days"]) and all(len(c) == 4 and day(c[0]) for c in M["days"]), "days: 날짜 순서와 형식")
    for v in M["view"]:
        text(v[0], "view"), text(v[1], "view"), ref([v[2]], "view")
    for i, x in enumerate(S):
        text(x.get("t"), f"src[{i}].t", 120), text(x.get("o"), f"src[{i}].o", 60)
        need(bool(re.match(r"https?://[^\s\"'<>]+$", str(x.get("u")))), f"src[{i}].u: 주소가 아님")
    return bad


if __name__ == "__main__":
    O = json.loads((root / "content/outlook.json").read_text(encoding="utf-8"))
    names = set(json.loads((root / "lab/sector_map.json").read_text(encoding="utf-8"))["map"].values())
    bad = check(O, names)
    M = root / "content/month.json"
    if M.exists():
        bad += check_month(json.loads(M.read_text(encoding="utf-8")), names)
    print("\n".join("틀림: " + b for b in bad) or f"통과 · 조사일 {O['checked']} · 분야 {len(O['ind'])}개 · 일정 {len(O['cal'])}개 · 출처 {len(O['src'])}개")
    sys.exit(bool(bad))
