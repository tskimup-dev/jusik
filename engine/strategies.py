"""매매 규칙 6개 (국내주식 · 일봉 · 매수 전용)

2026-12-29에 규칙 76개를 같은 계좌(동시 5종목·종목당 20%·왕복 비용 0.5%)로 약 5년 돌려 순위를 매기고 위에서 6개만 남김.
성적은 lab/rank_result.json 에서 읽음. 자료를 일부러 흔든 12번 중 9번 이상 버틴 1·2위만 추천과 매매에 쓰고, 3~6위는 '참고'로만 둠.

  entry(B, i) → None 또는 {"stop","target","note", "need": {"rank":…, "nsec":…}}
  need 가 있으면 그날 시장 전체를 봐야 아는 조건(거래대금 순위, 함께 오른 종목 수)이 남았다는 뜻 → confirm() 으로 마무리
"""
import time

YT = "https://www.youtube.com/watch?v="
MINVAL = 1e9          # 20일 평균 거래대금 10억 이상
UP5, TOP100 = .05, 100
LATE = .10            # 스윙: 오늘 이만큼 넘게 오른 종목은 늦은 것으로 보고 안 삼 (2027-01-02 combine_lab: 두 기간 모두 나아짐)


def _day(d):
    return str(d).replace("-", "")[:8]


def facts(B, i):
    """오늘(i) 종가까지 아는 값. 시험(rank_lab)과 같은 식"""
    c, h, l, v, b = B["c"], B["h"], B["l"], B["v"], B["bars"][i]
    if i < 60 or not c[i - 1] or not c[i]:
        return None
    if B.get("_f") and B["_f"][0] == i:
        return B["_f"][1]
    vals = [c[k] * v[k] for k in range(i - 20, i + 1)]
    ago20 = sum(vals[:-1]) / 20
    f = {"chg": c[i] / c[i - 1] - 1, "up": c[i] > b["o"], "wick": (h[i] - c[i]) / c[i], "val": vals[-1], "v20": sum(vals[1:]) / 20,
         "vr": vals[-1] / ago20 if ago20 else 0, "hi20": max(h[i - 20:i]), "hi60": max(h[i - 60:i]), "ma5": sum(c[i - 4:i + 1]) / 5,
         "hi250": max(h[max(0, i - 250):i])}   # 상장 1년이 안 된 종목은 상장 뒤 최고가 (시험과 같음)
    B["_f"] = (i, f)
    return f


def liquid(f):
    return bool(f) and f["v20"] >= MINVAL and f["chg"] < .29


class Strategy:
    key = name = short = source = ""
    rank, passed = 0, True
    bold = False                  # 공격형: 가장 뜨거운 종목을 따라 사는 위험한 규칙. 표시만 하고 추천·자동매매에는 안 씀
    entry_close = True            # 그날 종가에 삼
    videos, rules, exit = [], [], {}
    trend, fit, fit_why = True, "ok", ""
    kinds = ("스윙형",)

    def fam(self):
        return self.key

    def entry(self, B, i):
        raise NotImplementedError


class Friday(Strategy):
    key, short, rank = "friday", "금요일 주도주", 1
    name = "금요일 주도주 종가 → 월요일 아침"
    source, kinds = "홍인기", ("단타형",)
    fit_why = "금요일 장 끝날 때 한 번 사고, 다음 거래일 아침 9시에 팔아요"
    exit = {"morning": True}
    videos = [("대왕개미 홍인기 · 단타를 다시 시작한다면", YT + "UCSLIOFpWmk")]
    rules = ["금요일에만 봄", "종가가 최근 60일 최고가를 넘음", "오늘 5% 이상 상승", "거래대금 순위 50위 안",
             "함께 움직이는 종목 가운데 거래대금 100위 안이면서 5% 이상 오른 것이 3개 이상(자기 포함)",
             "금요일 종가에 사서 다음 거래일 아침 시가에 전부 판다"]

    def entry(self, B, i):
        f = facts(B, i)
        if not liquid(f) or time.strptime(_day(B["bars"][i]["d"]), "%Y%m%d").tm_wday != 4 or f["chg"] < .05 or B["c"][i] <= f["hi60"]:
            return None
        return {"stop": B["c"][i] * .9, "target": None, "need": {"rank": 50, "peer": 3}, "note": f"금요일에 {f['chg'] * 100:.1f}% 오르며 60일 최고가를 넘음"}


