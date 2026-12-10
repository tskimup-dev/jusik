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
            out.append({"name": idx["name"], "price": round(B["c"][i], 2),
                        "chg": round((B["c"][i] / B["c"][i - 1] - 1) * 100, 2), "regime": reg,
                        "above200": B["sma200"][i] is not None and B["c"][i] > B["sma200"][i],
                        "above50": above50, "good": good, "health": health, "up50": up50, "up200": up200,
                        "above5": above5, "mk": mk,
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


DISCOVER_DEFAULT = {"kr_up": 8, "kr_value": 8, "kr_div": 8, "kr_foreign": 8, "kr_ipo": 6,
                    "us_up": 8, "us_active": 8, "us_div": 8, "max_total": 90}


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
        if kw and kw["level"] != "투자주의":
            s["pre"] = None
            continue
        sc, why = p["score"], list(p["why"])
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
                    "price": s["price"], "kind": (s.get("style") or {}).get("kind"), **p})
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
        return json.loads(gzip.decompress(_decrypt(r.json(), pw)))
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


def combo_scores(stocks, sectors, mkt_ok):
    """모든 전략·매도 규칙을 겹쳐 본 종합 점수 (업데이트 시점 기준)"""
    tag = {(m, r["name"]): r["tag"] for m in ("KR", "US") for r in sectors.get(m, [])}
    GW = {"A": 3, "B": 2, "C": 1}
    for s in stocks:
        m = s["market"]
        fam = {}
        for g in s["signals"]:
            w = GW[g["grade"]] + (0.5 if g.get("fit") == "ok" else 0)
            fam[g["fam"]] = max(fam.get(g["fam"], 0), w)
        why_b, why_s = [], []
        b = sum(fam.values())
        if fam:
            why_b.append(f"매매법 {len(fam)}개 신호 +{b:g}")
            if s["buy_level"] == "강한 매수":
                b += 2; why_b.append("강한 매수 +2")
            if any("순매수" in r for g in s["signals"] for r in g["reasons"]):
                b += 1; why_b.append("외국인+기관 순매수 +1")
            t = tag.get((m, s.get("sector")))
            if t in ("주도", "떠오름"):
                b += 1; why_b.append(f"{'주도' if t == '주도' else '떠오르는'} 섹터 +1")
            if s.get("above200"):
                b += 0.5; why_b.append("200일선 위 +0.5")
            if not mkt_ok.get(m, True):
                b -= 1; why_b.append("시장 점검 주의 −1")
            rs = s.get("research")
            if rs and rs["up"] > rs["down"]:
                b += 0.5; why_b.append("증권사 목표가 상향 +0.5")
            elif rs and rs["down"] > rs["up"]:
                b -= 0.5; why_b.append("증권사 목표가 하향 −0.5")
            kw = s.get("krx_warn")
            if kw and kw["level"] != "투자주의":  # 투자주의(하루짜리)는 표시만, 점수 감점 없음
                b = 0; why_b.append(f"거래소 {kw['level']} → 매수 제외")
            vs = s["virt"]["score"]
            if vs >= 2:
                b -= vs / 2; why_b.append(f"매도 규칙 {vs:g}점 겹침 −{vs / 2:g}")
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
        s["combo"] = {"buy": round(b, 1), "sell": round(sc, 1), "why_b": why_b, "why_s": why_s}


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
    items, seen, tags = [], set(), {}
    for h in pf.get("holdings", []):
        items.append({**h, "_holding": True})
        seen.add(h["code"])
    for w in pf.get("watchlist", []):
        if w["code"] not in seen:
            items.append(w)
            seen.add(w["code"])
        tags.setdefault(w["code"], []).append(["관심", ""])

    sizes = {**DISCOVER_DEFAULT, **pf.get("discover", {})}
    max_total = int(sizes.pop("max_total", 90))
    if demo:
        disc, fnet = demo_discover(), None
    else:
        disc, fnet = universe.collect(sizes, print)
    for cat, lst in disc.items():
        for it in lst:
            tags.setdefault(it["code"], []).append([universe.CATS[cat], it.get("metric", "")])
            if it["code"] not in seen and len(items) < max_total:
                items.append({"code": it["code"], "name": it["name"], "market": it["market"]})
                seen.add(it["code"])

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
                      "S&P500": [{"code": f"DUS{k}", "name": f"Demo SP{k}", "market": "US", "metric": ""} for k in range(4)],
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

    stocks, bt_all = [], {s.key: [] for s in ALL}
    closes = {}  # 추천 기록 추적용: 종목별 최근 40일 종가
    sim = {"trades": {}, "px": {}}
    why_codes = {}
    n_scan = n_scan_kept = 0
    for n, it in enumerate(items):
        mkt = it.get("market", "KR")
        light = bool(it.get("_u"))
        scan = bool(it.get("_scan"))
        try:
            if demo:
                bars, src = data.demo_daily(n + 1, count, 50000 if mkt == "KR" else 150), "demo"
            elif light and mkt == "US":
                if it["code"] not in bulk:
                    raise ValueError("야후 일괄 시세 없음")
                bars, src = bulk[it["code"]], "yahoo"
            else:
                bars, src = data.daily(it, count)
            if len(bars) < 30:
                raise ValueError(f"상장 기간이 짧아 분석 불가 ({len(bars)}일)")
            B = prepare(bars)
            B["mkt"] = mkt
            flow = None
            tg = tags.get(it["code"], [])
            res = analyze(it, B, pf, None, mkt_ok.get(mkt, True), tg) if light else None
            if scan:
                n_scan += 1
                closes[it["code"]] = [(b["d"], round(b["c"], 4)) for b in B["bars"][-40:]]  # 예전 추천 종목은 빠져도 성과 추적
                good = [g for g in res["signals"] if g["grade"] in ("A", "B")]
                pre_ok = res.get("pre") and res["pre"]["score"] >= 4
                if not good and len({g["fam"] for g in res["signals"]}) < 2 and not pre_ok:
                    if not demo:
                        time.sleep(0.1)
                    continue  # 전체 훑기: A·B급 신호(또는 2갈래 이상 동시 신호)가 없으면 저장하지 않음 (용량·시간 절약)
                n_scan_kept += 1
            if mkt == "KR" and (not light or res["signals"]):
                try:
                    flow = data.demo_flow(n) if demo else data.kr_flow(it["code"], 20)
                except Exception as e:  # noqa: BLE001
                    if not light:
                        errors.append(f"{it.get('name')} 수급: {e}")
                res = analyze(it, B, pf, flow, mkt_ok.get(mkt, True), tg)
            elif res is None:
                res = analyze(it, B, pf, flow, mkt_ok.get(mkt, True), tg)
            res["tier"] = "u" if light else "core"
            sc = sec_map.get(it["code"])
            res["sector"], res["industry"] = (sc if sc else ("미분류", ""))
            res["source"] = src
            res["tags"] = tags.get(it["code"], [])
            if not demo and (not light or res["signals"]):
                try:
                    res["consensus"] = data.consensus(it)
                except Exception:  # noqa: BLE001
                    res["consensus"] = None
            elif demo:
                res["consensus"] = {"target": round(res["price"] * 1.18, 2), "opinion": "매수"}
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
        if not demo:
            time.sleep(0.1 if light else 0.4)

    if n_scan:
        print(f"[전체] 훑은 종목 {n_scan}개 중 신호 있는 {n_scan_kept}개만 저장")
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
    sectors = {"KR": sector_table(stocks, indices, "sector", "KR"), "US": sector_table(stocks, indices, "sector", "US"),
               "US_ind": sector_table(stocks, indices, "industry", "US")}
    # ── 추가 데이터: KIND 시장경보·관리종목, 증권사 리포트, 매크로 신호등 ──
    if demo:
        kr = [s for s in stocks if s["market"] == "KR"]
        alerts = {extra._norm(kr[0]["name"]): {"level": "투자경고", "reason": "단기 급등 등 시장경보", "date": "데모"}} if kr else {}
        research = {s["code"]: {"items": [{"date": "2026-12-05", "broker": "데모증권", "title": "목표주가 상향 — 실적 개선", "tp": round(s["price"] * 1.3), "dir": "상향"}],
                                "n": 1, "up": 1, "down": 0} for s in kr[1:4]}
        mac = extra.demo_macro()
    else:
        alerts = extra.kind_alerts(print)
        research = extra.naver_research([s["code"] for s in stocks if s["market"] == "KR"], print)
        mac = extra.macro(print)
    for s in stocks:
        a = alerts.get(extra._norm(s["name"])) if s["market"] == "KR" else None
        if a:
            s["krx_warn"] = a
            if a["level"] != "투자주의":  # 경고·위험·관리종목은 매수 추천에서 뺌
                s["buy_level"], s["buy_ok"] = "", ""
        if s["code"] in research:
            s["research"] = research[s["code"]]
    combo_scores(stocks, sectors, mkt_ok)
    pre_list = pre_board(stocks, sectors, mkt_ok)
    hist = load_history(demo, closes, pw)
    snap = snapshot(stocks, now)
    hist = [h for h in hist if h["day"] != snap["day"]] + [snap]
    hist = hist[-90:]
    track = track_history(hist, closes)
    payload = {
        "generated": now.strftime("%Y-%m-%d %H:%M KST"), "demo": demo, "live": live,
        "account": pf.get("account", {}), "risk_pct": pf.get("risk_pct", {}),
        "max_position_pct": pf.get("max_position_pct", 30), "bt_days": bt_days,
        "indices": indices, "market_ok": mkt_ok, "foreign": fx,
        "stocks": stocks,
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
    for e in errors:
        print("  ·", e)


if __name__ == "__main__":
    main()
