#!/usr/bin/env python3
"""
대시보드 생성기 (GitHub Actions에서 매일 실행)

  python engine/build.py           # 실데이터: 환경변수 SITE_PASSWORD 필수, PORTFOLIO_JSON(없으면 portfolio.json)
  python engine/build.py --demo    # 가짜 데이터로 화면 미리보기 (비밀번호: demo)

결과: site/index.html (내용 전체가 비밀번호로 AES-256 암호화됨)
"""
import base64
import gzip
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data  # noqa: E402
import universe  # noqa: E402
import extra  # noqa: E402
import news  # noqa: E402
from analyze import ETF_WORDS, analyze, settle, strategy_catalog  # noqa: E402
from ind import prepare, regime  # noqa: E402
import rotation  # noqa: E402
import peers  # noqa: E402
import etf  # noqa: E402
import events  # noqa: E402
import reading  # noqa: E402
import supply  # noqa: E402
from strategies import BY_KEY, market_ctx  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))


_KEY = {}


def encrypt(payload: bytes, password: str) -> dict:
    """같은 비밀번호·솔트로 파생한 키를 재사용 (브라우저도 한 번만 파생)"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    it = 250_000
    if not _KEY:
        _KEY["salt"] = os.urandom(16)
        _KEY["key"] = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=_KEY["salt"], iterations=it).derive(password.encode())
    iv = os.urandom(12)
    ct = AESGCM(_KEY["key"]).encrypt(iv, payload, None)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"v": 1, "iter": it, "salt": b64(_KEY["salt"]), "iv": b64(iv), "ct": b64(ct)}


def load_portfolio(demo):
    if demo:
        return json.loads((ROOT / "portfolio.example.json").read_text(encoding="utf-8"))
    env = os.environ.get("PORTFOLIO_JSON", "").strip()
    if env:
        return json.loads(env)
    p = ROOT / "portfolio.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    raise SystemExit("포트폴리오가 없습니다: PORTFOLIO_JSON 시크릿 또는 portfolio.json 을 만드세요.")


def half_drop(B):
    """김종봉 반토막 전략: 지수 최고 종가 대비 하락률과 분할 매수 단계"""
    c, bars = B["c"], B["bars"]
    i = len(c) - 1
    pk = max(range(len(c)), key=lambda k: c[k])
    peak = c[pk]
    dd = c[i] / peak - 1
    hi1y = max(c[max(0, i - 249):i + 1])
    if dd <= -0.65:
        st = "3차 매수 구간 (최고점 −65% 이하)"
    elif dd <= -0.57:
        st = "2차 매수 구간 (최고점 −57% 이하)"
    elif dd <= -0.50:
        st = "반토막 도달 → 장기 자금 1차 분할 매수"
    elif dd <= -0.35:
        st = "반토막 접근 → 장기 자금 준비, 반토막 가격에 1차 예약"
    elif dd <= -0.20:
        st = "약세장 → 현금 30% 이상 유지"
    else:
        st = "평상시 → 하락장 대비 현금 30% 유지, 몰빵 금지"
    return {"peak": round(peak, 2), "peak_d": bars[pk]["d"], "dd": round(dd * 100, 1), "dd1y": round((c[i] / hi1y - 1) * 100, 1),
            "half": round(peak * 0.5, 2), "lv2": round(peak * 0.43, 2), "lv3": round(peak * 0.35, 2), "stage": st,
            "nh120": c[i] >= max(c[max(0, i - 119):i + 1]) * 0.97,
            "pk_age": i - max(range(max(0, i - 249), i + 1), key=lambda k: c[k])}


PHASES = {}
PH_ORDER = {"방어": 0, "보통": 1, "과열": 2, "공격": 3}


def market_phase():
    """시장 단계: 지수들 중 가장 약한 쪽 (방어 < 보통 < 과열 < 공격)"""
    return {mk: min(v, key=lambda x: PH_ORDER[x]) for mk, v in PHASES.items()}


def money_raw(B):
    """돈의 흐름 재료: 3·6개월 수익률, 거래대금 급증, 52주 고가 근접, 50일선 위"""
    c, v = B["c"], B["v"]
    i = len(c) - 1
    r = lambda k: (c[i] / c[i - k] - 1) * 100 if i >= k and c[i - k] else None  # noqa: E731
    val = [a * b for a, b in zip(c, v)]
    v5 = sum(val[-5:]) / 5
    v50 = sum(val[-50:]) / min(50, len(val))
    hi = max(B["h"][-250:])
    return {"r63": r(63), "r126": r(126), "val5": v5, "surge": round(v5 / v50, 2) if v50 else 0,
            "near": c[i] >= hi * 0.85, "above50": bool(B["sma50"][i] and c[i] > B["sma50"][i]),
            "r5": r(5), "r21": r(21)}


def money_scores(stocks, pools, smart):
    """돈의 흐름 점수 0~10: RS 백분위, 거래대금 급증·순위, 외국인+기관, 52주 고가 근접"""
    import bisect
    for mk, pl in pools.items():
        pl["rs"].sort()
        pl["val"].sort(reverse=True)
    for s in stocks:
        mr = s.get("mraw")
        if not mr:
            continue
        pl = pools.get(s["market"], {"rs": [], "val": []})
        rsv = rs_value(mr)
        pct = round(bisect.bisect_left(pl["rs"], rsv) / max(1, len(pl["rs"])) * 100) if rsv is not None else 0
        sc, why = 0, []
        # 16차 점검: 상대강도는 3년 동안 다음 5일 수익을 못 맞힘(최근 3개월은 반대) → 3점에서 1점으로
        if pct >= 80:
            sc += 1; why.append(f"상대강도 상위 {100 - pct}% +1")
        if mr["surge"] >= 2:
            sc += 2; why.append(f"거래대금 {mr['surge']:.1f}배 급증 +2")
        rank = bisect.bisect_left([-x for x in pl["val"]], -mr["val5"]) + 1 if pl["val"] else 999
        if rank <= 100:
            sc += 1; why.append(f"거래대금 순위 {rank}위 +1")
        fl = s.get("flow")
        if s["market"] == "KR":
            d5 = (fl or {}).get("days", [])[:5]
            net = [x[1] + x[2] for x in d5]
            if (net and sum(1 for x in net if x > 0) >= 3 and sum(net) > 0) or s["code"] in smart:
                sc += 2; why.append("외국인·기관 순매수 우위 +2" if net else "외국인·기관 순매수 상위 +2")
            if fl and fl.get("cum", 0) > 0:
                sc += 1; why.append("20일 누적 순매수 +1")
        if mr["near"]:  # 16차 점검: 3년(최근 3개월 제외) 다음 5일 +0.33%p로 가장 나았음 → 2점
            sc += 2; why.append("52주 고가 15% 이내 +2")
        s["money"] = {"score": min(sc, 10), "rs": pct, "surge": mr["surge"], "why": why}


def rs_value(mr):
    """오닐식 상대강도 재료: 3개월 2배 가중 + 6개월"""
    if mr.get("r63") is None:
        return None
    return mr["r63"] * 2 + (mr.get("r126") if mr.get("r126") is not None else mr["r63"])


def sector_strength(stocks):
    """섹터 강도 순위: 1·4·12주 수익률 + 거래대금 증가 + 50일선 위 종목 비율 → 시장 안 백분위"""
    import statistics as st_
    agg = {}
    for s in stocks:
        mr = s.get("mraw")
        if not mr or not s.get("sector") or s["sector"] == "미분류" or mr.get("r63") is None:
            continue
        agg.setdefault((s["market"], s["sector"]), []).append(mr)
    rows = []
    for (mk, sec), L in agg.items():
        if len(L) < 3:
            continue
        med = lambda k: st_.median([x[k] for x in L if x.get(k) is not None] or [0])  # noqa: E731
        score = med("r5") * 0.5 + med("r21") + med("r63") * 0.5 + (med("surge") - 1) * 10 + (sum(x["above50"] for x in L) / len(L)) * 20
        rows.append({"market": mk, "sector": sec, "n": len(L), "r5": round(med("r5"), 1), "r21": round(med("r21"), 1),
                     "r63": round(med("r63"), 1), "surge": round(med("surge"), 2),
                     "breadth": round(sum(x["above50"] for x in L) / len(L) * 100), "score": round(score, 1)})
    out = {}
    for mk in ("KR", "US"):
        R = sorted([r for r in rows if r["market"] == mk], key=lambda r: -r["score"])
        for k, r in enumerate(R):
            r["rank"] = k + 1
            r["pct"] = round((1 - k / max(1, len(R))) * 100)
            r["zone"] = "상위" if k < max(1, round(len(R) * 0.3)) else ("하위" if k >= len(R) - round(len(R) * 0.3) else "중간")
        out[mk] = R
    return out


def market_overview(demo, count, errors):
    out, ok = [], {"KR": True, "US": True}
    for k, idx in enumerate(data.INDICES):
        try:
            long = max(count, 2000)  # 반토막 전략: 몇 년 치 최고점이 필요
            bars = data.demo_daily(900 + k, long, 2500) if demo else data.index_daily(idx, long)
            B = prepare(bars)
            i = len(bars) - 1
            reg = regime(B, i)
            above50 = B["sma50"][i] is not None and B["c"][i] > B["sma50"][i]
            up50 = B["sma50"][i] is not None and B["sma50"][i] > B["sma50"][i - 5]
            up200 = B["sma200"][i] is not None and B["sma200"][i] > B["sma200"][i - 20]
            health = sum([above50, up50, up200])
            above5 = B["sma5"][i] is not None and B["c"][i] > B["sma5"][i]
            good = health >= 2
            mk = "KR" if idx["code"] in ("^KS11", "^KQ11") else "US"
            ok[mk] = ok[mk] and good
            s60 = B["sma60"][i]
            ext = (B["c"][i] / s60 - 1) * 100 if s60 else 0
            if s60 and B["c"][i] < s60:
                ph = "방어"
            elif above50 and up50:
                ph = "과열" if ext > 8 else "공격"
            else:
                ph = "보통"
            PHASES.setdefault(mk, []).append(ph)
            out.append({"name": idx["name"], "price": round(B["c"][i], 2),
                        "chg": round((B["c"][i] / B["c"][i - 1] - 1) * 100, 2), "regime": reg,
                        "above200": B["sma200"][i] is not None and B["c"][i] > B["sma200"][i],
                        "above50": above50, "good": good, "health": health, "up50": up50, "up200": up200,
                        "above5": above5, "mk": mk, "phase": ph, "ext60": round(ext, 1),
                        "r5": round((B["c"][i] / B["c"][i - 5] - 1) * 100, 2), "r21": round((B["c"][i] / B["c"][i - 21] - 1) * 100, 2),
                        "r63": round((B["c"][i] / B["c"][i - 63] - 1) * 100, 2),
                        "spark": [round(x, 2) for x in B["c"][-60:]], **half_drop(B)})
        except Exception as e:  # noqa: BLE001
            errors.append(f"지수 {idx['name']}: {e}")
    # 김종봉: 코스피만 오르고 코스닥이 전고점을 못 넘으면 쏠림(버블) 경고
    by = {x["name"]: x for x in out}
    for a, b in (("코스피", "코스닥"), ("S&P 500", "나스닥")):
        if a in by and b in by and by[a].get("nh120") and by[b].get("dd1y", 0) <= -10 and by[b].get("pk_age", 0) >= 40:
            by[a]["warn"] = f"{a}는 고점권인데 {b}는 1년 고점보다 {by[b]['dd1y']}% 아래 → 소수 대형주 쏠림, 고점 경고 (김종봉)"
    return out, ok


DISCOVER_DEFAULT = {"kr_up": 8, "kr_value": 0, "kr_div": 0, "kr_foreign": 8, "kr_ipo": 6,  # 단타·스윙용: 가치·배당 목록은 끔
                    "us_up": 0, "us_active": 0, "us_div": 0, "max_total": 90}
# 18차(2026-12-17): 개별 종목은 국장만. 미국은 지수·시장 단계·매크로·섹터 강도(시장 흐름)만 봄
INDIVIDUAL_MARKETS = ("KR",)


def demo_discover():
    pick = lambda cat, rows: [{"code": c, "name": n, "market": m, "metric": x} for c, n, m, x in rows]  # noqa: E731
    return {"kr_up": pick("kr_up", [("D00101", "데모상승A", "KR", "+12.3%"), ("D00102", "데모상승B", "KR", "+8.1%")]),
            "kr_div": pick("kr_div", [("D00201", "데모배당A", "KR", "배당 6.10%")]),
            "kr_foreign": pick("kr_foreign", [("D00301", "데모외인A", "KR", "외인 55.2%")]),
            "kr_ipo": pick("kr_ipo", [("D00401", "데모신규A", "KR", "최근 4개월 상장")]),
            "us_up": pick("us_up", [("DMUS1", "Demo Gainer", "US", "+15.2%")]),
            "us_div": pick("us_div", [("DMUS2", "Demo Dividend", "US", "배당 4.20%")])}


def _pct_rank(vals):
    srt = sorted(v for v in vals if v is not None)
    return lambda v: 0.5 if v is None or not srt else sum(1 for x in srt if x <= v) / len(srt)


def pre_board(stocks, ctx):
    """내일 볼 종목: 종가 신호(2위 규칙)의 자리에는 왔고 오늘의 힘만 아직인 종목. 오늘 업종이 함께 오른 것 → 평소 거래대금 큰 순"""
    out = []
    for s in stocks:
        p = s.get("pre")
        if not p or any(g["passed"] for g in s["signals"]) or s["name"].upper().startswith(ETF_WORDS):
            s["pre"] = None
            continue
        n = ctx["npeer"].get(s["code"], 0)
        if n >= 2:
            p["why"].append(f"오늘 함께 움직이는 종목 {n}개가 같이 올라요")
        if s.get("krx_warn"):
            p["why"].append(f"⚠ 거래소 {s['krx_warn']['level']}")
        p["nsec"] = n
        out.append({"code": s["code"], "name": s["name"], "market": s["market"], "sector": s.get("sector"), "price": s["price"], "chg": s["chg"],
                    "kind": (s.get("style") or {}).get("kind"), "money": (s.get("money") or {}).get("score", 0), **p})
    out.sort(key=lambda x: (-(x["nsec"] >= 2), -x["v20"]))
    return out[:40]


def sector_table(stocks, indices, key="sector", market="KR", min_n=3):
    bench = next((x for x in indices if x.get("mk") == market and x["name"] in ("코스피", "S&P 500")), None)
    groups = {}
    for s in stocks:
        if s["market"] != market or not s.get(key) or s.get(key) == "미분류":
            continue
        groups.setdefault(s[key], []).append(s)
    rows = []
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None  # noqa: E731
    for name, mem in groups.items():
        if len(mem) < min_n:
            continue
        fs = [m["fs"] for m in mem]
        r5, r21, r63 = (avg([f[k] for f in fs if f[k] is not None]) for k in ("r5", "r21", "r63"))
        vis = sorted(f["vi"] for f in fs if f["vi"])
        lead = sorted([m for m in mem if m["fs"]["a50"] and m["fs"]["r63"] is not None],
                      key=lambda m: (m["fs"]["nh"], (m["fs"]["r63"] or 0) + (m["fs"]["r21"] or 0)), reverse=True)[:3]
        rows.append({"name": name, "n": len(mem), "r5": r5, "r21": r21, "r63": r63,
                     "rs21": round(r21 - bench["r21"], 2) if bench and r21 is not None else r21,
                     "rs63": round(r63 - bench["r63"], 2) if bench and r63 is not None else r63,
                     "b50": round(sum(f["a50"] for f in fs) / len(fs) * 100), "b200": round(sum(f["a200"] for f in fs) / len(fs) * 100),
                     "nh": sum(f["nh"] for f in fs), "nh10": sum(f["nh10"] for f in fs),
                     "vi": vis[len(vis) // 2] if vis else None,
                     "buys": sum(1 for m in mem if m["signals"]), "strong": sum(1 for m in mem if m["buy_level"] == "강한 매수"),
                     "leaders": [m["code"] for m in lead], "members": [m["code"] for m in mem]})
    if not rows:
        return []
    P = {k: _pct_rank([r[k] for r in rows]) for k in ("rs63", "rs21", "b50", "vi")}
    nhr = _pct_rank([r["nh"] / r["n"] for r in rows])
    br = _pct_rank([r["buys"] / r["n"] for r in rows])
    for r in rows:
        p63, p21 = P["rs63"](r["rs63"]), P["rs21"](r["rs21"])
        r["score"] = round(100 * (0.30 * p63 + 0.20 * p21 + 0.15 * P["b50"](r["b50"]) + 0.15 * nhr(r["nh"] / r["n"])
                                  + 0.10 * P["vi"](r["vi"]) + 0.10 * br(r["buys"] / r["n"])))
        r["tag"] = ("주도" if r["score"] >= 70 and (r["rs63"] or 0) > 0 else
                    "떠오름" if p21 >= 0.7 and p63 < 0.5 else "약세" if r["score"] < 30 else "")
    rows.sort(key=lambda r: -r["score"])
    return rows


def _decrypt(enc, password):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    d = base64.b64decode
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=d(enc["salt"]), iterations=enc["iter"]).derive(password.encode())
    return AESGCM(key).decrypt(d(enc["iv"]), d(enc["ct"]), None)


def load_history(demo, closes, pw=""):
    """지난 추천 기록: 배포된 사이트의 hist.json(암호화)을 받아 이어 씀"""
    if demo:  # 데모: 3일 전·1일 전에 추천했다고 가정한 가짜 기록
        out = []
        for back, day in ((3, "데모-3일 전"), (1, "데모-어제")):
            picks = [{"code": c, "name": c, "market": "KR", "price": v[-1 - back][1], "bd": v[-1 - back][0], "score": 5 - k}
                     for k, (c, v) in enumerate(list(closes.items())[:5])]
            out.append({"day": day, "t": day, "buy": picks[:3], "sell": picks[3:]})
        return out
    import requests
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return []
    owner, name = repo.split("/", 1)
    try:
        r = requests.get(f"https://{owner.lower()}.github.io/{name}/hist.json", timeout=20)
        if r.status_code != 200:
            print(f"[기록] 이전 기록 없음 (HTTP {r.status_code}) — 오늘부터 쌓아요")
            return []
        hist = json.loads(gzip.decompress(_decrypt(r.json(), pw)))
        # 18차: 개별 종목은 국장만 — 예전 기록에 남은 미국 종목 추천은 지움
        n0 = sum(len(h.get(k, [])) for h in hist for k in ("buy", "sell"))
        for h in hist:
            for k in ("buy", "sell"):
                h[k] = [p for p in h.get(k, []) if p.get("market", "KR") in INDIVIDUAL_MARKETS]
        n1 = sum(len(h.get(k, [])) for h in hist for k in ("buy", "sell"))
        if n1 < n0:
            print(f"[기록] 예전 미국 종목 추천 {n0 - n1}건 지움 (국장만)")
        return hist
    except Exception as e:  # noqa: BLE001
        print(f"[기록] 이전 기록 불러오기 실패: {e}")
        return []


def snapshot(stocks, now):
    """오늘 추천 기록 (쓰는 규칙 1·2위의 신호만, 거래대금 큰 순)"""
    hm = now.hour * 60 + now.minute
    mid = now.weekday() < 5 and 9 * 60 <= hm < 15 * 60 + 30     # 장중에 만든 것은 종가가 아니라 성적에서 뺌
    b = sorted([s for s in stocks if (s.get("combo") or {}).get("pass")], key=lambda s: -s["combo"]["buy"])[:20]
    return {"day": now.strftime("%Y-%m-%d"), "t": now.strftime("%m/%d %H:%M"), "sell": [],
            "buy": [{"code": s["code"], "name": s["name"], "market": s["market"], "price": s["price"], "bd": s["date"], "score": s["combo"]["buy"],
                     "r": next(g["key"] for g in s["signals"] if g["passed"]), "mid": mid} for s in b]}


def outcome(p, bars):
    """추천한 날 종가에 샀다면 규칙대로 언제 팔렸는지. bars [(날짜,종가,시가,고가,저가)] 추천일 다음 날부터"""
    x, e = BY_KEY[p["r"]].exit, p["price"]
    for n, (d, c, o, h, l) in enumerate(bars, 1):
        if x.get("morning"):
            return "다음 날 아침 매도", o, d
        if l <= e * (1 - x["sl"] / 100):
            return "손절", min(o, e * (1 - x["sl"] / 100)), d
        if h >= e * (1 + x["tp"] / 100):
            return "익절", max(o, e * (1 + x["tp"] / 100)), d
        if n >= x["hold"]:
            return f"{x['hold']}일 정리", c, d
    return "보유 중", None, None


def track_history(hist, closes):
    """지난 추천이 그 뒤 어떻게 움직였는지: 추천가 대비 매일 종가 수익률 + 규칙대로 팔았다면"""
    out, stat = [], {}
    for h in hist[::-1][:30]:
        day = {"day": h["day"], "t": h["t"], "buy": [], "sell": []}
        for p in h["buy"]:
            cl = closes.get(p["code"])
            if not cl or not p.get("price"):
                continue
            after = [x for x in cl if str(x[0]) > str(p.get("bd", ""))]
            q = {**p, "now": cl[-1][1], "ret": round((cl[-1][1] / p["price"] - 1) * 100, 2), "path": [round((x[1] / p["price"] - 1) * 100, 2) for x in after][:20]}
            if p.get("r") in BY_KEY and BY_KEY[p["r"]].passed:
                why, px, d = outcome(p, after)
                q.update(end=why, end_d=d, end_ret=round((px / p["price"] - 1) * 100 - .5, 2) if px else None)
                if px and not p.get("mid"):
                    stat.setdefault(p["r"], []).append(q["end_ret"])
            day["buy"].append(q)
        out.append(day)
    return out, {k: {"n": len(v), "win": round(100 * sum(x > 0 for x in v) / len(v)), "avg": round(sum(v) / len(v), 2)} for k, v in stat.items()}


def money_board(stocks):
    """돈이 몰리는 종목: 돈의 흐름 6점 이상 (차트 신호가 없어도)"""
    L = [s for s in stocks if (s.get("money") or {}).get("score", 0) >= 6]
    L.sort(key=lambda s: (-s["money"]["score"], -s["money"]["rs"]))
    return [{"code": s["code"], "name": s["name"], "market": s["market"], "sector": s.get("sector"),
             "price": s["price"], "money": s["money"], "sig": len(s["signals"]), "pass": (s.get("combo") or {}).get("pass"),
             "pre": bool(s.get("pre")), "kind": (s.get("style") or {}).get("kind")} for s in L[:60]]


def combo_scores(stocks, sec_rank=None, phase=None):
    """추천 순서 = 쓰는 규칙(1·2위) 신호가 난 종목을 오늘 거래대금이 큰 순으로 (순위 시험에서 쓴 방식 그대로).
    섹터 강도·돈의 흐름 점수·시장 단계는 참고로 적기만 하고 순서나 통과에는 쓰지 않음"""
    zone = {(r["market"], r["sector"]): r for r in (sec_rank or {}).get("KR", [])}
    for s in stocks:
        m = s["market"]
        ok = [g for g in s["signals"] if g["passed"]]
        money = (s.get("money") or {}).get("score", 0)
        rk = s.get("val_rank")
        why = []
        if ok:
            why.append(f"거래대금 {rk + 1}위" if rk is not None else "거래대금 순위 모름")
            why.append(f"함께 움직이는 종목 {s.get('npeer', 0)}개 동반 상승")
            if len(ok) > 1:
                why.append("함께 맞은 규칙: " + ", ".join(g["short"] for g in ok[1:]))
            z = zone.get((m, s.get("sector")))
            if z:
                why.append(f"참고: 업종 강도 {z['rank']}위 ({z['zone']})")
            why.append(f"참고: 돈의 흐름 {money}점")
            if s.get("krx_warn"):
                why.append(f"⚠ 거래소 {s['krx_warn']['level']} — 거래 제한·급변동 주의")
        s["combo"] = {"buy": round(max(.1, 10 - (rk if rk is not None else 99) / 10), 1) if ok else 0, "sell": 0, "why_b": why, "why_s": [], "pass": bool(ok), "gate": [], "codes": [],
                      "money": money, "need": 0, "chart": 0, "phase": (phase or {}).get(m, "보통")}


def slim(s):
    """가볍게 저장하는 전체 훑기 종목(신호 없음)은 화면에 필요한 것만 — 2,500개 넘게 담아도 휴대폰에서 열리게"""
    if not s.get("light"):
        return s
    v = s.get("virt") or {}
    out = {k: s[k] for k in ("code", "name", "market", "date", "price", "chg", "regime", "above200", "atr", "adr", "signals", "buy_level",
                             "pre", "tier", "light", "val_rank", "nsec", "npeer", "pals", "source", "tags", "consensus", "sector", "industry", "money", "combo", "fs", "data_bad")
           if k in s}
    out["virt"] = {"score": v.get("score", 0), "level": v.get("level", ""),
                   "items": [{"rule": i.get("rule"), "hit": True} for i in v.get("items", []) if i.get("hit")][:6]}
    st = s.get("style") or {}
    out["style"] = {k: st[k] for k in ("kind", "adr", "r1y", "mdd") if k in st} or None
    f = s.get("fund")
    if f:
        out["fund"] = {"tot": f.get("tot"), "cons": f.get("cons"), "deal": f.get("deal"), "peers": (f.get("peers") or [])[:3],
                       "res": (f.get("res") or [])[:3]}
    out["backtest"], out["chart"], out["flow"] = {}, None, None
    return out


def _cons(fund):
    c = (fund or {}).get("cons") or {}
    return {"target": c.get("target"), "opinion": c.get("opinion")} if c.get("target") else None


def demo_fund(it, bars):
    p = bars[-1]["c"]
    return {"tot": [["시총", "1조 2,345억"], ["PER", "12.3배"], ["PBR", "1.1배"], ["배당수익률", "1.8%"], ["외인소진율", "23.4%"],
                    ["52주 최고", f"{p * 1.3:,.0f}"], ["52주 최저", f"{p * 0.7:,.0f}"]],
            "cons": {"target": round(p * 1.2), "opinion": "매수", "date": "2026-12-10"},
            "res": [{"t": "데모 리포트: 실적 개선 기대", "b": "데모증권", "d": "2026-12-10", "id": 1}],
            "peers": [{"c": "D00101", "n": "데모상승A", "chg": 1.2, "cap": "5,000", "r3m": "12.3"}],
            "deal": [["20261217", 12000, -3000, -9000, 23.4], ["20261216", 8000, 2000, -10000, 23.3]], "ind": "278"}


def demo_fin():
    t = {"cols": [{"k": "2023", "t": "2023.12.", "e": False}, {"k": "2024", "t": "2024.12.", "e": False}, {"k": "2025", "t": "2025.12.", "e": True}],
         "rows": [["매출액", ["1,000", "1,200", "1,350"]], ["영업이익", ["100", "130", "160"]], ["당기순이익", ["70", "95", "120"]],
                  ["ROE", ["8.1", "9.5", "10.2"]], ["부채비율", ["80", "75", "70"]]], "summary": ["데모: 매출이 늘고 있어요"]}
    return {"y": t, "q": t}


from concurrent.futures import ThreadPoolExecutor  # noqa: E402
XPOOL = ThreadPoolExecutor(3)  # 신호 종목의 재무(연간·분기)·종목 뉴스를 동시에 받는 데 씀

FETCH_WORKERS = 3   # 일봉을 동시에 받는 수 (네이버에 무리 주지 않게 작게)
FETCH_AHEAD = 30    # 분석보다 앞서 미리 받아 둘 종목 수 (메모리 지킴)


class Prefetch:
    """일봉을 분석보다 몇 종목 앞서 미리 받아 둠 — 네트워크 기다리는 시간을 분석 시간과 겹쳐서 전체 시간을 줄임"""

    def __init__(self, items, fn, want, workers=FETCH_WORKERS, ahead=FETCH_AHEAD):
        from concurrent.futures import ThreadPoolExecutor
        self.items, self.fn, self.want, self.ahead = items, fn, want, ahead
        self.ex = ThreadPoolExecutor(workers)
        self.fut, self.nxt = {}, 0

    def get(self, i):
        while self.nxt < len(self.items) and self.nxt <= i + self.ahead:
            if self.want(self.items[self.nxt]):
                self.fut[self.nxt] = self.ex.submit(self.fn, self.items[self.nxt])
            self.nxt += 1
        f = self.fut.pop(i, None)
        return f.result() if f else self.fn(self.items[i])

    def close(self):
        self.ex.shutdown(wait=False, cancel_futures=True)


def load_json(name):
    try:
        return json.loads((ROOT / name).read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"[자료] {name} 못 읽음: {type(e).__name__}")
        return None


def breadth(today, friend, groups, day, indices):
    """시장 참여: 지수와 상관없이 실제로 몇 %의 종목이 올랐는지, 20일선 위에 있는지, 한 달 동안 지수와 종목 평균이 얼마나 벌어졌는지 (참고 표시만)"""
    out, by = [], {x["name"]: x for x in indices or []}
    for name, label in (("코스피", "코스피 전체"), ("코스닥", "코스닥 전체")):
        codes = [x["code"] for x in groups.get(label) or [] if x["code"] in today and today[x["code"]][0] == day and today[x["code"]][1] > 0]
        if len(codes) < 100:
            continue
        chg = sorted(today[k][2] for k in codes)
        C = [list(friend[k]["c"].values()) for k in codes if k in friend]
        over = [v[-1] > sum(v[-20:]) / 20 for v in C if len(v) >= 20]
        cut = lambda a, b: max(-.3, min(.3, b / a - 1))  # noqa: E731
        m = 1.
        for q in range(21, 0, -1):
            r = [cut(v[-q - 1], v[-q]) for v in C if len(v) > 21]
            m *= 1 + sum(r) / len(r) if r else 1
        ix = (by.get(name) or {}).get("r21")
        out.append({"k": name, "n": len(codes), "up": round(100 * sum(c > 0 for c in chg) / len(codes)), "avg": round(100 * sum(max(-.3, min(.3, c)) for c in chg) / len(codes), 2),
                    "ma20": round(100 * sum(over) / len(over)) if over else None, "m21": round((m - 1) * 100, 1), "ix21": ix, "gap": round(ix - (m - 1) * 100, 1) if ix is not None else None})
    return out


def load_inverse():
    d = load_json("lab/inverse_result.json")
    if not d:
        return None
    T = d["코스피200"]["표"]
    d2 = load_json("lab/inverse2_result.json") or {}
    real = d2.get("코스피200 실제 주문 방식(3일·−5%·+20%)")
    return {"real": real, "more": len((d2.get("코스피200") or {}).get("표") or []), "tried": len(T), "pass": len(d["통과"]), "hold": d["코스피200"]["그냥 보유(인버스)"], "lose": sum(r["옛날"]["avg"] <= 0 or r["최근"]["avg"] <= 0 for r in T),
            "table": [[r["이름"], r["옛날"]["n"], r["옛날"]["avg"], r["최근"]["n"], r["최근"]["avg"], r["2026년"]["n"], r["2026년"]["avg"] if r["2026년"]["n"] else None] for r in T]}


def load_etf():
    """ETF 시험(etf_lab) 요약: 두 기간·네 토막·최근 1년 대신 2026년, 그냥 들고 있었을 때"""
    d = load_json("lab/etf_result.json")
    if not d:
        return None
    T = {r["이름"]: r for r in d["표"]}
    return {"at": d["at"], "n": d["ETF"], "hold": d["코스피200 그냥 보유"], "span": d["기간"], "fake": d["가짜 규칙 통과"], "tried": len(d["표"]), "shake": {"버틴 수": d["흔들기"]["버틴 수"], "개수": d["흔들기"]["개수"], "해마다": [[k, v] for k, v in d["흔들기"]["해마다"].items()]} if d.get("흔들기") else None, "inv": load_inverse(),
            "r": {k: {w: {x: T[v][w][x] for x in ("n", "win", "avg", "total", "mdd", "sharpe")} for w in ("옛날", "최근", "2026년")} | {"why": T[v]["못 넘은 기준"], "luck": T[v]["아무 날보다"]} for k, v in etf.LAB.items() if v in T},
            "table": [[r["이름"], r["옛날"]["n"], r["옛날"]["avg"], r["옛날"]["mdd"], r["최근"]["n"], r["최근"]["avg"], r["최근"]["mdd"], r["못 넘은 기준"]] for r in d["표"]]}


def load_better():
    """2027-01-02 규칙 보강 전후 비교 (combine_lab·improve_lab·review_lab 에서 화면에 쓰는 것만)"""
    c, i, r, n = (load_json(f"lab/{k}_result.json") for k in ("combine", "improve", "review", "nextday"))
    if not c or not c.get("고른 것"):
        return None
    keep = lambda x: {k: x[k] for k in ("이름", "옛날", "최근", "최근 1년", "네 토막 샤프", "흔들기", "통과") if k in x}  # noqa: E731
    by = {x["이름"]: x for x in c["표"]}
    fail = [{"n": x["이름"], "a": x["옛날"], "b": x["최근"]} for x in (i or {}).get("새 규칙", [])] if i else []
    return {"at": c["at"], "span": c["기간"], "pick": c["고른 것"], "grid": c["친구 종목 숫자 바꿔도 나음"], "old": keep(by["원래"]), "new": keep(by[c["고른 것"]]), "cmp": {k: {"y": sorted(v["해마다"].items()), "line": v["선"], "rule": v["규칙마다"]} for k, v in c["비교"].items()},
            "late": (i or {}).get("이미 많이 오른 정도"), "crowd": (i or {}).get("쏠림과 소외"), "miss": (i or {}).get("놓친 종목"), "shock": (i or {}).get("충격"), "fresh": fail, "next": {k: x["스윙만"] for k, x in zip(("now", "open"), (n or {}).get("표", [])[:2])},
            "diag": {k: v for k, v in ((r or {}).get("진단") or {}).items() if k != "다시 뽑은 1년"}, "tried": [{"g": x["제안"], "n": x["이름"], "a": x["옛날"], "b": x["최근"], "ok": x["통과"]} for x in (r or {}).get("제안", [])]}


def load_season():
    """업종 지도 시험 결과에서 화면에 쓰는 것만"""
    d = load_json("lab/season_result.json")
    return {k: d[k] for k in ("at", "1월·7월", "충격") if k in d} if d else None


def load_lab():
    """규칙 순위 시험 결과에서 화면에 쓸 것만"""
    d = load_json("lab/rank_result.json")
    if not d:
        return None
    slim_ = lambda x: {k: x.get(k) for k in ("n", "win", "avg", "total", "mdd", "month_avg", "month_pos", "month_worst", "sharpe")}  # noqa: E731
    keep = {k: v for k, v in d.items() if k not in ("table", "folds", "errors")}
    keep["table"] = [{**{k: x.get(k) for k in ("key", "name", "src", "new", "score", "신호")}, "all": slim_(x["all"]), "a": slim_(x["앞"]), "b": slim_(x["뒤"]), "y": slim_(x["최근1년"])} for x in d["table"]]
    return keep


def demo_deals(stocks, closes):
    """데모: 종목마다 다른 가짜 외국인·기관 5일 수급"""
    for n, s in enumerate(stocks):
        days = [b[0] for b in closes.get(s["code"], [])[-5:]][::-1]
        s["fund"] = {**(s.get("fund") or {}), "deal": [[d, ((n * 37 + k * 11) % 41 - 17) * 900, ((n * 23 + k * 7) % 37 - 16) * 700, ((n * 13 + k * 5) % 31 - 15) * 1000, 20.0] for k, d in enumerate(days)]}


def load_quality():
    """거래량·수급·차트 기준을 쓰는 규칙에 더해 본 시험 결과 (화면용으로 줄임)"""
    d = load_json("lab/quality_result.json")
    if not d:
        return None
    rows = {k: [{"g": x["기준"].split("|")[0], "n": x["기준"].split("|")[-1], "left": x["남음"], "avg": x["전체"]["avg"], "ab": x["한 건 앞·뒤"], "total": x["전체"]["total"], "luck": x.get("아무거나보다"), "ok": x["통과"]}
                for x in d["table"] if x["규칙"] == k] for k in ("friday", "close_ab")}
    c, old = load_json("lab/confirm_result.json"), {}
    if c:                                                        # 시험에 쓰지 않은 옛날 자료에서도 나아졌는지
        t = {(x["규칙"], x["기준"].split("|")[-1]): x["전체"] for x in c["table"]}
        for k, R in rows.items():
            b = t.get((k, "그대로"))
            old[k] = {n: b[n] for n in ("n", "win", "avg", "total", "mdd")} if b else None
            for x in R:
                o = t.get((k, x["n"]))
                if o and b and x["n"] != "그대로":
                    x["old"], x["keep"] = o["avg"], o["avg"] > b["avg"] and o["total"] >= b["total"]
    return {"old": old, "old_from": c and c["from"], "old_to": c and c["to"], "at": d["at"], "from": d["from"], "to": d["to"], "tried": d["시험한 조합"], "rows": rows, "fake": d["가짜 기준 통과"],
            "day": [{"r": x["규칙"], "g": x["기준"], "avg": x["전체"]["avg"], "win": x["전체"]["win"], "total": x["전체"]["total"], "ok": x["통과"]} for x in d["table"] if x["규칙"] not in rows and x["기준"] == "그대로"]}


def mark_events(stocks, day, demo):
    """추천·공격형·보유 종목의 배당락·권리락 날짜 (공시에서 찾음)"""
    L = [s for s in stocks if s["market"] == "KR" and (s.get("signals") or s.get("holding"))][:80]
    if demo:
        for s in L[:2]:
            s["ev"], s["evbig"] = "다음 거래일 배당락", True
        return
    try:
        got = events.tag([s["code"] for s in L], datetime.strptime(str(day).replace("-", ""), "%Y%m%d").date())
    except Exception as e:  # noqa: BLE001
        print(f"[배당락] 실패: {type(e).__name__}")
        return
    for s in L:
        if s["code"] in got:
            s["ev"], s["evbig"] = got[s["code"]]
    print(f"[배당락·권리락] {len(L)}종목 확인, 표시 {len(got)}개")


T0 = time.time()


def lap(what):
    """단계별 걸린 시간 (Actions 기록에서 어디가 오래 걸리는지 보려고)"""
    print(f"[시간] {what}: 시작 후 {(time.time() - T0) / 60:.1f}분", flush=True)


def main():
    demo = "--demo" in sys.argv
    pw = "demo" if demo else os.environ.get("SITE_PASSWORD", "")
    if len(pw) < 4:
        raise SystemExit("SITE_PASSWORD 환경변수(시크릿)를 4자 이상으로 설정하세요.")
    pf = load_portfolio(demo)
    acct_assumed = not (pf.get("account") or {}).get("krw")
    if acct_assumed:  # 계좌 금액을 안 적었으면 5천만원(약 $35,000)으로 가정해 수량 계산
        pf["account"] = {**(pf.get("account") or {}), "krw": 50_000_000, "usd": (pf.get("account") or {}).get("usd") or 35_000}
    pf.setdefault("max_position_amt", {"krw": 5_000_000, "usd": 3_500})  # 종목당 최대 500만원
    st = pf.get("settings", {})
    count = 420  # 1년 최고가·200일선·최근 5분기 업종 표에 필요한 만큼만 (긴 기간 시험은 rank_lab 이 따로 함)
    errors = []

    indices, mkt_ok = market_overview(demo, count, errors)
    lap("지수·시장 현황")
    items, seen, tags = [], set(), {}
    for h in pf.get("holdings", []):
        if h.get("market", "KR") not in INDIVIDUAL_MARKETS:
            continue
        items.append({**h, "_holding": True})
        seen.add(h["code"])
    for w in pf.get("watchlist", []):
        if w.get("market", "KR") not in INDIVIDUAL_MARKETS:
            continue
        if w["code"] not in seen:
            items.append(w)
            seen.add(w["code"])
        tags.setdefault(w["code"], []).append(["관심", ""])

    sizes = {**DISCOVER_DEFAULT, **pf.get("discover", {})}
    max_total = int(sizes.pop("max_total", 90))
    if demo:
        disc, _ = demo_discover(), None
    else:
        disc, _ = universe.collect({k: v for k, v in sizes.items() if not k.startswith("us_")}, print)
    for cat, lst in disc.items():
        for it in lst:
            if it.get("market", "KR") not in INDIVIDUAL_MARKETS:
                continue
            tags.setdefault(it["code"], []).append([universe.CATS[cat], it.get("metric", "")])
            if it["code"] not in seen and len(items) < max_total:
                items.append({"code": it["code"], "name": it["name"], "market": it["market"]})
                seen.add(it["code"])

    lap("발굴 목록")
    # 지수 구성 종목 (코스피200·코스닥150·나스닥100·S&P500): 가볍게 분석
    n_core = len(items)
    ucfg = {"kospi200": True, "kosdaq150": True, "nasdaq100": True, "sp500": True, **pf.get("universe", {})}
    idx_groups = {}
    if not demo and any(ucfg.values()):
        try:
            idx_groups = universe.index_members(ucfg, print)
        except Exception as e:  # noqa: BLE001
            errors.append(f"지수 구성 종목: {e}")
    elif demo:
        idx_groups = {"코스피200": [{"code": f"U{k:05d}", "name": f"데모대형{k}", "market": "KR", "metric": ""} for k in range(6)],
                      "S&P500": [{"code": f"DUS{k}", "name": f"Demo SP{k}", "market": "US", "metric": ""} for k in range(12)],
                      "코스닥 전체": [{"code": f"S{k:05d}", "name": f"데모소형{k}", "market": "KR", "metric": ""} for k in range(30)]}
    for grp, lst in idx_groups.items():
        scan = grp in universe.SCAN_GROUPS
        for it in lst:
            if not scan:
                tags.setdefault(it["code"], []).append([grp, ""])
            if it["code"] not in seen:
                items.append({"code": it["code"], "name": it["name"], "market": it["market"], "_u": True, "_scan": scan})
                seen.add(it["code"])
    sec_map = {}
    for grp, lst in idx_groups.items():
        for it in lst:
            if it.get("sector"):
                sec_map[it["code"]] = (it["sector"], it.get("industry", ""))
    if not demo:
        try:
            kr_codes = sorted({x["code"] for x in items if not x.get("_scan")
                               and x.get("market", "KR") == "KR" and re.fullmatch(r"\d[0-9A-Z]{5}", str(x["code"]))})
            for code, v in universe.kr_sectors(print, kr_codes).items():
                sec_map.setdefault(code, v)
        except Exception as e:  # noqa: BLE001
            print(f"[섹터] 국내 업종 실패: {e}")
    else:
        demo_secs = ["반도체와반도체장비", "자동차", "제약", "전기제품", "은행"]
        for k, it in enumerate(items + [x for lst in idx_groups.values() for x in lst]):
            sec_map.setdefault(it["code"], (demo_secs[k % 5] if it.get("market", "KR") == "KR" else ["정보기술", "헬스케어", "금융"][k % 3],
                                            "Semiconductors" if k % 2 else "Software"))
    bulk = {}
    if not demo:
        us = [it["code"] for it in items[n_core:] if it.get("market") == "US"]
        if us:
            bulk = data.yahoo_bulk(us, count)
            print(f"[지수] 미국 일괄 시세 {len(bulk)}/{len(us)}개")
    print(f"분석 대상: 핵심 {n_core}개 + 지수 구성 {len(items) - n_core}개")
    lap("지수 구성·업종·주도주·미국 일괄 시세(섹터 흐름용)")
    def fetch_one(x):
        """일봉 + (국내면) 네이버 종목 종합정보(밸류·컨센서스·리포트·동종업계·5일 수급)를 함께 미리 받음"""
        bars, src = data.daily(x, count)
        fund = None
        if x.get("market", "KR") == "KR" and re.fullmatch(r"\d[0-9A-Z]{5}", str(x["code"])):
            try:
                fund = data.kr_integration(x["code"])
            except Exception:  # noqa: BLE001
                fund = None
        return bars, src, fund
    pre = None if demo else Prefetch(items, fetch_one, want=lambda x: not (x.get("_u") and x.get("market", "KR") == "US"))
    n_light = 0

    stocks = []
    friend = {}  # 함께 움직이는 종목(친구 종목) 계산 재료
    today, pieces = {}, {}  # 전 종목의 오늘 거래대금·등락률(순위용), 업종 돈의 이동 재료
    mkt_only = []  # 미국 지수 구성 종목: 섹터 강도용 재료 (사이트에 종목으로는 안 나옴)
    closes = {}  # 추천 기록 추적용: 종목별 최근 40일 종가
    n_scan = n_scan_kept = 0
    pools = {"KR": {"rs": [], "val": []}, "US": {"rs": [], "val": []}}
    for n, it in enumerate(items):
        mkt = it.get("market", "KR")
        light = bool(it.get("_u"))
        scan = bool(it.get("_scan"))
        try:
            fund = None
            if demo:
                bars, src = data.demo_daily(n + 1, count, 50000 if mkt == "KR" else 150), "demo"
                fund = demo_fund(it, bars) if mkt == "KR" else None
            elif light and mkt == "US":
                if it["code"] not in bulk:
                    raise ValueError("야후 일괄 시세 없음")
                bars, src = bulk[it["code"]], "yahoo"
            else:
                bars, src, fund = pre.get(n)
            if len(bars) < 30:
                raise ValueError(f"상장 기간이 짧아 분석 불가 ({len(bars)}일)")
            B = prepare(bars)
            B["mkt"] = mkt
            if mkt not in INDIVIDUAL_MARKETS:
                # 미국 개별 종목은 분석·추천·저장하지 않고, 섹터 강도(시장 흐름) 계산 재료만 남김
                r0 = analyze(it, B, pf, None, mkt_ok.get(mkt, True), [])
                sc = sec_map.get(it["code"])
                mkt_only.append({"code": it["code"], "market": mkt, "sector": sc[0] if sc else "미분류", "industry": sc[1] if sc else "",
                                 "fs": r0["fs"], "signals": r0["signals"], "buy_level": r0["buy_level"], "mraw": money_raw(B)})
                continue
            if mkt == "KR":
                x1, x0 = bars[-1], bars[-2]
                today[it["code"]] = (str(x1["d"]), x1["c"] * x1["v"], x1["c"] / x0["c"] - 1 if x0["c"] else 0, x1["c"] > max(b["h"] for b in bars[-251:-1]))
                pieces[it["code"]] = rotation.piece(bars)
                friend[it["code"]] = peers.piece(bars)
            mr = money_raw(B)
            if rs_value(mr) is not None:
                pools[mkt]["rs"].append(rs_value(mr))
            pools[mkt]["val"].append(mr["val5"])
            # 돈이 크게 몰리는 종목은 신호가 없어도 남김 (전체 훑기 용량을 지키려고 기준은 높게)
            strong = mr["above50"] and (((mr["r63"] or 0) >= 30 and mr["near"] and mr["surge"] >= 1.5) or mr["surge"] >= 3)
            flow = None
            tg = tags.get(it["code"], [])
            res = analyze(it, B, pf, None, mkt_ok.get(mkt, True), tg) if light else None
            if scan:
                n_scan += 1
                closes[it["code"]] = [tuple(b[k] for k in "dcohl") for b in B["bars"][-40:]]  # 예전 추천 종목은 빠져도 성과 추적
                if not res["signals"] and not res["maybe"] and not res.get("pre") and not strong:
                    # 18차: 코스피·코스닥 보통주는 빠짐없이 조회되게 가볍게 저장 (차트·백테스트·수급 상세는 생략해 용량 절약)
                    sc = sec_map.get(it["code"])
                    res.update(tier="s", light=True, mraw=mr, source=src, tags=tags.get(it["code"], []), fund=fund,
                               consensus=_cons(fund), backtest={}, chart=None)
                    res["sector"], res["industry"] = (sc if sc else ("미분류", ""))
                    stocks.append(res)
                    n_light += 1
                    continue
                n_scan_kept += 1
            if mkt == "KR" and (not light or res["signals"] or res["maybe"] or strong):
                try:
                    flow = data.demo_flow(n) if demo else data.kr_flow(it["code"], 20)
                except Exception as e:  # noqa: BLE001
                    if not light:
                        errors.append(f"{it.get('name')} 수급: {e}")
                res = analyze(it, B, pf, flow, mkt_ok.get(mkt, True), tg)
            elif res is None:
                res = analyze(it, B, pf, flow, mkt_ok.get(mkt, True), tg)
            res["tier"] = "u" if light else "core"
            res["mraw"] = mr
            res["fund"] = fund
            sc = sec_map.get(it["code"])
            res["sector"], res["industry"] = (sc if sc else ("미분류", ""))
            res["source"] = src
            res["tags"] = tags.get(it["code"], [])
            if mkt == "KR" and fund:
                res["consensus"] = _cons(fund)  # 종합정보에 들어 있어서 따로 안 받음
            elif not demo and (not light or res["signals"]):
                try:
                    res["consensus"] = data.consensus(it)
                except Exception:  # noqa: BLE001
                    res["consensus"] = None
            elif demo:
                res["consensus"] = {"target": round(res["price"] * 1.18, 2), "opinion": "매수"}
            # 신호·핵심 종목: 재무 요약(연간·분기)과 종목 뉴스도 (단타·스윙 재료 확인용)
            if mkt == "KR" and (not light or res["signals"] or res["maybe"] or strong):
                if demo:
                    res["fin"], res["snews"] = demo_fin(), [{"t": f"데모: {res['name']} 관련 소식", "o": "데모일보", "dt": "2026-12-17 09:00", "u": "https://example.com"}]
                else:
                    fy, fq, sn = (XPOOL.submit(data.kr_finance, it["code"], "annual"), XPOOL.submit(data.kr_finance, it["code"], "quarter"),
                                  XPOOL.submit(data.kr_stock_news, it["code"], 6))  # 세 가지를 동시에

                    def _r(f, d):
                        try:
                            return f.result()
                        except Exception:  # noqa: BLE001
                            return d
                    y, q = _r(fy, None), _r(fq, None)
                    res["fin"] = {"y": y, "q": q} if (y or q) else None
                    res["snews"] = _r(sn, [])
            # 공시: 핵심 종목과 신호가 난 종목만
            if not demo and (not light or res["signals"] or res["maybe"]):
                try:
                    if mkt == "US":
                        res["filings"] = data.sec_filings(it["code"])
                    elif os.environ.get("DART_API_KEY"):
                        res["filings"] = data.dart_filings(it["code"], os.environ["DART_API_KEY"])
                except Exception as e:  # noqa: BLE001
                    print(f"공시 실패 {it.get('name')}: {type(e).__name__}")
                if res.get("filings") and res["filings"].get("warn"):
                    for g in res["signals"] + res["maybe"]:
                        g["reasons"].append("⚠ " + res["filings"]["warn"])
            if mkt == "KR":                                      # 차트 읽기: 쉬운 말 + 차트에 그을 선
                try:
                    days = flow or [(d[0], d[2], d[1]) for d in (fund or {}).get("deal") or []]
                    res["read"], ln = reading.read(B, days)
                    if res.get("chart"):
                        res["chart"]["ln"] = ln
                except Exception as e:  # noqa: BLE001
                    print(f"차트 읽기 실패 {it.get('name')}: {type(e).__name__}")
            res["backtest"] = {}
            if light and not res["signals"] and not res["maybe"] and not res.get("pre") and not strong:
                res["chart"] = None  # 용량 절약: 신호 없는 지수 종목은 차트 생략
            closes[it["code"]] = [tuple(b[k] for k in "dcohl") for b in B["bars"][-40:]]
            stocks.append(res)
        except Exception as e:  # noqa: BLE001
            if "상장 기간" in str(e) or light:
                print(f"분석 제외: {it.get('name')} {e}")
            else:
                errors.append(f"{it.get('name', it['code'])}: {type(e).__name__} {e}")
                traceback.print_exc()
        if not demo and not light:
            time.sleep(0.2)  # 핵심 종목은 수급·컨센서스·공시까지 여러 번 받으니 조금 쉬어 감
        if (n + 1) % 500 == 0:
            lap(f"종목 분석 {n + 1}/{len(items)}")

    if pre:
        pre.close()
    lap(f"종목 분석 {len(items)}개 끝")
    if n_scan:
        print(f"[전체] 훑은 종목 {n_scan}개: 신호 있는 {n_scan_kept}개 자세히 + 나머지 {n_light}개 가볍게 저장")
    # 시장 전체를 봐야 아는 조건(거래대금 순위·업종 동반 상승)으로 신호 확정
    sec_of = {k: v[0] for k, v in sec_map.items()}
    try:
        pal = peers.table(friend, max((x[0] for x in today.values()), default=""))
    except Exception as e:  # noqa: BLE001
        pal = {}
        errors.append(f"함께 움직이는 종목 계산 실패 → 업종으로 대신함: {type(e).__name__}")
    print(f"[친구 종목] {len(pal)}개 종목, 평균 {sum(map(len, pal.values())) / max(1, len(pal)):.1f}개")
    ctx = market_ctx(today, sec_of, pal)
    nm_of = {x["code"]: x["name"] for x in items if x.get("market", "KR") == "KR"}
    for x in stocks:
        x["pals"] = [[k, nm_of.get(k, k), round(today[k][2] * 100, 1)] for k in ctx["pals"].get(x["code"], [])][:6] if x.get("signals") or x.get("maybe") or x.get("pre") else []
    for x in stocks:
        settle(x, ctx)
    mark_events(stocks, ctx["day"], demo)
    print("[규칙] 오늘 신호: " + ", ".join(f"{BY_KEY[k].short} {sum(any(g['key'] == k for g in x['signals']) for x in stocks)}개" for k in BY_KEY))
    rot = rotation.table(pieces, sec_of)
    led = rotation.leaders(pieces, sec_of, {x['code']: x['name'] for x in stocks})
    lab = load_lab()

    now = datetime.now(KST)
    hm, wd = now.hour * 60 + now.minute, now.weekday()
    live = []
    if wd < 5 and 9 * 60 <= hm < 15 * 60 + 30:
        live.append("국장")
    if (wd < 5 and hm >= 22 * 60 + 30) or (0 < wd <= 5 and hm < 6 * 60):
        live.append("미장")
    sectors = {"KR": sector_table(stocks, indices, "sector", "KR"), "US": sector_table(mkt_only, indices, "sector", "US"),
               "US_ind": sector_table(mkt_only, indices, "industry", "US")}
    for k in ("US", "US_ind"):  # 미국은 섹터 흐름만: 개별 종목 목록은 비움
        for r in sectors[k]:
            r["leaders"], r["members"] = [], []
    # ── 추가 데이터: KIND 시장경보·관리종목, 증권사 리포트, 매크로 신호등 ──
    if demo:
        kr = [s for s in stocks if s["market"] == "KR"]
        alerts = {extra._norm(kr[0]["name"]): {"level": "투자경고", "reason": "단기 급등 등 시장경보", "date": "데모"}} if kr else {}
        research = {s["code"]: {"items": [{"date": "2026-12-05", "broker": "데모증권", "title": "목표주가 상향 — 실적 개선", "tp": round(s["price"] * 1.3), "dir": "상향"}],
                                "n": 1, "up": 1, "down": 0} for s in kr[1:4]}
        mac = extra.demo_macro()
        news_now = news.demo()
    else:
        alerts = extra.kind_alerts(print)
        research = extra.naver_research([s["code"] for s in stocks if s["market"] == "KR"], print)
        mac = extra.macro(print)
        try:
            news_now = news.collect(print)  # 업데이트 시점 뉴스 (자동매매가 15분마다 올리는 최신 뉴스가 있으면 사이트가 그걸 먼저 보여 줌)
        except Exception as e:  # noqa: BLE001
            news_now = None
            print(f"[뉴스] 실패: {e}")
        lap("시장경보·리포트·매크로·뉴스")
    for s in stocks:
        a = alerts.get(extra._norm(s["name"])) if s["market"] == "KR" else None
        if a:
            s["krx_warn"] = a
            if a["level"] != "투자주의":  # 경고·위험·관리종목은 매수 추천에서 뺌
                s["buy_level"], s["buy_ok"] = "", ""
        if s["code"] in research:
            s["research"] = research[s["code"]]
    # 외국인+기관 순매수 상위: 네이버 순위표(sise_deal_rank)가 막혀서(410) 종목별 수급으로 직접 계산
    #   최근 5일 (외국인+기관) 순매수 금액 상위 50개 (국장)
    net5 = []
    for st in stocks:
        fl = st.get("flow")
        if st["market"] == "KR" and fl and fl.get("days"):
            amt = sum(d[1] + d[2] for d in fl["days"][:5]) * (st.get("price") or 0)
            if amt > 0:
                net5.append((amt, st["code"]))
    net5.sort(reverse=True)
    smart = {c for _, c in net5[:50]}
    print(f"[수급] 외국인+기관 5일 순매수 상위 {len(smart)}개 (종목별 수급 {len(net5)}개 중)")
    money_scores(stocks, pools, smart)
    sec_rank = sector_strength(stocks + mkt_only)
    phase = market_phase()
    flow_ok = any(st.get("flow") and st["flow"].get("days") for st in stocks if st["market"] == "KR")
    if not flow_ok:
        print("[수급] 외국인·기관 수급을 한 종목도 못 받음 → 돈의 흐름 점수는 6점 만점")
    combo_scores(stocks, sec_rank, phase)
    pre_list = pre_board(stocks, ctx)
    etf_now = None
    try:
        etf_now = etf.demo(ctx["day"]) if demo else etf.today(ctx["day"])
        print(f"[ETF] 국내 지수·업종 {etf_now['live']}개 · 신호 {sum(bool(r['sig']) for r in etf_now['rows'])}개")
    except Exception as e:  # noqa: BLE001
        errors.append(f"ETF: {type(e).__name__} {e}")
    lap("ETF")
    if demo:
        demo_deals(stocks, closes)
    try:
        sup = supply.board(stocks, closes)
        print(f"[수급판] {sup['n']}종목 · {sup['day']} 기준" if sup else "[수급판] 자료 없음")
    except Exception as e:  # noqa: BLE001
        sup = None
        errors.append(f"수급판: {type(e).__name__} {e}")
    hist = load_history(demo, closes, pw)
    snap = snapshot(stocks, now)
    hist = [h for h in hist if h["day"] != snap["day"]] + [snap]
    hist = hist[-90:]
    track, live_stat = track_history(hist, closes)
    payload = {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "news": news_now, "build_min": max(1, round((time.time() - T0) / 60)), "demo": demo, "live": live,
        "account": pf.get("account", {}), "risk_pct": pf.get("risk_pct", {}),
        "max_position_pct": pf.get("max_position_pct", 30),
        "indices": indices, "market_ok": mkt_ok, "supply": sup, "phase": phase, "sector_rank": sec_rank,
        "money_top": money_board(stocks),
        "stocks": [x for x in stocks if not x.get("light")],
        "lite": [slim(x) for x in stocks if x.get("light")],  # 신호 없는 코스피·코스닥 보통주 (검색·전체 종목·상세용)
        "sectors": sectors, "pre": pre_list,
        "discover": {**{c: {"label": universe.CATS[c], "items": v} for c, v in disc.items()},
                     **{"idx_" + g: {"label": g + (" (시총 상위 근사)" if g in ("코스피200", "코스닥150") else ""), "items": v}
                        for g, v in idx_groups.items()}}, "bt_summary": {}, "track": track, "live_stat": live_stat, "lab": lab, "quality": load_quality(), "rotation": rot, "leaders": led, "hot": ctx["hot"], "day": ctx["day"],
        "tally": rotation.tally(news_now), "outlook": load_json("content/outlook.json"), "month": load_json("content/month.json"), "better": load_better(), "peers": {k: "".join(v) for k, v in pal.items()}, "peers_day": ctx["day"], "season": load_season(), "breadth": breadth(today, friend, idx_groups, ctx["day"], indices), "etf": etf_now, "etf_lab": load_etf(), "insights": load_json("content/insights.json"), "macro": mac, "acct_assumed": acct_assumed, "max_position_amt": pf.get("max_position_amt"), "catalog": strategy_catalog(), "errors": errors,
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    enc = encrypt(gzip.compress(raw), pw)
    tpl = (ROOT / "template" / "index.html").read_text(encoding="utf-8")
    html = tpl.replace("/*__ENC__*/null", json.dumps(enc))
    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "hist.json").write_text(json.dumps(encrypt(gzip.compress(json.dumps(hist, ensure_ascii=False).encode()), pw)), encoding="utf-8")
    print(f"추천 기록: {len(hist)}일치 (오늘 매수 {len(snap['buy'])} · 매도 {len(snap['sell'])}), 추적 {len(track)}일")
    (out / ".nojekyll").write_text("")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    print(f"공시: {sum(1 for x in stocks if x.get('filings'))}개 종목 (DART 키 {'있음' if os.environ.get('DART_API_KEY') else '없음 → 국내 공시 생략'})")
    print(f"컨센서스 목표가: {sum(1 for x in stocks if x.get('consensus'))}/{len(stocks)}개")
    print(f"완료: 종목 {len(stocks)}개, 오류 {len(errors)}건, 원본 {len(raw) // 1024}KB → site/index.html")
    lap("전체 끝")
    for e in errors:
        print("  ·", e)


if __name__ == "__main__":
    main()