class CloseAB(Strategy):
    key, short, rank = "close_ab", "종가 신호", 2
    name = "종가 신호 A+B (쉬었다가 1년 최고가에 다시 다가서는 날)"
    source = "침착해 · 신정재 · 홍인기 + 동반 상승"
    fit_why = "장 끝날 때 한 번 사고, 손절은 증권사 자동 주문에 맡겨요"
    exit = {"sl": 10, "tp": 20, "hold": 20}
    videos = [("부자회사원 · 신고가 돌파 직장인", YT + "aIEKQ-92EhQ"), ("대왕개미 홍인기", YT + "UCSLIOFpWmk")]
    rules = ["1년 최고가의 93% 이상까지 올라옴 (A등급은 95%)", "최근 20일 동안은 1년 최고가를 찍지 않고 쉬었음",
             "오늘 2% 이상 10% 미만으로 오르고 시가보다 높게, 윗꼬리 2% 이하로 마감 (A등급은 1%). 이미 10% 넘게 오른 날은 사지 않음", "거래대금이 최근 20일 평균의 1.5배 이상 (A등급은 2배)",
             "거래대금 순위 50위 안", "함께 움직이는 종목 2개 이상이 같이 오름 (A등급은 3개)",
             "종가에 사서 −10% 손절, +20% 익절, 늦어도 20거래일째 종가에 정리"]

    def entry(self, B, i):
        f = facts(B, i)
        if not liquid(f) or not f["hi250"]:
            return None
        near = B["c"][i] / f["hi250"]
        if near < .93 or f["hi20"] >= f["hi250"] * .999 or not f["up"] or f["wick"] > .02 or f["vr"] < 1.5 or not .02 <= f["chg"] < LATE:
            return None
        strict = near >= .95 and f["wick"] <= .01 and f["vr"] >= 2
        return {"stop": B["c"][i] * .9, "target": B["c"][i] * 1.2, "need": {"rank": 50, "peer": 2}, "strict": strict,
                "note": f"1년 최고가의 {near * 100:.0f}% · 거래대금 {f['vr']:.1f}배"}


class Mover10(Strategy):
    key, short, rank, passed, bold = "mover10", "신고가 급등", 3, False, True
    name = "60일 신고가 + 10% 상승 + 거래대금 500억"
    source, kinds = "서희파더 검색식", ("단타형",)
    fit_why = "참고만 하세요. 5년 시험에서 손해였어요"
    exit = {"sl": 5, "tp": 10, "hold": 5}
    videos = [("부자회사원 · 고수 47명 총정리", YT + "ZLJLcWIfj-Q")]
    rules = ["종가가 최근 60일 최고가를 넘음", "오늘 10% 이상 상승 (상한가는 제외)", "오늘 거래대금 500억 원 이상", "윗꼬리 3% 이하",
             "같은 업종 동반 상승 3종목 이상", "종가에 사서 −5% 손절, +10% 익절, 늦어도 5거래일째 종가에 정리"]

    def entry(self, B, i):
        f = facts(B, i)
        if not liquid(f) or f["chg"] < .10 or f["val"] < 5e10 or f["wick"] > .03 or B["c"][i] <= f["hi60"]:
            return None
        return {"stop": B["c"][i] * .95, "target": B["c"][i] * 1.1, "need": {"nsec": 3}, "note": f"{f['chg'] * 100:.1f}% 올라 60일 최고가 돌파 · 거래대금 {f['val'] / 1e8:,.0f}억"}


class HighSector(Strategy):
    key, short, rank, passed, bold = "highsec", "업종 신고가", 5, False, True
    name = "1년 신고가 + 같은 업종 신고가 3개"
    source = "박세익 · 홍인기"
    fit_why = "참고만 하세요. 자료를 조금만 바꿔도 결과가 뒤집혔어요"
    exit = {"sl": 10, "tp": 20, "hold": 40}
    videos = [("부자회사원 · 고수 47명 총정리", YT + "ZLJLcWIfj-Q")]
    rules = ["종가가 1년 최고가를 넘음", "오늘 3% 이상 오르고 시가보다 높게 마감", "거래대금이 최근 20일 평균의 2배 이상, 순위 200위 안",
             "같은 업종에서 오늘 1년 신고가를 낸 종목이 3개 이상(자기 포함)", "종가에 사서 −10% 손절, +20% 익절, 늦어도 40거래일째 종가에 정리"]

    def entry(self, B, i):
        f = facts(B, i)
        if not liquid(f) or B["c"][i] <= f["hi250"] or f["vr"] < 2 or not f["up"] or f["chg"] < .03:
            return None
        return {"stop": B["c"][i] * .9, "target": B["c"][i] * 1.2, "need": {"rank": 200, "nh": 3}, "note": f"1년 최고가를 넘음 · 거래대금 {f['vr']:.1f}배"}


