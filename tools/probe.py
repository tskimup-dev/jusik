import re, requests, json
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
S = requests.Session(); S.headers.update(UA)
K = "https://kind.krx.co.kr/investwarn/"
for path, main in [("investattentwarnrisky.do", "investattentwarnriskyMain"), ("tradinghaltissue.do", "searchTradingHaltIssueMain")]:
    t = S.get(K + path, params={"method": main}, timeout=20).text
    print(f"\n### {path}")
    for m in re.finditer(r"(Sub|menuIndex|forward|searchCodeType|marketType|orderMode|currentPageSize|startDate|fromDate|selDate|searchFromDate)", t):
        pass
    for kw in ("Sub", "menuIndex", "forward", "fn_", "function f", "ajax", "searchForm"):
        idx = [m.start() for m in re.finditer(re.escape(kw), t)][:6]
        for i in idx:
            print(f"  [{kw}] ", re.sub(r"\s+", " ", t[max(0, i - 160):i + 220]))
    forms = re.findall(r"<form[^>]*>.*?</form>", t, flags=re.S)
    for f in forms:
        if "AKCFrm" in f: continue
        print("  FORM:", re.sub(r"\s+", " ", f)[:1500])
for u in ["https://finance.naver.com/research/company_list.naver", "https://finance.naver.com/sise/investment_alert.naver?type=warning"]:
    t = S.get(u, timeout=20).text
    print(f"\n### NEW {u}")
    print("  apis:", sorted(set(re.findall(r"https?://[a-zA-Z0-9.\-]*(?:api|stock)[a-zA-Z0-9.\-]*/[A-Za-z0-9/_\-.?=&{}]*", t)))[:40])
    print("  rel:", sorted(set(re.findall(r'"(/api/[^"]{3,120})"', t)))[:30])
    i = t.find("__NEXT_DATA__"); print("  next_data:", t[i:i+600] if i > 0 else "none")
    for kw in ("itemCode", "researchId", "nid", "goalPrice", "targetPrice", "brokerName"):
        j = t.find(kw); print(f"  [{kw}]", re.sub(r"\s+", " ", t[max(0, j-150):j+250]) if j > 0 else "-")
for u in ["https://m.stock.naver.com/api/research/company?page=1&pageSize=5", "https://m.stock.naver.com/api/stock/005930/research?page=1&pageSize=5",
          "https://m.stock.naver.com/api/research/list?category=company&page=1&pageSize=5", "https://stock.naver.com/api/research/company?page=1&pageSize=5"]:
    try:
        r = S.get(u, timeout=15); print(f"\n### TRY {u} -> {r.status_code} {r.text[:300]}")
    except Exception as e:
        print("TRY ERR", u, e)
try:
    r = S.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": "UNRATE"}, timeout=90)
    print("\n### FRED90", r.status_code, r.text[-80:])
except Exception as e:
    print("FRED90 ERR", e)
for sid in ("CUUR0000SA0", "LNS14000000"):
    try:
        r = S.get(f"https://api.bls.gov/publicAPI/v1/timeseries/data/{sid}", timeout=30)
        j = r.json(); d = j["Results"]["series"][0]["data"][:3]
        print(f"\n### BLS {sid} {r.status_code} {j.get('status')} {d}")
    except Exception as e:
        print("BLS ERR", sid, e)
