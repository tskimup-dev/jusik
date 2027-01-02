"""친구 종목: 지난 120거래일 동안 시장 전체 움직임을 뺀 등락률이 가장 비슷했던 종목들 (시험 improve_lab·combine_lab 과 같은 식)

네이버 업종 이름은 실제로 함께 움직이는 무리와 다를 때가 많아서, '같이 오르는 종목 수'를 셀 때 업종 대신 씀.
오늘 값은 쓰지 않음(어제까지의 움직임으로만 묶음)."""
import numpy as np

WIN, TOP, NEAR, MINVAL = 120, 15, .3, 1e9


def piece(bars):
    """종목마다 남겨 둘 것: 날짜별 종가와 어제까지의 20일 평균 거래대금"""
    b = bars[-(WIN + 12):]
    past = bars[-21:-1]
    return {"c": {str(x["d"]): x["c"] for x in b if x["v"] > 0}, "v20": sum(x["c"] * x["v"] for x in past) / max(1, len(past))}


def table(pieces, day):
    """{코드: [친구 종목 코드, 비슷한 순서]} · day(오늘)보다 앞선 120거래일만 씀"""
    cnt = {}
    for p in pieces.values():
        for d in p["c"]:
            cnt[d] = cnt.get(d, 0) + 1
    if not cnt:
        return {}
    lim = max(cnt.values()) * .3
    D = sorted(d for d, n in cnt.items() if n >= lim and d < str(day))[-(WIN + 1):]
    if len(D) < 61:
        return {}
    codes = sorted(pieces)
    C = np.array([[pieces[k]["c"].get(d, np.nan) for d in D] for k in codes], float)
    with np.errstate(all="ignore"):
        R = np.nan_to_num(np.clip(C[:, 1:] / C[:, :-1] - 1, -.3, .3))
    R -= R.mean(0, keepdims=True)
    live = np.array([i for i, k in enumerate(codes) if pieces[k]["v20"] >= MINVAL], int)
    if len(live) < 3:
        return {}
    x = R[live]
    x = (x - x.mean(1, keepdims=True)) / (x.std(1, keepdims=True) + 1e-9)
    S = (x @ x.T) / x.shape[1]
    np.fill_diagonal(S, -1)
    out = {}
    for a, i in enumerate(live):
        best = [b for b in np.argsort(-S[a])[:TOP] if S[a, b] >= NEAR]
        if best:
            out[codes[i]] = [codes[live[b]] for b in best]
    return out


def count(table_, act):
    """{코드: 함께 오른 수(자기 포함)} · act = 오늘 거래대금 100위 안이면서 5% 넘게 오른 종목 모음"""
    act = set(act)
    return {k: sum(x in act for x in v) + (k in act) for k, v in table_.items()}
