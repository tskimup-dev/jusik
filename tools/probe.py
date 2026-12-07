"""데이터 출처 확인용 1회성 점검 (결과만 로그로 출력)"""
import re
import requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
S = requests.Session(); S.headers.update(UA)

def show(tag, r, pat=None, n=600):
    t = r.text
    print(f"\n### {tag} -> {r.status_code} len={len(t)} url={r.url}")
    if pat:
        print("  matches:", len(re.findall(pat, t)), re.findall(pat, t)[:8])
    print("  methods:", sorted(set(re.findall(r"method=([A-Za-z]+)", t)))[:20])
    print("  inputs:", re.findall(r'name="([A-Za-z_]+)"', t)[:30])
    body = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S))
    print("  text:", re.sub(r"<[^>]+>", " ", body)[:n])

def tryit(tag, fn, *a, **k):
    try:
        show(tag, fn(*a, **k), k.pop("pat", None) if False else None)
    except Exception as e:
        print(f"\n### {tag} ERROR {e}")

K = "https://kind.krx.co.kr/investwarn/"
for path, main, sub in [("investattentwarnrisky.do", "investattentwarnriskyMain", "investattentwarnriskySub"),
                        ("undertakingattention.do", "searchUndertakingAttentionMain", "searchUndertakingAttentionSub"),
                        ("tradinghaltissue.do", "searchTradingHaltIssueMain", "searchTradingHaltIssueSub"),
                        ("adminissue.do", "searchAdminIssueMain", "searchAdminIssueSub")]:
    tryit(f"KIND GET {path} {main}", S.get, K + path, params={"method": main}, timeout=20)
    for mi in ("1", "2"):
        tryit(f"KIND POST {path} {sub} menuIndex={mi}", S.post, K + path,
              data={"method": sub, "menuIndex": mi, "currentPageSize": "100", "pageIndex": "1", "orderMode": "", "orderStat": "", "marketType": ""},
              headers={"Referer": K + path + "?method=" + main, "X-Requested-With": "XMLHttpRequest"}, timeout=20)

for u in ["https://finance.naver.com/sise/investment_alert.naver?type=caution", "https://finance.naver.com/sise/investment_alert.naver?type=warning",
          "https://finance.naver.com/sise/management.naver", "https://finance.naver.com/sise/trading_halt.naver"]:
    try:
        r = S.get(u, timeout=20); print(f"\n### NAVER {u} -> {r.status_code} len={len(r.text)} codes={len(set(re.findall(r'code=(\\d{6})', r.text)))}")
    except Exception as e:
        print("NAVER ERR", u, e)

for u in ["https://finance.naver.com/research/company_list.naver", "https://finance.naver.com/research/company_list.naver?searchType=itemCode&itemCode=005930"]:
    try:
        r = S.get(u, timeout=20); t = r.content.decode("euc-kr", "ignore")
        rows = re.findall(r'company_read\.naver\?nid=(\d+)[^"]*"[^>]*>([^<]+)<', t)
        print(f"\n### RESEARCH {u} -> {r.status_code} len={len(t)} rows={len(rows)} {rows[:3]}")
        print("  sample:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))[t.find("종목명") if "종목명" in t else 0:][:400])
        if rows:
            rr = S.get("https://finance.naver.com/research/company_read.naver?nid=" + rows[0][0] + "&page=1", timeout=20).content.decode("euc-kr", "ignore")
            i = rr.find("목표가")
            print("  read:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", rr[i - 300:i + 500])) if i > 0 else rr[:300])
    except Exception as e:
        print("RESEARCH ERR", e)

for sid in ("CPIAUCSL", "UNRATE", "FEDFUNDS", "DGS10"):
    try:
        r = S.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": sid}, timeout=30)
        print(f"\n### FRED {sid} -> {r.status_code} {r.text.splitlines()[:1]} ... {r.text.splitlines()[-2:]}")
    except Exception as e:
        print("FRED ERR", sid, e)
try:
    import yfinance as yf
    h = yf.Ticker("^VIX").history(period="5d"); print("\n### VIX", h["Close"].round(2).to_dict())
except Exception as e:
    print("VIX ERR", e)
