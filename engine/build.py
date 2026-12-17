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
import backtest  # noqa: E402
import data  # noqa: E402
import universe  # noqa: E402
import extra  # noqa: E402
import news  # noqa: E402
from analyze import analyze, strategy_catalog  # noqa: E402
from ind import prepare, regime  # noqa: E402
from strategies import ALL  # noqa: E402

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


def foreign_from_list(stocks):
    """네이버 순위표를 못 받으면: 점검 목록 국내 종목의 당일 외국인 순매매 금액으로 순위 (백만원)"""
    rows = []
    for s in stocks:
        if s["market"] == "KR" and s.get("flow") and s["flow"]["days"]:
            rows.append((s["name"], s["code"], s["flow"]["days"][0][2] * s["price"] / 1e6))
    if not rows:
        return {}
    rows.sort(key=lambda r: r[2], reverse=True)
    return {"내 점검 목록": {"buy": [r for r in rows if r[2] > 0][:10],
                         "sell": [(n, c, -a) for n, c, a in reversed(rows) if a < 0][:5]}}


def foreign(demo, errors):
    res = {}
    if demo:
        names = ["삼성전자", "SK하이닉스", "현대차", "LG에너지솔루션", "NAVER", "셀트리온", "기아", "KB금융"]
        for mk in ("코스피", "코스닥"):
            res[mk] = {"buy": [(n, "000000", 120000 - k * 9000) for k, n in enumerate(names[:6])],
                       "sell": [(n, "000000", 50000 - k * 7000) for k, n in enumerate(names[5:])]}
        return res
    for code, mk in (("01", "코스피"), ("02", "코스닥")):
        try:
            res[mk] = {"buy": data.foreign_top(code, "buy", 10), "sell": data.foreign_top(code, "sell", 5)}
        except Exception as e:  # noqa: BLE001
            print(f"외국인 순위표 {mk} 실패 → 점검 목록 기준으로 대체: {e}")
    return res


def _pct_rank(vals):
    srt = sorted(v for v in vals if v is not None)
    return lambda v: 0.5 if v is None or not srt else sum(1 for x in srt if x <= v) / len(srt)


def pre_board(stocks, sectors, mkt_ok):
    """곧 신호 후보: 준비 점수 + 유망 섹터 + 발굴 목록 가산 → 상위 40개"""
    hot = {}
    for mk in ("KR", "US"):
        for k, r in enumerate(sectors.get(mk) or []):
            if k < 5 or r.get("tag") in ("주도", "떠오름"):
                hot[(mk, r["name"])] = r
    out = []
    for s in stocks:
        p = s.get("pre")
        if not p:
            continue
        kw = s.get("krx_warn")
        sc, why = p["score"], list(p["why"])
        if kw:
            why.append(f"⚠ 거래소 {kw['level']}")
        r = hot.get((s["market"], s.get("sector")))
        if r:
            sc += 1
            why.append(f"유망 섹터 '{r['name']}'" + (f" ({r['tag']})" if r.get("tag") else ""))
            if r.get("tag") == "주도" and s["code"] not in r.get("leaders", []):
                sc += 1
                why.append("섹터 대장주가 먼저 오름 → 순환매 후보")
        disc = [t[0] for t in s.get("tags", []) if t[0].startswith(("국내 ", "미국 ")) and "상승률" not in t[0]]
        if disc:
            sc += 1
            why.append("발굴: " + ", ".join(disc[:2]))
        if not mkt_ok.get(s["market"], True):
            why.append("시장 점검 '주의' — 작게")
        p.update(total=sc, why=why)
        out.append({"code": s["code"], "name": s["name"], "market": s["market"], "sector": s.get("sector"),
                    "price": s["price"], "kind": (s.get("style") or {}).get("kind"),
                    "money": (s.get("money") or {}).get("score", 0), **p})
    out.sort(key=lambda x: (-x["total"], x["gap"]))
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
    def pick(s, score):
        return {"code": s["code"], "name": s["name"], "market": s["market"], "price": s["price"],
                "bd": s["chart"]["d"][-1] if s.get("chart") else "", "score": score}
    b = sorted([s for s in stocks if s.get("combo", {}).get("buy", 0) > 0], key=lambda s: -s["combo"]["buy"])[:10]
    sl = sorted([s for s in stocks if s.get("combo", {}).get("sell", 0) >= 2], key=lambda s: -s["combo"]["sell"])[:10]
    return {"day": now.strftime("%Y-%m-%d"), "t": now.strftime("%m/%d %H:%M"),
            "buy": [pick(s, s["combo"]["buy"]) for s in b], "sell": [pick(s, s["combo"]["sell"]) for s in sl]}