class OrderBlock(Strategy):
    key, short, rank, passed, entry_close = "ob", "오더블록 눌림", 4, False, False
    name = "오더블록 눌림 매수"
    source = "쉽알남 · 슈퍼트레이더"
    fit_why = "참고만 하세요. 5년 시험에서 손해였어요"
    exit = {"text": "전고점에서 절반 익절 → 나머지는 산 가격에 손절선 → 10일 최저가가 깨지면 정리. 손절은 구간의 최저가 아래"}
    videos = [("쉽알남", YT + "-Tp2fhvVVGM"), ("슈퍼트레이더", YT + "DtXM8CcpZZ0")]
    rules = ["앞 음봉의 몸통을 다음 양봉이 통째로 감싸면, 그 음봉 몸통 구간이 지지 구간", "60일선 위에서 생긴 구간만", "가격이 처음으로 그 구간까지 내려왔다가 양봉이나 긴 아래꼬리로 반등하면 다음 날 시가에 산다"]

    def entry(self, B, i):
        f = facts(B, i)
        if not f or f["v20"] < MINVAL or B["sma60"][i] is None:
            return None
        bars, c = B["bars"], B["c"]
        t = bars[i]
        for k in range(i - 3, i - 25, -1):
            p, q = bars[k - 1], bars[k]
            if not (p["c"] < p["o"] and q["c"] > q["o"] and q["c"] >= p["o"] and q["o"] <= p["c"]) or c[k] < B["sma60"][k]:
                continue
            ztop, zbot, low, mid = p["o"], p["c"], min(p["l"], q["l"]), bars[k + 1:i]
            if not mid or min(b["l"] for b in mid) <= low or min(b["l"] for b in mid) <= ztop:
                continue
            peak = max(b["h"] for b in bars[k:i])
            react = t["c"] > t["o"] or (min(t["o"], t["c"]) - t["l"]) >= 0.5 * (t["h"] - t["l"])
            if t["l"] <= ztop and t["c"] >= zbot and react and peak > t["c"] * 1.02:
                return {"stop": low * 0.995, "target": peak, "note": f"지지 구간 {zbot:,.0f}~{ztop:,.0f}원까지 처음 내려왔다 반등", "half": True}
            return None
        return None


class BNF(Strategy):
    key, short, rank, passed = "bnf", "25일선 급락 반등", 6, False
    name = "25일선에서 20% 넘게 떨어진 뒤 반등"
    source, trend = "BNF (주식 비급)", False
    fit_why = "참고만 하세요. 5년 시험에서 손해였어요"
    exit = {"text": "25일선에 닿으면 익절, −8% 손절, 10거래일 안에 못 가면 정리"}
    videos = [("주식 비급 · BNF", YT + "uQe4OJGu6-8")]
    rules = ["어제 종가가 25일선보다 20% 넘게 아래", "오늘 양봉으로 마감하면 종가에 산다", "25일선에 닿으면 판다. 손절 −8%, 늦어도 10거래일"]

    def entry(self, B, i):
        f, c = facts(B, i), B["c"]
        if not f or f["v20"] < MINVAL:
            return None
        s25 = sum(c[i - 24:i + 1]) / 25
        if c[i - 1] / s25 - 1 > -0.20 or not f["up"]:
            return None
        return {"stop": c[i] * 0.92, "target": s25, "note": f"25일선보다 {(1 - c[i - 1] / s25) * 100:.0f}% 아래에서 양봉"}


ALL = [Friday(), CloseAB(), Mover10(), OrderBlock(), HighSector(), BNF()]
BY_KEY = {s.key: s for s in ALL}
MEMBERS, SUB = ALL, BY_KEY
PASSED = [s.key for s in ALL if s.passed]


