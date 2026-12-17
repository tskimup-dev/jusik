"""통합 사이트 출처 점검 (형식만): 어떤 주소가 열리고, 어떤 모양(필드·링크 패턴)인지 숫자로만 남김.
기사 제목·본문 같은 내용은 저장하지 않아요 → lab/source_result.json"""
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "source_result.json"
CODES = ["005930", "247540", "196170"]  # 코스피 대형 · 코스닥 2개 (형식 확인용)


def shape(v, depth=0):
    """JSON 모양만 (값 없이)"""
    if depth > 3:
        return type(v).__name__
    if isinstance(v, dict):
        return {k: shape(x, depth + 1) for k, x in list(v.items())[:40]}
    if isinstance(v, list):
        return [len(v), shape(v[0], depth + 1) if v else None]
    return type(v).__name__


def get(url, **kw):
    t = time.time()
    try:
        r = data._S.get(url, timeout=15, **kw)
        return r, round(time.time() - t, 2), None
    except Exception as e:  # noqa: BLE001
        return None, round(time.time() - t, 2), type(e).__name__


def probe_json(url):
    r, sec, err = get(url)
    if err or r is None:
        return {"err": err, "sec": sec}
    out = {"status": r.status_code, "sec": sec, "bytes": len(r.content), "ctype": r.headers.get("content-type", "")[:40]}
    try:
        out["shape"] = shape(r.json())
    except Exception:  # noqa: BLE001
        out["json"] = False
    return out


def struct_of(html, pat):
    """pat에 맞는 링크 수 + 첫 링크를 감싼 태그들(이름·class)만"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    links = [a for a in soup.find_all("a", href=True) if re.search(pat, a["href"])]
    out = {"n_links": len(links), "n_unique": len({a["href"] for a in links})}
    if links:
        a = links[0]
        chain = []
        p = a
        for _ in range(5):
            p = p.parent
            if p is None:
                break
            chain.append(f"{p.name}.{'.'.join(p.get('class') or [])}")
        out["parents"] = chain
        out["a_class"] = a.get("class")
        out["href_example_shape"] = re.sub(r"\d", "9", a["href"])[:120]
        sib = a.find_parent(["li", "tr", "dl", "div"])
        if sib:
            txt = sib.get_text(" ", strip=True)
            out["has_date"] = bool(re.search(r"20\d\d[.-]\d\d[.-]\d\d|\d\d:\d\d", txt))
            out["item_tags"] = sorted({f"{t.name}.{'.'.join(t.get('class') or [])}" for t in sib.find_all(True)})[:25]
    return out


def probe_html(url, pat, enc=None, headers=None):
    r, sec, err = get(url, headers=headers or {})
    if err or r is None:
        return {"err": err, "sec": sec}
    if enc:
        r.encoding = enc
    out = {"status": r.status_code, "sec": sec, "bytes": len(r.content), "ctype": r.headers.get("content-type", "")[:40]}
    if r.status_code == 200:
        out.update(struct_of(r.text, pat))
    return out


def main():
    res = {"when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    # 종목 정보 (재무·밸류·수급·컨센서스) — 네이버 모바일
    for c in CODES:
        res[f"integration_{c[-2:]}"] = probe_json(f"https://m.stock.naver.com/api/stock/{c}/integration")
        res[f"basic_{c[-2:]}"] = probe_json(f"https://m.stock.naver.com/api/stock/{c}/basic")
        res[f"finance_annual_{c[-2:]}"] = probe_json(f"https://m.stock.naver.com/api/stock/{c}/finance/annual")
        res[f"trend_{c[-2:]}"] = probe_json(f"https://m.stock.naver.com/api/stock/{c}/trend?pageSize=20")
        time.sleep(0.5)
    # 종목 뉴스
    for u in (f"https://m.stock.naver.com/api/news/stock/{CODES[0]}?pageSize=5&page=1",
              f"https://m.stock.naver.com/api/news/stock/{CODES[1]}?pageSize=5&page=1"):
        res["stock_news_" + u.split("/stock/")[1][:6][-2:]] = probe_json(u)
    # 시장 뉴스 (포털)
    res["m_news_mainnews"] = probe_json("https://m.stock.naver.com/api/news/list?category=mainnews&page=1&pageSize=20")
    res["m_news_flashnews"] = probe_json("https://m.stock.naver.com/api/news/list?category=flashnews&page=1&pageSize=20")
    res["fin_mainnews"] = probe_html("https://finance.naver.com/news/mainnews.naver", r"news_read|article", "euc-kr")
    res["fin_news_list_258"] = probe_html("https://finance.naver.com/news/news_list.naver?mode=LSS2D&section_id=101&section_id2=258",
                                          r"news_read|article", "euc-kr")
    res["naver_news_sec_258"] = probe_html("https://news.naver.com/breakingnews/section/101/258", r"n\.news\.naver\.com/mnews/article")
    res["naver_news_sec_101"] = probe_html("https://news.naver.com/section/101", r"n\.news\.naver\.com/mnews/article")
    res["daum_news_economy"] = probe_html("https://news.daum.net/economy", r"v\.daum\.net/v/|/v/\d+")
    # 정부 발표
    res["korea_press"] = probe_html("https://www.korea.kr/briefing/pressReleaseList.do", r"pressReleaseView\.do")
    res["korea_policy"] = probe_html("https://www.korea.kr/news/policyNewsList.do", r"policyNewsView\.do")
    res["mofe_main"] = probe_html("https://www.mofe.go.kr/", r"nw/nes|detailNesDtaView|bbsId")
    res["fsc_press"] = probe_html("https://www.fsc.go.kr/no010101", r"no010101/\d+")
    res["bok_press"] = probe_html("https://www.bok.or.kr/portal/bbs/B0000338/list.do?menuNo=200761", r"view\.do|nttId")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: (v.get("status"), v.get("n_links"), v.get("err")) for k, v in res.items() if isinstance(v, dict)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
