import re, requests, json, datetime
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
S = requests.Session(); S.headers.update(UA)
K = "https://kind.krx.co.kr/investwarn/"
today = datetime.date.today(); start = today - datetime.timedelta(days=30)
S.get(K + "investattentwarnrisky.do", params={"method": "investattentwarnriskyMain"}, timeout=20)
def clean(t): return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", t))
for mi, fw in (("1", "invstcautnisu_sub"), ("2", "invstwarnisu_sub"), ("3", "invstriskisu_sub")):
    for extra in ({}, {"startDate": start.isoformat(), "endDate": today.isoformat()}):
        d = {"method": "investattentwarnriskySub", "currentPageSize": "3000", "pageIndex": "1", "orderMode": "3" if mi != "1" else "4",
             "orderStat": "D", "searchCodeType": "", "searchCorpName": "", "repIsuSrtCd": "", "menuIndex": mi, "forward": fw,
             "searchFromDate": today.isoformat(), "marketType": "", **extra}
        r = S.post(K + "investattentwarnrisky.do", data=d, headers={"Referer": K + "investattentwarnrisky.do?method=investattentwarnriskyMain", "X-Requested-With": "XMLHttpRequest"}, timeout=30)
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S)
        print(f"\n### WARN menu={mi} extra={bool(extra)} -> {r.status_code} len={len(r.text)} rows={len(rows)}")
        for x in rows[:4]: print("   ", clean(x)[:300])
        print("   codes:", re.findall(r"\b\d{6}\b", r.text)[:10], " onclick:", re.findall(r"onclick=\"([^\"]{0,80})", r.text)[:3])
S.get(K + "tradinghaltissue.do", params={"method": "searchTradingHaltIssueMain"}, timeout=20)
for extra in ({}, {"marketType": ""}, {"searchMode": "", "paxreq": "", "outsvcno": ""}):
    d = {"method": "searchTradingHaltIssueSub", "currentPageSize": "3000", "pageIndex": "1", "searchCodeType": "", "searchCorpName": "", "forward": "tradinghaltissue_sub", **extra}
    r = S.post(K + "tradinghaltissue.do", data=d, headers={"Referer": K + "tradinghaltissue.do?method=searchTradingHaltIssueMain", "X-Requested-With": "XMLHttpRequest"}, timeout=30)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S)
    print(f"\n### HALT {extra} -> {r.status_code} len={len(r.text)} rows={len(rows)}")
    for x in rows[:4]: print("   ", clean(x)[:300])
r = S.post(K + "adminissue.do", data={"method": "searchAdminIssueSub", "currentPageSize": "3000", "pageIndex": "1", "menuIndex": "1"}, timeout=30)
rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S)
print(f"\n### ADMIN rows={len(rows)}"); [print("   ", clean(x)[:200], re.findall(r'"([^"]*\d{6}[^"]*)"', x)[:3]) for x in rows[1:4]]
j = S.get("https://m.stock.naver.com/api/research/company", params={"page": 1, "pageSize": 3}, timeout=20).json()
print("\n### RLIST", json.dumps(j[:1], ensure_ascii=False))
rid = j[0]["researchId"]
for u in [f"https://m.stock.naver.com/api/research/company/{rid}", f"https://m.stock.naver.com/api/research/{rid}",
          "https://m.stock.naver.com/api/research/company?page=1&pageSize=3&itemCode=005930",
          "https://m.stock.naver.com/api/research/company?page=1&pageSize=3&searchType=itemCode&itemCode=005930",
          "https://m.stock.naver.com/api/stock/005930/research"]:
    try:
        r = S.get(u, timeout=15); print(f"\n### R {u} -> {r.status_code} {r.text[:500]}")
    except Exception as e: print("R ERR", u, e)
