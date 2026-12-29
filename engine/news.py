"""국내 증권·경제 뉴스 + 정부 발표 모으기 — 제목·출처·시각·링크만 (기사 본문은 가져오지 않아요)

출처 (2026-12 점검: GitHub·집 컴퓨터 모두에서 열림)
- 네이버 증권 주요뉴스·속보 (모바일 JSON)
- 다음 경제 헤드라인 (HTML)
- 정책브리핑 보도자료·정책뉴스 (HTML, 2026-07 RSS 중단으로 목록 페이지를 읽음)
- 금융위원회 보도자료 (HTML)
jusik(업데이트 때)과 자동매매(15분마다)가 같이 씀. 의존성: requests, beautifulsoup4"""
import re
import time
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
_S = requests.Session()
_S.headers.update(UA)
ECON = ("재정경제", "기획예산", "기획재정", "금융", "산업", "국토", "과학기술", "중소벤처", "공정거래", "한국은행", "데이터처", "통계",
        "고용노동", "기후에너지", "해양수산", "농림", "국세", "관세", "조달")


def _get(url, **kw):
    r = _S.get(url, timeout=15, **kw)
    r.raise_for_status()
    if "charset" not in r.headers.get("Content-Type", "").lower():   # 글자 방식 표시가 없으면 requests 가 서양 글자로 읽어 한글이 깨짐
        try:
            r.content.decode("utf-8")
            r.encoding = "utf-8"
        except UnicodeDecodeError:
            r.encoding = "euc-kr"
    return r


def _dt(s):
    """여러 모양의 시각 → 'YYYY-MM-DD HH:MM' (모르면 원래 글자). 'N분 전'·'N시간 전'·'N일 전'도 바꿈"""
    s = str(s or "").strip()
    if s.startswith("방금"):
        return datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    m = re.search(r"(\d+)\s*(분|시간|일)\s*전", s)
    if m:
        k = int(m.group(1))
        dt = datetime.now(KST) - (timedelta(minutes=k) if m.group(2) == "분" else timedelta(hours=k) if m.group(2) == "시간" else timedelta(days=k))
        return dt.strftime("%Y-%m-%d %H:%M")
    d = re.sub(r"\D", "", s)
    if len(d) >= 12:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]} {d[8:10]}:{d[10:12]}"
    if len(d) == 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    m = re.search(r"(20\d\d)[.\-](\d\d)[.\-](\d\d)", s)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else s[:16]


def naver_list(category="mainnews", n=20):
    """네이버 증권 주요뉴스(mainnews) · 속보(flashnews)"""
    js = _get(f"https://m.stock.naver.com/api/news/list?category={category}&page=1&pageSize={int(n)}").json()
    out = []
    for x in js if isinstance(js, list) else []:
        if not x.get("tit"):
            continue
        u = f"https://n.news.naver.com/mnews/article/{x.get('oid')}/{x.get('aid')}" if x.get("oid") and x.get("aid") else None
        out.append({"t": x["tit"].strip(), "o": x.get("ohnm") or "네이버 증권", "dt": _dt(x.get("dt")), "u": u, "src": "네이버"})
    return out