def track_history(hist, closes):
    """지난 추천이 그 뒤 어떻게 움직였는지: 추천가 대비 매일 종가 수익률"""
    out = []
    for h in hist[:-1][::-1][:30]:
        day = {"day": h["day"], "t": h["t"], "buy": [], "sell": []}
        for side in ("buy", "sell"):
            for p in h[side]:
                cl = closes.get(p["code"])
                if not cl or not p.get("price"):
                    continue
                path = [round((c / p["price"] - 1) * 100, 2) for d, c in cl if str(d) > str(p.get("bd", ""))][:20]
                day[side].append({**p, "now": cl[-1][1], "ret": round((cl[-1][1] / p["price"] - 1) * 100, 2), "path": path})
        out.append(day)
    return out


MONEY_MIN = {"공격": 6, "과열": 6, "보통": 6, "방어": 4}
# 17차(2026-12-15): 시장 단계는 참고용 — 방어여도 신호를 거르지 않고, 돈의 흐름 기준도 단계와 상관없이 하나로
PHASE_GATE = False
MONEY_MIN_ALL = 4
# 18차: 외국인·기관 수급(최대 3점)을 못 받은 날은 만점이 9점→6점이라 같은 비율로 기준도 3점
MONEY_MIN_NOFLOW = 3
WEAK_SECTOR_PENALTY = 1   # 18차: 약한 섹터(하위 30%)는 빼지 않고 1점 감점 (근거 검증 전이라 참고 수준)
OVERSOLD = {"rsi2", "stoch", "bnf", "bbw", "rsimfi"}


def money_board(stocks):
    """돈이 몰리는 종목: 돈의 흐름 6점 이상 (차트 신호가 없어도)"""
    L = [s for s in stocks if (s.get("money") or {}).get("score", 0) >= 6]
    L.sort(key=lambda s: (-s["money"]["score"], -s["money"]["rs"]))
    return [{"code": s["code"], "name": s["name"], "market": s["market"], "sector": s.get("sector"),
             "price": s["price"], "money": s["money"], "sig": len(s["signals"]), "pass": (s.get("combo") or {}).get("pass"),
             "pre": bool(s.get("pre")), "kind": (s.get("style") or {}).get("kind")} for s in L[:60]]


