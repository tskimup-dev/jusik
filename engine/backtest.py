"""가격 데이터만으로 전략 규칙 검증. 신호 다음날 시가 진입, R 단위(1R = 진입가-최초손절가)로 기록."""
from ind import regime


def run(B, strat, cost_pct=0.25, start=210):
    bars, n = B["bars"], len(B["bars"])
    trades, i = [], max(start, 60)
    while i < n - 1:
        sig = strat.entry(B, i)
        if not sig:
            i += 1
            continue
        close = sig.get("close", strat.entry_close)
        entry = B["c"][i] if close else bars[i + 1]["o"]
        fill_open = True
        if sig.get("limit"):  # 다음 날 지정가: 저가가 닿아야 체결, 시가가 더 낮으면 시가
            nb, lim = bars[i + 1], sig["limit"]
            if sig.get("gapskip") is not None and nb["o"] <= B["c"][i] * (1 - sig["gapskip"]):
                i += 1
                continue
            if nb["l"] > lim:
                i += 1
                continue
            entry, fill_open, close = min(nb["o"], lim), nb["o"] <= lim, False
        if sig.get("buy_k"):  # 변동성 돌파: 다음 날 시가 + K를 뚫어야 체결
            entry = bars[i + 1]["o"] + sig["buy_k"]
            if bars[i + 1]["h"] < entry:
                i += 1
                continue
            sig = {**sig, "stop": entry - sig["buy_k"]}
        if entry <= sig["stop"]:
            i += 1
            continue
        r0 = entry - sig["stop"]
        tgt = sig["target"]
        if tgt is not None:  # 목표가는 신호일 종가 기준 손익비를 실제 진입가에 다시 적용
            rr = (tgt - B["c"][i]) / (B["c"][i] - sig["stop"]) if B["c"][i] > sig["stop"] else 1.5
            tgt = entry + rr * r0
        tr = {"entry": entry, "stop": sig["stop"], "target": tgt, "r0": r0, "in_idx": i if close else i + 1, "parts": [], "half_px": sig.get("half_px"), "sub": sig.get("sub"),
              "exit5": sig.get("exit5", False), "t2": sig.get("target2"), "fill_open": fill_open}
        reg = regime(B, i)
        above200 = B["sma200"][i] is not None and B["c"][i] > B["sma200"][i]
        out = None
        for j in range(i + 1, n):
            out = strat.update(B, j, tr)
            if out:
                break
        if not out:
            j, out = n - 1, (bars[-1]["c"], "보유중")
        rest = 1 - sum(f for f, _ in tr["parts"])
        pnl = sum(f * (p - entry) for f, p in tr["parts"]) + rest * (out[0] - entry)
        R = (pnl - entry * cost_pct / 100) / r0
        trades.append({"in": bars[i + 1]["d"], "out": bars[j]["d"], "entry": round(entry, 4),
                       "exit": round(out[0], 4), "why": out[1], "R": round(R, 2), "days": j - i - 1,
                       "regime": reg, "above200": above200, "sig_d": bars[i]["d"], "sub": tr.get("sub"),
                       "risk": round(r0 / entry * 100, 2),
                       "ret": round((pnl / entry - cost_pct / 100) * 100, 2)})
        i = j + 1
    return trades


def stats(trs):
    if not trs:
        return {"n": 0}
    rs = [t["R"] for t in trs]
    win = [r for r in rs if r > 0]
    loss = [r for r in rs if r <= 0]
    eq = peak = mdd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        mdd = min(mdd, eq - peak)
    return {"n": len(rs), "win": round(len(win) / len(rs) * 100), "avgR": round(sum(rs) / len(rs), 2),
            "sumR": round(sum(rs), 1), "pf": round(sum(win) / abs(sum(loss)), 2) if loss and sum(loss) else None,
            "mdd": round(mdd, 1), "days": round(sum(t["days"] for t in trs) / len(trs)),
            "best": max(rs), "worst": min(rs)}
