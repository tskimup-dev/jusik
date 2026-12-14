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
    fit, fit_why = "ok", ""  # 직장인·5천만원 미만 계좌에 바로 적용 가능한지 (ok / hard)
    family = ""  # 같은 매매법 묶음 (규칙 탭에서 한 카드로 합치고, 동시 신호 개수에서 한 번만 셈)

    def fam(self):
        return self.family or self.key

    def entry(self, B, i):
        raise NotImplementedError

    def update(self, B, j, tr):
        raise NotImplementedError


class Turtle20(Strategy):
    fit_why = "종가 기준 돌파, 손절·추적청산 모두 감시주문으로 가능"
    key, short, family = "turtle20", "터틀 20일", "turtle"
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
    fit_why = "종가 기준, 보유 기간이 길어 직장인에게 맞음"
    key, short, family = "turtle55", "터틀 55일", "turtle"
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
    fit_why = "종가로 판단, 하루 한 번 확인"
    key, short, family = "macross", "20/60 교차", "gc"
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
    fit, fit_why = "hard", "장중 고점을 뚫는 순간 사고 당일 저가로 손절하는 매매 — 장중 대응이 핵심"
    key, short = "qulla", "쿨라매기 돌파"
    name = "쿨라매기 돌파 (급등 후 수렴 → 돌파)"
    videos = [("손절봇", YT + "9mhbF8oM8Z8"), ("3 지수이평 10/20/50", YT + "0f--ixRY5vU")]
    rules = ["최근 3개월 안에 30% 이상 오른 적 있는 종목만", "2주 이상 옆으로 쉬며 폭이 좁아지고 저점이 높아질 것",
             "10일선·20일선 위에 붙어 있을 것", "수렴 구간 고점을 종가로 돌파 (거래량 증가면 가산)",
             "손절 = 돌파한 날 저가, 손절폭이 평균 일변동폭(ADR)보다 크면 패스",
             "3~5일 뒤 절반 익절 + 나머지 손절을 본전으로", "나머지는 종가가 10일선 아래면 청산",
             "시장 전체가 하락장이면 쉬기", "1회 손실 계좌의 0.25~1%, 한 종목 최대 30%",
             "같은 생각(3 지수이평 10·20·50): 하락 뒤 첫 반등은 거르고, 이평 정배열 + 변동성 수축 + 거래량 터진 박스 고점 돌파만. 몸통이 20일 지수이평 아래로 마감하면 익절, 같은 자리가 또 나오면 재진입"]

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
    fit_why = "박스 하단 지정가 매수 + 손절 감시주문"
    key, short = "patrick", "패트릭 박스"
    name = "패트릭 닐 박스 매매"
    videos = [("차트슈타인", YT + "FXD1OFjkpzs"), ("패트릭 닐 · 박스 3종", YT + "gphyN2eGnNI"), ("패트릭 닐 · 볼륨 프로파일", YT + "pHadJo--QMc")]
    rules = ["꼭짓점(고점·저점) 3개 이상 확인된 박스권만", "박스 하단에서 상승 장악형 양봉 → 매수, 목표 = 박스 상단",
             "박스 상단을 돌파한 뒤 되돌림이 상단에서 지지되면 → 매수, 손익비 1:3",
             "손절 = 직전 저점 아래", "돌파 후 다시 박스 안으로 들어오면 가짜 돌파",
             "박스권(횡보)에서 갭 돌파는 되돌림 가능성 높음", "진입 후 목표가까지 그대로 둔다",
             "박스는 3번 닿아 확인되고 4번째 닿을 때 매매. 박스 모양 P(위쪽 매물)·b(아래쪽 매물)·D(가운데)로 어느 쪽이 쌓였는지 본다",
             "매매 3종: ① 박스 하단 매수 ② 돌파 후 되돌림 지지 매수(1:3) ③ 하단을 깼다가 다시 박스 안으로 들어오면(가짜 이탈) 매수",
             "주간 매물대: 거래가 가장 많은 가격(POC)과 상·하단(VAH/VAL)을 지지·저항으로. 매집 확인은 A/D(누적 분산) 선으로",
             "보유 중 박스 밖으로 갭 상승해 열리면 그 시가에 익절",
             "1회 위험 1%, 이 매매법으로 계좌가 −20%면 멈추고 점검"]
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
    fit, fit_why = "hard", "원래 분봉 스윕·다음 봉 반응을 보는 기법 — 일봉판은 신호가 늦고 역추세라 소액 직장인에겐 비추천"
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
    fit_why = "종가 매매는 국장 대체거래소(NXT) 18~20시로 가능"
    key, short = "kang", "강창권 눌림 종가"
    name = "강창권 장대양봉 후 조정 종가매매"
    videos = [("부자회사원 · 강창권 실전 주식투자기법", YT + "SN89jW86s-g"), ("슈퍼트레이더 · 거래량 보는 법", YT + "Ab9vMgC--H8")]
    rules = ["기준: 거래량 터진 장대양봉(몸통 7% 이상, 거래량 20일 평균의 2배 이상)",
             "① 2~3일 조정: 장대양봉 뒤 짧은 캔들 2~3개가 장대양봉 종가 −5% 안, 5일선 위, 거래량 감소 → 종가 매수 / 5일선 이탈 시 매도",
             "② 4음1양: 장대양봉 뒤 음봉 4개, 5번째 양봉이 20일선 근처에서 지지 + 거래량 감소 → 종가 매수",
             "③ 2주 조정: 장대양봉 뒤 8~12봉 거래량 줄며 조정, 거래량 늘며 5일선 위 양봉 → 매수 / 20일선 이탈까지 보유",
             "단기 고점: 장대양봉 2개로 이틀 50% 이상 오르면 고점 매도", "추격 매수 금지 · 20일선 이탈은 손절 원칙",
             "신고가 종목은 종가가 5일선 위면 보유, 대장주 위주",
             "(슈퍼트레이더 거래량 · 같은 규칙이라 병합) 대량 거래 장대양봉 뒤 몸통 중심선을 지키며 거래량이 마르는 횡보 = 최고의 매수 자리, 전고점 돌파 때 2차 상승"]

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
    fit_why = "종가로 판단, 다음 날 지정가"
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
    fit_why = "종가로 판단, 하루 한 번 확인"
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
    fit, fit_why = "hard", "핵심인 10→20→30→40% 불타기와 클라이맥스 매도는 장중 감시·큰 자금이 필요 (1단위 돌파만은 가능)"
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
    fit_why = "직장인 추세추종 영상 기준 — 아침 예약·퇴근 후 점검"
    key, short = "oneil", "베이스 돌파"
    name = "오닐·미너비니 베이스 돌파 (컵·VCP·W·깃발)"
    videos = [("부자회사원 · 추세추종 매수매도 바이블", YT + "2F0FinMjh_Y"), ("주식 한끝 · 컵앤핸들 한국 대형주 검증", YT + "13GQQu_X0es")]
    rules = ["시장 점검: 지수가 50일선 위 · 50일선 상승 · 200일선 상승 (3개 충족=매수, 2개=소액, 1개 이하=쉬기)",
             "먼저 30% 이상 오른 뒤 쉬는 베이스(컵): 최소 5주, 고점 대비 12~35% 조정 후 둥글게 회복, 후반으로 갈수록 거래량 감소",
             "베이스 고점(피벗)을 평소(50일 평균) 거래량보다 40% 이상 많게 돌파한 날 매수", "돌파 가격보다 5% 이상 올라가 있으면 추격 금지",
             "한국 대형주는 손잡이를 기다리지 않는다: 10년 검증에서 손잡이까지 기다리면 31회·승률 16%·손실, 컵 고점 돌파 즉시 사면 108회·승률 36%·+134% (주식 한끝)",
             "손절은 매수가 −8%(이유 불문) 또는 마지막 수축 구간 저점, 익절은 +25% — 단 3주 안에 +20% 넘게 오른 강한 종목은 8주 보유",
             "업종 1등주·시장보다 강한 종목(상대강도) 위주, 관심종목 10~20개",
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
            if top < 1.3 * min(l[max(0, i - n - 60):i - n]):  # 컵 앞에 30% 이상 상승이 있어야 함
                continue
            if sum(v[i - 10:i]) / 10 >= B["vol50"][i]:
                continue
            if c[i] > top >= c[i - 1] and v[i] >= 1.4 * B["vol50"][i] and c[i] <= top * 1.05:
                stop = max(c[i] * 0.92, min(l[i - 10:i]) * 0.99)
                return {"stop": stop, "target": c[i] * 1.25, "note": f"{n // 5}주 베이스(조정 {depth * 100:.0f}%) 피벗 {top:,.2f} 돌파 — 손잡이 없이 진입",
                        "chase": top * 1.05}
        return None

    def update(self, B, j, tr):
        b = B["bars"][j]
        if not tr.get("hold8") and j - tr["in_idx"] <= 15 and b["h"] >= tr["entry"] * 1.20:
            tr["hold8"], tr["target"] = tr["in_idx"] + 40, None  # 3주 안에 +20% → 8주 보유
        if tr.get("hold8"):
            _breakeven(B, j, tr)
            if b["l"] <= tr["stop"]:
                return (min(b["o"], tr["stop"]), "본전/추적 손절")
            return (B["c"][j], "강세 8주 보유 완료") if j >= tr["hold8"] else None
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        if B["sma50"][j] and B["c"][j] < B["sma50"][j] and B["v"][j] > (B["vol50"][j] or 0):
            return (B["c"][j], "50일선 대량 이탈")
        return None


class BollingerW(Strategy):
    fit_why = "종가 확인 후 지정가"
    key, short = "bbw", "볼린저 쌍바닥"
    family = "bollinger"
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
    fit_why = "종가 확인 후 지정가"
    key, short = "bbsq", "볼린저 스퀴즈"
    family = "bollinger"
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
    fit_why = "종가로 판단"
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
    fit_why = "종가 매수는 NXT, 5일선 이탈 매도는 감시주문"
    key, short = "kimyj", "신고가 상승음봉"
    name = "김영준 신고가 상승음봉 · 박스 돌파 후 역망치"
    videos = [("부자회사원 · 실전투자의 비밀", YT + "GPEHVfqwiTQ"), ("부자회사원 · 이종호 대형주 추세추종", YT + "PkIDWRnexHk")]
    rules = ["① 큰 거래대금(국내 150억↑)과 함께 +10% 이상 장대양봉으로 20일 신고가", "그 뒤 5일선 위에서 거래량 줄어든 짧은 음봉 = 매수 (양봉 추격 금지)",
             "기관(특히 금융투자·사모·투신) 순매수가 함께면 확률↑", "매도: 종가가 5일선 이탈",
             "② 박스 상단을 큰 거래량 윗꼬리 양봉(역망치)으로 한 번 찌르고, 다음 봉 거래량 감소, 5일선 위 버팀 → 매수",
             "(이종호 · 같은 규칙이라 병합) 1조 넘는 거래대금이 터진 신고가 뒤 거래량이 마르는 음봉에서 매수"]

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
    fit_why = "국장은 NXT 18~20시 매수 + 다음 날 지정가 익절 예약"
    key, short = "closebet", "종가배팅"
    name = "종가배팅 (돌팬티·신정재: 신고가·좁은 이격·깔끔한 양봉·거래량·조정기간)"
    videos = [("부자회사원 · 종가베팅 4인", YT + "tl2xQbATydA"), ("부자회사원 · 신정재 종가베팅", YT + "2BjAgJIglAs")]
    rules = ["거래대금 상위 인기주 중에서 고른다", "신고가 · 전고점과 이격 좁음 · 윗꼬리 짧은 깔끔한 양봉 · 평소보다 큰 거래량 · 충분한 조정기간(약 3개월) · 재료",
             "시황: 지수가 5일선 위로 올라선 반등 구간에서 잘 통하고, 5일선 아래로 밀리는 구간은 쉬기", "외국인·기관 연속 순매수면 확신↑",
             "장 막판(15:10~15:30) 또는 직장인은 대체거래소(NXT) 애프터마켓 18~20시에 매수", "다음 날 1~3% 수익이면 나눠서 익절, 갭하락 대비 현금 40% 남기기, 3종목 정도 분산",
             "(공돌 · 병합) 하루 10분 종가배팅 두 자리: ① 장대양봉 다음 날 몸통 작은 단봉 ② 연속 2음봉(상승 음봉은 제외) — 재료가 살아 있을 때만",
             "(공돌) 상승장은 종가배팅, 하락장은 같은 종목을 다음 날 시가에 사는 편이 유리. 손절은 20일선 이탈 또는 3~5일 지나도 반등 없으면"]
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


# ═════════════ 3차 학습 영상 (2026-12-04) ═════════════
class LarryVB(Strategy):
    fit, fit_why = "hard", "9시 시가를 보고 바로 '시가+K' 주문을 넣어야 함 — 출근 시간과 겹침"
    key, short = "larry", "변동성 돌파"
    name = "래리 윌리엄스 변동성 돌파 (전일 변동폭 × 0.5)"
    videos = [("돈이 만든 세계 · 래리 윌리엄스", YT + "x5fBdDht5xU"),
              ("슈퍼트레이더 · 시가 90분 단타 (분봉판, 같은 발상)", YT + "qNcBzk4zzdU")]
    rules = ["K = 전날(오늘) 고가 − 저가의 절반", "다음 날 시가 + K 를 뚫는 순간 매수 (강한 매수세가 붙었다는 뜻)",
             "다음 날 아침 시초가에 전량 매도 — 질질 끌지 않음", "이 사이트 추가 조건: 5·10·20·60일선 위 + 20일선 상승, 종가가 당일 범위 위쪽, 최근 20일 '노이즈'(꼬리 비율) 0.55 이하, K가 주가의 1~5%",
             "직장인: 아침 9시 시가 확인 후 '자동감시 매수(시가+K 이상)' 걸고, 체결되면 다음 날 '시초가 매도' 예약",
             "슈퍼트레이더 시가 90분(첫 15분봉 고·저점) 매매는 분봉이 필요해 이 사이트로는 못 함 — 같은 '시가 직후 힘의 방향' 발상이라 이 카드로 병합"]

    def entry(self, B, i):
        b, s20 = B["bars"][i], B["sma20"]
        if i < 30 or None in (s20[i], s20[i - 5], B["sma60"][i]):
            return None
        k = 0.5 * (b["h"] - b["l"])
        if not (0.01 <= k / b["c"] <= 0.05) or b["c"] <= s20[i] or s20[i] <= s20[i - 5] or b["c"] < B["sma60"][i]:
            return None
        if b["c"] < B["sma5"][i] or b["c"] < B["sma10"][i] or b["c"] < b["l"] + 0.6 * (b["h"] - b["l"]):
            return None
        bars = B["bars"]
        noise = sum(1 - abs(x["c"] - x["o"]) / (x["h"] - x["l"]) for x in bars[i - 19:i + 1] if x["h"] > x["l"]) / 20
        if noise > 0.55:  # 꼬리만 긴 지저분한 종목은 돌파가 잘 실패함
            return None
        return {"stop": b["c"] - k, "target": None, "buy_k": k,
                "note": f"내일 시가 + {k:,.2f} 돌파 시 매수, 모레 시초가 매도"}

    def update(self, B, j, tr):
        if j > tr["in_idx"]:
            return (B["bars"][j]["o"], "다음 날 시초가 청산")
        return None


class OrderBlock(Strategy):
    fit_why = "구간 지정가 매수 + 손절·절반 익절 예약"
    key, short, family = "ob", "오더블록 눌림", "ob"
    name = "오더블록 눌림 매수 + 반익절·반본절 (쉽알남 · 슈퍼트레이더)"
    videos = [("쉽알남 · 투자 초보자 필수 영상", YT + "-Tp2fhvVVGM"), ("슈퍼트레이더 · 캔들 차트 보는 법", YT + "DtXM8CcpZZ0"),
              ("타니샤 가르그 캔들 3공식", YT + "a6LRWJZIhDI"), ("1분봉 스캘퍼 구간", YT + "yGW67G5vdcM")]
    rules = ["오더블록: 앞 음봉의 몸통을 다음 양봉 몸통이 통째로 감싸면(상승장악형), 감싸진 음봉 몸통 구간이 지지 구간",
             "같은 생각(1분봉 스캘퍼 구간): 반전 직전 마지막 캔들이 구간, 다시 오면 진입·1:2 예약주문(브래킷) — 1분봉이라 직장인은 일봉에만 적용",
             "가격이 나중에 그 구간으로 내려와 닿고 반등(양봉·아래꼬리)하면 매수", "손절: 오더블록을 만든 캔들들의 최저가가 깨지면",
             "익절: 눌림 전 고점을 넘으면 절반 익절, 나머지는 손절을 매수가(본전)로 → 이후 어떤 일이 생겨도 수익으로 끝남",
             "나머지 절반은 추세가 끝날 때까지(10일 신저가 이탈) 들고 감",
             "슈퍼트레이더: 오더블록에서 핀바(긴 아래꼬리)가 다시 나오면 진입, 손절은 오더블록 아래, 익절은 손절폭의 2배 이상",
             "지지·저항은 선이 아니라 구역: 추세가 실제로 뒤집히기 직전 '마지막 캔들'의 고가~저가 박스가 진짜 구역 (타니샤 가르그)",
             "구역에 닿았다고 바로 팔지 않는다 — 반대 신호(장악형·긴 꼬리)가 나올 때 정리, 구역 안에서 위아래로 털면 반대 신호 한 번에 정리",
             "하락 쪽(양봉을 감싼 음봉)은 매도 구간 — 이 사이트에서는 보유 종목 경고로만 씀"]

    def entry(self, B, i):
        if i < 60 or B["sma60"][i] is None:
            return None
        bars, c = B["bars"], B["c"]
        t = bars[i]
        for k in range(i - 3, i - 25, -1):
            p, q = bars[k - 1], bars[k]
            if not (p["c"] < p["o"] and q["c"] > q["o"] and q["c"] >= p["o"] and q["o"] <= p["c"]):
                continue
            if c[k] < B["sma60"][k]:
                continue
            ztop, zbot = p["o"], p["c"]
            low = min(p["l"], q["l"])
            mid = bars[k + 1:i]
            if not mid or min(b["l"] for b in mid) <= low or min(b["l"] for b in mid) <= ztop:
                continue  # 처음 되돌아온 경우만
            peak = max(b["h"] for b in bars[k:i])
            react = t["c"] > t["o"] or (min(t["o"], t["c"]) - t["l"]) >= 0.5 * (t["h"] - t["l"])
            if t["l"] <= ztop and t["c"] >= zbot and react and peak > t["c"] * 1.02:
                return {"stop": low * 0.995, "target": peak, "note": f"오더블록 {zbot:,.2f}~{ztop:,.2f} 첫 되돌림 반등, 전고점 {peak:,.2f}에서 반익절",
                        "half": True}
            return None
        return None

    def update(self, B, j, tr):
        b = B["bars"][j]
        if b["l"] <= tr["stop"]:
            return (min(b["o"], tr["stop"]), "손절" if tr["stop"] < tr["entry"] else "반익절 후 본전 청산")
        if tr.get("target") and b["h"] >= tr["target"]:
            tr["parts"].append((0.5, max(b["o"], tr["target"])))
            tr["target"], tr["stop"] = None, tr["entry"]
            return None
        ll = B["ll10"][j]
        if tr["parts"] and ll is not None and B["c"][j] < ll:
            return (B["c"][j], "10일 신저가 이탈(나머지 절반)")
        return None


def _two_r(B, i, x):
    if x and x.get("target") == "2R":
        x["target"] = B["c"][i] + 2 * (B["c"][i] - x["stop"]) if B["c"][i] > x["stop"] else None
    return x


class CandleSetup(Strategy):
    fit_why = "종가 패턴 확인 후 다음 날 지정가, 손절·익절 예약"
    key, short = "candle", "캔들 패턴"
    name = "캔들 패턴 확인 매매 (인사이드바·상승삼법·적삼병·모닝스타·장악형 확인)"
    videos = [("슈퍼트레이더 · 캔들 차트 보는 법", YT + "DtXM8CcpZZ0"), ("슈퍼트레이더 · 캔들 (타니샤 가르그)", YT + "VDRLkLB6AFw"),
              ("타니샤 가르그 캔들 3공식", YT + "a6LRWJZIhDI")]
    rules = ["읽는 순서: 양·음봉(누가 이겼나) → 몸통 길이(힘의 크기) → 꼬리 위치·길이(어디서 반격이 있었나). 꼬리 없는 장대봉은 한쪽이 끝까지 밀어붙인 것",
             "장악형도 무조건이 아님: 두 봉을 상위 시간봉 하나로 합쳐 보면 망치형(긴 아래꼬리)·역망치형이 되는지로 한 번 더 확인 — 일봉이면 주봉으로 (타니샤 가르그)",
             "들어가기 전에 목표가(다음 저항 구역)를 먼저 정해 둔다 — 잔파동에 흔들려 일찍 팔지 않기 위해",
             "패턴은 아무 데서나 보지 않음: 지지·저항, 추세선, 피보나치 0.382~0.618이 겹치는 자리에서만 의미",
             "인사이드바: 상승 추세(20일 지수이평 위)에서 큰 양봉 안에 작은 봉 → 큰 양봉 고점을 '더 큰 거래량'으로 돌파하면 매수, 손절은 큰 양봉 저점",
             "상승삼법: 장대양봉 → 그 범위 안의 작은 봉 2~4개 → 첫 장대양봉 종가 위로 마감하는 장대양봉 → 매수, 손절 첫 장대양봉 저점",
             "적삼병: 20일선 위에서 꼬리 짧은 양봉 3개가 직전 고점 돌파 + 거래량이 평균 이상 → 매수. 양봉이 점점 짧아지면 힘이 빠지는 것",
             "모닝스타: 하락 끝 큰 음봉 → 작은 봉 → 첫 음봉 고점 위로 마감하는 큰 양봉 → 매수, 손절 가운데 봉 저점",
             "상승장악형은 다음 날 양봉이 한 번 더 확인해 줄 때 진입 (가짜 신호 거르기)",
             "모두 익절은 손절폭의 2배 이상. 이 사이트는 다른 전략 신호에 반전 캔들이 겹치면 등급 근거 1개로도 더함 (타니샤 가르그 캔들 원칙 병합)"]

    def entry(self, B, i):
        return _two_r(B, i, self._entry(B, i))

    def _entry(self, B, i):
        if i < 30 or None in (B["ema20"][i], B["vol20"][i - 1], B["sma20"][i]):
            return None
        bars, c, v = B["bars"], B["c"], B["v"]
        t, p, q = bars[i], bars[i - 1], bars[i - 2]
        body = lambda b: abs(b["c"] - b["o"])  # noqa: E731
        bull = lambda b: b["c"] > b["o"]  # noqa: E731
        up = c[i] > B["ema20"][i]
        # 인사이드바 돌파 (마더바 = i-2, 인사이드 = i-1)
        if up and bull(q) and p["h"] <= q["h"] and p["l"] >= q["l"] and t["c"] > q["h"] and v[i] > v[i - 2]:
            return {"stop": q["l"], "target": "2R", "note": "인사이드바 → 마더바 고점 거래량 돌파"}
        # 상승삼법 (장대양봉 k, 작은 봉 2~4개, 오늘 장대양봉)
        for n in (2, 3, 4):
            k = i - n - 1
            if k < 1:
                break
            big = bars[k]
            if up and bull(big) and bull(t) and body(big) >= 1.5 * (B["atr20"][k] or 1e9) * 0.6 \
                    and all(b["h"] <= big["h"] and b["l"] >= big["l"] for b in bars[k + 1:i]) \
                    and t["c"] > big["c"] and body(t) >= 0.7 * body(big):
                return {"stop": big["l"], "target": "2R", "note": f"상승삼법 (작은 봉 {n}개 뒤 재돌파)"}
        # 적삼병
        if B["sma20"][i] and c[i] > B["sma20"][i] and all(bull(b) and (b["h"] - b["c"]) <= 0.3 * (b["h"] - b["l"] + 1e-9) for b in (q, p, t)) \
                and q["c"] < p["c"] < t["c"] and B["hh20"][i] and t["c"] > B["hh20"][i] and v[i] >= B["vol20"][i - 1] \
                and body(t) >= 0.6 * body(q):
            return {"stop": min(q["l"], B["sma20"][i]), "target": "2R", "note": "적삼병 + 20일 고점 돌파 + 거래량"}
        # 모닝스타
        if not bull(q) and body(q) >= (B["atr20"][i] or 1e9) * 0.8 and body(p) <= 0.35 * body(q) and bull(t) \
                and t["c"] > q["o"] and B["sma200"][i] and c[i] > B["sma200"][i]:
            return {"stop": p["l"], "target": "2R", "note": "모닝스타 (세 번째 양봉이 첫 음봉 고점 위 마감)"}
        # 상승장악형 + 확인 양봉
        e0, e1 = bars[i - 2], bars[i - 1]
        if (not bull(e0)) and bull(e1) and e1["c"] >= e0["o"] and e1["o"] <= e0["c"] and e1["l"] < e0["l"] \
                and bull(t) and t["c"] > e1["c"] and min(B["l"][i - 20:i]) >= e1["l"] * 0.97 and B["sma200"][i] and c[i] > B["sma200"][i]:
            return {"stop": min(e0["l"], e1["l"]) * 0.995, "target": "2R", "note": "20일 저점권 상승장악형 + 확인 양봉"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        if j - tr["in_idx"] >= 15 and B["c"][j] < B["ema20"][j]:
            return (B["c"][j], "20일 지수이평 이탈")
        return None


class LeeTrend(Strategy):
    fit_why = "눌림 지정가 매수 + 다음 날 +5% 지정가 매도 예약 (5천만원 이하는 미수·레버리지 없이)"
    key, short = "jhlee", "대형주 추세 눌림"
    name = "이종호(전황) 대형주 추세추종 눌림 매수"
    videos = [("부자회사원 · 이종호 대형주 추세추종 투자법칙", YT + "PkIDWRnexHk")]
    rules = ["지수부터: 지수가 60·120일선 정배열이고 20일선 위일 때가 비중을 실을 구간",
             "종목: 거래대금 큰 대형주·주도주 (변동성이 작아야 비중을 실을 수 있음), 지수보다 강하고(상대강도) 섹터가 단체로 오를 때 그중 거래대금 1등",
             "재료는 '숫자가 찍힌' 뉴스여야 함 — 이 사이트로는 판단 못 하니 직접 확인",
             "차트: 60일선·120일선 정배열 초입 또는 진행 중, 종가가 20일선 위 (20일선 아래면 회복할 때까지 관망)",
             "돌파 매수는 포기, 고점에서 평소 변동폭(대형주 2~4%, 주도주 3~8%)만큼 눌린 자리에서 매수",
             "손절: 20일선이 깨지거나, 고점 대비 10% 이상 빠지면. 대형주는 정확히 샀다면 2% 안팎",
             "익절: 수익이 나면 그날은 들고 가서 다음 날 오전 슈팅에 매도 (보통 5~10%), 보유는 3거래일을 넘기지 않음",
             "자금: 좋은 섹터가 나올 때 2~3종목에 집중, 수익의 50%는 인출, 비중은 금액이 아니라 계좌 비율로"]

    def entry(self, B, i):
        if i < 130 or None in (B["sma20"][i], B["sma60"][i], B["sma120"][i], B["sma120"][i - 10], B["adr20"][i]):
            return None
        c = B["c"]
        if not (B["sma60"][i] > B["sma120"][i] and B["sma120"][i] >= B["sma120"][i - 10] and c[i] > B["sma20"][i]):
            return None
        if B["adr20"][i] > 4.5 or c[i] / c[i - 63] - 1 <= 0.05:
            return None
        val = c[i] * (B["vol20"][i] or 0)
        if val < (3e10 if B.get("mkt", "KR") == "KR" else 3e8):
            return None
        hi = max(B["h"][i - 9:i + 1])
        dd = c[i] / hi - 1
        lo_band = -max(0.03, 1.2 * B["adr20"][i] / 100)
        if not (-0.10 <= dd <= lo_band):
            return None
        stop = max(B["sma20"][i] * 0.99, hi * 0.90)
        if stop >= c[i]:
            return None
        return {"stop": stop, "target": None, "note": f"10일 고점 대비 {dd * 100:.1f}% 눌림, 20일선 위 · 60>120 정배열"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        b = B["bars"][j]
        if j > tr["in_idx"] and b["h"] >= tr["entry"] * 1.05:
            return (max(b["o"], tr["entry"] * 1.05), "다음 날 슈팅 +5% 매도")
        if B["c"][j] < B["sma20"][j]:
            return (B["c"][j], "20일선 이탈")
        if j - tr["in_idx"] >= 3:
            return (B["c"][j], "3거래일 보유 종료")
        return None


class VolumeMFI(Strategy):
    fit_why = "종가 확인 후 NXT 또는 다음 날 지정가"
    key, short = "volmfi", "거래량 3박자"
    name = "거래량 3박자: MFI 상승 다이버전스 + 200일선 위 + 볼륨 오실레이터 상승"
    videos = [("슈퍼트레이더 · 거래량 보는 법", YT + "Ab9vMgC--H8"), ("마크 어셀 · MFI + 볼린저", YT + "M9d6MloylOQ")]
    rules = ["오를 때 거래량이 늘고 눌릴 때 거래량이 줄면 건강한 추세, 눌림에서 거래량이 가장 마른 날이 매수 자리",
             "저항선 돌파는 이전 거래량을 압도하는 거래량이 실려야 진짜 돌파",
             "MFI(거래량 반영 RSI): 가격 저점은 낮아지는데 MFI 저점은 높아지면 상승 다이버전스",
             "매수 = ① MFI 상승 다이버전스 ② 종가가 200일선 위 ③ 볼륨 오실레이터(거래량 5·10일 지수이평 차이) 상승 → 그 봉 종가에 매수",
             "손절: 다이버전스 저점 아래, 익절: 손절폭의 2배",
             "어셀 변형: 볼린저 하단을 건드린 뒤 부드럽게 만든 MFI가 위로 꺾이고, 신호 캔들이 밴드 안에서 마감하면 매수",
             "어셀 익절: 중심선(20일선) 위 첫 음봉에 절반, 나머지는 종가가 중심선 아래로 마감하면 정리",
             "매도 경고(보유 점검표에 반영): 고점에서 긴 윗꼬리가 거래량 늘며 2번 이상, 신고가인데 거래량 고점은 낮아짐, MFI 하락 다이버전스"]
    entry_close = True

    def entry(self, B, i):
        return _two_r(B, i, self._entry(B, i))

    def _entry(self, B, i):
        if i < 60 or None in (B["sma200"][i], B["mfi"][i], B["vo"][i], B["vo"][i - 1]):
            return None
        c, mf = B["c"], B["mfi"]
        if c[i] <= B["sma200"][i] or B["vo"][i] <= B["vo"][i - 1] or B["bars"][i]["c"] <= B["bars"][i]["o"]:
            return None
        lows = [p for p in pivots(B, i, k=3, lookback=40) if p[2] == "L"]
        if len(lows) < 2:
            return None
        (i1, p1, _), (i2, p2, _) = lows[-2], lows[-1]
        if i - i2 > 8 or None in (mf[i1], mf[i2]):
            return None
        if p2 < p1 and mf[i2] > mf[i1] + 3 and mf[i2] < 45:
            return {"stop": p2 * 0.99, "target": "2R", "note": f"MFI 상승 다이버전스 ({mf[i1]:.0f}→{mf[i2]:.0f}) + 거래량 증가"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        return None


class SMCZone(Strategy):
    fit_why = "손절·익절을 한 번에 걸고 끝 — 직장인에 딱 맞는 방식"
    key, short, family = "smc", "추세전환 매물대", "ob"
    name = "추세 전환 + 매물대 되돌림 (트레이딩뷰 1위 지표 쉬운 버전 · 스마트머니)"
    videos = [("매매법아카이브 · 트레이딩뷰 1등 지표", YT + "UWpIZ49PoRY")]
    rules = ["쉬운 말로: 흐름 돌파(BOS) · 추세 전환(CHoCH) · 매물대(오더블록) · 가격의 갭(FVG)",
             "① 추세 전환: 내려가던 가격이 바로 앞 고점을 '종가로' 넘음",
             "② 큰돈의 흔적: 그 전환 캔들 거래량이 앞 20개 평균의 1.5배 이상",
             "③ 매물대: 전환 직전 가장 낮은 곳에서 주문이 몰린 캔들 = 상자. 가격이 상자로 되돌아와 상자 안에서 양봉으로 마감하면 매수",
             "손절: 상자 바닥과 신호 캔들 저가 중 더 낮은 곳, 익절: 손절폭의 2배 (추세가 막 뒤집힌 강한 자리는 3배)",
             "들어갈 때 손절·익절을 한 번에 걸고, 그다음엔 아무 판단도 하지 않음 — 신호가 드문 게 정상",
             "같은 '오더블록' 개념이라 쉽알남·슈퍼트레이더 오더블록 카드와 병합 (그쪽은 장악형 기준, 이쪽은 추세 전환+거래량 기준)"]

    def entry(self, B, i):
        if i < 60 or not B["vol20"][i]:
            return None
        bars, c = B["bars"], B["c"]
        t = bars[i]
        if t["c"] <= t["o"]:
            return None
        pv = pivots(B, i, k=3, lookback=80)
        for k in range(i - 2, i - 30, -1):
            if not B["vol20"][k - 1] or B["v"][k] < 1.5 * B["vol20"][k - 1]:
                continue
            hs = [p for p in pv if p[2] == "H" and p[0] < k - 1]
            if len(hs) < 2 or not (hs[-1][1] < hs[-2][1]):  # 직전까지 고점이 낮아지던 하락 흐름
                continue
            ph_i, ph = hs[-1][0], hs[-1][1]
            if not (c[k] > ph and c[k - 1] <= ph):
                continue
            m = min(range(ph_i, k + 1), key=lambda x: bars[x]["l"])
            bot, top = bars[m]["l"], max(bars[m]["o"], bars[m]["c"])
            mid = bars[k + 1:i]
            if not mid or min(b["c"] for b in mid) < bot or min(b["l"] for b in mid) <= top:
                return None  # 이미 한 번 되돌아왔거나 상자가 깨짐 → 첫 되돌림만
            if t["l"] <= top and t["c"] >= bot:
                stop = min(bot, t["l"]) * 0.995
                strong = (bars[k]["c"] - bars[k]["o"]) >= 1.5 * (B["atr20"][k] or 1e9)
                rr = 3 if strong else 2
                return {"stop": stop, "target": c[i] + rr * (c[i] - stop),
                        "note": f"추세 전환(거래량 {B['v'][k] / B['vol20'][k - 1]:.1f}배) 뒤 매물대 {bot:,.2f}~{top:,.2f} 첫 되돌림 양봉, 손익비 1:{rr}"}
            return None
        return None

    def update(self, B, j, tr):
        return _stop_target_exit(B, j, tr)


class GoldenMid(Strategy):
    fit_why = "중간선에 알림만 걸어 두고, 반등 양봉 종가 확인 후 매수 · 손절과 분할 익절은 예약"
    key, short, family = "gcmid", "진짜 골든크로스 눌림", "gc"
    name = "진짜 골든크로스 → 중간선 눌림 반등 매수 (김진리)"
    videos = [("김진리 · 골든크로스 정석대로 사면 물리는 이유", YT + "5vcyOyCtaVE")]
    rules = ["골든크로스가 뜰 땐 이미 많이 오른 뒤 — 크로스에서 바로 사면 줄 맨 끝에 서는 것, 횡보장에선 가짜 크로스가 반복",
             "진짜 골든크로스 3조건: ① 5일선이 20일선을 뚫음 ② 20일선이 5봉 전보다 높음(위로 향함) ③ 거래량 5일 평균 > 거래량 20일 평균",
             "매수 1단계: 크로스 전 바닥과 크로스 뒤 고점의 중간(0.5)에 선을 긋고 알림 — 고점이 새로 생기면 중간선도 올림",
             "2단계: 가격이 중간선에 닿았을 때 20일선이 아직 위로 향하는지 확인 (꺾였으면 패스)",
             "3단계: 양봉이면서 직전 캔들 고가 위로 마감한 '반등 캔들'의 종가에 매수",
             "손절: 크로스 전 바닥 살짝 아래 / 익절: 전고점에서 절반 → 나머지 손절을 매수가로 → 최종 목표 = 전고점 + (전고점 − 바닥)",
             "중간선 터치 후 10봉 안에 반등 캔들이 없으면 넘김, 바닥이 깨지면 끝, 두 달(약 40봉) 안 내려오면 알림 삭제",
             "거래 적은 종목·하루 수십 % 움직이는 테마주에는 쓰지 않음 — 시가총액 큰 종목만",
             "놓친 매매는 손실이 아니다: 안 내려오고 계속 오르면 그냥 보냄 (추격 금지)"]

    def entry(self, B, i):
        if i < 70 or None in (B["sma20"][i], B["sma20"][i - 5], B["adr20"][i]):
            return None
        s5, s20, v, bars, c = B["sma5"], B["sma20"], B["v"], B["bars"], B["c"]
        if B["adr20"][i] > 6 or c[i] * (B["vol20"][i] or 0) < (1e10 if B.get("mkt", "KR") == "KR" else 1e8):
            return None
        t, p = bars[i], bars[i - 1]
        if not (t["c"] > t["o"] and t["c"] > p["h"] and s20[i] > s20[i - 5]):
            return None
        vma = lambda k, n: sum(v[k - n + 1:k + 1]) / n  # noqa: E731
        for g in range(i - 2, i - 41, -1):
            if None in (s5[g], s20[g], s5[g - 1], s20[g - 1], s20[g - 5]):
                return None
            if not (s5[g - 1] <= s20[g - 1] and s5[g] > s20[g]):
                continue
            if not (s20[g] > s20[g - 5] and vma(g, 5) > vma(g, 20)):
                return None  # 가장 최근 크로스가 가짜면 쉬기
            bottom = min(B["l"][g - 20:g + 1])
            after = bars[g:i]
            if min(b["l"] for b in after + [t]) <= bottom:
                return None  # 바닥 깨짐
            top_k = max(range(g, i), key=lambda k: bars[k]["h"])
            top = bars[top_k]["h"]
            mid = (bottom + top) / 2
            touch = next((k for k in range(top_k + 1, i + 1) if bars[k]["l"] <= mid), None)
            if touch is None or i - touch > 10 or top <= c[i] * 1.01:
                return None
            return {"stop": bottom * 0.99, "target": top, "half": True, "target2": top + (top - bottom),
                    "note": f"진짜 골든크로스 뒤 중간선 {mid:,.2f} 눌림 → 반등 양봉, 전고점 {top:,.2f} 절반·최종 {top + (top - bottom):,.2f}"}
        return None

    def update(self, B, j, tr):
        b = B["bars"][j]
        if b["l"] <= tr["stop"]:
            return (min(b["o"], tr["stop"]), "손절" if tr["stop"] < tr["entry"] else "절반 익절 후 본전 청산")
        if not tr["parts"] and tr.get("target") and b["h"] >= tr["target"]:
            tr["parts"].append((0.5, max(b["o"], tr["target"])))
            tr["stop"], tr["target"] = tr["entry"], tr.get("t2")
            return None
        if tr["parts"] and tr.get("target") and b["h"] >= tr["target"]:
            return (max(b["o"], tr["target"]), "최종 목표가")
        return None


class EnvelopePull(Strategy):
    fit_why = "퇴근 후 15일선 근처 가격에 자동감시 매수, 잔고편입 자동매도(+3·5·9%)와 손실제한을 미리 걸어 둠"
    key, short = "envpull", "엔벨로프 눌림"
    name = "엔벨로프(20·40) 돌파 종목의 7·15일선 눌림 매수 (공돌)"
    videos = [("부자회사원 · 직장 다니며 자동매매로 5억, 공돌", YT + "HNSltde3ULA")]
    rules = ["재료로 고른 관심 종목 중 고점이 20일선보다 40% 이상 올라간 종목만 (엔벨로프 20·40 상단 돌파 = 단발성 재료가 아닌 연속 상승). 장이 좋으면 30%, 나쁘면 50%",
             "5·10·20일선 대신 그 중간인 7일선·15일선에서 눌림 매수 — 세력이 5·10일선을 일부러 깨고 사는 경우가 많아서",
             "7일선은 수익은 크지만 위험도 큼 → 직장인은 15일선이 안정적. 7일선에서 이미 반등한 종목은 15일선에서 다시 사지 않음",
             "직장인 방법: 퇴근 후 '캔들 저가와 15일선이 만날 가격'을 어림해 자동감시 매수를 걸고, 매일 밤 조금씩 고쳐 줌",
             "익절: 잔고편입 자동매도로 +3%에 30%, +5%에 30%, +9%에 나머지",
             "손절: 종가 기준 20일선 이탈(장중 이탈은 무시), 또는 매수 후 3~5일(장 좋으면 5일, 나쁘면 3일) 안에 반등이 없으면 정리",
             "종목당 비중 10~20%, 오버나이트 악재 대비"]

    def entry(self, B, i):
        if i < 60 or None in (B["sma20"][i],):
            return None
        c, l = B["c"], B["l"]
        s7 = sum(c[i - 6:i + 1]) / 7
        s15 = sum(c[i - 14:i + 1]) / 15
        env = next((k for k in range(i - 1, i - 16, -1) if B["sma20"][k] and B["h"][k] >= B["sma20"][k] * 1.4), None)
        if env is None or c[i] < B["sma20"][i]:
            return None
        s7p = [sum(c[k - 6:k + 1]) / 7 for k in range(env + 1, i)]
        touch7 = [k for k, v in zip(range(env + 1, i), s7p) if l[k] <= v * 1.01]
        bounced = any(c[x] > B["h"][k] for k in touch7 for x in range(k + 1, i))
        if bounced and s7 / s15 - 1 < 0.10:
            return None  # 7일선에서 이미 반등한 종목은 15일선 매수 안 함
        if not (l[i] <= s15 * 1.01 and c[i] >= s15 * 0.97):
            return None
        return {"stop": B["sma20"][i] * 0.99, "target": c[i] * 1.03, "tp3": True,
                "note": f"20일선 +40% 엔벨로프 돌파 뒤 15일선({s15:,.2f}) 눌림"}

    def update(self, B, j, tr):
        b, c = B["bars"][j], B["c"]
        e = tr["entry"]
        if c[j] < B["sma20"][j]:
            return (c[j], "종가 20일선 이탈")
        for lv, fr in ((1.03, 0.3), (1.05, 0.3)):
            if b["h"] >= e * lv and not any(abs(px - e * lv) < 1e-9 for _, px in tr["parts"]):
                tr["parts"].append((fr, e * lv))
        if b["h"] >= e * 1.09:
            return (e * 1.09, "+9% 나머지 익절")
        if j - tr["in_idx"] >= 4 and not tr["parts"]:
            return (c[j], "5일 안에 반등 없음")
        return None


class SupportBreakHold(Strategy):
    fit_why = "지지선 아래 가격에 분할 자동매수를 걸어 두고, +3~5% 익절 예약"
    key, short, trend = "brkhold", "지지 이탈 후 버팀", False
    name = "지지선이 깨진 뒤 버티는 자리 분할 매수 (제시모어 · 역발상 눌림)"
    videos = [("부자회사원 · 직장 다니며 주식으로 월 1억", YT + "ZYOHxksOAIw"), ("파이낸서 · 직장인입니다만, 주식으로 더 법니다", YT + "msekByu2v8c")]
    rules = ["모두가 '지지선 깨졌다, 끝났다'며 팔 때 산다: 누구나 아는 60일선(또는 20일선·W 바닥) 지지가 깨지고 그보다 약 5% 더 내려간 자리",
             "떨어지는 칼날은 잡지 않음: 하락이 멈추고 옆으로 버틸 때부터 분할로 모음 (외국인·기관이 아래에서 받아내는 흔적)",
             "조건: 재료·실적 기대는 살아 있어야 함 — 이 사이트는 '최근 6개월 강한 상승 + 200일선 위'로 대신 판단, 재료는 직접 확인",
             "출근 전·퇴근 후 자동매수: 지지선 −5% 근처에 나눠서 걸어 둠",
             "익절: 모으는 도중이라도 +3~5%면 툭툭 판다. 손절: 재료가 사라졌거나, 모은 저점을 깨거나, 예상 못 한 급락",
             "절친 종목: 1년 이상 꾸준히 볼 우량주 1~2개(예: 삼성전자·SK하이닉스)를 정해 두고 눌릴 때 사고 기대감 높을 때 파는 것을 반복",
             "서정: 시장이 주목하는 섹터 + 실적이 좋아지는 종목이 크게 오른 뒤 쉬어 갈 때 여러 번 나눠 산다",
             "한 종목은 계좌의 20% 이내, 처음엔 가볍게 툭 던지듯 시작"]

    def entry(self, B, i):
        if i < 140 or None in (B["sma60"][i], B["sma200"][i]):
            return None
        c = B["c"]
        if c[i] / c[i - 126] - 1 < 0.25 or B["sma60"][i] < B["sma200"][i]:
            return None
        s60 = B["sma60"][i]
        if not (s60 * 0.90 <= c[i] <= s60 * 0.97):
            return None
        held = [k for k in range(i - 40, i - 5) if B["l"][k] >= B["sma60"][k] * 0.99]
        if len(held) < 25:
            return None  # 그동안 60일선을 지켜 온 종목만
        lo3 = min(B["l"][i - 2:i + 1])
        if lo3 < min(B["l"][i - 7:i - 2]) or (max(B["h"][i - 2:i + 1]) - lo3) / lo3 > 0.06:
            return None  # 아직 저점을 갱신 중이거나 출렁임이 큼 → 버팀 아님
        return {"stop": min(B["l"][i - 7:i + 1]) * 0.98, "target": c[i] * 1.05,
                "note": f"60일선({s60:,.2f}) 이탈 후 {c[i] / s60 * 100 - 100:.1f}% 아래에서 사흘째 버팀"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= 15:
            return (B["c"][j], "3주 지나도 반등 없음")
        return None


class DryPullback(Strategy):
    fit_why = "종가 확인 후 NXT 또는 다음 날 지정가, 손절은 터진 캔들 저가·8일선 감시주문"
    key, short = "drydip", "마른 음봉 눌림"
    name = "거래량 터진 다음 '마른 음봉' 매수 (유목민 눌림목)"
    videos = [("트레이드업 · 유목민 음봉에 사서 버는 매매법", YT + "bz_Lygf_KPc")]
    rules = ["① 터짐: 바닥권(60일 최저가 +30% 이내)에서 거래량이 20일 평균의 2.5배 이상(책: 전날의 5~10배) 터진 양봉 — 이날은 사지 않고 그 캔들 저가에 선만 그음",
             "② 기다림: 터진 다음 날부터 5거래일 동안 매일 거래량을 터진 날과 비교 (그냥 날아가면 내 것이 아님)",
             "③ 마른 음봉: 음봉 · 거래량이 터진 날의 절반 이하 · 전날보다 20% 이상 감소 · 종가가 20일선(생명선) 위 → 그 종가에 매수",
             "터진 다음 날 첫 음봉이라도 거래량이 더 많으면 '파는 사람이 몰린 음봉' → 사지 않음",
             "손절: 종가가 터진 캔들 저가 아래로 마감. 익절: 오르는 동안 8일선을 난간으로 잡고, 종가가 8일선 아래로 마감한 날 정리",
             "승률은 10번에 3번 남짓이어도 손실은 5% 안쪽, 이길 때 크게 — 1회 위험은 계좌의 2%"]
    entry_close = True

    def entry(self, B, i):
        if i < 70 or not B["vol20"][i] or B["sma20"][i] is None:
            return None
        bars, v, c = B["bars"], B["v"], B["c"]
        t, p = bars[i], bars[i - 1]
        if not (t["c"] < t["o"] and c[i] > B["sma20"][i] and v[i] <= v[i - 1] * 0.8):
            return None
        for k in range(i - 1, i - 6, -1):
            bk = bars[k]
            if bk["c"] > bk["o"] and B["vol20"][k - 1] and v[k] >= 2.5 * B["vol20"][k - 1] \
                    and bk["c"] <= min(B["l"][max(0, k - 59):k + 1]) * 1.3:
                if v[i] > v[k] * 0.5:
                    return None
                if any(bars[x]["c"] < bars[x]["o"] and v[x] <= v[k] * 0.5 and v[x] <= v[x - 1] * 0.8 and c[x] > B["sma20"][x]
                       for x in range(k + 1, i)):
                    return None  # 이미 앞에서 신호가 났음 (처음 맞는 음봉만)
                if min(B["l"][k + 1:i + 1]) < bk["l"]:
                    return None
                return {"stop": bk["l"], "target": None,
                        "note": f"{i - k}일 전 거래량 {v[k] / B['vol20'][k - 1]:.1f}배 양봉 → 오늘 거래량 {v[i] / v[k] * 100:.0f}% 마른 음봉"}
        return None

    def update(self, B, j, tr):
        c = B["c"]
        if c[j] < tr["stop"]:
            return (c[j], "터진 캔들 저가 이탈")
        s8 = sum(c[j - 7:j + 1]) / 8
        if j > tr["in_idx"] and c[j] < s8:
            return (c[j], "종가 8일선 이탈")
        return None


# ── 6차 영상 (2026-12) ──
def _cached(B, key, fn):
    if key not in B:
        B[key] = fn()
    return B[key]


def _half_at(B, j, tr, price, why=""):
    """공통 익절: 가격에 닿으면 절반 익절 + 나머지 손절을 본전으로"""
    if not tr.get("half") and price and B["h"][j] >= price:
        tr["half"] = True
        tr["parts"].append((0.5, max(B["bars"][j]["o"], price)))
        tr["stop"] = max(tr["stop"], tr["entry"])
        return True
    return False


def _stoch_d(B, n=14, d=3):
    h, l, c = B["h"], B["l"], B["c"]
    k = [None] * len(c)
    for i in range(n - 1, len(c)):
        hi, lo = max(h[i - n + 1:i + 1]), min(l[i - n + 1:i + 1])
        k[i] = 50.0 if hi == lo else (c[i] - lo) / (hi - lo) * 100
    return [None if i < n + d - 2 else sum(k[i - d + 1:i + 1]) / d for i in range(len(c))]


def _heikin(B):
    bars = B["bars"]
    out, po, pc = [], None, None
    for b in bars:
        hc = (b["o"] + b["h"] + b["l"] + b["c"]) / 4
        ho = (b["o"] + b["c"]) / 2 if po is None else (po + pc) / 2
        out.append((ho, hc))
        po, pc = ho, hc
    return out


def _lead_macd(B):
    """제로랙(선행) MACD 12/26/9 + 500봉 백분위 강도(−100~+100)"""
    from ind import ema

    def zl(x, n):
        e1 = ema(x, n)
        e2 = ema([v for v in e1 if v is not None], n)
        e2 = [None] * (len(e1) - len(e2)) + e2
        return [None if a is None or b is None else 2 * a - b for a, b in zip(e1, e2)]
    a, b = zl(B["c"], 12), zl(B["c"], 26)
    m = [None if x is None or y is None else x - y for x, y in zip(a, b)]
    vals = [v for v in m if v is not None]
    s = zl(vals, 9)
    s = [None] * (len(m) - len(s)) + s
    import bisect
    st, win, q = [None] * len(m), [], []
    for i, v in enumerate(m):
        if v is None:
            continue
        bisect.insort(win, v)
        q.append(v)
        if len(q) > 500:
            old = q.pop(0)
            del win[bisect.bisect_left(win, old)]
        if len(win) >= 120:
            st[i] = bisect.bisect_right(win, v) / len(win) * 200 - 100
    return m, s, st


class TylerPivot(Strategy):
    fit_why = "종가 확인 후 NXT 또는 다음 날 지정가, 손절은 감시주문"
    key, short = "pivot", "피봇 돌파"
    name = "타일러 피봇 라인 돌파 (30일 지수이평 위)"
    videos = [("타일러 · 피봇 이평", YT + "asCn74ELEY8")]
    rules = ["30일 지수이평 위에 있고 이평이 오르는 종목만",
             "최근 고점이 2번 이상 같은 높이에서 막힌 자리(또는 내려오는 고점 추세선) = 피봇 라인",
             "종가가 피봇 라인 위로 마감 → 그 종가에 매수, 손절 = 직전 저점",
             "익절 ① 왼쪽의 더 높은 고점(다음 저항)에서 절반 ② 진입 캔들 고가를 넘긴 뒤 종가가 헐 이동평균(30) 아래면 나머지 정리"]
    entry_close = True

    def entry(self, B, i):
        if i < 90 or None in (B["ema30"][i], B["ema30"][i - 5]) or B["ema30"][i] <= B["ema30"][i - 5]:
            return None
        c, h, l = B["c"], B["h"], B["l"]
        if c[i] <= B["ema30"][i]:
            return None
        highs = [p for p in pivots(B, i, k=2, lookback=30) if p[2] == "H"]
        if len(highs) < 2:
            return None
        line = max(highs[-1][1], highs[-2][1])
        if abs(highs[-1][1] / highs[-2][1] - 1) > 0.015 or not (c[i - 1] <= line < c[i]):
            return None
        stop = min(l[i - 10:i + 1]) * 0.995
        left = [x for x in h[i - 120:highs[-2][0]] if x > line * 1.03]
        tgt = min(left) if left else None
        if c[i] <= stop:
            return None
        if not tgt or (tgt - c[i]) < 1.5 * (c[i] - stop):
            tgt = c[i] + 2 * (c[i] - stop)
        return {"stop": stop, "target": None, "half_px": tgt, "note": f"쌍고점 피봇 {line:,.2f} 종가 돌파 · 1차 익절 {tgt:,.2f}"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _half_at(B, j, tr, tr.get("half_px") or tr["entry"] + 2 * tr["r0"])
        if B["c"][j] > B["h"][tr["in_idx"]]:
            tr["run"] = True
        if tr.get("run") and B["hma30"][j] and B["c"][j] < B["hma30"][j]:
            return (B["c"][j], "헐 이동평균(30) 종가 이탈")
        return None


class RaschkeMACD(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "raschke", "MACD+RSI"
    name = "라쉬케 MACD + RSI 3단계 확인"
    videos = [("린다 라쉬케 · MACD+RSI", YT + "C5bH25rzo_c")]
    rules = ["① 0선 아래 바닥권에서 MACD 골든크로스(히스토그램이 커짐)",
             "② RSI(14)가 50 위로", "③ MACD가 0선을 위로 뚫는 날 거래량이 평균 이상 → 그 종가에 매수",
             "손절 = 최근 10일 저점, 1차 익절 2R에서 절반",
             "나머지: MACD 데드크로스 + RSI 70 아래로 내려오면 정리 (RSI 70 위에서는 강해서 하루 더 본다)"]
    entry_close = True

    def entry(self, B, i):
        m, s, r = B["macd"], B["macds"], B["rsi14"]
        if i < 60 or None in (m[i], m[i - 1], s[i], r[i]) or not B["vol20"][i]:
            return None
        if not (m[i - 1] <= 0 < m[i] and m[i] > s[i] and r[i] > 50 and B["v"][i] >= B["vol20"][i]):
            return None
        gc = any(m[k] is not None and s[k] is not None and s[k - 1] is not None and m[k - 1] <= s[k - 1] and m[k] > s[k] and m[k] < 0
                 for k in range(i - 15, i + 1))
        if not gc:
            return None
        stop = min(B["l"][i - 10:i + 1]) * 0.995
        if B["c"][i] <= stop:
            return None
        return {"stop": stop, "target": None, "note": f"바닥 골든크로스 → RSI {r[i]:.0f} → MACD 0선 돌파 + 거래량"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _half_at(B, j, tr, tr["entry"] + 2 * tr["r0"])
        m, s, rs = B["macd"][j], B["macds"][j], B["rsi14"][j]
        if None not in (m, s, rs) and m < s and rs < 70:
            return (B["c"][j], "MACD 데드크로스 + RSI 70 아래")
        return None


class CCI100(Strategy):
    fit_why = "일봉 종가 판단, 손절 −10% 감시주문"
    key, short = "cci100", "CCI 100"
    name = "라잔 CCI(100) + 100일선 추세 매매"
    videos = [("라잔 · CCI 100 (국장 10년 검증)", YT + "NW6lfCY6TLo")]
    rules = ["종가가 100일선 위", "CCI(100)가 +100을 위로 뚫는 날 → 그 종가에 매수",
             "청산 = 종가가 100일선 아래로 마감, 손절 = −10%",
             "영상 검증: 국내 10년 평균 +9.7%, 승률 29% — 작게 자주 잃고 크게 버는 구조라 끝까지 반복해야 함"]
    entry_close = True

    def entry(self, B, i):
        cc, s = B["cci100"], B["sma100"]
        if i < 110 or None in (cc[i], cc[i - 1], s[i]) or B["c"][i] <= s[i]:
            return None
        if not (cc[i - 1] <= 100 < cc[i]):
            return None
        return {"stop": B["c"][i] * 0.90, "target": None, "note": f"CCI(100) {cc[i]:.0f} 돌파 · 100일선 위"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if B["sma100"][j] and B["c"][j] < B["sma100"][j]:
            return (B["c"][j], "100일선 종가 이탈")
        return None


class CloudBounce(Strategy):
    fit_why = "일봉 종가 판단, 손절 5일 저점 감시주문"
    key, short = "cloud", "일목 구름 반등"
    name = "마르코 일목 구름 터치 반등"
    videos = [("마르코 · 일목 구름 (국장 10년 검증)", YT + "6LXCWdxWfvU")]
    rules = ["구름이 초록(선행스팬1 > 선행스팬2)이고 가격이 구름 위에 있던 종목",
             "가격이 구름 상단을 건드린 뒤 양봉으로 구름 위에서 마감 → 그 종가에 매수",
             "손절 = 최근 5일 저점, 1차 익절 2R에서 절반",
             "나머지: 종가가 3일 연속 구름 안 또는 구름 아래로 마감하면 정리"]
    entry_close = True

    def entry(self, B, i):
        t, g = B["cloud_top"], B["cloud_green"]
        if i < 90 or None in (t[i], t[i - 5]) or not g[i]:
            return None
        bars = B["bars"]
        b = bars[i]
        if not (b["l"] <= t[i] * 1.005 and b["c"] > t[i] and b["c"] > b["o"]):
            return None
        if any(B["c"][k] < (t[k] or 0) for k in range(i - 5, i)):
            return None
        stop = min(B["l"][i - 4:i + 1]) * 0.995
        if B["c"][i] <= stop:
            return None
        return {"stop": stop, "target": None, "note": f"초록 구름 상단 {t[i]:,.2f} 터치 후 양봉 마감"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _half_at(B, j, tr, tr["entry"] + 2 * tr["r0"])
        t = B["cloud_top"]
        if j - tr["in_idx"] >= 3 and all(t[k] and B["c"][k] <= t[k] for k in range(j - 2, j + 1)):
            return (B["c"][j], "3일 연속 구름 안 마감")
        return None


class StochPull(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "stoch", "스토캐 눌림"
    name = "브라이언 스토캐스틱 %D 눌림 재진입"
    videos = [("브라이언 · 스토캐스틱", YT + "5WJXKd3Iy4k")]
    rules = ["100일선 위(상승 추세)인 종목만", "스토캐스틱은 느린 %D 한 줄만 본다, 50선은 추세의 기준선",
             "눌림에서 %D가 20 아래로 갔다가 다시 20 위로 올라오는 날 → 그 종가에 매수 (볼린저 하단 근처면 가산)",
             "손절 = 최근 5일 저점, 목표 = 손절폭의 2배"]
    entry_close = True

    def entry(self, B, i):
        d = _cached(B, "_stochd", lambda: _stoch_d(B))
        if i < 110 or None in (d[i], d[i - 1], B["sma100"][i]) or B["c"][i] <= B["sma100"][i]:
            return None
        if not (d[i - 1] <= 20 < d[i]):
            return None
        stop = min(B["l"][i - 4:i + 1]) * 0.995
        if B["c"][i] <= stop:
            return None
        bb = B["bbl"][i] and min(B["l"][i - 3:i + 1]) <= B["bbl"][i] * 1.01
        return {"stop": stop, "target": B["c"][i] + 2 * (B["c"][i] - stop),
                "note": f"%D {d[i - 1]:.0f}→{d[i]:.0f} 재돌파" + (" · 볼린저 하단 터치" if bb else "")}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        return None


class HeikinPull(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "heikin", "하이킨아시 눌림"
    name = "하이킨아시 색 전환 + 20일 지수이평 눌림"
    videos = [("하이킨아시 · 더블 하이킨아시", YT + "xSZCBCwabuk")]
    rules = ["20일 지수이평이 오르는 상승 추세에서", "가격이 20일 지수이평까지 눌린 뒤",
             "하이킨아시 캔들이 음봉 2개 이상 → 양봉으로 색이 바뀌는 날 → 그 종가에 매수",
             "손절 = 최근 3일 저점, 1차 익절 2R에서 절반",
             "나머지: 종가가 22일 지수이평(≈20일) 아래로 마감하면 정리"]
    entry_close = True

    def entry(self, B, i):
        e = B["ema20"]
        if i < 60 or None in (e[i], e[i - 5]) or e[i] <= e[i - 5]:
            return None
        ha = _cached(B, "_ha", lambda: _heikin(B))
        red = lambda k: ha[k][1] < ha[k][0]  # noqa: E731
        if red(i) or not (red(i - 1) and red(i - 2)):
            return None
        if min(B["l"][i - 3:i + 1]) > e[i] * 1.01 or B["c"][i] < e[i]:
            return None
        stop = min(B["l"][i - 2:i + 1]) * 0.995
        if B["c"][i] <= stop:
            return None
        return {"stop": stop, "target": None, "note": "20일 지수이평 눌림 + 하이킨아시 양봉 전환"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _half_at(B, j, tr, tr["entry"] + 2 * tr["r0"])
        if j > tr["in_idx"] and B["ema20"][j] and B["c"][j] < B["ema20"][j] * 0.995:
            return (B["c"][j], "20일 지수이평 종가 이탈")
        return None


class LeadMACD(Strategy):
    fit_why = "일봉 종가 판단, 손절 진입 캔들 저가 감시주문"
    key, short = "leadmacd", "선행 MACD"
    name = "베른트 선행 MACD + 강도 막대"
    videos = [("베른트 · 선행 MACD", YT + "d_W2n_BURqY")]
    rules = ["선행(제로랙) MACD 12/26/9 — 일반 MACD보다 빠름", "강도 막대 = 지금 MACD가 최근 500봉 중 몇 등인지(−100~+100)",
             "막대가 ±90에 못 닿고 안에서만 움직이면 교차 신호 무시",
             "매수 ① 막대가 −90 아래로 빠졌던 강한 하락 뒤 MACD가 0선 위로 ② 막대가 처음 +90을 넘는 날 → 그 종가",
             "손절 = 진입 캔들 저가(장대양봉이면 몸통 절반)",
             "막대가 +90 위면 데드크로스가 나와도 보유. 청산: MACD 0선 아래 또는 막대가 90 안으로 들어오며 데드크로스"]
    entry_close = True

    def entry(self, B, i):
        m, s, st = _cached(B, "_lead", lambda: _lead_macd(B))
        if i < 150 or None in (m[i], m[i - 1], st[i], st[i - 1]):
            return None
        bar = B["bars"][i]
        why = None
        if st[i - 1] <= 90 < st[i] and m[i] > 0:
            why = f"강도 막대 첫 +90 돌파 ({st[i]:.0f})"
        elif m[i - 1] <= 0 < m[i] and any(x is not None and x < -90 for x in st[i - 30:i]):
            why = "강도 −90 아래 하락 뒤 선행 MACD 0선 돌파"
        if not why or bar["c"] <= bar["o"]:
            return None
        body = bar["c"] - bar["o"]
        stop = bar["o"] + body / 2 if B["atr20"][i] and body > 1.5 * B["atr20"][i] else bar["l"] * 0.995
        return {"stop": stop, "target": None, "note": why}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _breakeven(B, j, tr)
        m, s, st = B["_lead"]
        if m[j] is not None and m[j] < 0:
            return (B["c"][j], "선행 MACD 0선 아래")
        if None not in (st[j], st[j - 1], s[j]) and st[j - 1] > 90 >= st[j] and m[j] < s[j]:
            return (B["c"][j], "강도 +90 이탈 + 데드크로스")
        return None


class ConnorsRSI2(Strategy):
    fit_why = "일봉 종가 판단 → 종가(NXT)·다음 날 지정가, 반등 시 정리"
    key, short = "rsi2", "RSI2 과매도"
    name = "코너스 RSI(2) 상승 추세 속 과매도"
    videos = [("미시가 · 전설 트레이더 체크리스트", YT + "qelKZvilV8c")]
    rules = ["200일선 위(상승 추세) 종목만 — 200일선 아래 과매도는 함정",
             "2일 RSI가 10 이하(극단 과매도) → 그 종가에 매수 (더 빠지면 나눠서)",
             "익절 = 종가가 5일선 위로 회복한 날, 안전 손절 −8% 또는 10일 보유 후 정리"]
    entry_close = True
    trend = False

    def entry(self, B, i):
        r = B["rsi2"]
        if i < 210 or None in (r[i], B["sma200"][i]) or B["c"][i] <= B["sma200"][i] or r[i] > 10:
            return None
        if r[i - 1] is not None and r[i - 1] <= 10:
            return None
        return {"stop": B["c"][i] * 0.92, "target": None, "note": f"200일선 위 · RSI(2) {r[i]:.0f}"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if B["sma5"][j] and B["c"][j] > B["sma5"][j] and j > tr["in_idx"]:
            return (B["c"][j], "5일선 회복 익절")
        if j - tr["in_idx"] >= 10:
            return (B["c"][j], "10일 보유 정리")
        return None


# ── 8차 영상 (2026-12-10): 단타형·스윙형 변형 ──
class NamFirstBar(Strategy):
    fit_why = "일봉 종가 판단(5일선 위 마감 확인) → 종가·NXT 매수, 다음 날 대응은 예약주문"
    key, short = "namsg", "남석관 첫 장대양봉"
    name = "남석관 첫 장대양봉 → 5일선 회복 종가 매수"
    videos = [("주식 비급 · 남석관 단타(시장 스위치)", YT + "uQe4OJGu6-8")]
    rules = ["약 3개월 옆으로 기던 종목에서 처음 나온 +25%(미장 +15%) 이상 장대양봉, 200일선 위, 거래대금 큰 중심주",
             "그 뒤 10일 안에 5일선까지 눌렸다가 5일선 위에서 마감한 날 종가 매수 (닿자마자 사면 10번 중 7번 손실)",
             "상승장: 다음 날 갭에 팔지 않고 종가 20일선 이탈 또는 20거래일에 정리, 손절 −7%",
             "하락장(코스피 60일선 아래)에는 쉬고 과매도 반등(BNF)으로"]
    entry_close = True

    def entry(self, B, i):
        c, h, l, v = B["c"], B["h"], B["l"], B["v"]
        if i < 260 or None in (B["sma5"][i], B["sma200"][i], B["vol20"][i]):
            return None
        big = 1.25 if B.get("mkt", "KR") == "KR" else 1.15
        k = next((k for k in range(i - 1, i - 11, -1) if c[k - 1] and c[k] / c[k - 1] >= big), None)
        if k is None or c[k] <= (B["sma200"][k] or 1e18):
            return None
        if any(c[j - 1] and c[j] / c[j - 1] >= big for j in range(k - 60, k)):
            return None  # '첫' 장대양봉만
        base = c[k - 60:k]
        if max(base) / min(base) > 1.6:
            return None  # 석 달 횡보
        if not (l[i] <= B["sma5"][i] * 1.01 and c[i] > B["sma5"][i] and c[i - 1] >= (B["sma5"][i - 1] or 0) * 0.97):
            return None
        if any(l[j] <= (B["sma5"][j] or 0) and c[j] > (B["sma5"][j] or 1e18) for j in range(k + 1, i)):
            return None  # 첫 번째 5일선 회복만
        return {"stop": c[i] * 0.93, "target": None, "note": f"{i - k}일 전 첫 장대양봉 +{(c[k] / c[k - 1] - 1) * 100:.0f}% → 5일선 찍고 위에서 마감"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j > tr["in_idx"] and B["sma20"][j] and B["c"][j] < B["sma20"][j]:
            return (B["c"][j], "종가 20일선 이탈")
        if j - tr["in_idx"] >= 20:
            return (B["c"][j], "20거래일 정리")
        return None


class CameronPull(Strategy):
    fit_why = "일봉 종가 판단 → 종가·다음 날 지정가, 손절 = 폭발한 날 저가 감시주문"
    key, short = "cameron", "카메론 첫 눌림"
    name = "로스 카메론 '이미 오르는 종목'의 첫 눌림"
    videos = [("차트 지니어스 · 카메론 눌림목", YT + "XP0BZ2aUepk")]
    rules = ["하루 +10% 이상 & 거래량 20일 평균의 5배 이상 터진 종목만 (수익의 90%가 여기서)",
             "바로 쫓지 않고 첫 눌림(음봉 1~2개) 뒤 '앞 캔들 고가를 넘어 마감'한 날 종가 매수",
             "손절 = 거래량 터진 날의 최저가(꼬리에 털리지 않게) — 손절이 멀면 수량을 줄여 잃는 돈은 같게",
             "목표 2R, 하루 손실 한도에 닿으면 그날은 끝"]
    entry_close = True

    def entry(self, B, i):
        c, h, l, v, o = B["c"], B["h"], B["l"], B["v"], [b["o"] for b in B["bars"]]
        if i < 60:
            return None
        k = next((k for k in range(i - 2, i - 11, -1)
                  if c[k - 1] and c[k] / c[k - 1] >= 1.10 and B["vol20"][k - 1] and v[k] >= 5 * B["vol20"][k - 1]), None)
        if k is None:
            return None
        if not (c[i - 1] < o[i - 1] and c[i] > h[i - 1] and c[i] > l[k]):
            return None
        if any(c[j] > h[j - 1] for j in range(k + 2, i)):
            return None  # 첫 눌림 뒤 첫 돌파만
        stop = l[k] * 0.995
        if (c[i] - stop) / c[i] > 0.25:
            return None
        return {"stop": stop, "target": c[i] + 2 * (c[i] - stop), "note": f"{i - k}일 전 +{(c[k] / c[k - 1] - 1) * 100:.0f}%·거래량 {v[k] / B['vol20'][k - 1]:.0f}배 → 첫 눌림 후 전일 고가 돌파"}

    def update(self, B, j, tr):
        return _stop_target_exit(B, j, tr)


class BNFGap(Strategy):
    fit_why = "일봉 종가 판단, 매도는 25일선 가격 지정가 예약"
    key, short = "bnf", "BNF 25일선 이격"
    name = "BNF 25일선 과대 이격 반등 (공포장용)"
    videos = [("주식 비급 · BNF·김종봉 공포장", YT + "uQe4OJGu6-8")]
    rules = ["모두가 던져서 25일선보다 20% 이상 아래로 떨어진 종목에서 반등 양봉이 나오면 종가 매수",
             "25일선에 닿으면 매도 (그 가격에 지정가 예약)", "안전 손절 −8%, 10거래일 안에 못 가면 정리",
             "코스피가 60일선 아래인 공포장에서 주로 쓰는 매매 — 대형주 위주, 크기는 작게"]
    entry_close = True
    trend = False

    def entry(self, B, i):
        c, o = B["c"], [b["o"] for b in B["bars"]]
        if i < 40:
            return None
        s25 = sum(c[i - 24:i + 1]) / 25
        if c[i - 1] / s25 - 1 > -0.20 or c[i] <= o[i]:
            return None
        return {"stop": c[i] * 0.92, "target": s25, "note": f"25일선 대비 {(c[i - 1] / s25 - 1) * 100:.0f}% → 반등 양봉"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= 10:
            return (B["c"][j], "10거래일 정리")
        return None


class FourCheck(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "check4", "4중 확인 교차"
    name = "200일선 + 10/20 골든크로스 + MACD + RSI 70 미만 (4개 모두)"
    videos = [("6억 단타 4가지 체크리스트", YT + "r3qDdgPgH7E")]
    rules = ["① 종가 200일선 위 ② 10일선이 20일선을 위로 교차 ③ MACD 히스토그램 양(+) ④ RSI 70 미만 — 네 개 모두일 때만",
             "손절 = 최근 10일 저점, 청산 = 종가 20일선 이탈 또는 10/20 데드크로스",
             "하나라도 찝찝하면 들어가지 않는다"]
    entry_close = True

    def entry(self, B, i):
        s10, s20, m, ms, r = B["sma10"], B["sma20"], B["macd"], B["macds"], B["rsi14"]
        if i < 210 or None in (s10[i], s10[i - 1], s20[i], s20[i - 1], m[i], ms[i], r[i], B["sma200"][i]):
            return None
        if not (B["c"][i] > B["sma200"][i] and s10[i - 1] <= s20[i - 1] and s10[i] > s20[i] and m[i] > ms[i] and r[i] < 70):
            return None
        stop = min(B["l"][i - 9:i + 1]) * 0.995
        return {"stop": stop, "target": None, "note": f"10/20 골든크로스 · MACD+ · RSI {r[i]:.0f}"} if B["c"][i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        s10, s20 = B["sma10"][j], B["sma20"][j]
        if j > tr["in_idx"] and s20 and (B["c"][j] < s20 * 0.99 or (s10 and s10 < s20)):
            return (B["c"][j], "20일선 이탈·데드크로스")
        return None


class Wave120(Strategy):
    fit_why = "일봉 종가 판단 → 지정가 분할(2회 이내), 목표 = 전고점 지정가"
    key, short = "wave120", "120일선 파동"
    name = "120일선 위 상승 파동의 눌림 (지지대 겹침)"
    videos = [("주식한 아저씨 · 파동 스윙", YT + "s_F5ivQLcGk"), ("스틴스 · 시장 구조 스윙", YT + "BFEYKTV36hg")]
    rules = ["120일선을 돌파해 오르는 종목, 급등한 날·돌파한 날 추격 금지",
             "눌림이 120일선(또는 과거 저항대) 근처까지 와서 양봉으로 버틸 때 매수 — 나눠 사도 2번까지",
             "목표 = 직전 고점(도달하면 하루 이틀 안에 전량), 손절 = 종가가 120일선 3% 아래",
             "고점·저점이 모두 높아지는 구조일 때만, 저점이 처음 낮아지면 쉬기 (스틴스)"]
    entry_close = True

    def entry(self, B, i):
        c, l, h, o = B["c"], B["l"], B["h"], [b["o"] for b in B["bars"]]
        s = B["sma120"]
        if i < 140 or None in (s[i], s[i - 20]) or s[i] <= s[i - 20]:
            return None
        if not (l[i] <= s[i] * 1.03 and c[i] > s[i] and c[i] > o[i]):
            return None
        hi = max(h[i - 60:i])
        if hi < c[i] * 1.08:
            return None
        return {"stop": s[i] * 0.97, "target": hi, "note": f"120일선 지지 양봉 · 목표 전고점 {hi:,.2f}"}

    def update(self, B, j, tr):
        return _stop_target_exit(B, j, tr)


class RsiMfiBottom(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "rsimfi", "RSI+MFI 바닥"
    name = "RSI 침체 + MFI 20 상향 돌파 (자금 유입 바닥)"
    videos = [("이현우 · 2개의 저점 신호", YT + "i8uWvl6bR2E")]
    rules = ["RSI(14) 40 이하 침체권에서 MFI(14)가 20을 위로 넘는 날 = 돈이 다시 들어오는 바닥",
             "가격 저점은 낮아지는데 MFI 저점은 높아지면(다이버전스) 더 좋음",
             "손절 = 최근 10일 저점, 익절 = 2R 또는 20일선",
             "200일선 아래 종목이면 작게 (하락 추세의 바닥 잡기는 함정이 많음)"]
    entry_close = True
    trend = False

    def entry(self, B, i):
        r, mf = B["rsi14"], B["mfi"]
        if i < 60 or None in (r[i], mf[i], mf[i - 1]) or r[i] > 40:
            return None
        if not (mf[i - 1] <= 20 < mf[i]):
            return None
        stop = min(B["l"][i - 9:i + 1]) * 0.995
        c = B["c"][i]
        return {"stop": stop, "target": c + 2 * (c - stop), "note": f"RSI {r[i]:.0f} · MFI {mf[i - 1]:.0f}→{mf[i]:.0f}"} if c > stop else None

    def update(self, B, j, tr):
        return _stop_target_exit(B, j, tr)


class KChikou(Strategy):
    fit_why = "일봉 종가 판단 → 다음 날 지정가"
    key, short = "kchikou", "케이 후행스팬"
    name = "케이 일목: 후행스팬 돌파 + 구름 위 + 모멘텀"
    videos = [("케이 · 일목 후행스팬과 구름대", YT + "u-d-Wp7N9hA")]
    rules = ["전환선·기준선 교차는 쓰지 않는다 — 후행스팬과 구름만",
             "후행스팬(지금 종가 vs 26봉 전 가격)이 캔들을 위로 뚫고 머리(최근 3봉)가 위로 + 가격이 구름 위 + 모멘텀 빠른선이 느린선 위 → 종가 매수",
             "손절 = 직전 저점(최근 5일), 청산 = 모멘텀 엇갈림 또는 후행스팬이 캔들 아래로 (먼저 오는 것)",
             "구름이 얇아 들락날락하거나 두꺼운 구름 안이면 횡보 → 쉼"]
    entry_close = True

    def _mom(self, B):
        from ind import ema
        c = B["c"]
        r = [None if k < 26 else (c[k] / c[k - 26] - 1) * 100 for k in range(len(c))]
        vals = [x for x in r if x is not None]
        f, sl = ema(vals, 5), ema(vals, 15)
        pad = len(r) - len(vals)
        return [None] * pad + f, [None] * pad + sl

    def entry(self, B, i):
        c, t, bot = B["c"], B["cloud_top"], B["cloud_bot"]
        if i < 90 or None in (t[i], bot[i]):
            return None
        f, sl = _cached(B, "_kmom", lambda: self._mom(B))
        if None in (f[i], sl[i]):
            return None
        up_now = c[i] > max(B["h"][i - 26], c[i - 26])
        up_before = c[i - 1] > max(B["h"][i - 27], c[i - 27])
        head_up = c[i] > c[i - 3]
        thick = (t[i] - bot[i]) / c[i]
        if not (up_now and not up_before and head_up and c[i] > t[i] and f[i] > sl[i] and thick > 0.01):
            return None
        stop = min(B["l"][i - 4:i + 1]) * 0.995
        return {"stop": stop, "target": None, "note": "후행스팬이 캔들 위로 + 구름 위 + 모멘텀 상승"} if c[i] > stop else None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        _half_at(B, j, tr, tr["entry"] + 2 * tr["r0"])
        f, sl = B["_kmom"]
        c = B["c"]
        if j > tr["in_idx"] and ((f[j] is not None and sl[j] is not None and f[j] < sl[j]) or c[j] < c[j - 26]):
            return (c[j], "모멘텀 엇갈림·후행스팬 하향")
        return None


# ── 7차 정리: 전략 34개 → 매매법 12개 (같은 생각끼리 합침, 신호 판단 코드는 그대로 '변형'으로 씀) ──

# ───────── 주도주 단타 (14차: 유튜브 23편 공통 규칙) ─────────
_LEAD_V = [("부자회사원 · 홍인기 단타전략", YT + "PmDiHEceHDg"), ("대왕개미 홍인기 · 100만원 단타", YT + "aCn1jpHdrAk"),
           ("홍인기 · 안정적인 단타 오디오북", YT + "DvKQhn9ZtGc"), ("홍인기 · 단타 기초", YT + "ozCjEBgeUiQ"),
           ("홍인기 · 단타 기법 총정리", YT + "qBchP3YNSZw"), ("홍인기 · 대박 종목", YT + "j6A7Kf9WYXs"),
           ("홍인기 · 매매 타이밍", YT + "YsY_IM-EOdE"), ("주식단테 · 시초가 단타", YT + "WwqDWLDxvt0"),
           ("대장주 차트분석 2026-12-06", YT + "J82rPpUBcOY")]
_HP_V = [("고가놀이 패턴", YT + "BrNbkPJRsKY"), ("마하세븐 스캘핑", YT + "cF3vDAX-QYM"), ("마하세븐 매매기법", YT + "yv545c1KkOQ"),
         ("미너비니 VCP", YT + "Yg4vYGL4WWg")]
_EP_V = [("쿨라매기 · 경비원 1억 달러", YT + "oMjmyRe0eF0"), ("쿨라매기 · 스웨덴 전설 한국 대입", YT + "7hbyl36UfgQ"),
         ("시가 90분 원캔들", YT + "qNcBzk4zzdU"), ("9~10시 1시간 매매", YT + "pGg_JBGLbdI")]


def _val(B, k):
    return B["c"][k] * B["v"][k]


def _avg_val(B, i, n=20):
    xs = [_val(B, k) for k in range(max(0, i - n), i)]
    return sum(xs) / len(xs) if xs else 0


class LeadFirstBar(Strategy):
    fit_why = "전날 종가에 지정가 예약 → 낮에 체결되면 손절·익절도 예약주문, 3일째 정리"
    key, short = "lead1", "주도주 첫 장대양봉 다음 날"
    name = "주도주 첫 장대양봉 → 다음 날 전일 종가 눌림 매수 (홍인기)"
    videos = _LEAD_V
    rules = ["오늘의 주도 업종: 같은 업종에서 +5% 넘게 오른 종목이 3개 이상 → 그중 상승률 1등(대장)만. 2등주는 사지 않는다",
             "그 대장이 거래대금 평소 3배·100억 이상으로 +10% 넘게 오르며 6개월 고점을 종가로 돌파한 '처음' 장대양봉, 윗꼬리 짧게",
             "그날 장 막판(15:10~15:20) 종가 근처에서 매수 → 다음 날 갭상승을 노리는 오버나잇 (다음 날 전일 종가 눌림 매수는 3년 검증에서 손실이라 쓰지 않음)",
             "다음 날 시초가가 1% 넘게 갭하락하면 시초가에 바로 매도. 손절 −3%, 익절 +7%, 늦어도 3일째 종가에 정리",
             "검증(국내 638종목·3년·수수료 0.3%): 승률 37% · 평균 +0.38R · 손익비 1.6 — 업종 대장 조건이 없으면 +0.23R로 떨어짐"]
    BIG, NEWHI, VALX, MINVAL, WICK = 1.10, 120, 3.0, 1e10, 0.35
    STOP, TGT, HOLD, GAPSKIP, GAPOUT = 0.03, 0.07, 3, 0.01, True
    LEADN, MODE = 3, "close"  # LEADN: 같은 업종에서 +5% 이상 오른 종목 수(자기 포함) 하한 + 그중 1등, MODE: limit(다음 날 전일 종가) / close(당일 종가 오버나잇)

    def entry(self, B, i):
        if B.get("mkt", "KR") != "KR" or i < max(self.NEWHI, 61) + 1:
            return None
        c, h, l = B["c"], B["h"], B["l"]
        if not c[i - 1] or c[i] / c[i - 1] < self.BIG:
            return None
        if self.NEWHI and c[i] <= max(h[i - self.NEWHI:i]):
            return None
        if any(c[k - 1] and c[k] / c[k - 1] >= self.BIG for k in range(i - 60, i)):
            return None
        val = _val(B, i)
        if val < self.MINVAL or val < self.VALX * _avg_val(B, i):
            return None
        rng = h[i] - l[i]
        if rng <= 0 or (h[i] - c[i]) / rng > self.WICK:
            return None
        if self.LEADN and (B.get("lead") or {}).get(i, 0) < self.LEADN:
            return None
        if self.MODE == "close":
            return {"stop": c[i] * (1 - self.STOP), "target": c[i] * (1 + self.TGT), "close": True,
                    "note": f"첫 장대양봉 +{(c[i] / c[i - 1] - 1) * 100:.0f}% · 거래대금 {val / 1e8:,.0f}억 → 종가 매수, 내일 갭에 익절"}
        return {"stop": c[i] * (1 - self.STOP), "target": c[i] * (1 + self.TGT), "limit": c[i], "gapskip": self.GAPSKIP,
                "note": f"첫 장대양봉 +{(c[i] / c[i - 1] - 1) * 100:.0f}% · 거래대금 {val / 1e8:,.0f}억 → 내일 {c[i]:,.0f}원 지정가"}

    def update(self, B, j, tr):
        b = B["bars"][j]
        if j == tr["in_idx"] and not tr.get("fill_open"):
            if b["l"] <= tr["stop"]:
                return (tr["stop"], "손절")
            if j - tr["in_idx"] >= self.HOLD - 1:
                return (B["c"][j], f"{self.HOLD}일째 정리")
            return None
        if self.GAPOUT and j > tr["in_idx"] and b["o"] <= B["c"][j - 1] * 0.99:
            return (b["o"], "시초가 갭하락 매도")
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= self.HOLD - 1:
            return (B["c"][j], f"{self.HOLD}일째 정리")
        return None


class HighPlay(LeadFirstBar):
    fit_why = "일봉 종가로 패턴 확인 → 기준봉 종가에 지정가 예약, 손절·익절 예약주문"
    key, short = "highplay", "고가놀이"
    name = "고가놀이: 거래량 폭발 기준봉 위에서 쉬는 종목 → 기준봉 종가 매수 (마하세븐·미너비니)"
    videos = _HP_V
    rules = ["기준봉: 전날보다 거래량 5배 이상, +10% 이상, 40일 신고가 장대양봉 (거래대금 50억 이상)",
             "그 뒤 3~7일 동안 종가가 기준봉 종가를 한 번도 깨지 않고, 거래량은 기준봉의 절반 이하로 마름 (조정 때 거래량 감소 = 파는 사람 없음)",
             "기준봉 종가 +1%에 지정가 매수, 손절: 기준봉 종가 −7% (−3%는 흔들기에 너무 자주 털림), 익절: 손절폭의 2배, 5일 안에 정리",
             "거래량이 늘어난 음봉이 나오면 사지 않는다",
             "검증(국내 638종목·3년·수수료 0.3%): 승률 49% · 평균 +0.17R, 코스닥 20일선 위에서만 하면 승률 54% · +0.26R"]
    BIG, VOLX, NEWHI, RMIN, RMAX, DRY, MINVAL = 1.10, 5.0, 40, 3, 7, 0.5, 5e9
    STOP, TR, HOLD, GAPOUT, LEADN, MODE = 0.07, 2.0, 5, False, 0, "limit"

    def entry(self, B, i):
        if B.get("mkt", "KR") != "KR" or i < 70:
            return None
        c, h, v = B["c"], B["h"], B["v"]
        for k in range(i - self.RMIN, i - self.RMAX - 1, -1):
            if not (c[k - 1] and c[k] / c[k - 1] >= self.BIG and v[k - 1] and v[k] >= self.VOLX * v[k - 1]):
                continue
            if c[k] <= max(h[k - self.NEWHI:k]) or _val(B, k) < self.MINVAL:
                return None
            if self.LEADN and (B.get("lead") or {}).get(k, 0) < self.LEADN:
                return None
            rest = range(k + 1, i + 1)
            if min(c[j] for j in rest) < c[k] or max(h[j] for j in rest) > c[k] * 1.2:
                return None
            if sum(v[j] for j in rest) / len(rest) > self.DRY * v[k]:
                return None
            if any(v[j] > v[j - 1] * 1.5 and c[j] < B["bars"][j]["o"] for j in rest):
                return None
            lim = c[k] * 1.01
            stop = c[k] * (1 - self.STOP)
            return {"stop": stop, "target": lim + self.TR * (lim - stop), "limit": lim, "gapskip": None,
                    "note": f"{i - k}일 전 기준봉 +{(c[k] / c[k - 1] - 1) * 100:.0f}% 위에서 쉬는 중 → {lim:,.0f}원 지정가"}
        return None


class EpisodicPivot(Strategy):
    fit, fit_why = "hard", "뉴스 갭 당일 종가 판단은 가능, 원래 규칙(첫 5분봉 고점 돌파)은 장중 대응"
    key, short = "ep", "뉴스 갭 (EP)"
    name = "쿨라매기 에피소딕 피봇: 큰 뉴스 갭상승 + 거래량 폭발이 하루 종일 버틴 날"
    videos = _EP_V
    rules = ["시가가 전날보다 10% 이상 갭상승 + 거래량 평소 3배 이상 (진짜 뉴스)",
             "갭을 메우지 않고 시가 위·당일 범위 위쪽에서 마감 (원래는 첫 5분봉 고점 돌파 때 매수, 못 넘으면 안 산다)",
             "손절 = 당일 저가, 손절폭이 평소 하루 변동폭(ADR)보다 크면 패스. 1회 손실 계좌 0.5%",
             "3일째 절반 익절 + 손절을 본전으로, 나머지는 종가가 10일선 아래로 마감하는 날"]
    entry_close = True
    GAP, VX, HALF_DAY, EXIT, LEADN = 0.10, 3.0, 3, "sma10", 0

    def entry(self, B, i):
        if i < 60 or None in (B["vol20"][i - 1], B["adr20"][i]):
            return None
        b, c = B["bars"][i], B["c"]
        if not c[i - 1] or b["o"] < c[i - 1] * (1 + self.GAP) or b["v"] < self.VX * B["vol20"][i - 1]:
            return None
        if c[i] < b["o"] or c[i] < b["l"] + 0.5 * (b["h"] - b["l"]):
            return None
        stop = b["l"]
        if c[i] <= stop or (c[i] - stop) / c[i] * 100 > B["adr20"][i]:
            return None
        if self.LEADN and (B.get("lead") or {}).get(i, 0) < self.LEADN:
            return None
        return {"stop": stop, "target": None, "note": f"갭 +{(b['o'] / c[i - 1] - 1) * 100:.0f}% · 거래량 {b['v'] / B['vol20'][i - 1]:.1f}배, 시가 위 마감"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        held = j - tr["in_idx"]
        if not tr.get("half") and held >= self.HALF_DAY and B["c"][j] > tr["entry"]:
            tr["half"] = True
            tr["parts"].append((0.5, B["c"][j]))
            tr["stop"] = max(tr["stop"], tr["entry"])
        if self.EXIT == "sma10" and held >= 1 and B["sma10"][j] and B["c"][j] < B["sma10"][j]:
            return (B["c"][j], "10일선 종가 이탈")
        if self.EXIT == "d5" and held >= 5:
            return (B["c"][j], "5일 정리")
        return None


# ───────── 15차: 차트·수급 영상 (볼린저 바닥 · 장대양봉 허리 지지 2차 상승) ─────────
def _bb_low(B, n, k=2.0):
    key = f"_bbl{n}"
    if key not in B:
        from ind import sma as _sma, stdev as _sd
        m, sd = _sma(B["c"], n), _sd(B["c"], n)
        B[key] = [None if a is None or b is None else a - k * b for a, b in zip(m, sd)]
    return B[key]


class BBFloor(Strategy):
    fit_why = "일봉 종가로 확인 → 다음 날 시가 매수, 손절·목표 예약주문"
    key, short = "bbfloor", "볼린저 바닥 (5·60 하한선)"
    name = "볼린저 바닥: 5일 하한선이 60일 하한선 밑으로 빠진 뒤, 양봉 몸통이 60일 하한선을 뚫고 올라올 때"
    videos = [("슈퍼개미 상한가 차트패턴 (볼린저 5·60)", YT + "8PTDYXzv5cE")]
    rules = ["볼린저 밴드 5일(2σ) 하한선이 60일(2σ) 하한선 아래로 내려간 적이 최근 10일 안에 있음 (단기 급락)",
             "오늘 양봉의 시가는 60일 하한선 아래, 종가는 위 (몸통으로 돌파. 갭으로 뜬 건 제외)",
             "손절: 최근 5일 최저가 아래 · 목표: 손절폭 2배 · 10일 안에 안 되면 정리"]
    HOLD, TR = 10, 2.0

    def entry(self, B, i):
        if i < 70:
            return None
        l5, l60 = _bb_low(B, 5), _bb_low(B, 60)
        b, c = B["bars"][i], B["c"]
        if l60[i] is None or not (b["o"] < l60[i] < c[i] and c[i] > b["o"]):
            return None
        if not any(l5[k] is not None and l60[k] is not None and l5[k] < l60[k] for k in range(i - 10, i)):
            return None
        stop = min(B["l"][i - 4:i + 1]) * 0.995
        if c[i] <= stop:
            return None
        return {"stop": stop, "target": c[i] + self.TR * (c[i] - stop), "note": f"60일 하한선 {l60[i]:,.0f} 몸통 돌파"}

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= self.HOLD:
            return (B["c"][j], f"{self.HOLD}일 정리")
        return None


class WaistHold(Strategy):
    fit_why = "일봉 종가로 확인 → 다음 날 시가 매수, 손절·목표 예약주문"
    key, short = "waist", "장대양봉 허리 지지 2차 상승"
    name = "수급 장대양봉(거래량 폭발) 뒤 거래량이 줄며 몸통 절반(허리)을 지키다 다시 고개 들 때 (2차 상승)"
    videos = [("거래량 확실하게 이해 (허리 지지)", YT + "cr1Imugb2gg"), ("거래량 보는 법 (눌림 거래량 감소)", YT + "Ab9vMgC--H8"),
              ("종목선정 1순위 수급 (뛰어넘는 거래량)", YT + "ERl0YbpoaCc"), ("수급=거래량 · 2차 급등", YT + "5P-WRlCmbIs")]
    rules = ["기준봉: 평소(20일 평균)보다 거래량 3배 이상, +7% 이상 장대양봉 (몸통 5% 이상)",
             "그 뒤 3~12일 동안 저가가 기준봉 몸통 절반(허리)을 깨지 않고, 거래량은 기준봉의 60% 이하로 줄어듦 (물량 소화)",
             "오늘 양봉으로 전날 고가를 넘으면 다음 날 시가 매수 · 손절: 허리 −2% · 목표: 기준봉 고가 + (고가−허리) · 10일 정리"]
    HOLD = 10

    def entry(self, B, i):
        if i < 40:
            return None
        c, o, h, l, v = B["c"], B.get("o") or [b["o"] for b in B["bars"]], B["h"], B["l"], B["v"]
        B["o"] = o
        if not (c[i] > o[i] and c[i] > h[i - 1]):
            return None
        for k in range(i - 3, i - 13, -1):
            v20 = B["vol20"][k - 1]
            if not v20 or not c[k - 1] or c[k] / c[k - 1] < 1.07 or (c[k] - o[k]) / o[k] < 0.05 or v[k] < 3 * v20:
                continue
            waist = (o[k] + c[k]) / 2
            rest = range(k + 1, i)
            if min(l[j] for j in rest) < waist or max(h[j] for j in rest) > h[k] * 1.1:
                return None
            if sum(v[j] for j in rest) / len(rest) > 0.6 * v[k]:
                return None
            stop = waist * 0.98
            if c[i] <= stop:
                return None
            return {"stop": stop, "target": max(h[k] + (h[k] - waist), c[i] + 1.5 * (c[i] - stop)),
                    "note": f"{i - k}일 전 기준봉(거래량 {v[k] / v20:.0f}배) 허리 {waist:,.0f} 지지 후 재상승"}
        return None

    def update(self, B, j, tr):
        r = _stop_target_exit(B, j, tr)
        if r:
            return r
        if j - tr["in_idx"] >= self.HOLD:
            return (B["c"][j], f"{self.HOLD}일 정리")
        return None

class Group(Strategy):
    """같은 생각의 전략 여러 개를 하나로: 변형 중 먼저 맞는 신호 1개를 쓰고, 청산은 그 변형의 규칙대로"""

    def __init__(self, key, short, name, members, rules, fit_why="", trend=True, kinds=("스윙형",)):
        self.key, self.short, self.name, self.rules, self.trend = key, short, name, rules, trend
        self.kinds = list(kinds)  # 이 매매법이 맞는 종목 유형 (단타형·스윙형)
        self.members = sorted(members, key=lambda m: m.fit != "ok")  # 바로 적용 가능한 변형 먼저
        self.fit = "ok" if any(m.fit == "ok" for m in members) else "hard"
        self.fit_why = fit_why or self.members[0].fit_why
        self.entry_close = self.members[0].entry_close
        seen, vids = set(), []
        for m in members:
            for v in m.videos:
                if v[1] not in seen:
                    seen.add(v[1])
                    vids.append(v)
        self.videos = vids

    def entry(self, B, i):
        for m in self.members:
            x = m.entry(B, i)
            if x:
                x = dict(x)
                x.setdefault("trend", m.trend)
                x.update(sub=m.key, sub_name=m.short, close=m.entry_close, fit=m.fit, fit_why=m.fit_why,
                         note=f"[{m.short}] {x['note']}")
                return x
        return None

    def update(self, B, j, tr):
        return SUB[tr.get("sub") or self.members[0].key].update(B, j, tr)


MEMBERS = [LeadFirstBar(), HighPlay(), BBFloor(), WaistHold(), Turtle20(), Turtle55(), MACross(), Qullamaggie(), PatrickBox(), ICTSweep(), KangPullback(),
           MA20Turn(), Kojiro(), Livermore(), ONeilBase(), BollingerW(), BollingerSqueeze(), Emmanuel(), KimNewHigh(), CloseBet(),
           LarryVB(), OrderBlock(), SMCZone(), GoldenMid(), EnvelopePull(), SupportBreakHold(), DryPullback(), CandleSetup(), LeeTrend(),
           VolumeMFI(), TylerPivot(), RaschkeMACD(), CCI100(), CloudBounce(), StochPull(), HeikinPull(), LeadMACD(), ConnorsRSI2(),
           NamFirstBar(), CameronPull(), BNFGap(), FourCheck(), Wave120(), RsiMfiBottom(), KChikou()]
SUB = {m.key: m for m in MEMBERS}
_m = lambda *ks: [SUB[k] for k in ks]  # noqa: E731

ALL = [
    Group("breakout", "주도주 돌파", "주도주 돌파 (터틀 · 오닐 · 타일러 피봇 · 쿨라매기 · 볼린저 수축 · 임마누엘 · 데이브)",
          _m("turtle20", "turtle55", "oneil", "pivot", "qulla", "bbsq", "squeeze200"),
          ["시장 공격 단계 + 강한 섹터 + 돈의 흐름 6점 이상인 종목만 (먼저 크게 올랐거나 200일선 위에서 쉬는 종목)",
           "매수: 20·55일 신고가 · 컵 베이스 고점 · 쌍고점 피봇 · 수렴(가격·볼린저 폭이 가장 좁음) 고점을 거래량 1.4배 이상으로 종가 돌파",
           "돌파 가격보다 5% 넘게 올라가 있으면 추격 금지, 하락 뒤 첫 반등·이평 엉킨 횡보장은 거른다",
           "손절: 매수가 −2ATR · −8% · 돌파한 날 저가 중 가까운 쪽",
           "익절: +2R 절반 + 본전 손절, 나머지는 종가 10일 최저가(장기 20일) 이탈. 3주 안 +20%면 8주 보유",
           "맞으면 불타기, 틀려도 물타기 금지"]),
    Group("pullback", "주도주 눌림", "주도주 눌림 (이종호 · 120일선 파동 · 하이킨아시 · 일목 구름 · 케이 후행스팬 · 공돌)",
          _m("jhlee", "wave120", "heikin", "cloud", "kchikou", "envpull"),
          ["추세가 살아 있는 강한 섹터의 종목만: 60·120일선 정배열, 20일 지수이평 상승, 초록 구름 위, 주봉·일봉 방향이 같음",
           "눌림 자리: 20일 지수이평 · 15일선 · 구름 상단 · 120일선(과거 저항대와 겹치면 더 좋음)",
           "매수: 그 자리의 반등 양봉(하이킨아시 색 전환 · 구름 위 마감 · 후행스팬 재돌파) 종가, 또는 15일선 가격 자동감시",
           "손절: 최근 3~5일 저점, 120일선 −3%, 3~5일 안 반등 없으면 정리",
           "익절: +2R 절반 또는 전고점, 나머지는 종가 20일 지수이평 이탈 · 구름 안 3일 · 후행스팬 꺾임",
           "돌파 추격은 하지 않는다. 분할 매수는 계획된 지지대 2번까지"]),
    Group("dry", "마른 눌림", "거래량 폭발 뒤 마른 눌림 (유목민 · 강창권 · 김영준 · 남석관 · 로스 카메론)",
          _m("drydip", "namsg", "cameron", "kang", "kimyj"),
          ["기준 캔들: 거래대금 상위 종목의 거래량 2~5배 장대양봉(+10~25%) · 신고가 — 이날은 사지 않고 저가에 선만",
           "매수: 뒤이어 거래량이 절반 이하로 마른 2~10일 눌림이 5일선·20일선 위에서 버티다 5일선 위 마감(또는 앞 캔들 고가 돌파)한 날 종가",
           "거래량이 늘어난 음봉은 파는 사람이 몰린 것 → 사지 않음, 양봉 추격 금지",
           "손절: 기준 캔들(폭발한 날) 저가 또는 −7%, 손절이 멀면 수량을 줄인다",
           "익절: 단타형은 +1.5R 전량 또는 다음 날 갭, 상승장·강한 종목은 종가 20일선 이탈까지(최대 20거래일)",
           "기관·외국인 순매수가 같이 들어오면 확률↑"], kinds=("단타형", "스윙형")),
    Group("turn", "추세 전환", "추세 전환 (20일선 변곡 · 김진리 골든크로스 · 4중 확인 · 고지로 · 라쉬케 · 라잔 CCI · 베른트)",
          _m("ma20turn", "gcmid", "check4", "kojiro", "macross", "raschke", "cci100", "leadmacd"),
          ["시장 공격·보통 단계, 돈의 흐름이 들어오기 시작한 종목 (거래대금 증가 · 순매수 전환)",
           "신호: 20일선이 위로 꺾임 · 5일선이 20일선을 뚫고 20일선 상승 + 거래량 증가 · 4중 확인(200일선 위 + 10/20 GC + MACD+ + RSI<70)",
           "지표는 선을 넘는 날만: MACD·선행 MACD 0선 돌파, CCI(100) +100 돌파 (100일선 위)",
           "크로스에서 바로 사지 말고 중간선까지 눌렸다 반등할 때 — 안 내려오면 보낸다",
           "손절: 크로스 전 바닥 · 최근 10일 저점",
           "익절: +2R 절반, 나머지는 20일선 이탈 · 데드크로스 · 100일선 이탈"]),
    Group("zone", "지지 구역 반등", "지지 구역 반등 (패트릭 닐 · 스마트머니 · 오더블록 · ICT · 캔들 · MFI · 과매도 반등)",
          _m("patrick", "smc", "brkhold", "ob", "ict", "candle", "volmfi", "rsimfi", "bbw", "stoch", "rsi2", "bnf"),
          ["3번 이상 확인된 박스 하단 · 매물대(POC) · 오더블록(상승장악형이 감싼 음봉 몸통)을 지지 구역으로",
           "매수: 구역에 닿은 뒤 장악형·긴 아래꼬리 양봉, 가짜 이탈 뒤 복귀, MFI 상승 전환(RSI 40 이하 + MFI 20 돌파)",
           "과매도 반등(볼린저 W · 스토캐스틱 · RSI2 · BNF 25일선 이격)은 시장 방어 단계에서도 허용 — 작게, 짧게",
           "손절: 구역 최저가 아래, 과매도 반등은 −8%",
           "익절: 박스 상단 · 전고점 · 2~3R, 과매도는 5일선·25일선·중심선에서 전량",
           "구역과 무관한 곳의 캔들 패턴은 무시"], trend=False, kinds=("스윙형", "단타형")),
    Group("leader", "주도주 단타", "주도주 단타 (홍인기 · 마하세븐 · 고가놀이 · 쿨라매기 · 미너비니 등 23편 공통)",
          _m("lead1", "highplay"),
          ["거래대금 상위에서 오늘의 주도 업종(+5% 넘는 종목 3개 이상)을 찾고 그 업종의 1등(대장)만. 2등주·역배열·하락장은 쉰다",
           "첫 장대양봉(6개월 고점 돌파, 거래대금 폭발) 대장 → 그날 종가 근처 매수, 다음 날 갭에 +7% 익절, 시초가 −1% 갭하락이면 바로 매도",
           "거래량 폭발 기준봉 위에서 거래량이 마르며 쉬는 종목(고가놀이) → 기준봉 종가 지정가, 손절 기준봉 −7%, 익절 2R",
           "손절은 사기 전에 정하고 기계적으로, 물타기 금지, 오른 종목에만 더 산다. 늦어도 3~5일 안에 정리",
           "유튜브의 1분봉·호가창 기술(첫 5분봉, 9 EMA, 25% 되돌림)은 일봉 자동매매로 검증할 수 없어 원리만 반영",
           "3년 검증: 전일 종가 눌림 매수·손절 1~2%는 승률 9~30%로 손실 → 빼고, 업종 대장 + 종가 매수 + 손절 3%로 바꿔 +0.38R"],
          kinds=("단타형",)),
    Group("closebet", "종가배팅", "종가배팅 (신정재 · 돌팬티 등 4인 · 공돌)",
          _m("closebet"),
          ["거래대금 상위 인기주 중 신고가 · 전고점과 이격 좁음 · 윗꼬리 짧은 양봉 · 큰 거래량 · 충분한 조정 기간",
           "지수가 5일선 위로 올라선 반등 구간에서만, 시장 방어 단계에서는 쉰다",
           "장 막판(15:10~15:30) 또는 대체거래소(NXT) 18~20시 매수",
           "다음 날 +1~3%면 나눠서 익절, 3~5일 반등 없거나 20일선 이탈이면 정리, 손절 −3~5%",
           "상한가 따라잡기는 하지 않는다 (실제 체결되는 날은 다음 날 평균 −9.7%)",
           "현금 40% 남기고 3종목 정도 분산"], kinds=("단타형",)),
]


# ── 매매법 묶음: 화면에서 6개 큰 갈래로 보여주고, 동시 신호도 갈래당 1개로 셈 ──
FAMILY = {"leader": "lead", "breakout": "brk", "pullback": "trend", "dry": "dry", "turn": "turn", "zone": "zone", "closebet": "short"}
OLD_GROUP = {"brkhigh": "breakout", "brksq": "breakout", "trendpull": "pullback", "trendturn": "turn", "momentum": "turn",
             "box": "zone", "ob": "zone", "oversold": "zone", "reversal": "zone", "larry": "closebet"}
for _s in ALL:
    _s.family = FAMILY.get(_s.key, _s.key)
BY_KEY = {s.key: s for s in ALL}

# 대시보드 '전략 설명' 탭에 함께 보여줄 공통 원칙
PRINCIPLES = [
    {"title": '① 시장부터 본다',
     "videos": [('30대 우영이의 일기 · 돈타쿠', 'https://www.youtube.com/watch?v=ajn-33nYqlA'), ('부자회사원 · 추세추종 매수매도 바이블', 'https://www.youtube.com/watch?v=2F0FinMjh_Y'), ('부자회사원 · 신정재 종가베팅', 'https://www.youtube.com/watch?v=2BjAgJIglAs'), ('부자회사원 · 이종호', 'https://www.youtube.com/watch?v=PkIDWRnexHk'), ('김작가TV · 김종봉', 'https://www.youtube.com/watch?v=cX8NAxq84Tw'), ('부자회사원 · 유목민 3부', 'https://www.youtube.com/watch?v=w47WBHDe8nA'), ('미시가 · 전설 트레이더 체크리스트', 'https://www.youtube.com/watch?v=qelKZvilV8c')],
     "rules": ['장세 먼저: 지수가 50일선 위 · 50일선 상승 · 200일선 상승이면 매수, 2개면 소액, 1개 이하면 쉰다 (오닐·이종호)', '종목은 계절이 있다: 돈을 쓰는 건 상승 2단계뿐 — 종가 > 50·150·200일선, 52주 고가 −25% 이내의 이미 강한 종목 (와인스타인·미너비니)', "돈이 몰리는 섹터의 1등주: 같은 섹터가 단체로 오르면 그중 거래대금 1등 → '유망 섹터' 메뉴", '큰 흐름은 중앙은행과 지수 위치: 긴축이 풀릴 신호, 지수 반토막이면 장기 분할 매수, 코스피만 오르면 쏠림 경고', '시장 스위치: 코스피가 60일선 위면 돌파·눌림(오래 보유), 아래 공포장이면 과매도 반등(BNF)만 짧게. 60일선보다 8% 넘게 뜬 과열장은 손절을 조금 넓게 (주식 비급)']},
    {"title": '② 돈과 위험 관리',
     "videos": [('제이 트레이더 · 파비오', 'https://www.youtube.com/watch?v=BHYta_mQFuk'), ('슈퍼트레이더', 'https://www.youtube.com/watch?v=sTSvaQ9336M'), ('손절봇', 'https://www.youtube.com/watch?v=9mhbF8oM8Z8'), ('쉽알남', 'https://www.youtube.com/watch?v=-Tp2fhvVVGM'), ('상승효과TV', 'https://www.youtube.com/watch?v=tcU5XihZAUk'), ('부자회사원 · 공돌', 'https://www.youtube.com/watch?v=HNSltde3ULA'), ('로스 카메론 4규칙', 'https://www.youtube.com/watch?v=cW11yJS6Jik'), ('테스타 4규칙', 'https://www.youtube.com/watch?v=O5ua2wyE4hc')],
     "rules": ['한 번 손실은 계좌의 1~2% 이하, 한 종목은 계좌의 10~20% — 손절가는 사기 전에 먼저 적고, 닿으면 고민 없이 나온다', '목표까지 거리가 손절폭의 2배가 안 되면 들어가지 않는다. 승률 30%여도 손익비가 크면 이긴다 (로스 카메론·테스타)', '근거가 많이 겹치면 A급 → 크게, 적거나 역추세면 C급 → 작게 (파비오). 처음엔 가볍게, 맞으면 늘리고 잃은 뒤엔 키우지 않는다', '하루(직장인은 한 주) 손실 한도를 숫자로 정하고, 크게 잃으면 크기를 절반 이하로. 물타기·대출·신용 금지', '현금도 종목: 항상 일부를 남기고 시장이 환호할수록 늘린다', '종목 유형별로 다르게: 단타형은 손익비 1:1~1.5로 짧게·승률 위주, 스윙형은 1:2 이상으로 길게. 장투형은 자동매매에서 빼고 직접 (41억 트레이더·스틴스)']},
    {"title": '③ 직장인 운영법',
     "videos": [('부자회사원 · 공돌 자동매매', 'https://www.youtube.com/watch?v=HNSltde3ULA'), ('부자회사원 · 제시모어', 'https://www.youtube.com/watch?v=ZYOHxksOAIw'), ('토스증권 API 반자동매매', 'https://www.youtube.com/watch?v=9TD9aFY2SP8'), ('잼블랙 · 자동매매 인터뷰', 'https://www.youtube.com/watch?v=_aQCszVAKDM'), ('5분봉 노이즈밴드 논문 (Beat the Market)', 'https://www.youtube.com/watch?v=bz31eagkyhg'), ('파이낸서 · 직장인 3명', 'https://www.youtube.com/watch?v=msekByu2v8c'), ('주식투자훈련소', 'https://www.youtube.com/watch?v=8mq5Djb2OIg'), ('주식다마고치', 'https://www.youtube.com/watch?v=td5nV9hYqaM')],
     "rules": ['판단은 종가로, 주문은 예약으로: 퇴근 후 종목 정리 → 밤에 자동감시 매수·손절·익절 설정 → 낮에는 체결만 확인', '반자동이 맞다: 스캔·주문·손절은 프로그램, 종목 승인만 사람 — 뇌동매매가 줄어든다 (tossbot이 이 방식)', '종가 매수가 필요하면 15시 이후 또는 대체거래소(NXT) 18~20시, 미장은 정규장에서만', '1분봉·호가창 단타는 직장인에게 맞지 않는다 — 원리만 가져오고, 절친 종목(잘 아는 우량주 1~2개)을 눌릴 때 반복 매매']},
    {"title": '④ 원칙을 지키는 법',
     "videos": [('상승효과TV', 'https://www.youtube.com/watch?v=tcU5XihZAUk'), ('머니벌크업', 'https://www.youtube.com/watch?v=XoekvY4tk10'), ('김진리', 'https://www.youtube.com/watch?v=5vcyOyCtaVE'), ('부자회사원 · 유목민 3부', 'https://www.youtube.com/watch?v=w47WBHDe8nA'), ('테스타 4규칙', 'https://www.youtube.com/watch?v=O5ua2wyE4hc'), ('개인 자동매매 실전 5호', 'https://www.youtube.com/watch?v=MMk7JTbJdE4'), ('해외선물 시그널 홍보 (반면교사)', 'https://www.youtube.com/watch?v=fJz8UI6mNPw'), ("'로스 카메론 지표' 홍보 (반면교사)", 'https://www.youtube.com/watch?v=UNIKnjVt8rY')],
     "rules": ['매매법은 익숙한 1~2개만, 조건이 나오면 들어가고 안 나오면 아무것도 안 한다. 놓친 매매는 손실이 아니다', '매일 기록한다(이 사이트의 추천 기록·백테스트). 규칙을 어긴 다음 날은 보기만 한다 (테스타)', '새 방법은 백테스트 → 모의 → 자금의 1% 실전 → 검증 후 증액 (공돌·잼블랙)', "광고 숫자를 믿지 않는다: 며칠짜리 승률, 최고점까지 계산한 수익, '84만원→145억', 익절이 손절보다 작은 구조. 백테스트는 수수료·슬리피지를 넣고 다시 — 첫 5분봉 논문 전략(+675%)도 국내 수수료면 −99.9%", '살 때는 나눠서 신중하게, 팔 때는 과감하게 — 감정 대신 미리 정한 기준으로']},
    {"title": '⑤ 익절 규칙',
     "videos": [('제이 트레이더 · 파비오', 'https://www.youtube.com/watch?v=BHYta_mQFuk'), ('쉽알남', 'https://www.youtube.com/watch?v=-Tp2fhvVVGM'), ('손절봇 · 쿨라매기', 'https://www.youtube.com/watch?v=9mhbF8oM8Z8'), ('타일러 · 피봇 이평', 'https://www.youtube.com/watch?v=asCn74ELEY8'), ('라잔 · CCI 100', 'https://www.youtube.com/watch?v=NW6lfCY6TLo'), ('마르코 · 일목 구름', 'https://www.youtube.com/watch?v=6LXCWdxWfvU'), ('마크 어셀 · MFI + 볼린저', 'https://www.youtube.com/watch?v=M9d6MloylOQ'), ('베른트 · 선행 MACD', 'https://www.youtube.com/watch?v=d_W2n_BURqY'), ('패트릭 닐 · 박스 3종', 'https://www.youtube.com/watch?v=gphyN2eGnNI'), ('부자회사원 · 공돌 자동매매', 'https://www.youtube.com/watch?v=HNSltde3ULA')],
     "rules": ['사기 전에 손절가와 1차 목표가(다음 저항)를 같이 적는다. 목표가 손절폭의 2배(돌파는 3배)가 안 되면 사지 않는다', '1차 익절: +2R 또는 첫 저항에서 절반 → 남은 절반 손절을 본전으로. +1R만 와도 손절은 본전으로 올린다', '나머지는 매매법마다 정한 선 하나가 깨질 때까지: 단기 5·8·10일선 / 중기 20일선 / 장기 100일선·구름. 강하면(3주 +20%, 지표 극단) 서두르지 않는다', '역추세·과매도 반등은 짧게(5일선 회복·중심선), 박스 밖 갭 상승은 시가 익절', '익절도 예약 주문(OCO)으로 걸고 장중 시세에 반응하지 않는다. 판 뒤 같은 조건이 또 나오면 다시 들어가면 된다']},
]

# ── 9차 정리: 원칙 10줄 (직장인 기준) ──
_V = [v for P in PRINCIPLES for v in P["videos"]] + [("주식 비급 · 시장 스위치", YT + "uQe4OJGu6-8"),
     ("41억 트레이더 · 단타/스윙 시스템", YT + "mENeWpnsqK8"), ("스틴스 · 포지션 크기", YT + "BFEYKTV36hg"),
     ("첫 5분봉 논문 검증 (수수료)", YT + "Mlebn-n5T6w")]
_seen = set()
_V = [v for v in _V if not (v[1] in _seen or _seen.add(v[1]))]
PRINCIPLES = [
    {"title": "① 시장과 돈의 흐름", "videos": _V[:12],
     "rules": ["시장이 방어 단계(지수가 60일선 아래)면 사지 않는다 — 과매도 반등만 작게. 현금도 종목이다",
               "돈이 몰리는 섹터(강도 상위 30%)의 이미 강한 종목(상대강도 상위·거래대금 급증·외국인·기관 순매수)만 산다. 싸 보이는 종목은 사지 않는다"]},
    {"title": "② 매매와 위험", "videos": _V[12:26],
     "rules": ["사기 전에 손절가와 1차 목표를 적는다. 목표가 손절폭의 2배(단타형 1.5배)가 안 되면 사지 않는다",
               "한 번 손실은 계좌의 1%, 수량은 '잃을 돈 ÷ 손절폭'으로 정한다",
               "판단은 종가로, 주문은 예약으로. 낮에는 체결만 확인한다",
               "+1R이면 손절을 본전으로, +2R이면 절반 익절, 나머지는 추세선 하나가 깨질 때까지",
               "물타기 · 추격(돌파가 +5% 위) · 상한가 따라잡기는 하지 않는다",
               "하루 손실 2%면 그날은 끝. 규칙을 어긴 다음 날은 보기만 한다"]},
    {"title": "③ 검증과 기록", "videos": _V[26:],
     "rules": ["새 방법은 수수료를 넣은 백테스트 → 모의 → 소액 실전 순서로만 쓴다",
               "광고 숫자는 믿지 않는다. 매일 기록하고, 놓친 매매는 손실이 아니다"]},
]

