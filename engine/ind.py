"""지표 계산 (pandas 없이 리스트로 처리)"""


def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def atr(bars, n=20):
    tr = [bars[0]["h"] - bars[0]["l"]]
    for i in range(1, len(bars)):
        h, l, pc = bars[i]["h"], bars[i]["l"], bars[i - 1]["c"]
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sma(tr, n)


def prior_max(x, n):
    """i 시점 직전 n개(오늘 제외)의 최댓값"""
    return [max(x[i - n:i]) if i >= n else None for i in range(len(x))]


def prior_min(x, n):
    return [min(x[i - n:i]) if i >= n else None for i in range(len(x))]


def adr_pct(bars, n=20):
    """평균 일중 변동폭 % (쿨라매기 ADR)"""
    r = [(b["h"] / b["l"] - 1) * 100 if b["l"] > 0 else 0 for b in bars]
    return sma(r, n)


def ema(x, n):
    out, k, e = [None] * len(x), 2 / (n + 1), None
    for i, v in enumerate(x):
        e = v if e is None else e + k * (v - e)
        if i >= n - 1:
            out[i] = e
    return out


def mfi(bars, n=14):
    """머니플로우 인덱스: 거래량을 반영한 RSI"""
    tp = [(b["h"] + b["l"] + b["c"]) / 3 for b in bars]
    out = [None] * len(bars)
    for i in range(n, len(bars)):
        pos = neg = 0.0
        for k in range(i - n + 1, i + 1):
            f = tp[k] * bars[k]["v"]
            if tp[k] > tp[k - 1]:
                pos += f
            elif tp[k] < tp[k - 1]:
                neg += f
        out[i] = 100.0 if neg == 0 else 100 - 100 / (1 + pos / neg)
    return out


def wma(x, n):
    out = [None] * len(x)
    w = n * (n + 1) / 2
    for i in range(n - 1, len(x)):
        seg = x[i - n + 1:i + 1]
        if any(v is None for v in seg):
            continue
        out[i] = sum(v * (k + 1) for k, v in enumerate(seg)) / w
    return out