# ---------------- 시장 전체를 봐야 아는 조건 ----------------
def market_ctx(rows, sector, friends=None):
    """rows {코드: (날짜, 종가×거래량, 등락률, 1년 신고가인지)}, sector {코드: 업종} → 거래대금 순위와 동반 상승 수 (시험과 같은 식)
    friends {코드: [함께 움직이는 종목]} 이 있으면 동반 수를 그것으로 세고, 없으면 업종으로 대신함"""
    if not rows:
        return {"day": None, "rank": {}, "nsec": {}, "npeer": {}, "pals": {}, "by": "업종", "nh": {}, "hot": []}
    day = max(x[0] for x in rows.values())
    cur = {k: x[1:3] for k, x in rows.items() if x[0] == day and x[1] > 0}
    high = {}
    for k in cur:
        if len(rows[k]) > 3 and rows[k][3] and sector.get(k, "미분류") != "미분류":
            high[sector[k]] = high.get(sector[k], 0) + 1
    order = sorted(cur, key=lambda k: -cur[k][0])
    rank = {k: n for n, k in enumerate(order)}
    cnt = {}
    for k in order[:TOP100]:
        s = sector.get(k)
        if s and s != "미분류" and cur[k][1] >= UP5:
            cnt.setdefault(s, []).append(k)
    act = {k for k in order[:TOP100] if cur[k][1] >= UP5}
    nsec = {k: len(cnt.get(sector.get(k), [])) for k in cur}
    pals = {k: [x for x in friends.get(k, []) if x in act] for k in cur} if friends else {}
    npeer = {k: len(pals[k]) + (k in act) for k in cur} if friends else nsec
    return {"npeer": npeer, "pals": pals, "by": "친구" if friends else "업종", "day": day, "rank": rank, "nsec": {k: len(cnt.get(sector.get(k), [])) for k in cur}, "nh": {k: high.get(sector.get(k), 0) for k in cur},
            "hot": sorted(([s, v] for s, v in cnt.items() if len(v) >= 2), key=lambda x: (-len(x[1]), rank[x[1][0]]))}


def confirm(need, code, ctx):
    """남은 조건 확인 → (맞음, 설명)"""
    r, n, h = ctx["rank"].get(code), ctx["nsec"].get(code, 0), (ctx.get("nh") or {}).get(code, 0)
    m = (ctx.get("npeer") or ctx["nsec"]).get(code, 0)
    if r is None or r >= need.get("rank", 10 ** 9) or n < need.get("nsec", 0) or h < need.get("nh", 0) or m < need.get("peer", 0):
        return False, ""
    if need.get("peer"):
        return True, f"거래대금 {r + 1}위 · 함께 움직이는 종목 {m}개 동반 상승"
    return True, f"거래대금 {r + 1}위 · " + (f"같은 업종 신고가 {h}종목" if need.get("nh") else f"같은 업종 {n}종목 동반 상승")


def plan(s, entry, stop, target):
    """직장인용 주문 계획"""
    w = lambda x: f"{x:,.0f}원"  # noqa: E731
    x = s.exit
    if not s.passed and "sl" in x:
        return ["참고용이에요. 추천과 자동매매에는 쓰지 않아요", f"파는 법: −{x['sl']}% 손절, +{x['tp']}% 익절, 늦어도 {x['hold']}거래일"]
    if x.get("morning"):
        return [f"사기: 오늘 장 끝나기 직전(15:20 무렵) {w(entry)} 근처. 오늘을 놓쳤으면 이 규칙은 건너뛰어요",
                "팔기: 다음 거래일 아침 9시 시작하자마자 전부 팔아요. 더 들고 가지 않아요", "주의: 밤사이 떨어진 채 시작하면 손절선으로 막을 수 없어요"]
    if "sl" in x:
        return [f"사기: 오늘 장 끝나기 직전(15:20 무렵) {w(entry)} 근처",
                f"손절: 체결되면 바로 {w(stop)} 자동 매도를 걸어요 (−{x['sl']}%)", f"익절: {w(target)} (+{x['tp']}%). 그 전에 직접 팔아도 돼요",
                f"늦어도 {x['hold']}거래일째 종가에 정리해요"]
    return ["참고용이에요. 추천과 자동매매에는 쓰지 않아요", x["text"]]


PRINCIPLES = [
    {"title": "사기 전에", "videos": [],
     "rules": ["돈이 몰리는 업종에서, 이미 신고가 근처까지 올라온 종목만 본다. 싸 보인다고 사지 않는다",
               "손절할 가격을 먼저 정하고, 그만큼 잃어도 괜찮은 수량만 산다", "애매하면 쉰다. 조건이 하나라도 빠지면 사지 않는다"]},
    {"title": "사고 나서", "videos": [],
     "rules": ["손절선은 내리지 않는다. 떨어진 종목을 더 사지 않는다", "금요일에 산 것은 다음 거래일 아침에 반드시 판다", "계좌가 10% 줄면 한 종목에 넣는 돈도 줄인다"]},
    {"title": "규칙을 바꿀 때", "videos": [],
     "rules": ["새 방법은 먼저 이 순위 시험을 통과해야 한다. 자료를 조금 흔들어도 결과가 버텨야 한다", "과거 성적은 미래를 보장하지 않는다. 처음에는 모의로, 실전은 1주부터"]},
]