def combo_scores(stocks, sectors, mkt_ok, sec_rank=None, phase=None, flow_ok=True):
    """종목 고르기 순서: ① 시장 단계 ② 섹터 강도 ③ 돈의 흐름 ④ 차트 자리
    종합 = 돈의 흐름 60% + 차트 등급 40% (0~10), 앞의 문(시장·섹터·돈)을 못 넘으면 매수 후보 아님"""
    zone = {(r["market"], r["sector"]): r for mk in ("KR", "US") for r in (sec_rank or {}).get(mk, [])}
    tag = {(mk, r["name"]): r["tag"] for mk in ("KR", "US") for r in sectors.get(mk, [])}
    GW = {"A": 3, "B": 2, "C": 1}
    for s in stocks:
        m = s["market"]
        ph_raw = (phase or {}).get(m, "보통")
        ph = ph_raw if PHASE_GATE else "참고"
        sigs = s["signals"]
        if ph == "방어":
            sigs = [g for g in sigs if g.get("sub") in OVERSOLD]
        fam = {}
        for g in sigs:
            w = GW[g["grade"]] + (0.5 if g.get("fit") == "ok" else 0)
            fam[g["fam"]] = max(fam.get(g["fam"], 0), w)
        chart = min(sum(fam.values()) + (2 if s["buy_level"] == "강한 매수" and fam else 0), 10)
        money = (s.get("money") or {}).get("score", 0)
        z = zone.get((m, s.get("sector")))
        why_b, gate, codes = [], [], []
        b = round(money * 0.6 + chart * 0.4, 1) if fam else 0
        if fam:
            why_b.append(f"돈의 흐름 {money}점 × 0.6 + 차트 {chart:g}점 × 0.4")
        if ph == "방어":
            gate.append("시장 방어 단계 → 과매도 반등만" if fam else "시장 방어 단계 (과매도 반등 신호 없음)")
            if not fam:
                codes.append("phase")
        elif ph_raw in ("방어", "과열") and not PHASE_GATE:
            why_b.append(f"참고: 시장 {ph_raw} 단계 (추천엔 영향 없음)")
        if z and z["zone"] == "하위" and ph != "방어":
            if b:
                b -= WEAK_SECTOR_PENALTY; why_b.append(f"약한 섹터 하위 {z['rank']}위 −{WEAK_SECTOR_PENALTY} (빼지는 않음)")
        elif z and z["zone"] == "상위":
            b += 1; why_b.append(f"강한 섹터 {z['rank']}위 +1")
        need = MONEY_MIN[ph] if PHASE_GATE else (MONEY_MIN_ALL if (flow_ok or m != "KR") else MONEY_MIN_NOFLOW)
        if not flow_ok and m == "KR" and fam:
            why_b.append(f"외국인·기관 수급 자료 없음 → 돈의 흐름 기준 {need}점")
        if money < need:
            gate.append(f"돈의 흐름 {money}점 < {need}점")
            codes.append("money")
        if ph == "보통" and b:
            why_b.append("시장 보통 단계 → 크기 절반")
        if ph == "과열" and b:
            why_b.append("시장 과열 → 추격 금지·손절 조금 넓게")
        rs = s.get("research")
        if b and rs and rs["up"] > rs["down"]:
            b += 0.5; why_b.append("증권사 목표가 상향 +0.5")
        kw = s.get("krx_warn")
        if kw:  # 거래소 경고·위험도 추천에 포함 (표시만)
            why_b.append(f"⚠ 거래소 {kw['level']} — 변동성·거래 제한 주의")
        vs = s["virt"]["score"]
        if vs >= 2 and b:
            b -= vs / 2; why_b.append(f"매도 규칙 {vs:g}점 겹침 −{vs / 2:g}")
        ok = bool(fam) and b > 0 and money >= need
        why_s = []
        sc = s["virt"]["score"]
        if sc:
            why_s.append(f"매도 규칙 {len([i for i in s['virt']['items'] if i['hit']])}개 {sc:g}점")
            if not s.get("above200"):
                sc += 0.5; why_s.append("200일선 아래 +0.5")
            t = tag.get((m, s.get("sector")))
            if t == "약세":
                sc += 1; why_s.append("약세 섹터 +1")
            if fam:
                sc -= len(fam); why_s.append(f"매수 신호 {len(fam)}개와 충돌 −{len(fam)}")
            if s.get("krx_warn") and s["krx_warn"]["level"] != "투자주의":
                sc += 1; why_s.append(f"거래소 {s['krx_warn']['level']} +1")
        s["combo"] = {"buy": round(max(b, 0), 1), "sell": round(sc, 1), "why_b": why_b, "why_s": why_s,
                      "pass": ok, "gate": gate, "codes": codes, "money": money, "need": need, "chart": chart, "phase": ph_raw}


LEADERS = {}  # 오늘 업종 대장 {코드: (같은 업종 +5% 종목 수, 업종)}
LEAD_DAY = time.strftime("%Y%m%d", time.gmtime(time.time() + 9 * 3600))


