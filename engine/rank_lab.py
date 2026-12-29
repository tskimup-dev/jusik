"""모든 규칙 순위 매기기 (통계만, 종목 이름 없음): 지금 사이트 규칙 전부 + 종가 신호 + 영상·PDF에서 새로 뽑은 규칙을
똑같은 계좌(동시 5종목, 종목당 20%, 왕복 비용 0.5%)로 약 5년 돌려 순위를 매김.

- 순위 기준(돌리기 전에 정함): 앞 절반과 뒤 절반의 '달별 수익의 안정성(샤프)' 중 나쁜 쪽. 앞·뒤 각각 15건 미만이면 순위에서 뺌
- 시장 단계(방어)는 매수에 쓰지 않음. 참고로 방어를 뺀 결과도 함께 적음
- '고르는 일' 자체의 실력: 6개월마다 그때까지의 자료만으로 상위 6개를 골라 다음 6개월에 쓴 결과를 따로 이어 붙임
- 흔들어 보기(기준을 돌리기 전에 정함): 상위 10개를 ① 종목 10%의 업종을 지운 자료 6번 ② 신호 20%를 놓친 경우 4번 ③ 비용 0.3%·0.7% 로 다시 매김.
  원래 점수가 0보다 크고 12번 중 9번 이상 0보다 큰 규칙만 '사용'. 나머지는 순위에 들어도 '참고'
- 한계: 일봉이라 분봉 매매법은 시험하지 못함, 상장폐지 종목 없음, 업종 분류는 현재 기준(큰 업종도 전 종목), 같은 날 익절·손절이 모두 닿으면 손절로 처리
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import data  # noqa: E402
import overhaul_lab as L  # noqa: E402
import universe  # noqa: E402
from audit_lab import pool  # noqa: E402
from close_lab import ma  # noqa: E402
from early_lab import roll  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "lab" / "rank_result.json"
COST, TOP = 0.5, 6
START = 260


def rsi(c, n=14):
    d = np.diff(c, axis=1, prepend=c[:, :1])
    up, dn = np.nan_to_num(np.maximum(d, 0)), np.nan_to_num(np.maximum(-d, 0))
    a = np.zeros_like(up)
    b = np.zeros_like(up)
    for t in range(1, c.shape[1]):
        a[:, t] = (a[:, t - 1] * (n - 1) + up[:, t]) / n
        b[:, t] = (b[:, t - 1] * (n - 1) + dn[:, t]) / n
    return 100 - 100 / (1 + a / np.maximum(b, 1e-9))


def ema(c, n):
    out = np.full(c.shape, np.nan)
    x = np.where(np.isfinite(c), c, 0)
    k = 2 / (n + 1)
    e = x[:, 0]
    for t in range(c.shape[1]):
        e = np.where(np.isfinite(c[:, t]), np.where(e > 0, e + k * (x[:, t] - e), x[:, t]), e)
        out[:, t] = e
    return out


def new_rules(o, h, l, c, v, val, rank, nsec, nhsec, D):
    """이름 → (신호, 진입가 행렬 또는 None=그날 종가, 파는 방법). 전부 그날 종가까지 아는 값만 씀"""
    N, T = c.shape
    lag = lambda a, n=1: np.concatenate([np.full((N, n), np.nan), np.asarray(a, float)[:, :-n]], 1)  # noqa: E731
    hs, ls = np.nan_to_num(h, nan=0), np.nan_to_num(l, nan=1e12)
    hi = {n: roll(hs, n, np.max) for n in (20, 60, 120, 250)}
    lo = {n: roll(ls, n, np.min) for n in (60, 120)}
    m = {n: ma(c, n) for n in (5, 8, 10, 20, 50, 60, 120, 150, 200)}
    prev = lag(c)
    chg = np.nan_to_num(c / prev - 1)
    vr = np.nan_to_num(val / np.maximum(lag(ma(val, 20)), 1))
    wick = (h - c) / c
    up, body = c > o, np.abs(c - o) / c
    rise = lambda a, n: a > lag(a, n)  # noqa: E731
    any_in = lambda s, a, b: np.any([lag(s, p) == 1 for p in range(a, b + 1)], axis=0)  # noqa: E731
    R = rsi(c)
    F = {}

    def add(key, name, src, sig, e=None, **ex):
        F[key] = (name, src, sig, e, ex)
    A = (c >= hi[250] * .95) & (hi[20] < hi[250] * .999) & up & (wick <= .01) & (vr >= 2) & (rank < 50) & (chg >= .02) & (nsec >= 3)
    Bg = (c >= hi[250] * .93) & (hi[20] < hi[250] * .999) & up & (wick <= .02) & (vr >= 1.5) & (rank < 50) & (chg >= .02) & (nsec >= 2)
    add("close_a", "종가 신호 A", "침착해·신정재·홍인기 + 업종 동반", A, tp=20, sl=10, hold=20)
    add("close_ab", "종가 신호 A+B", "침착해·신정재·홍인기 + 업종 동반", A | Bg, tp=20, sl=10, hold=20)
    new250 = (c > hi[250]) & (vr >= 2) & up & (chg >= .03)
    add("high52", "1년 신고가 돌파 첫날", "윌리엄 오닐·이정윤·박세익", new250 & (hi[20] < hi[250] * .999), tp=20, sl=10, hold=60)
    add("highsec", "1년 신고가 + 같은 업종 신고가 3개", "박세익·홍인기", new250 & (nhsec >= 3) & (rank < 200), tp=20, sl=10, hold=40)
    add("box6m", "반년 횡보 박스 돌파", "듀크·전황·이정윤", (hi[120] / lo[120] <= 1.4) & (c > hi[120]) & (vr >= 2) & up, sl=10, below=m[20], hold=120)
    add("stage2", "150일선 위 저항 돌파(2단계 시작)", "와인스타인·올투", (c > m[150]) & any_in(c < m[150], 1, 30) & (m[150] >= lag(m[150], 20) * .995) & (c > hi[60]) & (vr >= 2) & up, sl=10, below=m[50], hold=120)
    brk = (c > hi[120]) & (vr >= 2) & up
    z = np.zeros((N, T), bool)
    for p in range(3, 21):
        line = lag(np.where(brk, hi[120], np.nan), p)
        z |= (l <= line * 1.02) & (c >= line) & (np.nan_to_num(roll(ls, p, np.min), nan=0) >= line * .95 if p > 1 else True)
    add("retest", "돌파선까지 되돌림 뒤 반등", "PDF 2번 타점·유목민", z & up & (vr < 1.5), tp=20, sl=7, hold=40)
    nh = c > hi[120]
    add("pull20", "신고가 뒤 20일선 눌림", "남석관", any_in(nh, 3, 15) & rise(m[20], 5) & (m[20] > m[60]) & (l <= m[20] * 1.01) & (c >= m[20]) & up & (vr < 1), tp=20, sl=8, hold=30)
    touch50 = l <= m[50] * 1.01
    add("pull50", "신고가 뒤 50일선 첫 눌림", "올투·유목민 45일선", any_in(c > hi[250], 5, 60) & rise(m[50], 10) & touch50 & ~any_in(touch50, 1, 20) & (c >= m[50]) & up, tp=20, sl=8, hold=60)
    add("ma60120", "60·120일선 정배열 전환 + 거래대금 상위", "전황", (m[60] > m[120]) & any_in(m[60] < m[120], 1, 20) & (c > hi[20]) & (rank < 100) & (vr >= 1.5) & up, sl=10, below=m[60], hold=120)
    big = (chg >= .10) & (c > hi[20]) & (vr >= 3) & (wick <= .03)
    quiet = ~any_in(chg >= .10, 1, 20)
    z = np.zeros((N, T), bool)
    for p in (1, 2, 3):
        z |= (lag(big & quiet & (c > m[200]), p) == 1) & (val <= .5 * lag(val, p))
    add("dry5", "첫 장대양봉 뒤 거래량 마른 음봉", "부자회사원 정리·수급단타왕", z & (c < o) & (body <= .03) & (c >= m[5]), sl=7, below=m[10], hold=30)
    lim = chg >= .29
    z = np.zeros((N, T), bool)
    for p in range(4, 11):
        z |= (lag(lim, p) == 1) & (val < .5 * lag(val, p))
    add("limit8", "상한가 뒤 8일선 눌림", "유목민", z & (l <= m[8] * 1.01) & (c >= m[8]), tp=15, sl=7, hold=15)
    z = (lag(lim, 3) == 1) & (lag(val, 1) < lag(val, 3)) & (lag(val, 2) < lag(val, 3)) & (lag(c, 1) >= (lag(o, 3) + lag(c, 3)) / 2) & (lag(c, 2) >= (lag(o, 3) + lag(c, 3)) / 2)
    add("limit2", "상한가 뒤 이틀 쉬고 재돌파", "마다스 강민석", z & (c > lag(h, 1)) & (val > lag(val, 1)) & up, tp=15, sl=7, hold=10)
    ref = (chg >= .15) & (val >= 1e11) & (c > m[120])
    lim_e = np.full((N, T), np.nan)
    top = np.full((N, T), np.nan)
    for p in range(2, 16):
        q = np.isnan(lim_e) & (lag(ref, p) == 1) & (np.nan_to_num(roll(hs, p - 1, np.max) if p > 2 else lag(h, 1)) <= lag(c, p) * 1.1) & ((roll(ls, p - 1, np.min) if p > 2 else lag(l, 1)) > lag(o, p))
        lim_e = np.where(q, lag(o, p), lim_e)
    add("jjswing", "장대양봉 시가까지 눌림", "JJ리더 직장인 스윙", l <= lim_e, np.minimum(np.where(np.isfinite(o), o, lim_e), lim_e), tp=10, sl=10, hold=20)
    add("rsi30", "RSI 30 회복(과매도 반등)", "역추세 정리·시윤주식", (lag(R) < 30) & (R >= 30) & up & (rank < 300), sl=10, above=m[20], hold=20)
    add("env20", "엔벨로프 -20% 하단 반등", "역추세 정리", (l <= m[20] * .8) & up & (rank < 300), tp=10, sl=10, hold=15)
    k26, k9, k52 = (roll(hs, 26, np.max) + roll(ls, 26, np.min)) / 2, (roll(hs, 9, np.max) + roll(ls, 9, np.min)) / 2, (roll(hs, 52, np.max) + roll(ls, 52, np.min)) / 2
    cloud = np.fmax(lag((k9 + k26) / 2, 26), lag(k52, 26))
    macd = ema(c, 12) - ema(c, 26)
    sig9 = ema(np.where(np.isfinite(c), macd - np.nanmin(macd) + 1, np.nan), 9) + np.nanmin(macd) - 1
    add("fuji126", "RSI 바닥 → MACD → 구름 돌파", "후지모토 1:2:6", any_in(R < 30, 1, 40) & (macd > sig9) & (c > cloud) & (lag(c) <= lag(cloud)) & up & (rank < 500), tp=20, sl=10, hold=60)
    mend = np.array([t + 1 == T or D[t + 1][:6] != D[t][:6] for t in range(T)])
    ends = np.where(mend)[0]
    m10 = np.full((N, T), np.nan)
    for q in range(9, len(ends)):
        m10[:, ends[q]] = np.nanmean(c[:, ends[q - 9:q + 1]], 1)
    me_up, me_dn = np.zeros((N, T), bool), np.zeros((N, T), bool)
    for q in range(10, len(ends)):
        a, b = ends[q - 1], ends[q]
        me_up[:, b] = (c[:, b] > m10[:, b]) & (c[:, a] <= m10[:, a])
        me_dn[:, b] = c[:, b] < m10[:, b]
    big200 = np.zeros((N, T), bool)
    a60 = np.nan_to_num(ma(val, 60))
    big200[(-a60).argsort(0).argsort(0) < 200] = True
    add("month10", "월봉 10개월선 돌파(큰 종목)", "성승현", me_up & big200, flag=me_dn, hold=250)
    add("mover10", "신고가 + 10% 상승 + 거래대금 500억", "서희파더 검색식", (c > hi[60]) & (val >= 5e10) & (chg >= .10) & (wick <= .03) & (nsec >= 3), tp=10, sl=5, hold=5)
    add("strong", "거래대금 20위 강세 대장주", "홍인기", (c >= o * 1.1) & (val >= 1e11) & (rank < 20) & (nsec >= 3), tp=10, sl=5, hold=5)
    add("overnight", "신고가 근접 종가 → 다음 날 아침", "돌팬티·신정재·디앤서", (c >= hi[250] * .97) & (c >= m[5]) & (wick <= .01) & up & (chg >= .03) & (rank < 50) & (nsec >= 2), nextopen=True, hold=1)
    fri = np.array([time.strptime(d, "%Y%m%d").tm_wday == 4 for d in D])
    add("friday", "금요일 주도주 종가 → 월요일 아침", "홍인기", (c > hi[60]) & (chg >= .05) & (rank < 50) & (nsec >= 3) & fri[None, :], nextopen=True, hold=1)
    add("re20", "20일선 이탈 뒤 거래대금 실린 회복", "전황", (lag(c) < lag(m[20])) & (c > m[20]) & (m[60] > m[120]) & (rank < 30) & (chg >= .03) & (vr >= 1.2) & up, sl=7, below=m[20], hold=40)
    z = np.zeros((N, T), bool)
    for p in range(1, 6):
        z |= (lag((chg >= .10) & (c > hi[250]) & (rank < 50), p) == 1) & (val <= .4 * lag(val, p))
    add("doji5", "신고가 장대양봉 뒤 거래량 준 도지", "김형준", z & (body <= .01) & (c >= m[5]), sl=7, below=m[5], hold=20)
    add("panic10", "오르던 종목의 10일선 투매 받기", "공돌투자자", (c < m[10]) & ~any_in(c < m[10], 1, 10) & rise(m[20], 5) & (c > m[60]) & (rank < 100), tp=5, sl=7, hold=5)
    # 최근 한 달 영상(구독자 30만 이상 채널)과 '돈이 몰리는 곳' 규칙
    base = (chg >= .10) & (val >= 5e10) & (wick <= .03) & (c > m[200])
    top_w = (h - np.maximum(o, c)) / c
    add("ymin500", "500억 장대양봉 다음 날 갭·윗꼬리 종가", "유목민(부자회사원)", (lag(base) == 1) & (o > prev) & (c >= prev) & (top_w >= .03) & (chg < .15), tp=10, sl=7, hold=10)
    add("jhlead", "60·120일선 정배열 + 신고가 장대양봉", "전황(부자회사원)", (m[60] > m[120]) & rise(m[120], 20) & (c > hi[60]) & (chg >= .05) & (rank < 30) & (vr >= 1.5) & up, sl=10, below=m[20], hold=120)
    add("siyun5", "강한 종목이 5일선을 되찾는 날", "시윤주식", any_in((c > hi[120]) & (chg >= .10) & (val >= 1e10), 3, 20) & rise(m[60], 10) & (lag(c) < lag(m[5])) & (c > m[5]) & up, tp=15, sl=7, hold=20)
    z = np.zeros((N, T), bool)
    for p in range(5, 11):
        z |= (lag((chg >= .20) & (val >= 1e10) & (nsec >= 3), p) == 1) & (roll(np.nan_to_num(c, nan=1e12), p - 1, np.min) >= lag(c, p)) & (c > np.fmax(roll(hs, p, np.max), 0))
    add("survivor", "급등 뒤 1주 안 밀리고 신고가", "시윤주식 주도주 구별법", z & up, tp=20, sl=10, hold=20)
    r120 = c / lag(c, 120) - 1
    ok20 = np.isfinite(r120) & (np.nan_to_num(ma(val, 20)) >= 1e9)
    rs = np.where(ok20, r120, np.nan)
    order = np.where(ok20, rs, -9).argsort(0).argsort(0)
    pct = 1 - (N - 1 - order) / np.maximum(1, ok20.sum(0))
    add("rs95", "상대강도 상위 5% + 60일 신고가", "KB증권 민재기·오닐", ok20 & (pct >= .95) & (c > hi[60]) & (vr >= 1.5) & (nsec >= 2) & up, sl=10, below=m[20], hold=60)
    r20 = lag(ma(rank.astype(float), 20))
    add("rankjump", "돈이 갑자기 몰린 첫날", "거래대금 순위 200위 밖 → 30위 안", (r20 > 200) & (rank < 30) & (chg >= .05) & (wick <= .03) & (nsec >= 3) & up, tp=20, sl=10, hold=20)
    in30 = rank < 30
    add("stay3", "돈이 3일째 머무는 주도주", "거래대금 30위 안 3일 연속 + 업종 동반", in30 & (lag(in30) == 1) & (lag(in30, 2) == 1) & ~(lag(in30, 3) == 1) & (c > hi[20]) & (nsec >= 3) & up, tp=20, sl=10, hold=20)
    return F, chg


def walk(k, i, e, ex, o, h, l, c):
    """신호마다 파는 날과 수익률. 손절은 장중(시가가 더 낮으면 시가), 이평 이탈은 그날 종가"""
    n, T = len(e), c.shape[1]
    r, x = np.full(n, np.nan), np.full(n, -1)
    last = e.copy()
    hold = ex["hold"]

    def out(q, px, j):
        q = q & np.isnan(r)
        r[q] = (px / e - 1)[q]
        x[q] = (i + j)[q]
    for j in range(1, hold + 1):
        t = i + j
        live = np.isnan(r) & (t < T)
        if not live.any():
            break
        tt = np.minimum(t, T - 1)
        O, Hh, Lo, C = (np.where(np.isfinite(a[k, tt]), a[k, tt], last) for a in (o, h, l, c))
        if ex.get("nextopen"):
            out(live, O, j)
        if ex.get("sl"):
            s = e * (1 - ex["sl"] / 100)
            out(live & (Lo <= s), np.minimum(O, s), j)
        if ex.get("tp"):
            s = e * (1 + ex["tp"] / 100)
            out(live & (Hh >= s), np.maximum(O, s), j)
        if ex.get("below") is not None:
            out(live & (C < ex["below"][k, tt]), C, j)
        if ex.get("above") is not None:
            out(live & (C >= ex["above"][k, tt]), C, j)
        if ex.get("flag") is not None:
            out(live & ex["flag"][k, tt], C, j)
        if j == hold:
            out(live, C, j)
        last = np.where(live, C, last)
    q = np.isnan(r)                       # 자료 끝까지 안 판 것: 마지막 종가로 평가
    r[q] = (last / e - 1)[q]
    x[q] = T - 1
    return r, x, q


def main():
    t0 = time.time()
    say = lambda *a: print(f"[{(time.time() - t0) / 60:.1f}분]", *a, flush=True)  # noqa: E731
    items = pool(20)

    def one(it):
        try:
            b = data.naver_daily(it["code"], 1500)
            return (it["code"], b) if len(b) >= 300 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(one, items) if x]
    codes, Bars = [x for x, _ in got], [b for _, b in got]
    sec = universe.kr_sectors(print, codes)
    names = sorted({v[0] for v in sec.values()})
    sid = np.array([names.index(sec[x][0]) if x in sec else -1 for x in codes])
    say("종목", len(Bars), "/", len(items), "업종", len(names))
    cnt = {}
    for b in Bars:
        for x in b:
            cnt[x["d"]] = cnt.get(x["d"], 0) + 1
    D = sorted(d for d, n in cnt.items() if n >= len(Bars) * 0.3)
    days = {"d": D, "i": {d: i for i, d in enumerate(D)}}
    N, T = len(Bars), len(D)
    o, h, l, c, v = (np.full((N, T), np.nan) for _ in range(5))
    for k, b in enumerate(Bars):
        for x in b:
            i = days["i"].get(x["d"])
            if i is not None and x["v"] > 0:
                o[k, i], h[k, i], l[k, i], c[k, i], v[k, i] = x["o"], x["h"], x["l"], x["c"], x["v"]
    closes = c.copy()
    for k in range(N):
        r = closes[k]
        for i in range(1, T):
            if r[i] != r[i]:
                r[i] = r[i - 1]
    np.seterr(all="ignore")
    nd, _, idx = L.index_gates(D)
    val = np.nan_to_num(c * v)
    rank = (-val).argsort(0).argsort(0)
    lag = lambda a, n=1: np.concatenate([np.full((N, n), np.nan), a[:, :-n]], 1)  # noqa: E731
    chg0 = np.nan_to_num(c / lag(c) - 1)
    hi250 = roll(np.nan_to_num(h, nan=0), 250, np.max)
    act, newhi = (rank < 100) & (chg0 >= .05), c > hi250
    def rules_with(sid):
        A, B = np.zeros((max(1, len(names)), T)), np.zeros((max(1, len(names)), T))
        for s in range(len(names)):
            A[s], B[s] = act[sid == s].sum(0), newhi[sid == s].sum(0)
        has = sid[:, None] >= 0
        return (*new_rules(o, h, l, c, v, val, rank, np.where(has, A[sid], 0), np.where(has, B[sid], 0), D), A)
    F, chg, SA = rules_with(sid)
    v20 = np.nan_to_num(ma(val, 20))
    jump = (l < lag(c) * 0.69) | (h > lag(c) * 1.31)      # 액면분할·감자 등으로 값이 튄 날 뒤 120일은 제외
    taint = np.zeros((N, T), bool)
    cj = np.cumsum(jump, 1)
    taint[:, 120:] = (cj[:, 120:] - cj[:, :-120]) > 0
    taint[:, :120] = cj[:, :120] > 0
    # 참고: 오늘 주도 업종(거래대금 100위 안에서 5% 이상 오른 종목 3개 이상)이 다음 날에도 주도하는지, 대장주를 그날 종가에 사면 어떤지
    ld = SA >= 3
    days_on = [t for t in range(START, T - 5) if ld[:, t].any()]
    again = {str(n): round(100 * float(np.mean([ld[s, t + n] for t in days_on for s in np.where(ld[:, t])[0]])), 1) for n in (1, 2, 3, 5)}
    base = round(100 * float(ld[:, START:].mean()), 1)
    lead_r = {"다음 날 시가": [], "다음 날 종가": [], "5일 뒤 종가": []}
    mkt = {"다음 날 종가": [], "5일 뒤 종가": []}
    for t in days_on:
        for s in np.where(ld[:, t])[0]:
            z = np.where((sid == s) & act[:, t] & ~taint[:, t] & (chg0[:, t] < .29))[0]
            if len(z):
                k = z[np.argmax(val[z, t])]
                lead_r["다음 날 시가"].append(o[k, t + 1] / c[k, t] - 1)
                lead_r["다음 날 종가"].append(c[k, t + 1] / c[k, t] - 1)
                lead_r["5일 뒤 종가"].append(c[k, t + 5] / c[k, t] - 1)
                mkt["다음 날 종가"].append(np.nanmedian(c[:, t + 1] / c[:, t]) - 1)
                mkt["5일 뒤 종가"].append(np.nanmedian(c[:, t + 5] / c[:, t]) - 1)
    lead_stat = {"다시 주도": again, "아무 업종이나 주도": base, "표본": len(lead_r["다음 날 시가"]),
                 "대장": {k: {"avg": round(float(np.nanmean(v)) * 100, 2), "win": round(100 * float(np.mean(np.array(v)[np.isfinite(v)] > 0)), 1)} for k, v in lead_r.items()},
                 "보통 종목": {k: round(float(np.nanmean(v)) * 100, 2) for k, v in mkt.items()}}
    say("주도 업종", lead_stat)
    trades, info = {}, {}

    def collect(sig, e, exi):
        k, i = np.where(sig & ~taint & (v20 >= L.MINVAL) & (chg < .29) & np.isfinite(c))
        q = i >= START
        k, i = k[q], i[q]
        q = i < T - 1
        k, i = k[q], i[q]
        px = (c if e is None else e)[k, i].astype(float)
        r, x, op = walk(k, i, px, exi, o, h, l, c)
        bad = (np.cumsum(jump, 1)[k, x] - cj[k, i]) > 0     # 들고 있는 동안 값이 튄 것은 뺌
        return [(0, 0, int(a), D[b], D[z], float(p), float(rr * 100 - COST), float(val[a, b]), bool(w))
                       for a, b, z, p, rr, w, y in zip(k, i, x, px, r, op, bad) if not y]
    for key, (name, src, sig, e, exi) in F.items():
        trades[key] = collect(sig, e, exi)
        info[key] = {"name": name, "src": src, "exit": {a: (b if isinstance(b, (int, float, bool)) else "이평·월봉") for a, b in exi.items()}, "new": True}
        say(key, name, "신호", len(trades[key]))
    L.GATES.update({"없음": None})
    L.GATE_NAMES = ("없음",)
    errs = {}
    with Pool(initializer=init) as p:
        for n, (out, e) in enumerate(p.imap_unordered(L.work, list(enumerate(Bars)), chunksize=4)):
            errs.update(e)
            for t in out:
                trades.setdefault(L.RULES[t[0]].key, []).append(t)
            if (n + 1) % 500 == 0:
                say("기존 규칙", n + 1)
    for m in L.RULES:
        info[m.key] = {"name": m.name, "new": False}
    rng = np.random.default_rng(7)                          # 비교용: 거래대금 50위 안에서 아무거나 하루 2개
    pk, pi = [], []
    for t in range(START, T - 1):
        z = np.where((rank[:, t] < 50) & (chg[:, t] < .29) & ~taint[:, t])[0]
        for a in rng.choice(z, min(2, len(z)), replace=False):
            pk.append(a), pi.append(t)
    pk, pi = np.array(pk), np.array(pi)
    r, x, op = walk(pk, pi, c[pk, pi], {"tp": 20, "sl": 10, "hold": 20}, o, h, l, c)
    rnd = [(0, 0, int(a), D[b], D[z], float(c[a, b]), float(rr * 100 - COST), float(val[a, b]), bool(w)) for a, b, z, rr, w in zip(pk, pi, x, r, op)]
    mid = START + (T - START) // 2

    def ev(trs, a, b):
        eq, rets, n = L.simulate([t for t in trs if t[3] >= D[a]], days, closes, D[a], D[b])
        return (L.score(eq, D[a:b + 1], rets) if rets else {"n": 0, "sharpe": -9}), eq, rets

    def rate(trs, a, b):
        m = a + (b - a) // 2
        s1, s2 = ev(trs, a, m)[0], ev(trs, m + 1, b)[0]
        ok = s1["n"] >= 15 and s2["n"] >= 15
        return (min(s1["sharpe"], s2["sharpe"]) if ok else None), s1, s2
    table = []
    for key, trs in trades.items():
        if not trs:
            continue
        sc, s1, s2 = rate(trs, START, T - 1)
        table.append({"key": key, **info[key], "score": sc, "all": ev(trs, START, T - 1)[0], "앞": s1, "뒤": s2, "최근1년": ev(trs, T - 250, T - 1)[0],
                      "방어 뺌": ev([t for t in trs if t[3] in nd], START, T - 1)[0], "방어 때만": ev([t for t in trs if t[3] not in nd], START, T - 1)[0], "신호": len(trs)})
    table.sort(key=lambda x: -(x["score"] if x["score"] is not None else -99))
    pick = []
    for x in table:                                         # 같은 뿌리(A 와 A+B)는 하나만
        if x["score"] is None or (x["key"] in ("close_a", "close_ab") and any(p in ("close_a", "close_ab") for p in pick)):
            continue
        pick.append(x["key"])
        if len(pick) == TOP:
            break
    say("상위", pick)
    # 흔들어 보기
    top10, shake = [x["key"] for x in table[:10] if x["score"] is not None], {}
    g = np.random.default_rng(29)
    for n in range(6):
        F2 = rules_with(np.where(g.random(N) < .1, -1, sid))[0]
        for k in top10:
            trs = collect(*F2[k][2:]) if k in F2 else trades[k]
            shake.setdefault(k, []).append(rate(trs, START, T - 1))
        del F2
        say("흔들기", n + 1)
    for n in range(4):
        for k in top10:
            shake[k].append(rate([t for t in trades[k] if g.random() >= .2], START, T - 1))
    for dc in (.2, -.2):
        for k in top10:
            shake[k].append(rate([(*t[:6], t[6] + dc, *t[7:]) for t in trades[k]], START, T - 1))
    shaken = {k: {"점수": [None if a is None else round(float(a), 2) for a, _, _ in v], "0보다 큼": sum((a or -1) > 0 for a, _, _ in v), "번": len(v),
                  "두 기간 수익": sum((b.get("total") or -1) > 0 and (d.get("total") or -1) > 0 for _, b, d in v)} for k, v in shake.items()}
    say(shaken)
    folds, oos, oosr, ds, lvl, cut = [], [], [], [], 1.0, START + 500
    while cut + 40 < T:
        end = min(cut + 125, T - 1)
        cand = []
        for key, trs in trades.items():
            if key == "close_a":
                continue
            sc = rate([t for t in trs if t[4] < D[cut]], START, cut - 1)[0]
            if sc is not None:
                cand.append((sc, key))
        cand.sort(reverse=True)
        ks = [k for _, k in cand[:TOP]]
        s, eq, rt = ev([t for k in ks for t in trades[k] if D[cut] <= t[3]], cut, end)
        folds.append({"from": D[cut], "to": D[end], "pick": ks, "ret": s.get("total"), "n": s["n"]})
        say(folds[-1])
        oos += list(eq * lvl)
        lvl = oos[-1]
        ds += D[cut:end + 1]
        oosr += rt
        cut = end + 1
    # '앞·뒤 모두 수익이던 규칙만' 고르는 방식의 실력: 같은 6개월 이어 붙이기
    oos2, oosr2, ds2, lvl, cut, folds2 = [], [], [], 1.0, START + 500, []
    while cut + 40 < T:
        end = min(cut + 125, T - 1)
        cand = []
        for key, trs in trades.items():
            if key == "close_a":
                continue
            sc = rate([t for t in trs if t[4] < D[cut]], START, cut - 1)[0]
            if sc is not None and sc > 0:
                cand.append((sc, key))
        ks = [k for _, k in sorted(cand, reverse=True)[:TOP]]
        s, eq, rt = ev([t for k in ks for t in trades[k] if D[cut] <= t[3]], cut, end)
        folds2.append({"from": D[cut], "to": D[end], "pick": ks, "ret": s.get("total", 0), "n": s["n"]})
        oos2 += list(eq * lvl)
        lvl = oos2[-1]
        ds2 += D[cut:end + 1]
        oosr2 += rt
        cut = end + 1
    say("통과 규칙만", folds2)
    near = lambda q, d: q[max(x for x in q if x <= d)]  # noqa: E731
    by = {x["key"]: x for x in table}
    good = [k for k in pick if by[k]["score"] > 0 and shaken.get(k, {}).get("0보다 큼", 0) >= 9]
    gm = [t for k in good for t in trades[k]]

    def line(trs):                                          # 달마다 계좌 값 (시작 = 100)
        eq = ev(trs, START, T - 1)[1]
        return [[D[START + i][:6], round(float(eq[i]) * 100, 1)] for i in range(len(eq)) if i + 1 == len(eq) or D[START + i][:6] != D[START + i + 1][:6]]
    lines = {"합침": line(gm), **{k: line(trades[k]) for k in good}}
    days_held = {k: round(float(np.mean([days["i"][t[4]] - days["i"][t[3]] for t in trades[k] if t[3] >= D[START] and t[3] in days["i"] and t[4] in days["i"]])), 1) for k in pick}
    merged = [t for k in pick for t in trades[k]]
    res = {"at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stocks": N, "from": D[START], "to": D[-1], "split": D[mid], "cost": COST, "slots": L.SLOTS, "errors": errs,
           "rules": len(table), "양수": sum((x["all"].get("total") or -1) > 0 for x in table), "앞뒤 모두 양수": sum((x["앞"].get("total") or -1) > 0 and (x["뒤"].get("total") or -1) > 0 for x in table),
           "pick": pick, "pick합침": ev(merged, START, T - 1)[0], "pick합침 최근1년": ev(merged, T - 250, T - 1)[0], "아무거나": ev(rnd, START, T - 1)[0],
           "지수": {k: round((near(q, D[-1]) / near(q, D[START]) - 1) * 100, 1) for k, q in idx.items()},
           "고르기 실력": {**L.score(np.array(oos), ds, oosr), "from": ds[0]}, "folds": folds,
           "통과": good, "통과합침": ev(gm, START, T - 1)[0], "통과합침 최근1년": ev(gm, T - 250, T - 1)[0], "통과합침 앞": ev(gm, START, mid)[0], "통과합침 뒤": ev(gm, mid + 1, T - 1)[0],
           "통과만 고르기 실력": {**L.score(np.array(oos2), ds2, oosr2), "from": ds2[0]}, "folds2": folds2, "선": lines, "보유일": days_held, "주도 업종": lead_stat, "흔들기": shaken, "table": table}
    (OUT.parent / "sector_map.json").write_text(json.dumps({"at": res["at"], "map": {x: sec[x][0] for x in codes if x in sec}}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    say("끝", res["pick합침"], res["고르기 실력"], res["아무거나"])


def init():
    L.GATES.update({"없음": None})
    L.GATE_NAMES = ("없음",)


if __name__ == "__main__":
    main()
