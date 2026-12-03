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
    entry_close = False  # True면 신호 당일 종가에 진입 (종가배팅)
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
              ("차트해커 앤드류", YT + "9nkJquB32h4"), ("손절봇 · 리처드 데니스", YT + "Wj2Qw39Sjuw")]
    rules = ["종가가 직전 20일 최고가를 돌파하면 매수", "200일선 위에서만 매수 (슈퍼트레이더)",
             "손절 = 매수가 − 2×ATR(20)", "종가가 직전 10일 최저가를 이탈하면 청산 (추적)",
             "한 번 매매 손실은 계좌의 2% 이내",
             "맞으면 불타기: 가격이 0.5N(ATR) 오를 때마다 1단위 추가, 최대 4단위, 손절은 마지막 매수가 − 2N",
             "계좌가 10% 줄면 1단위 크기를 20% 줄이기"]

    def entry(self, B, i):
        hh, s200, a = B["hh20"][i], B["sma200"][i], B["atr20"][i]
        if None in (hh, s200, a) or B["c"][i] <= hh or B["c"][i] < s200:
            return None
        return {"stop": B["c"][i] - 2 * a, "target": None,
                "note": f"20일 고가 {hh:,.2f} 돌파 · 불타기 +{0.5 * a:,.2f}마다"}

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



# ═════════════ 2차 학습 영상 (2026-12) ═════════════
def _value(B, k):
    return B["c"][k] * B["v"][k]


