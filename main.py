"""Cross-sectional momentum rotation for agent-fun/bars-replay/v1.

Reads hello/batch messages via vendor/makefun_bars.py; each batch carries
one hourly bar per symbol (when present) and the account; returned orders
fill at the next bar open. Deterministic: no clock, env or randomness.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

USDC = 1_000_000
MIN_ORDER = 50 * USDC          # skip dust; fee/impact would eat it
MAX_WEIGHT = 0.24              # under the 2500bps cap, headroom for drift
MAX_INVESTED = 0.90
REBALANCE_EVERY = 6
MIN_HISTORY = 13
TOP_N = 3
SLIPPAGE_BPS = 150
MAX_IMPACT_BPS = 80

closes = {}        # symbol -> [close ints, oldest first]
entry_ref = {}     # symbol -> close int when the buy was decided
bar_count = 0
last_rebalance = -10**9
orders_sent = 0
tradable_bars = 0
peak_equity = 0
cooldown_until = -1


def ema(values, span):
    if not values:
        return None
    k = 2.0 / (span + 1)
    out = float(values[0])
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def score(hist, min_mom=0.004):
    """Weighted 6/12/24h momentum penalised by hourly log-return vol."""
    if len(hist) < MIN_HISTORY or hist[-1] <= 0:
        return None
    mom, wsum = 0.0, 0.0
    for span, w in ((6, 0.5), (12, 0.3), (24, 0.2)):
        if len(hist) > span and hist[-1 - span] > 0:
            mom += w * (hist[-1] / hist[-1 - span] - 1.0)
            wsum += w
    if wsum == 0:
        return None
    mom /= wsum
    rets = [math.log(hist[i] / hist[i - 1]) for i in range(max(1, len(hist) - 24), len(hist))
            if hist[i] > 0 and hist[i - 1] > 0]
    if len(rets) >= 3:
        mean = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
    else:
        vol = 0.02
    vol = max(vol, 0.002)
    trend = ema(hist[-24:], 12)
    if trend is None or hist[-1] <= trend:
        return None                      # trend filter: above 12h EMA only
    if mom <= min_mom:      # must clear roughly round-trip fees+slippage
        return None
    return mom / (1.0 + 8.0 * vol), vol


def sell_order(state, symbol):
    held = state.positions.get(symbol)
    if not held or held.qty <= 0:
        return None
    if state.value(symbol, held.qty) < USDC:   # below min notional
        return None
    return {"side": "sell", "symbol": symbol, "qty": held.qty,
            "max_slippage_bps": SLIPPAGE_BPS}


def on_batch(state, batch):
    global bar_count, last_rebalance, orders_sent, peak_equity, cooldown_until, tradable_bars
    try:
        for bar in batch.get("bars") or []:
            try:
                sym, c = bar["symbol"], int(bar["c"])
            except Exception:
                continue
            if c > 0:
                closes.setdefault(sym, []).append(c)
                closes[sym] = closes[sym][-72:]
        bar_count += 1
        if state.warming_up:
            return []
        tradable_bars += 1
        peak_equity = max(peak_equity, state.equity)
        orders = []

        # Drawdown guard: cut everything if equity is 12% off its peak.
        if peak_equity > 0 and state.equity < 0.88 * peak_equity and state.positions:
            for sym in sorted(state.positions):
                o = sell_order(state, sym)
                if o:
                    orders.append(o)
                    entry_ref.pop(sym, None)
            cooldown_until = bar_count + REBALANCE_EVERY
            peak_equity = state.equity
            orders_sent += len(orders)
            return orders[:16]

        # Per-bar exits between rebalances.
        exited = set()
        for sym in sorted(state.positions):
            hist = closes.get(sym) or []
            if len(hist) < 2:
                continue
            ref = entry_ref.setdefault(sym, hist[-1])
            trend = ema(hist[-24:], 12)
            if hist[-1] < 0.92 * ref or (trend and hist[-1] < 0.98 * trend):
                o = sell_order(state, sym)
                if o:
                    orders.append(o)
                    exited.add(sym)
                    entry_ref.pop(sym, None)

        ready = any(len(h) >= MIN_HISTORY for h in closes.values())
        due = bar_count - last_rebalance >= REBALANCE_EVERY
        if not ready or not due or bar_count < cooldown_until:
            orders_sent += len(orders)
            return orders[:16]
        last_rebalance = bar_count

        # Late-window guardrail: if fewer than 8 trades look likely, relax
        # the momentum gate so rotation still happens (min-trades rule).
        min_mom = 0.0 if (tradable_bars >= 54 and orders_sent < 8) else 0.004
        ranked = []
        for sym in sorted(closes):
            s = score(closes[sym], min_mom)
            if s:
                ranked.append((s[0], sym, s[1]))
        ranked.sort(reverse=True)
        # Hysteresis: an incumbent that is still eligible stays, even if a
        # challenger scores slightly higher -- avoids paying fees to churn.
        by_sym = {sym: (sc, vol) for sc, sym, vol in ranked}
        picks = [(by_sym[sym][0], sym, by_sym[sym][1])
                 for sym in sorted(state.positions) if sym in by_sym][:TOP_N]
        for sc, sym, vol in ranked:
            if len(picks) >= TOP_N:
                break
            if sym not in {x[1] for x in picks}:
                picks.append((sc, sym, vol))
        pick_syms = {sym for _, sym, _ in picks}

        # Sell holdings that fell out of the top set (proceeds land next bar,
        # so they cannot fund this bar's buys -- sizing below uses cash only).
        for sym in sorted(state.positions):
            if sym not in pick_syms and sym not in exited:
                o = sell_order(state, sym)
                if o:
                    orders.append(o)
                    entry_ref.pop(sym, None)

        if picks:
            raw = {sym: max(sc, 1e-9) / max(vol, 0.002) for sc, sym, vol in picks}
            total_raw = sum(raw.values())
            cash = state.cash
            for _, sym, _ in picks:
                if sym in exited:
                    continue
                weight = min(MAX_WEIGHT, MAX_INVESTED * raw[sym] / total_raw)
                target = int(state.equity * weight)
                held = state.positions.get(sym)
                current = state.value(sym, held.qty) if held else 0
                want = target - current
                if want < (250 * USDC if current else MIN_ORDER):
                    continue
                spend = min(want, int(cash * 0.98), state.weight_room(sym))
                if spend < MIN_ORDER:
                    continue
                try:
                    impact = state.impact_bps(sym, spend)
                except Exception:
                    impact = None
                if impact is not None and impact > MAX_IMPACT_BPS:
                    spend = spend * MAX_IMPACT_BPS // max(impact, 1)
                    if spend < MIN_ORDER:
                        continue
                orders.append({"side": "buy", "symbol": sym,
                               "notional_quote_units": spend,
                               "max_slippage_bps": SLIPPAGE_BPS})
                cash -= spend
                if not current and closes.get(sym):
                    entry_ref[sym] = closes[sym][-1]  # top-ups keep the old stop
        orders_sent += len(orders)
        return orders[:16]
    except Exception:
        return []          # never crash the replay on malformed data


if __name__ == "__main__":
    makefun_bars.run(on_batch)