def slim(s):
    """가볍게 저장하는 전체 훑기 종목(신호 없음)은 화면에 필요한 것만 — 2,500개 넘게 담아도 휴대폰에서 열리게"""
    if not s.get("light"):
        return s
    v = s.get("virt") or {}
    out = {k: s[k] for k in ("code", "name", "market", "date", "price", "chg", "regime", "above200", "atr", "adr", "signals", "buy_level",
                             "pre", "tier", "light", "source", "tags", "consensus", "sector", "industry", "money", "combo", "fs", "data_bad")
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
    bt_days = int(st.get("backtest_days", 750))
    count = bt_days + 260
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
        disc, fnet = demo_discover(), None
    else:
        disc, fnet = universe.collect({k: v for k, v in sizes.items() if not k.startswith("us_")}, print)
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
                               and x.get("market", "KR") == "KR" and re.fullmatch(r"\d{6}", str(x["code"]))})
            for code, v in universe.kr_sectors(print, kr_codes).items():
                sec_map.setdefault(code, v)
        except Exception as e:  # noqa: BLE001
            print(f"[섹터] 국내 업종 실패: {e}")
        LEADERS.update(universe.leaders_today())
        print(f"[주도주] 오늘 업종 대장 {len(LEADERS)}개: " + ", ".join(f"{v[1]}({v[0]})" for v in list(LEADERS.values())[:8]))
    else:
        demo_secs = ["반도체", "자동차", "바이오", "2차전지", "금융"]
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
        if x.get("market", "KR") == "KR" and re.fullmatch(r"\d{6}", str(x["code"])):
            try:
                fund = data.kr_integration(x["code"])
            except Exception:  # noqa: BLE001
                fund = None
        return bars, src, fund
    pre = None if demo else Prefetch(items, fetch_one, want=lambda x: not (x.get("_u") and x.get("market", "KR") == "US"))
    n_light = 0

    stocks, bt_all = [], {s.key: [] for s in ALL}
    mkt_only = []  # 미국 지수 구성 종목: 섹터 강도용 재료 (사이트에 종목으로는 안 나옴)
    closes = {}  # 추천 기록 추적용: 종목별 최근 40일 종가
    sim = {"trades": {}, "px": {}}
    why_codes = {}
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
            if mkt == "KR" and it["code"] in LEADERS and bars[-1]["d"] == LEAD_DAY:
                B["lead"] = {len(bars) - 1: LEADERS[it["code"]][0]}  # 오늘 업종 대장 (주도주 단타 규칙용)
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
                closes[it["code"]] = [(b["d"], round(b["c"], 4)) for b in B["bars"][-40:]]  # 예전 추천 종목은 빠져도 성과 추적
                good = [g for g in res["signals"] if g["grade"] in ("A", "B")]
                pre_ok = res.get("pre") and res["pre"]["score"] >= 4
                if not good and len({g["fam"] for g in res["signals"]}) < 2 and not pre_ok and not strong:
                    # 18차: 코스피·코스닥 보통주는 빠짐없이 조회되게 가볍게 저장 (차트·백테스트·수급 상세는 생략해 용량 절약)
                    sc = sec_map.get(it["code"])
                    res.update(tier="s", light=True, mraw=mr, source=src, tags=tags.get(it["code"], []), fund=fund,
                               consensus=_cons(fund), backtest={}, chart=None)
                    res["sector"], res["industry"] = (sc if sc else ("미분류", ""))
                    stocks.append(res)
                    n_light += 1
                    continue
                n_scan_kept += 1
            if mkt == "KR" and (not light or res["signals"] or strong):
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
            if mkt == "KR" and (not light or res["signals"] or strong):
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
            if not demo and (not light or res["signals"] or res["virt"]["level"]):
                try:
                    if mkt == "US":
                        res["filings"] = data.sec_filings(it["code"])
                    elif os.environ.get("DART_API_KEY"):
                        res["filings"] = data.dart_filings(it["code"], os.environ["DART_API_KEY"])
                except Exception as e:  # noqa: BLE001
                    print(f"공시 실패 {it.get('name')}: {type(e).__name__}")
                if res.get("filings") and res["filings"].get("warn"):
                    for g in res["signals"]:
                        g["reasons"].append("⚠ " + res["filings"]["warn"])
            cost = st.get("cost_pct_kr", 0.25) if mkt == "KR" else st.get("cost_pct_us", 0.1)
            res["backtest"] = {}
            for s in ALL:
                trs = backtest.run(B, s, cost)
                for t in trs:
                    t["name"] = res["name"]
                bt_all[s.key] += trs
                res["backtest"][s.key] = {"stats": backtest.stats(trs), "trades": [] if light else trs[-12:]}
                if trs:
                    sim["trades"].setdefault(it["code"], {})[s.key] = [
                        [t["in"], t["out"], t["R"], t["ret"], t["days"], why_codes.setdefault(t["why"], len(why_codes))]
                        for t in trs]
            cc = B["c"]
            lb = len(cc) - 1
            sim["px"][it["code"]] = {"d": [B["bars"][max(0, lb - k)]["d"] for k in (bt_days, 500, 250, 0)],
                                     "c": [round(cc[max(0, lb - k)], 4) for k in (bt_days, 500, 250, 0)]}
            if light and not res["signals"] and not res["virt"]["level"] and not res.get("pre"):
                res["chart"] = None  # 용량 절약: 신호 없는 지수 종목은 차트 생략
            closes[it["code"]] = [(b["d"], round(b["c"], 4)) for b in B["bars"][-40:]]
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
    summary = {}
    for s in ALL:
        trs = bt_all[s.key]
        summary[s.key] = {
            "all": backtest.stats(trs),
            "up": backtest.stats([t for t in trs if t["regime"] == "상승"]),
            "side": backtest.stats([t for t in trs if t["regime"] == "횡보"]),
            "down": backtest.stats([t for t in trs if t["regime"] == "하락"]),
            "a200": backtest.stats([t for t in trs if t["above200"]]),
            "b200": backtest.stats([t for t in trs if not t["above200"]]),
        }

    fx = fnet or foreign(demo, errors)
    if not fx:
        fx = foreign_from_list(stocks)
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
        print("[수급] 외국인·기관 수급을 한 종목도 못 받음 → 돈의 흐름 기준 3점 (만점 9→6점에 맞춤)")
    combo_scores(stocks, sectors, mkt_ok, sec_rank, phase, flow_ok)
    pre_list = pre_board(stocks, sectors, mkt_ok)
    hist = load_history(demo, closes, pw)
    snap = snapshot(stocks, now)
    hist = [h for h in hist if h["day"] != snap["day"]] + [snap]
    hist = hist[-90:]
    track = track_history(hist, closes)
    payload = {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "news": news_now, "build_min": max(1, round((time.time() - T0) / 60)), "demo": demo, "live": live,
        "account": pf.get("account", {}), "risk_pct": pf.get("risk_pct", {}),
        "max_position_pct": pf.get("max_position_pct", 30), "bt_days": bt_days,
        "indices": indices, "market_ok": mkt_ok, "foreign": fx, "phase": phase, "sector_rank": sec_rank,
        "money_top": money_board(stocks),
        "stocks": [x for x in stocks if not x.get("light")],
        "lite": [slim(x) for x in stocks if x.get("light")],  # 신호 없는 코스피·코스닥 보통주 (검색·전체 종목·상세용)
        "sectors": sectors, "pre": pre_list,
        "discover": {**{c: {"label": universe.CATS[c], "items": v} for c, v in disc.items()},
                     **{"idx_" + g: {"label": g + (" (시총 상위 근사)" if g in ("코스피200", "코스닥150") else ""), "items": v}
                        for g, v in idx_groups.items()}}, "bt_summary": summary, "track": track, "macro": mac, "acct_assumed": acct_assumed, "max_position_amt": pf.get("max_position_amt"), "catalog": strategy_catalog(), "errors": errors,
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    enc = encrypt(gzip.compress(raw), pw)
    sim["why"] = {v: k for k, v in why_codes.items()}
    simraw = json.dumps(sim, ensure_ascii=False, separators=(",", ":")).encode()
    sim_enc = encrypt(gzip.compress(simraw), pw)
    tpl = (ROOT / "template" / "index.html").read_text(encoding="utf-8")
    html = tpl.replace("/*__ENC__*/null", json.dumps(enc))
    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "bt.json").write_text(json.dumps(sim_enc), encoding="utf-8")
    (out / "hist.json").write_text(json.dumps(encrypt(gzip.compress(json.dumps(hist, ensure_ascii=False).encode()), pw)), encoding="utf-8")
    print(f"추천 기록: {len(hist)}일치 (오늘 매수 {len(snap['buy'])} · 매도 {len(snap['sell'])}), 추적 {len(track)}일")
    print(f"시뮬레이션 데이터: 원본 {len(simraw) // 1024}KB → site/bt.json")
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
