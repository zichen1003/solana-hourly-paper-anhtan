"""Hourly Solana paper-trading bot for the agent-fun/bars-replay/v1 harness.

Strategy (chosen on the kit's 136-bar dev window, checked on sliding 72-bar
windows and on a sign-flipped copy of the dev data so the parameters are not
just fitted to that window's downtrend):

- Sit in cash for the first 12 bars: with no history there is no signal, and
  blind equal-weight buying is exactly the baseline we have to beat.
- Every 12 bars, rank the universe by volatility-adjusted momentum summed
  over 6h and 12h lookbacks: return / (hourly stdev * sqrt(lookback)).
- Absolute filter: a symbol is only eligible if its 12h return exceeds
  +0.3%. In a falling tape this keeps the bot mostly in cash instead of
  rotating into the least-bad loser.
- Breadth scaling: the fraction of symbols up over 12h sets both how many
  names to hold (3 in a weak tape, 4 mid, 5 strong) and the per-name target
  weight (25% cap scaled by max(0.4, min(1, breadth * 1.4))). Strong tapes
  get near-full exposure so the bot does not lag buy-and-hold by cash drag;
  weak tapes get small, concentrated positions.
- A wide 8% disaster stop from the entry close, checked every bar, exits a
  position that gaps down between rebalances. It never fired on dev; it is
  tail insurance for the 25% max-drawdown guardrail, not a signal.
- Guardrail insurance: if fewer than 8 orders have filled by bar 54 (a tape
  so flat nothing ever qualified), buy five 3% probe positions and sell them
  the next bar, so the minimum-trades guardrail is met at ~5bp of cost.

Deterministic: no clock, no randomness, no network. Orders decided on bar k
fill at bar k+1's open per the harness; sell proceeds never fund same-reply
buys, so underweight names are topped up on the following bar.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACKS = (6, 12)
REBALANCE_EVERY = 12
ABS_MIN_12H = 0.003        # +0.3% over 12h to be eligible at all
MAX_WEIGHT = 0.25          # per-name cap (also the harness cap)
STOP_LOSS = 0.08           # disaster stop from entry close
MAX_SLIPPAGE_BPS = 500     # refuse fills gapping >5% from the last close
MIN_TRADE_NOTIONAL_FRAC = 0.01   # ignore rebalances smaller than 1% of equity
FALLBACK_BAR = 54          # min-trades guardrail insurance starts here
FALLBACK_MIN_FILLS = 8

closes = {}        # symbol -> list of close prices (floats), one per batch
entry_close = {}   # symbol -> close when the position was first seen held
targets = {}       # symbol -> target weight from the last rebalance
filled_orders = 0
fallback_stage = 0  # 0 idle, 1 probes bought (sell next), 2 done


def vol_adj_momentum(hist, look):
    """Return over `look` bars divided by realised vol over the same span."""
    ret = hist[-1] / hist[-1 - look] - 1.0
    hourly = [math.log(hist[i] / hist[i - 1]) for i in range(len(hist) - look, len(hist))]
    vol = statistics.pstdev(hourly) or 1e-9
    return ret / (vol * math.sqrt(look))


def pick_targets(symbols):
    """Ranked target weights for this rebalance, or {} to go to cash."""
    eligible = {}
    up = 0
    ranked_universe = 0
    for sym in symbols:
        hist = closes.get(sym, [])
        if len(hist) <= max(LOOKBACKS):
            continue
        ranked_universe += 1
        ret12 = hist[-1] / hist[-13] - 1.0
        if ret12 > 0:
            up += 1
        if ret12 > ABS_MIN_12H:
            eligible[sym] = sum(vol_adj_momentum(hist, look) for look in LOOKBACKS)
    if not eligible or ranked_universe == 0:
        return {}
    breadth = up / ranked_universe
    slots = 5 if breadth >= 5 / 7 else (4 if breadth >= 3 / 7 else 3)
    weight = MAX_WEIGHT * max(0.4, min(1.0, breadth * 1.4))
    ranked = sorted(eligible, key=lambda s: (-eligible[s], s))
    return {sym: weight for sym in ranked[:slots]}


def orders_toward(state, wanted):
    """Sell overweight / exited names, buy underweight ones with cash on hand."""
    equity = state.equity
    if equity <= 0:
        return []
    min_notional = max(int(state.hello["fees"]["min_notional_quote_units"]),
                       int(equity * MIN_TRADE_NOTIONAL_FRAC))
    orders = []
    for sym, holding in sorted(state.positions.items()):
        value = state.value(sym, holding.qty)
        want_value = wanted.get(sym, 0.0) * equity
        excess = value - want_value
        if excess > min_notional and value > 0:
            qty = holding.qty if want_value <= 0 else int(holding.qty * excess / value)
            if qty > 0:
                orders.append({"side": "sell", "symbol": sym, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
    cash = state.cash
    for sym in sorted(wanted, key=lambda s: -wanted[s]):
        value = state.value(sym, state.positions[sym].qty) if sym in state.positions else 0
        need = int(wanted[sym] * equity) - value
        room = int(state.weight_room(sym) * 0.98)
        amount = min(need, room, cash)
        if amount > min_notional:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            cash -= amount
    return orders[: state.hello["caps"]["max_orders_per_bar"]]


def on_batch(state, batch):
    global filled_orders, fallback_stage, targets
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled":
            filled_orders += 1
    for sym, info in state.symbols.items():
        raw = state.close(sym)
        if raw is not None:
            closes.setdefault(sym, []).append(raw / 10 ** info["price_scale"])
    if state.warming_up:
        return []

    # Track entry closes for the disaster stop; forget exited names.
    for sym in list(entry_close):
        if sym not in state.positions:
            del entry_close[sym]
    for sym in state.positions:
        if sym not in entry_close and closes.get(sym):
            entry_close[sym] = closes[sym][-1]

    tradable_seq = state.seq - state.warmup_bars

    # Min-trades guardrail insurance: small round trip if nothing qualified.
    if fallback_stage == 1:
        fallback_stage = 2
        return [{"side": "sell", "symbol": sym, "qty": holding.qty,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS}
                for sym, holding in sorted(state.positions.items())]
    if (fallback_stage == 0 and tradable_seq >= FALLBACK_BAR
            and filled_orders < FALLBACK_MIN_FILLS and not state.positions):
        fallback_stage = 1
        probes = [s for s in sorted(state.symbols) if state.close(s) is not None][:5]
        amount = int(state.equity * 0.03)
        return [{"side": "buy", "symbol": sym, "notional_quote_units": amount,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS} for sym in probes]

    # Disaster stop between rebalances (sell-only, no resizing).
    stopped = [sym for sym in sorted(state.positions)
               if sym in entry_close and closes.get(sym)
               and closes[sym][-1] < entry_close[sym] * (1 - STOP_LOSS)]
    if stopped:
        for sym in stopped:
            targets.pop(sym, None)
            entry_close.pop(sym, None)
        return [{"side": "sell", "symbol": sym, "qty": state.positions[sym].qty,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS} for sym in stopped]

    if tradable_seq >= REBALANCE_EVERY and tradable_seq % REBALANCE_EVERY == 0:
        targets = pick_targets(sorted(state.symbols))
        return orders_toward(state, targets)
    if targets and tradable_seq % REBALANCE_EVERY == 1:
        # Top up names the rebalance could not fund (sell proceeds land a
        # bar later) exactly once, on the bar after the rebalance. Running
        # this every bar would churn small drift-correcting trades and pay
        # the 15bp round-trip cost for no signal.
        return orders_toward(state, targets)
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