def hma(x, n):
    """헐 이동평균: 가격 변화에 빠르게 반응 (타일러 청산용)"""
    a, b = wma(x, n // 2), wma(x, n)
    d = [None if p is None or q is None else 2 * p - q for p, q in zip(a, b)]
    return wma(d, max(2, int(n ** 0.5)))


def rsi(c, n=14):
    """와일더 RSI"""
    out = [None] * len(c)
    if len(c) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g, l = g / n, l / n
    out[n] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return out


def cci(bars, n=100):
    tp = [(b["h"] + b["l"] + b["c"]) / 3 for b in bars]
    out = [None] * len(bars)
    for i in range(n - 1, len(bars)):
        seg = tp[i - n + 1:i + 1]
        m = sum(seg) / n
        md = sum(abs(v - m) for v in seg) / n
        out[i] = 0.0 if md == 0 else (tp[i] - m) / (0.015 * md)
    return out


def ichimoku_cloud(bars):
    """일목 구름 (선행스팬1·2를 26봉 앞으로) → i 시점 구름 상단·하단·초록 여부"""
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    mid = lambda i, n: (max(h[i - n + 1:i + 1]) + min(l[i - n + 1:i + 1])) / 2 if i >= n - 1 else None  # noqa: E731
    top, bot, green = [None] * len(bars), [None] * len(bars), [None] * len(bars)
    for i in range(len(bars)):
        j = i - 26
        if j < 51:
            continue
        a = (mid(j, 9) + mid(j, 26)) / 2
        b = mid(j, 52)
        top[i], bot[i], green[i] = max(a, b), min(a, b), a > b
    return top, bot, green


def stdev(x, n):
    out = [None] * len(x)
    for i in range(n - 1, len(x)):
        w = x[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = (sum((v - m) ** 2 for v in w) / n) ** 0.5
    return out


def prepare(bars):
    c = [b["c"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    v = [b["v"] for b in bars]
    sd = stdev(c, 20)
    m20 = sma(c, 20)
    bbu = [None if m is None else m + 2 * d for m, d in zip(m20, sd)]
    bbl = [None if m is None else m - 2 * d for m, d in zip(m20, sd)]
    bw = [None if m in (None, 0) else (u - lo) / m for m, u, lo in zip(m20, bbu, bbl)]
    e12, e26 = ema(c, 12), ema(c, 26)
    macd = [None if a is None or b is None else a - b for a, b in zip(e12, e26)]
    sig = ema([m for m in macd if m is not None], 9)
    macds = [None] * (len(macd) - len(sig)) + sig
    ct, cb, cg = ichimoku_cloud(bars)
    return {
        "bars": bars, "c": c, "h": h, "l": l, "v": v,
        "bbu": bbu, "bbl": bbl, "bw": bw, "sma40": sma(c, 40), "vol50": sma(v, 50),
        "sma5": sma(c, 5), "sma10": sma(c, 10), "sma20": sma(c, 20), "sma50": sma(c, 50),
        "sma60": sma(c, 60), "sma120": sma(c, 120), "sma200": sma(c, 200), "ema20": ema(c, 20),
        "mfi": mfi(bars), "vo": [None if a is None or b in (None, 0) else (a - b) / b * 100 for a, b in zip(ema(v, 5), ema(v, 10))],
        "atr20": atr(bars, 20), "adr20": adr_pct(bars, 20), "vol20": sma(v, 20),
        "hh20": prior_max(h, 20), "hh55": prior_max(h, 55),
        "ll10": prior_min(l, 10), "ll20": prior_min(l, 20),
        "sma100": sma(c, 100), "sma150": sma(c, 150), "ema10": ema(c, 10), "ema30": ema(c, 30), "ema50": ema(c, 50),
        "hma30": hma(c, 30), "rsi14": rsi(c, 14), "rsi2": rsi(c, 2), "cci100": cci(bars, 100),
        "macd": macd, "macds": macds, "cloud_top": ct, "cloud_bot": cb, "cloud_green": cg,
    }


def pivots(B, end, k=2, lookback=80):
    """프랙탈 꼭짓점 [(idx, price, 'H'|'L')], end 이전에 확정된 것만"""
    h, l = B["h"], B["l"]
    out = []
    for i in range(max(k, end - lookback), end - k):
        if h[i] == max(h[i - k:i + k + 1]):
            out.append((i, h[i], "H"))
        if l[i] == min(l[i - k:i + k + 1]):
            out.append((i, l[i], "L"))
    return out


def regime(B, i):
    """돈타쿠식 장세: 꼭짓점 고점·저점이 높아지면 상승, 지지가 깨지며 낮아지면 하락"""
    pv = pivots(B, i + 1)
    hs = [p[1] for p in pv if p[2] == "H"][-2:]
    ls = [p[1] for p in pv if p[2] == "L"][-2:]
    c = B["c"][i]
    if len(hs) < 2 or len(ls) < 2:
        return "횡보"
    if (hs[1] > hs[0] and ls[1] > ls[0]) or (ls[1] > ls[0] and c > hs[1]):
        return "상승"
    if (hs[1] < hs[0] and ls[1] < ls[0]) or (hs[1] < hs[0] and c < ls[1]):
        return "하락"
    return "횡보"


def volume_profile(B, i, days=60, bins=24):
    """일봉 거래량을 고가~저가에 고르게 나눈 근사 볼륨 프로파일 → POC / 가치구간"""
    s = max(0, i + 1 - days)
    hi, lo = max(B["h"][s:i + 1]), min(B["l"][s:i + 1])
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    vol = [0.0] * bins
    for j in range(s, i + 1):
        a = int((B["l"][j] - lo) / step)
        z = min(bins - 1, int((B["h"][j] - lo) / step))
        for k in range(a, z + 1):
            vol[k] += B["v"][j] / (z - a + 1)
    p = max(range(bins), key=lambda k: vol[k])
    tot, acc, a, z = sum(vol), vol[p], p, p
    while acc < tot * 0.7 and (a > 0 or z < bins - 1):
        up = vol[z + 1] if z < bins - 1 else -1
        dn = vol[a - 1] if a > 0 else -1
        if up >= dn:
            z += 1
            acc += up
        else:
            a -= 1
            acc += dn
    return {"poc": lo + step * (p + 0.5), "vah": lo + step * (z + 1), "val": lo + step * a}


def find_box(B, i, lookback=30):
    """패트릭 박스: 오늘(i) 이전 구간에서 상·하단 꼭짓점이 합쳐 3개 이상 닿은 박스권"""
    s = max(0, i - lookback)
    if i - s < 10:
        return None
    top, bot = max(B["h"][s:i]), min(B["l"][s:i])
    hgt = top - bot
    if bot <= 0 or not (0.04 <= hgt / bot <= 0.35):
        return None
    tol = hgt * 0.15
    pv = [p for p in pivots(B, i, lookback=lookback + 5) if p[0] >= s]
    tt = sum(1 for p in pv if p[2] == "H" and p[1] >= top - tol)
    bt = sum(1 for p in pv if p[2] == "L" and p[1] <= bot + tol)
    if tt >= 1 and bt >= 1 and tt + bt >= 3:
        return {"top": top, "bot": bot, "touches": tt + bt, "start": s}
    return None
