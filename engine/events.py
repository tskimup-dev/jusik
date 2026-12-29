"""배당락·권리락·액면분할처럼 주가가 끊겨 보이는 날을 공시에서 찾음 (네이버 공시, 읽기만).
배당락: 이 날부터 사면 이번 배당을 못 받고, 배당만큼 내려서 시작하는 일이 많음.
권리락·무상증자·액면분할: 주식 수가 늘며 가격이 크게 낮아져 보임 → 손절 주문이 잘못 걸릴 수 있어 더 조심."""
import re
import threading
import time
from datetime import date, datetime, timedelta

URL = 'https://m.stock.naver.com/api/stock/{}/disclosure'
_C, _L = {}, threading.Lock()
SKIP = ('자회사', '종속회사', '철회')
# (제목에 든 말, 보여 줄 이름, 날짜 앞에 오는 말, 크게 끊기는 일인지)
KINDS = ((('배당락',), '배당락', ('적용일',), False), (('권리락',), '권리락', ('적용일',), True),
         (('현금ㆍ현물', '배당'), '배당락', ('배당기준일',), False), (('무상증자', '결정'), '무상증자', ('신주배정기준일', '신주배정 기준일'), True),
         (('주식분할', '결정'), '액면분할', ('신주권상장예정일', '신주의 상장 예정일', '신주권상장'), True), (('주식병합', '결정'), '주식병합', ('신주권상장예정일', '신주의 상장 예정일', '신주권상장'), True),
         (('감자', '결정'), '감자', ('신주상장예정일', '신주권상장', '감자기준일'), True), (('유상증자', '주주배정'), '유상증자', ('신주배정기준일', '신주배정 기준일'), True))
# 거래소가 쉬는 날 (2027년, 배당기준일을 거래일로 바꿀 때만 씀)
REST = {'2026-12-31', '2027-01-01', '2027-02-08', '2027-02-09', '2027-03-01', '2027-05-05', '2027-05-13', '2027-08-16', '2027-09-14', '2027-09-15', '2027-09-16', '2027-10-04', '2027-10-11', '2027-12-27', '2027-12-31'}


def _get(url):
    import requests
    r = requests.get(url, timeout=6, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://m.stock.naver.com/'})
    r.raise_for_status()
    return r


def back(d, n):
    """d 가 쉬는 날이면 그 앞 거래일로, 거기서 n 거래일 앞"""
    def open_(x):
        return x.weekday() < 5 and x.isoformat() not in REST
    while not open_(d):
        d -= timedelta(days=1)
    for _ in range(n):
        d -= timedelta(days=1)
        while not open_(d):
            d -= timedelta(days=1)
    return d


def supply(code, day):
    """외국인·기관 최근 5거래일 수급 (오늘은 빼고, 저녁에 확정된 값만). (한마디, 외국인 주, 기관 주) 또는 None. 참고 표시만"""
    key = ('s' + code, day.isoformat())
    with _L:
        if key in _C:
            return _C[key][1]
    n = lambda v: float(str(v or 0).replace(',', '').replace('+', '') or 0)  # noqa: E731
    try:
        rows = [x for x in _get(f'https://m.stock.naver.com/api/stock/{code}/trend?pageSize=10').json() if str(x['bizdate']) < day.strftime('%Y%m%d')][:5]
        if len(rows) < 5:
            return None
        f, o = sum(n(x.get('foreignerPureBuyQuant')) for x in rows), sum(n(x.get('organPureBuyQuant')) for x in rows)
    except Exception:
        return None
    got = ('좋음' if f > 0 and o > 0 else '불량' if f <= 0 and o <= 0 else '보통', round(f), round(o))
    with _L:
        _C[key] = (time.time(), got)
    return got


def ahead(d):
    """다음 거래일"""
    d += timedelta(days=1)
    while d.weekday() > 4 or d.isoformat() in REST:
        d += timedelta(days=1)
    return d


def friday(d):
    """d 부터 처음 오는, 장이 열리는 금요일"""
    while d.weekday() != 4 or d.isoformat() in REST:
        d += timedelta(days=1)
    return d


def tag(codes, today):
    """{종목: (짧은 글, 조심할 일인지)}. 조심 = 권리락처럼 크게 끊기거나 다음 거래일이 배당락"""
    from concurrent.futures import ThreadPoolExecutor
    nxt, out = ahead(today), {}
    with ThreadPoolExecutor(5) as ex:
        for code, ev in zip(codes, ex.map(lambda c: events(c, today), codes)):
            s = note(ev, today, nxt)
            if s:
                out[code] = (s, any(today.isoformat() < e['d'] and (e['big'] or e['d'] == nxt.isoformat()) for e in ev))
    return out


def plain(text):
    t = re.sub(r'\\u003[cCeE]', lambda m: '<' if m.group().lower().endswith('c') else '>', text)
    return re.sub(r'(\\[nrt]|&nbsp;|\s)+', ' ', re.sub(r'<[^>]+>', ' ', t))


def kind(title):
    if any(w in title for w in SKIP):
        return None
    return next((k for k in KINDS if all(w in title for w in k[0])), None)


def when(k, text):
    """공시 글에서 날짜를 찾음. 배당·증자 기준일은 하루 앞 거래일이 '락' 날 (사고 이틀 뒤 결제)"""
    for word in k[2]:
        m = re.search(re.escape(word) + r'[^0-9]{0,30}(20\d\d)[-.년 ]+(\d{1,2})[-.월 ]+(\d{1,2})', text)
        if m:
            d = date(*map(int, m.groups()))
            return back(d, 1) if '기준일' in word and k[1] != '감자' else d
    return None


def events(code, today=None, days=400):
    """[{d 날짜, t 이름, big 크게 끊기는 일}] — 지난 5일 ~ 앞으로 60일. 자료를 못 받으면 None"""
    today = today or date.today()
    key = (code, today.isoformat())
    with _L:
        if key in _C and time.time() - _C[key][0] < 3 * 3600:
            return _C[key][1]
    out, seen = {}, 0
    try:
        for x in _get(URL.format(code) + '?page=1&pageSize=60').json():
            k, at = kind(str(x.get('title', ''))), datetime.fromisoformat(str(x['datetime'])[:19]).date()
            if not k or (today - at).days > 100 or seen >= 5:
                continue
            seen += 1
            d = when(k, plain(_get(URL.format(code) + '/' + str(int(x['disclosureId']))).text))
            if d and -5 <= (d - today).days <= 60:
                out.setdefault((d.isoformat(), k[1]), dict(d=d.isoformat(), t=k[1], big=k[3]))
        got = sorted(out.values(), key=lambda e: e['d'])
    except Exception:
        return None
    with _L:
        if len(_C) > 400:
            _C.clear()
        _C[key] = (time.time(), got)
    return got


def note(ev, today, nxt=None):
    """화면에 쓸 짧은 글. nxt 는 다음 거래일"""
    out = []
    for e in ev or []:
        d = date.fromisoformat(e['d'])
        if d < today:
            continue
        near = '오늘' if d == today else '다음 거래일' if nxt and d == nxt else f'{d.month}/{d.day}'
        out.append(f"{near} {e['t']}")
    return ' · '.join(out[:3])
