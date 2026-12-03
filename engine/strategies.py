"""
매매 규칙 (일봉, 매수 전용). 모든 규칙은 i번째 봉 '종가' 기준으로 판단합니다.

각 전략:
  entry(B, i)        → None 또는 {"stop", "target"(없으면 None), "note"}
  update(B, j, tr)   → None(보유 유지) 또는 (청산가격, 사유). tr(거래 상태)를 고쳐 손절 이동·분할 청산을 기록
"""
from ind import find_box, pivots

YT = "https://www.youtube.com/watch?v="


def _stop_target_exit(B, j, tr):
    """공통: 손절/목표 장중 체결 (같은 날 둘 다 닿으면 보수적으로 손절)"""
    b = B["bars"][j]
    if b["l"] <= tr["stop"]:
        return (min(b["o"], tr["stop"]), "손절" if tr["stop"] < tr["entry"] else "본전/추적 손절")
    if tr.get("target") and b["h"] >= tr["target"]:
        return (max(b["o"], tr["target"]), "목표가")
    return None


def _breakeven(B, j, tr):
    """파비오: +1R 도달 후 손절을 본전으로"""
    if tr["stop"] < tr["entry"] and B["h"][j] >= tr["entry"] + tr["r0"]:
        tr["stop"] = tr["entry"]


class Strategy:
    key = name = short = source = ""
    videos = []
    rules = []
    trend = True  # 추세 순방향 전략인지 (역추세면 파비오 규칙상 C급)

    def entry(self, B, i):
        raise NotImplementedError

    def update(self, B, j, tr):
        raise NotImplementedError


