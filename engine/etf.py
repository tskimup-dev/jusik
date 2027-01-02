"""국내 지수·업종 ETF 목록 (해외·채권·레버리지·인버스·커버드콜 제외) — 네이버 ETF 목록 한 번 조회, 무료"""
import json
import re

from data import _get

URL = "https://finance.naver.com/api/sise/etfItemList.nhn"
KIND = {1: "지수", 2: "업종"}
NO = re.compile(r"레버리지|인버스|2X|3X|선물|커버드콜|콜매도|채권|국채|혼합|금리|KOFR|CD|TDF|TRF|머니마켓|단기|미국|나스닥|S&P|다우|차이나|중국|항셍|일본|니케이|인도|베트남|유로|유럽|글로벌|선진국|신흥국|대만|아시아|월드|달러|엔화|골드|구리|은현물|금현물|원유|WTI|리츠|부동산|인프라|비트코인|버퍼|타겟|프리미엄|위클리|데일리", re.I)


def parse(raw):
    for enc in ("utf-8", "cp949"):
        try:
            js = json.loads(raw.decode(enc))
            break
        except (UnicodeDecodeError, ValueError):
            continue
    else:
        raise ValueError("ETF 목록을 읽지 못함")
    return js["result"]["etfItemList"]


def etf_list():
    """[{code, name, kind, chg(%), val(원), cap(억)}] 거래대금 큰 순"""
    out = []
    for x in parse(_get(URL).content):
        kind, name, code = KIND.get(int(x.get("etfTabCode") or 0)), str(x.get("itemname") or "").strip(), str(x.get("itemcode") or "")
        if not kind or not name or NO.search(name) or not re.fullmatch(r"\d[0-9A-Z]{5}", code):
            continue
        out.append({"code": code, "name": name, "kind": kind, "chg": float(x.get("changeRate") or 0), "val": float(x.get("amonut") or x.get("amount") or 0) * 1e6, "cap": float(x.get("marketSum") or 0)})
    return sorted(out, key=lambda x: -x["val"])