def daum_economy(n=20):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(_get("https://news.daum.net/economy").text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a.item_newsheadline2"):
        t = a.select_one("strong.tit_txt")
        href = a.get("href") or ""
        if not t or href in seen:
            continue
        seen.add(href)
        info = [x.get_text(" ", strip=True) for x in a.select("span.txt_info")]
        out.append({"t": t.get_text(" ", strip=True), "o": info[0] if info else "다음 뉴스", "dt": _dt(info[1]) if len(info) > 1 else "",
                    "u": href, "src": "다음"})
        if len(out) >= n:
            break
    return out


def korea_kr(kind="press", n=20, econ_only=True):
    """정책브리핑: 보도자료(press) · 정책뉴스(policy) — 경제 관련 부처만 (없으면 전부)"""
    from bs4 import BeautifulSoup
    url, pat = (("https://www.korea.kr/briefing/pressReleaseList.do", r"pressReleaseView\.do") if kind == "press"
                else ("https://www.korea.kr/news/policyNewsList.do", r"policyNewsView\.do"))
    soup = BeautifulSoup(_get(url).text, "html.parser")
    rows, seen = [], set()
    for a in soup.find_all("a", href=True):
        if not re.search(pat, a["href"]):
            continue
        nid = re.search(r"newsId=(\d+)", a["href"])
        if not nid or nid.group(1) in seen:
            continue
        seen.add(nid.group(1))
        t = a.find("strong") or a.select_one("span.text") or a
        src = a.select_one("span.source")
        src_txt = src.get_text(" ", strip=True) if src else ""
        title = re.sub(r"\s+", " ", t.get_text(" ", strip=True))
        if not title:
            continue
        org = re.sub(r"20\d\d[.\-]\d\d[.\-]\d\d\.?|\d\d:\d\d", " ", src_txt)
        org = re.sub(r"\s+", " ", org).strip(" |·-") or "정부"
        view = "briefing/pressReleaseView.do" if kind == "press" else "news/policyNewsView.do"
        rows.append({"t": title, "o": org, "dt": _dt(src_txt or a.get_text(" ", strip=True)),
                     "u": f"https://www.korea.kr/{view}?newsId={nid.group(1)}", "src": "정책브리핑"})
    econ = [r for r in rows if any(k in r["o"] for k in ECON)]
    return (econ if (econ_only and econ) else rows)[:n]


def fsc_press(n=10):
    """금융위원회 보도자료"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(_get("https://www.fsc.go.kr/no010101").text, "html.parser")
    out, seen = [], set()
    for a in soup.select("div.subject a[href]"):
        m = re.search(r"/no010101/(\d+)", a["href"])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        li = a.find_parent("li")
        txt = li.get_text(" ", strip=True) if li else ""
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if title:
            out.append({"t": title, "o": "금융위원회", "dt": _dt(txt), "u": f"https://www.fsc.go.kr/no010101/{m.group(1)}", "src": "금융위원회"})
        if len(out) >= n:
            break
    return out


SOURCES = {
    "market": [("네이버 주요뉴스", lambda: naver_list("mainnews", 20)), ("다음 경제", lambda: daum_economy(20))],
    "flash": [("네이버 속보", lambda: naver_list("flashnews", 30))],
    "gov": [("정책브리핑 보도자료", lambda: korea_kr("press", 25)), ("금융위원회", lambda: fsc_press(10)),
            ("정책브리핑 정책뉴스", lambda: korea_kr("policy", 10))],
}


def collect(log=print):
    """{at, market:[…], flash:[…], gov:[…], errors:[…]} — 출처 하나가 실패해도 나머지는 그대로"""
    out = {"at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "errors": []}
    for sec, srcs in SOURCES.items():
        items, seen = [], set()
        for name, fn in srcs:
            try:
                got = fn()
            except Exception as e:  # noqa: BLE001
                out["errors"].append(f"{name}: {type(e).__name__}")
                continue
            for it in got:
                k = re.sub(r"\W", "", it["t"])[:40]
                if k and k not in seen:
                    seen.add(k)
                    items.append(it)
            time.sleep(0.2)
        items.sort(key=lambda x: x.get("dt") or "", reverse=True)
        out[sec] = items
    log(f"[뉴스] 시장 {len(out['market'])} · 속보 {len(out['flash'])} · 정부 {len(out['gov'])}"
        + (f" · 실패 {', '.join(out['errors'])}" if out["errors"] else ""))
    return out


def demo():
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    return {"at": now, "errors": [],
            "market": [{"t": "데모: 코스피, 외국인 순매수에 반등", "o": "데모일보", "dt": now, "u": "https://example.com/1", "src": "네이버"}],
            "flash": [{"t": "데모: 데모상승A 공급계약 체결", "o": "데모통신", "dt": now, "u": "https://example.com/2", "src": "네이버"}],
            "gov": [{"t": "데모: 자본시장 활성화 방안 발표", "o": "금융위원회", "dt": now[:10], "u": "https://example.com/3", "src": "금융위원회"}]}