class Turtle20(Strategy):
    key, short = "turtle20", "터틀 20일"
    name = "터틀 시스템1: 20일 신고가 돌파"
    videos = [("슈퍼트레이더", YT + "sTSvaQ9336M"), ("부자회사원 · 터틀의 방식", YT + "40hNEL9Cc7Y"),
              ("차트해커 앤드류", YT + "9nkJquB32h4")]
    rules = ["종가가 직전 20일 최고가를 돌파하면 매수", "200일선 위에서만 매수 (슈퍼트레이더)",
             "손절 = 매수가 − 2×ATR(20)", "종가가 직전 10일 최저가를 이탈하면 청산 (추적)",
             "한 번 매매 손실은 계좌의 2% 이내"]

    def entry(self, B, i):
        hh, s200, a = B["hh20"][i], B["sma200"][i], B["atr20"][i]
        if None in (hh, s200, a) or B["c"][i] <= hh or B["c"][i] < s200:
            return None
        return {"stop": B["c"][i] - 2 * a, "target": None, "note": f"20일 고가 {hh:,.2f} 돌파"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        ll = B["ll10"][j]
        if ll is not None and B["c"][j] < ll:
            return (B["c"][j], "10일 신저가 이탈")
        return None


class Turtle55(Strategy):
    key, short = "turtle55", "터틀 55일"
    name = "터틀 시스템2: 55일 신고가 돌파 + 4ATR 추적청산"
    videos = [("부자회사원 · 투자 말고 트레이딩", YT + "Zi6rGO2qyjs")]
    rules = ["종가가 직전 55일 최고가를 돌파하면 매수", "손절 = 매수가 − 2×ATR",
             "종가가 직전 20일 최저가를 이탈하면 청산", "또는 보유 중 최고 종가 − 4×ATR 아래로 내려오면 청산 (먼저 오는 쪽)",
             "처음이면 지수 ETF·시가총액 상위 종목, 주봉 운용도 가능"]

    def entry(self, B, i):
        hh, a = B["hh55"][i], B["atr20"][i]
        if None in (hh, a) or B["c"][i] <= hh:
            return None
        return {"stop": B["c"][i] - 2 * a, "target": None, "note": f"55일 고가 {hh:,.2f} 돌파"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        tr["peak"] = max(tr.get("peak", tr["entry"]), B["c"][j])
        a = B["atr20"][j]
        if a and B["c"][j] < tr["peak"] - 4 * a:
            return (B["c"][j], "4ATR 추적청산")
        ll = B["ll20"][j]
        if ll is not None and B["c"][j] < ll:
            return (B["c"][j], "20일 신저가 이탈")
        return None


class MACross(Strategy):
    key, short = "macross", "20/60 교차"
    name = "이동평균 20/60 골든크로스"
    videos = [("부자회사원 · 터틀의 방식", YT + "40hNEL9Cc7Y")]
    rules = ["20일선이 60일선을 위로 교차하면 매수", "20일선이 60일선 아래로 교차하면 매도",
             "보조 손절 = 매수가 − 2×ATR"]

    def entry(self, B, i):
        a, b, pa, pb = B["sma20"][i], B["sma60"][i], B["sma20"][i - 1], B["sma60"][i - 1]
        if None in (a, b, pa, pb, B["atr20"][i]) or not (pa <= pb and a > b):
            return None
        return {"stop": B["c"][i] - 2 * B["atr20"][i], "target": None, "note": "20일선이 60일선 상향 돌파"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if B["sma20"][j] is not None and B["sma20"][j] < B["sma60"][j]:
            return (B["c"][j], "데드크로스")
        return None


class Qullamaggie(Strategy):
    key, short = "qulla", "쿨라매기 돌파"
    name = "쿨라매기 돌파 (급등 후 수렴 → 돌파)"
    videos = [("손절봇", YT + "9mhbF8oM8Z8")]
    rules = ["최근 3개월 안에 30% 이상 오른 적 있는 종목만", "2주 이상 옆으로 쉬며 폭이 좁아지고 저점이 높아질 것",
             "10일선·20일선 위에 붙어 있을 것", "수렴 구간 고점을 종가로 돌파 (거래량 증가면 가산)",
             "손절 = 돌파한 날 저가, 손절폭이 평균 일변동폭(ADR)보다 크면 패스",
             "3~5일 뒤 절반 익절 + 나머지 손절을 본전으로", "나머지는 종가가 10일선 아래면 청산",
             "시장 전체가 하락장이면 쉬기", "1회 손실 계좌의 0.25~1%, 한 종목 최대 30%"]

    def entry(self, B, i):
        if i < 80 or None in (B["sma10"][i], B["sma20"][i], B["adr20"][i], B["sma10"][i - 1]):
            return None
        c, h, l = B["c"], B["h"], B["l"]
        # 1) 급등 이력: 최근 63일 안에서 저점→이후 고점 30% 이상
        lo, run = float("inf"), 0
        for k in range(i - 63, i - 5):
            lo = min(lo, l[k])
            run = max(run, h[k] / lo - 1)
        if run < 0.30:
            return None
        # 2) 수렴: 직전 10일 박스가 좁고, 뒤 5일 폭 < 앞 5일 폭, 저점 상승
        s = i - 10
        top, bot = max(h[s:i]), min(l[s:i])
        rng1 = max(h[s:s + 5]) - min(l[s:s + 5])
        rng2 = max(h[s + 5:i]) - min(l[s + 5:i])
        if (top / bot - 1) > 0.20 or rng2 > rng1 or min(l[s + 5:i]) < min(l[s:s + 5]):
            return None
        # 3) 이평선 위에서 서핑
        if c[i - 1] < B["sma10"][i - 1] or c[i - 1] < B["sma20"][i - 1]:
            return None
        # 4) 돌파
        if c[i] <= top:
            return None
        stop = l[i]
        if (c[i] - stop) / c[i] * 100 > B["adr20"][i] or c[i] <= stop:
            return None
        vol_ok = B["vol20"][i] and B["v"][i] > 1.5 * B["vol20"][i]
        return {"stop": stop, "target": None,
                "note": f"수렴 고점 {top:,.2f} 돌파" + (" · 거래량 급증" if vol_ok else "")}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        held = j - tr["in_idx"]
        if not tr.get("half") and held >= 3 and B["c"][j] > tr["entry"]:
            tr["half"] = True
            tr["parts"].append((0.5, B["c"][j]))
            tr["stop"] = max(tr["stop"], tr["entry"])
        if B["sma10"][j] and B["c"][j] < B["sma10"][j] and held >= 1:
            return (B["c"][j], "10일선 종가 이탈")
        return None


class PatrickBox(Strategy):
    key, short = "patrick", "패트릭 박스"
    name = "패트릭 닐 박스 매매"
    videos = [("차트슈타인", YT + "FXD1OFjkpzs")]
    rules = ["꼭짓점(고점·저점) 3개 이상 확인된 박스권만", "박스 하단에서 상승 장악형 양봉 → 매수, 목표 = 박스 상단",
             "박스 상단을 돌파한 뒤 되돌림이 상단에서 지지되면 → 매수, 손익비 1:3",
             "손절 = 직전 저점 아래", "돌파 후 다시 박스 안으로 들어오면 가짜 돌파",
             "박스권(횡보)에서 갭 돌파는 되돌림 가능성 높음", "진입 후 목표가까지 그대로 둔다"]
    trend = False

    def entry(self, B, i):
        box = find_box(B, i)
        if not box:
            return None
        bars = B["bars"]
        t, p = bars[i], bars[i - 1]
        top, bot = box["top"], box["bot"]
        hgt = top - bot
        engulf = t["c"] > t["o"] and t["c"] >= max(p["o"], p["c"]) and t["o"] <= max(p["o"], p["c"])
        if t["l"] <= bot + hgt * 0.2 and engulf and t["c"] < top:
            stop = min(bot, t["l"]) * 0.995
            if t["c"] > stop and (top - t["c"]) / (t["c"] - stop) >= 1.5:
                return {"stop": stop, "target": top, "note": f"박스 {bot:,.2f}~{top:,.2f} 하단 지지 반등", "box": box}
        recent = bars[i - 5:i]
        if (any(b["c"] > top for b in recent) and any(b["l"] <= top * 1.01 for b in recent[-3:] + [t])
                and t["c"] > top and t["c"] > t["o"]):
            stop = min(b["l"] for b in recent[-3:] + [t]) * 0.995
            if t["c"] > stop:
                return {"stop": stop, "target": t["c"] + 3 * (t["c"] - stop),
                        "note": f"박스 상단 {top:,.2f} 돌파 후 지지 확인", "box": box, "trend": True}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        return None


class ICTSweep(Strategy):
    key, short = "ict", "ICT 유동성 스윕"
    name = "ICT 유동성 사냥 (저점 스윕 후 복귀)"
    videos = [("트레이더 블랙 · JadeCap", YT + "SK5z_T0GtZ8")]
    rules = ["의미 있는 스윙 저점을 하나만 정한다", "가격이 그 저점을 깨고 내려갔다가 종가는 다시 위에서 마감 (스윕)",
             "바로 사지 말고 다음 봉의 반등을 확인한 뒤 매수", "손절 = 스윕 때 찍은 최저가", "목표 = 손절폭의 1.5배",
             "기준선이 없으면 억지로 매매하지 않기"]
    trend = False

    def entry(self, B, i):
        if i < 50:
            return None
        lows = [p for p in pivots(B, i - 1, k=3, lookback=40) if p[2] == "L"]
        if not lows:
            return None
        level = min(lows[-3:], key=lambda p: p[1])[1]
        y, t = B["bars"][i - 1], B["bars"][i]
        if y["l"] < level < y["c"] and t["c"] > t["o"] and t["c"] > y["h"]:
            stop = y["l"]
            if t["c"] > stop:
                return {"stop": stop, "target": t["c"] + 1.5 * (t["c"] - stop),
                        "note": f"스윙 저점 {level:,.2f} 스윕 후 반등 확인"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        return None


class KangPullback(Strategy):
    key, short = "kang", "강창권 눌림 종가"
    name = "강창권 장대양봉 후 조정 종가매매"
    videos = [("부자회사원 · 강창권 실전 주식투자기법", YT + "SN89jW86s-g")]
    rules = ["기준: 거래량 터진 장대양봉(몸통 7% 이상, 거래량 20일 평균의 2배 이상)",
             "① 2~3일 조정: 장대양봉 뒤 짧은 캔들 2~3개가 장대양봉 종가 −5% 안, 5일선 위, 거래량 감소 → 종가 매수 / 5일선 이탈 시 매도",
             "② 4음1양: 장대양봉 뒤 음봉 4개, 5번째 양봉이 20일선 근처에서 지지 + 거래량 감소 → 종가 매수",
             "③ 2주 조정: 장대양봉 뒤 8~12봉 거래량 줄며 조정, 거래량 늘며 5일선 위 양봉 → 매수 / 20일선 이탈까지 보유",
             "단기 고점: 장대양봉 2개로 이틀 50% 이상 오르면 고점 매도", "추격 매수 금지 · 20일선 이탈은 손절 원칙",
             "신고가 종목은 종가가 5일선 위면 보유, 대장주 위주"]

    BIG = 0.07

    def _big(self, B, k):
        b = B["bars"][k]
        return (b["o"] > 0 and (b["c"] - b["o"]) / b["o"] >= self.BIG and B["vol20"][k - 1]
                and b["v"] >= 2 * B["vol20"][k - 1])

    def entry(self, B, i):
        if i < 30 or None in (B["sma5"][i], B["sma20"][i]):
            return None
        bars, c = B["bars"], B["c"]
        t = bars[i]
        for k in range(i - 13, i - 1):
            if not self._big(B, k):
                continue
            big = bars[k]
            body = big["c"] - big["o"]
            after = bars[k + 1:i + 1]
            n = len(after)
            vavg = sum(b["v"] for b in after[:-1]) / max(1, n - 1)
            # ① 2~3일 조정 (짧은 캔들이 상단에서 버팀)
            if n in (2, 3) and all(abs(b["c"] - b["o"]) <= 0.4 * body and b["c"] >= big["c"] * 0.95
                                   and b["v"] < big["v"] * 0.7 for b in after) and c[i] > B["sma5"][i]:
                return {"stop": min(B["sma5"][i], min(b["l"] for b in after)) * 0.99, "target": None,
                        "note": "장대양봉 후 2~3일 짧은 조정", "exit5": True}
            # ② 4음1양
            if n == 5 and all(b["c"] < b["o"] for b in after[:4]) and t["c"] > t["o"] \
                    and t["l"] <= B["sma20"][i] * 1.03 and t["c"] >= B["sma20"][i] * 0.98 and vavg < big["v"] * 0.6:
                return {"stop": min(t["l"], B["sma20"][i]) * 0.98, "target": None, "note": "4음1양 20일선 지지"}
            # ③ 2주 조정 후 거래량 증가 양봉
            if 9 <= n <= 13 and vavg < big["v"] * 0.5 and t["c"] > t["o"] and t["v"] > 1.5 * vavg \
                    and c[i] > B["sma5"][i] and min(b["l"] for b in after) > big["o"]:
                return {"stop": min(b["l"] for b in after[:-1]) * 0.99, "target": None,
                        "note": f"장대양봉 후 {n - 1}봉 기간조정 → 거래량 증가 양봉"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        c = B["c"]
        if j >= 2 and c[j - 2] > 0 and c[j] / c[j - 2] - 1 >= 0.5:
            return (c[j], "단기 고점(이틀 50%↑)")
        line = "sma5" if tr.get("exit5") else "sma20"
        if B[line][j] and c[j] < B[line][j] and j > tr["in_idx"]:
            return (c[j], "5일선 이탈" if line == "sma5" else "20일선 이탈")
        return None


ALL = [Turtle20(), Turtle55(), MACross(), Qullamaggie(), PatrickBox(), ICTSweep(), KangPullback()]
BY_KEY = {s.key: s for s in ALL}

# 대시보드 '전략 설명' 탭에 함께 보여줄 공통 원칙
PRINCIPLES = [
    {"title": "파비오 발렌티니: 근거 개수로 A/B/C 등급, 등급별 위험 비중",
     "videos": [("제이 트레이더", YT + "BHYta_mQFuk"), ("청담동 차트킹", YT + "8ArYH9L6lMk")],
     "rules": ["근거가 많이 겹칠수록 A급 → 위험 비중 크게, 적으면 C급 → 작게", "추세 반대 방향(역추세) 매매는 무조건 C급",
               "수익이 손절폭만큼(+1R) 나면 손절을 본전으로", "거래량이 가장 많이 쌓인 가격대(POC)를 지지·저항으로",
               "가격과 매수세가 엇갈리면(괴리) 매집·분배 신호 — 이 사이트에서는 외국인+기관 순매수로 대신"]},
    {"title": "돈타쿠: 장세부터 판단",
     "videos": [("30대 우영이의 일기", YT + "ajn-33nYqlA")],
     "rules": ["지지선이 계속 깨지면 하락장, 저항이 계속 뚫리면 상승장", "장세 판단을 먼저 하고 그 방향으로 차트를 해석",
               "강한 상승 뒤 되돌림이 얕고 옆으로 기다가 다시 오르면 힘이 바뀐 것", "손절이 나면 내 판단(뷰) 자체를 다시 점검"]},
    {"title": "공통 자금 관리",
     "videos": [("슈퍼트레이더", YT + "sTSvaQ9336M"), ("손절봇", YT + "9mhbF8oM8Z8")],
     "rules": ["한 번 매매 손실은 계좌의 2% 이하 (쿨라매기는 0.25~1%)", "승률 25~40%여도 손익비가 크면 이길 수 있음",
               "손절선에 닿으면 고민하지 말고 나온다", "시장이 나쁠 때는 덜, 좋을 때 크게"]},
]