class MA20Turn(Strategy):
    key, short = "ma20turn", "20일선 변곡"
    name = "20일선 하락→상승 변곡점 매수 (세력선)"
    videos = [("슈퍼개미 차트픽", YT + "gpsNL5axmEI")]
    rules = ["캔들이 20일선 아래, 20일선이 내려가던 종목만", "오늘 종가가 20일 전 종가를 넘으면 20일선이 위로 꺾임 → 매수",
             "이후 20일선은 지지선, 종가가 20일선을 깨고 20일선도 다시 꺾이면 매도",
             "참고: 영상은 60/120일선 골든크로스는 이미 늦은 신호라 오히려 매도, 데드크로스 뒤 매수를 권함 (여기선 백테스트로만 비교)"]
    trend = False

    def entry(self, B, i):
        c, s20 = B["c"], B["sma20"]
        if i < 45 or None in (s20[i], s20[i - 3]) or not (s20[i - 3] > s20[i - 1]):
            return None
        if not (c[i] > c[i - 20] and c[i - 1] <= c[i - 21] and c[i - 1] < s20[i - 1]):
            return None
        stop = min(B["l"][i - 10:i + 1]) * 0.99
        return {"stop": stop, "target": None, "note": f"20일 전 종가 {c[i - 20]:,.2f} 돌파 → 20일선 상승 전환"} if c[i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        c = B["c"]
        if j - tr["in_idx"] >= 2 and c[j] < B["sma20"][j] and c[j] < c[j - 20]:
            return (c[j], "20일선 이탈 + 하락 전환")
        return None


class Kojiro(Strategy):
    key, short = "kojiro", "이평 대순환"
    name = "이동평균선 대순환 (5·20·40일, 고지로 강사)"
    videos = [("부자회사원 · 이동평균선 투자법", YT + "lCIw8uaHAJE")]
    rules = ["5·20·40일선만 본다 (단기·중기·장기)", "스테이지6 상승변화기 '단>장>중': 역배열이 충분히 길었고 5일선이 20·40일선을 차례로 돌파 → 조기 매수",
             "스테이지1 안정상승기 '단>중>장' 정배열 → 보유·추가 (거래대금 터지면 비중 크게)", "캔들이 5일선 위에 있을 때만 진입",
             "스테이지2: 5일선이 20일선 아래로 + 20일선이 평평·하락 → 매도 (20일선이 계속 오르면 눌림목으로 보고 보유)"]

    def entry(self, B, i):
        s5, s20, s40, c = B["sma5"], B["sma20"], B["sma40"], B["c"]
        if i < 100 or None in (s40[i - 60], s5[i], B["atr20"][i]):
            return None
        rev = sum(1 for k in range(i - 60, i) if s5[k] < s20[k] < s40[k])
        st6 = s5[i] > s40[i] > s20[i] and s5[i - 1] <= s40[i - 1] and rev >= 15 and s20[i] >= s20[i - 3] * 0.998
        st1 = s5[i] > s20[i] > s40[i] and not (s5[i - 1] > s20[i - 1] > s40[i - 1]) and s40[i] > s40[i - 5]
        if not (st6 or st1) or c[i] < s5[i]:
            return None
        big = B["vol20"][i] and B["v"][i] > 2 * B["vol20"][i]
        return {"stop": c[i] - 2 * B["atr20"][i], "target": None,
                "note": ("스테이지6 '단>장>중' 상승변화기" if st6 else "스테이지1 정배열 진입") + (" · 거래량 급증" if big else "")}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        s5, s20 = B["sma5"], B["sma20"]
        if s5[j] < s20[j] and s20[j] <= s20[j - 3]:
            return (B["c"][j], "스테이지2 (5<20, 20일선 꺾임)")
        return None


class Livermore(Strategy):
    key, short = "livermore", "리버모어 피벗"
    name = "제시 리버모어 피벗 돌파 + 피라미딩"
    videos = [("차트슈타인 · 제시 리버모어", YT + "PgVNhywf--s")]
    rules = ["저점을 높인 뒤(전환점) 직전 고점을 큰 거래량으로 뚫으면 추세 시작 → 매수", "처음엔 자금의 10%만, +20%마다 20%·30%·40% 추가 (불타기, 물타기 금지)",
             "마지막 추가 매수가에서 −10%면 전량 청산", "조정은 직전 상승폭의 절반 이내·거래량 감소면 눌림목",
             "위험 신호: 역대급 거래량 + 장대 윗꼬리/음봉 반전, 또는 신고가인데 거래량 감소 → 전량 매도",
             "누적 손실 30%면 매매 중단, 복귀는 절반 금액으로"]

    def entry(self, B, i):
        if i < 60 or not B["vol20"][i]:
            return None
        pv = pivots(B, i, k=3, lookback=60)
        hs = [p for p in pv if p[2] == "H"]
        ls = [p for p in pv if p[2] == "L"]
        if len(hs) < 1 or len(ls) < 2 or ls[-1][1] <= ls[-2][1]:
            return None
        lvl = hs[-1][1]
        c = B["c"]
        if not (c[i] > lvl >= c[i - 1] and B["v"][i] >= 1.5 * B["vol20"][i]):
            return None
        stop = max(ls[-1][1] * 0.99, c[i] * 0.90)
        return {"stop": stop, "target": None, "note": f"저점 상승 후 피벗 {lvl:,.2f} 거래량 돌파 · +20%마다 불타기"} if c[i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        b, v20 = B["bars"][j], B["vol20"][j - 1]
        rng = b["h"] - b["l"]
        if v20 and b["v"] >= 3 * v20 and rng > 0 and (b["h"] - max(b["o"], b["c"])) / rng >= 0.5 and b["c"] > tr["entry"]:
            return (b["c"], "클라이맥스 거래량 + 윗꼬리 (위험 신호)")
        tr["peak"] = max(tr.get("peak", tr["entry"]), b["c"])
        if b["c"] < tr["peak"] * 0.9 and b["c"] > tr["entry"]:
            tr["stop"] = max(tr["stop"], tr["peak"] * 0.9)
        return None


class ONeilBase(Strategy):
    key, short = "oneil", "베이스 돌파"
    name = "오닐·미너비니 베이스 돌파 (컵·VCP·W·깃발)"
    videos = [("부자회사원 · 추세추종 매수매도 바이블", YT + "2F0FinMjh_Y")]
    rules = ["시장 점검: 지수가 50일선 위 · 50일선 상승 · 200일선 상승 (3개 충족=매수, 2개=소액, 1개 이하=쉬기)",
             "크게 오른 뒤 쉬는 베이스: 최소 5주, 고점 대비 12~35% 조정, 후반으로 갈수록 거래량 감소",
             "베이스 고점(피벗)을 50일 평균 거래량의 150% 이상으로 돌파한 날 매수", "돌파 가격보다 5% 이상 올라가 있으면 추격 금지",
             "손절은 매수가 −7~10% 또는 마지막 수축 구간 저점", "업종 1등주·시장보다 강한 종목(상대강도) 위주, 관심종목 10~20개",
             "아침: 손절 근처 종목 자동매도, 돌파 임박 종목 자동매수 예약 / 퇴근 후: 종가·거래량 확인"]

    def entry(self, B, i):
        if i < 120 or not B["vol50"][i]:
            return None
        h, l, c, v = B["h"], B["l"], B["c"], B["v"]
        for n in (60, 40, 25):
            top = max(h[i - n:i])
            low = min(l[i - n:i])
            depth = 1 - low / top
            if not (0.12 <= depth <= 0.35):
                continue
            if sum(v[i - 10:i]) / 10 >= B["vol50"][i]:
                continue
            if c[i] > top >= c[i - 1] and v[i] >= 1.5 * B["vol50"][i] and c[i] <= top * 1.05:
                stop = max(c[i] * 0.92, min(l[i - 10:i]) * 0.99)
                return {"stop": stop, "target": None, "note": f"{n // 5}주 베이스(조정 {depth * 100:.0f}%) 피벗 {top:,.2f} 돌파",
                        "chase": top * 1.05}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        if B["sma50"][j] and B["c"][j] < B["sma50"][j] and B["v"][j] > (B["vol50"][j] or 0):
            return (B["c"][j], "50일선 대량 이탈")
        return None


class BollingerW(Strategy):
    key, short = "bbw", "볼린저 쌍바닥"
    name = "존 볼린저 W 쌍바닥"
    videos = [("주식이 알고싶다 · 존 볼린저", YT + "PSItEYeP-eA"), ("슈퍼트레이더 · 볼린저밴드", YT + "kLEDyQlkMZQ")]
    rules = ["볼린저밴드 20일·2표준편차", "첫 저점은 하단밴드 밖, 두 번째 저점은 밴드 안(가격은 더 낮아도 됨), 두 번째 저점 거래량이 더 적을 것",
             "종가가 중심선(20일선)을 위로 넘고 거래량이 20일 평균의 1.3배 이상인 날 매수", "손절 = 두 번째 저점 아래, 목표 = 손익비 2:1",
             "손절폭이 너무 크면 패스", "밴드 상·하단 역매매는 중심선이 평평한 횡보장에서만"]
    trend = False

    def entry(self, B, i):
        if i < 60 or None in (B["bbl"][i - 40], B["sma20"][i], B["vol20"][i]):
            return None
        l, bbl, v, c, mid = B["l"], B["bbl"], B["v"], B["c"], B["sma20"]
        if not (c[i] > mid[i] and c[i - 1] <= mid[i - 1] and v[i] >= 1.3 * B["vol20"][i]):
            return None
        firsts = [k for k in range(i - 40, i - 6) if l[k] < bbl[k]]
        if not firsts:
            return None
        k1 = min(firsts, key=lambda k: l[k])
        k2 = min(range(k1 + 4, i), key=lambda k: l[k])
        if not (l[k2] >= bbl[k2] and l[k2] <= l[k1] * 1.03 and v[k2] < v[k1]):
            return None
        stop = l[k2] * 0.99
        if c[i] <= stop or (c[i] - stop) / c[i] > 0.12:
            return None
        return {"stop": stop, "target": c[i] + 2 * (c[i] - stop), "note": "W 쌍바닥 + 중심선 거래량 돌파"}

    def update(self, B, j, tr):
        return _stop_target_exit(B, j, tr)


class BollingerSqueeze(Strategy):
    key, short = "bbsq", "볼린저 스퀴즈"
    name = "볼린저밴드 수축 후 돌파"
    videos = [("슈퍼트레이더 · 볼린저밴드", YT + "kLEDyQlkMZQ")]
    rules = ["밴드 폭이 최근 120일 중 가장 좁은 수준(하위 10%)까지 수축", "수축 뒤 종가가 상단밴드를 거래량과 함께 돌파 + 중심선 상승",
             "상단은 위로, 하단은 아래로 벌어지면 추세 시작", "청산: 종가가 중심선(20일선) 아래", "상단 꺾이고 하단 올라오면 추세 끝"]

    def entry(self, B, i):
        bw = B["bw"]
        if i < 140 or None in (bw[i - 120], B["vol20"][i]):
            return None
        hist = sorted(x for x in bw[i - 120:i] if x is not None)
        if min(bw[i - 5:i]) > hist[len(hist) // 10]:
            return None
        c = B["c"]
        if not (c[i] > B["bbu"][i] and B["v"][i] >= 1.5 * B["vol20"][i] and B["sma20"][i] > B["sma20"][i - 3]):
            return None
        stop = B["sma20"][i]
        return {"stop": stop, "target": None, "note": "밴드 수축 후 상단 돌파"} if c[i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j > tr["in_idx"] and B["c"][j] < B["sma20"][j]:
            return (B["c"][j], "중심선 이탈")
        return None


class Emmanuel(Strategy):
    key, short = "squeeze200", "20·200 수렴"
    name = "임마누엘 20일·200일선 수렴 돌파"
    videos = [("차트 승부사 고니", YT + "z-jew4y_D0Y")]
    rules = ["200일선이 위를 향하고 가격이 그 위일 때만 매수 (역추세 금지)", "20일선과 200일선이 가까이 모인(수렴) 뒤 20일선을 위로 돌파하면 진입",
             "수렴이 덜 된 상태의 장대봉 돌파는 가짜일 확률 높음", "손절 = 200일선 아래", "20·200일선이 엉켜 옆으로 가는 횡보장은 쉬기",
             "200일선을 장대 음봉으로 깨고 반등이 200일선에 막히면 청산"]

    def entry(self, B, i):
        s20, s200, c = B["sma20"], B["sma200"], B["c"]
        if i < 230 or None in (s200[i - 20], s20[i]):
            return None
        if not (s200[i] > s200[i - 20] and abs(s20[i] / s200[i] - 1) <= 0.03):
            return None
        if not (c[i] > s20[i] and c[i] > s200[i] and c[i - 1] <= s20[i - 1]):
            return None
        stop = min(s200[i], B["l"][i]) * 0.98
        return {"stop": stop, "target": None, "note": "20·200일선 수렴 후 상향 돌파"} if c[i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if B["c"][j] < B["sma200"][j] and B["c"][j] < B["bars"][j]["o"]:
            return (B["c"][j], "200일선 음봉 이탈")
        return None


class KimNewHigh(Strategy):
    key, short = "kimyj", "신고가 상승음봉"
    name = "김영준 신고가 상승음봉 · 박스 돌파 후 역망치"
    videos = [("부자회사원 · 실전투자의 비밀", YT + "GPEHVfqwiTQ")]
    rules = ["① 큰 거래대금(국내 150억↑)과 함께 +10% 이상 장대양봉으로 20일 신고가", "그 뒤 5일선 위에서 거래량 줄어든 짧은 음봉 = 매수 (양봉 추격 금지)",
             "기관(특히 금융투자·사모·투신) 순매수가 함께면 확률↑", "매도: 종가가 5일선 이탈",
             "② 박스 상단을 큰 거래량 윗꼬리 양봉(역망치)으로 한 번 찌르고, 다음 봉 거래량 감소, 5일선 위 버팀 → 매수"]

    def entry(self, B, i):
        if i < 30 or None in (B["sma5"][i], B["vol20"][i]):
            return None
        bars, c, v = B["bars"], B["c"], B["v"]
        t = bars[i]
        kr_like = True
        for k in range(i - 5, i):
            b = bars[k]
            big = b["o"] > 0 and (b["c"] / b["o"] - 1) >= 0.10 and B["hh20"][k] and b["c"] > B["hh20"][k] \
                and (v[k] >= 2.5 * (B["vol20"][k - 1] or 1e18))
            if not big:
                continue
            body = b["c"] - b["o"]
            if t["c"] < t["o"] and (t["o"] - t["c"]) <= 0.4 * body and c[i] > B["sma5"][i] and v[i] < v[k] * 0.6:
                return {"stop": B["sma5"][i] * 0.98, "target": None, "note": "신고가 장대양봉 뒤 상승음봉", "exit5": True}
        box = find_box(B, i - 2)
        if box and kr_like:
            for k in (i - 2, i - 1):
                b = bars[k]
                rng = b["h"] - b["l"]
                if rng <= 0 or not (b["h"] > box["top"] and b["c"] > b["o"] and (b["h"] - b["c"]) >= 0.4 * rng
                                    and v[k] >= 2 * (B["vol20"][k - 1] or 1e18)):
                    continue
                if v[i] < v[k] and c[i] > B["sma5"][i] and B["l"][i] >= box["top"] * 0.97:
                    return {"stop": box["top"] * 0.95, "target": c[i] + 3 * (c[i] - box["top"] * 0.95),
                            "note": f"박스 상단 {box['top']:,.2f} 역망치 후 거래량 감소"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if tr.get("exit5") and j > tr["in_idx"] and B["c"][j] < B["sma5"][j]:
            return (B["c"][j], "5일선 이탈")
        return None


class CloseBet(Strategy):
    key, short = "closebet", "종가배팅"
    name = "종가배팅 (돌팬티·신정재: 신고가·좁은 이격·깔끔한 양봉·거래량·조정기간)"
    videos = [("부자회사원 · 종가베팅 4인", YT + "tl2xQbATydA"), ("부자회사원 · 신정재 종가베팅", YT + "2BjAgJIglAs")]
    rules = ["거래대금 상위 인기주 중에서 고른다", "신고가 · 전고점과 이격 좁음 · 윗꼬리 짧은 깔끔한 양봉 · 평소보다 큰 거래량 · 충분한 조정기간(약 3개월) · 재료",
             "시황: 지수가 5일선 위로 올라선 반등 구간에서 잘 통하고, 5일선 아래로 밀리는 구간은 쉬기", "외국인·기관 연속 순매수면 확신↑",
             "장 막판(15:10~15:30) 또는 직장인은 대체거래소(NXT) 애프터마켓 18~20시에 매수", "다음 날 1~3% 수익이면 나눠서 익절, 갭하락 대비 현금 40% 남기기, 3종목 정도 분산"]
    entry_close = True

    def entry(self, B, i):
        if i < 130 or not B["vol20"][i]:
            return None
        b, c = B["bars"][i], B["c"]
        rng = b["h"] - b["l"]
        if rng <= 0 or b["c"] <= b["o"]:
            return None
        clean = (b["h"] - b["c"]) <= 0.25 * rng
        prior_high = max(B["h"][i - 120:i - 1])
        near = prior_high * 0.98 <= b["c"] <= prior_high * 1.06
        calm = max(B["h"][i - 60:i - 5]) / min(B["l"][i - 60:i - 5]) - 1 <= 0.35
        vol = B["v"][i] >= 2 * B["vol20"][i]
        if clean and near and calm and vol and b["c"] > B["sma20"][i]:
            return {"stop": b["c"] * 0.97, "target": b["c"] * 1.025, "note": "신고가권 깔끔한 거래량 양봉 (다음 날 +2.5% 목표)"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= 1:
            return (B["c"][j], "다음 날 종가 정리")
        return None


ALL = [Turtle20(), Turtle55(), MACross(), Qullamaggie(), PatrickBox(), ICTSweep(), KangPullback(),
       MA20Turn(), Kojiro(), Livermore(), ONeilBase(), BollingerW(), BollingerSqueeze(), Emmanuel(), KimNewHigh(), CloseBet()]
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
    {"title": "직장인 추세추종: 시장 점검과 예약 주문 (오닐·미너비니)",
     "videos": [("부자회사원 · 추세추종 매수매도 바이블", YT + "2F0FinMjh_Y"), ("부자회사원 · 신정재 종가베팅", YT + "2BjAgJIglAs")],
     "rules": ["지수 50일선 위 · 50일선 상승 · 200일선 상승: 3개면 매수, 2개면 소액, 1개 이하면 쉬기",
               "종가배팅은 지수가 5일선 위로 올라선 반등 구간에서만", "모든 판단은 종가 기준, 퇴근 후 20분",
               "돌파 가격보다 5% 이상 올라가 있으면 추격 금지", "아침엔 자동매도(손절)·자동매수(돌파) 예약, 퇴근 후 종가·거래량 확인"]},
    {"title": "캔들 읽기 (타니샤 가르그)",
     "videos": [("슈퍼트레이더 · 캔들 차트", YT + "VDRLkLB6AFw")],
     "rules": ["몸통 크기 = 힘, 꼬리 = 반격의 흔적", "상승장악형·망치형은 지지선 근처에서 나올 때만 의미",
               "이 사이트는 매수 신호에 반전 캔들이 겹치면 등급 근거 1개로 더함"]},
    {"title": "단타 원칙 (직장인은 참고만)",
     "videos": [("주식투자훈련소", YT + "8mq5Djb2OIg"), ("주식다마고치", YT + "td5nV9hYqaM")],
     "rules": ["종목은 전날 미리 골라두기 (정배열·전고점 근처·거래량·재료)", "추격하지 말고 지지선 바로 위에서 사서 손절을 짧게",
               "큰 움직임은 오전 9~10시", "1분봉·호가창 매매는 이 사이트로는 할 수 없음"]},
    {"title": "공통 자금 관리",
     "videos": [("슈퍼트레이더", YT + "sTSvaQ9336M"), ("손절봇", YT + "9mhbF8oM8Z8")],
     "rules": ["한 번 매매 손실은 계좌의 2% 이하 (쿨라매기는 0.25~1%)", "승률 25~40%여도 손익비가 크면 이길 수 있음",
               "손절선에 닿으면 고민하지 말고 나온다", "시장이 나쁠 때는 덜, 좋을 때 크게"]},
]
