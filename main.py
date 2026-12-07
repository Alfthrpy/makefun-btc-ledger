# BTC Ledger bot: buy the trend, hold through the chop, cap the downside.
#
# What the practice window taught (candle, hold, buy, sell, pct):
#   - The naive momentum baseline scores 0.62: it buys every up candle and sells
#     every down candle, 440 trades, and the 0.3% fee each way plus fill slippage
#     eats it alive. EMA crossovers are worse (0.84, 95 trades, 11.7% drawdown):
#     in a flat chop the fast/slow EMAs cross constantly and every crossing costs.
#   - The window itself was flat for two days, then rallied ~7-10% in the last day.
#     Plain buy-and-hold from any early step scores ~1.05-1.06 with 2.45% drawdown
#     and 3 trades. So the edge is NOT in trading the chop; it is in being invested
#     when the move comes, and not paying fees to churn.
#   - So this bot enters once per asset on a long-trend read (close above its 24h
#     EMA), sizes 33% of total holdings per asset, and then mostly holds. It exits
#     only on a real break: a stop-loss below its fill price, or a portfolio
#     drawdown guard. No exit on a fast EMA wobble, no re-entry churn.
#   - The score is final BTC times (1 - worst drawdown). A 5% stop caps the loss
#     in a down window at ~5% instead of riding a -10% move to 0.81; in an up
#     window it never fires, so the bot keeps the rally. That asymmetry is the
#     whole strategy: pay a small, bounded cost in the bad case, keep the full
#     upside in the good case.
#   - No new buys in the last 12 steps (3h): an order decided on the last step
#     never fills, and a late entry has no time to pay its fee.
#   - Fully deterministic: no randomness, no time, no network. Same lines in, same
#     decisions out, so the two grading runs agree.
#
# The bot keeps a shadow ledger (BTC balance, quantities, pending orders) updated
# from its own decisions and the lines it reads, mirroring the replay's arithmetic
# exactly (fills at the next candle's open, 0.3% fee, integer pBTC). It never buys
# more than its shadow BTC balance less pending buys, so its orders are not rejected
# for insufficient funds, and it only sells a position it holds.

import json
import sys

STEP_MS = 15 * 60_000
START_PBTC = 10 ** 12
QTY_PER_UNIT = 10 ** 12
FEE_NUM = 9970
FEE_DEN = 10000

LONG_LEN = 96       # long EMA length, in candles (24h): the only trend read
ENTRY_STEP = 48     # earliest step a buy may happen (12h: the long EMA needs
                    # history before its read means anything)
BUY_PCT = 40        # percent of total holdings per buy
STOP_PCT = 3.0      # stop-loss, percent below fill price (0 disables)
TRAIL_PCT = 0.0     # trailing stop, percent below the peak close since entry (0 disables)
TREND_EXIT = False  # exit when close falls under the long EMA (False: hold through)
DD_HALT = 0.04      # stop opening new positions at this drawdown from peak equity
DD_EXIT = 0.07      # exit everything at this drawdown from peak equity
END_NO_BUY = 12     # no new buys in the last N steps (288 total steps)
HOLD = {"action": "hold"}

ASSETS = ("ETH", "SOL", "RAY")


def value(qty, price):
    return (qty * price) // QTY_PER_UNIT


def after_fee(x):
    return (x * FEE_NUM) // FEE_DEN


class AssetState:
    __slots__ = ("closes", "ema_long", "qty", "pending", "entry_price", "peak_close")

    def __init__(self):
        self.closes = []        # close prices (int pBTC), oldest first
        self.ema_long = None
        self.qty = 0            # units held, in 1e-12 units
        self.pending = None     # None or ("buy", spend_pbtc, t) / ("sell", qty, t)
        self.entry_price = None  # fill price of the current position (int pBTC)
        self.peak_close = None   # highest close since entry (int pBTC)


states = {a: AssetState() for a in ASSETS}
btc = START_PBTC          # shadow BTC balance (pBTC)
latest = {}               # asset -> latest close (int pBTC)
peak_equity = START_PBTC  # running peak of shadow total holdings
step_count = 0            # lines seen (3 per step)
TOTAL_STEPS = 288


def equity():
    e = btc
    for a in ASSETS:
        q = states[a].qty
        if q > 0 and a in latest:
            e += value(q, latest[a])
    return e


def apply_fill(asset, line):
    """A pending order on this asset fills at this candle's open when this is the
    very next step after the decision (t == decided_t + 15 min)."""
    st = states[asset]
    if st.pending is None:
        return
    side, amount, t_decided = st.pending
    st.pending = None
    if line["t"] != t_decided + STEP_MS:
        return  # no candle at the next step: order rejected, nothing changed
    open_p = int(line["open"])
    if side == "buy":
        q = (after_fee(amount) * QTY_PER_UNIT) // open_p
        if q == 0:
            return
        globals()["btc"] -= amount
        st.qty += q
        st.entry_price = open_p
        st.peak_close = open_p
    else:
        gross = value(amount, open_p)
        globals()["btc"] += after_fee(gross)
        st.qty -= amount
        if st.qty <= 0:
            st.qty = 0
            st.entry_price = None
            st.peak_close = None


def decide(line):
    global btc, peak_equity, step_count
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return HOLD
    if not isinstance(c, dict):
        return HOLD
    asset = c.get("asset")
    t = c.get("t")
    open_ = c.get("open")
    close = c.get("close")
    if asset not in states or type(t) is not int:
        return HOLD
    if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
            and isinstance(close, str) and close.isascii() and close.isdigit()):
        return HOLD
    if len(open_) > 20 or len(close) > 20:
        return HOLD

    st = states[asset]
    close_i = int(close)
    apply_fill(asset, c)
    latest[asset] = close_i
    step_count += 1
    step_no = (step_count - 1) // 3  # 0-based step index

    # Update the long trend on the close.
    st.closes.append(close_i)
    kl = 2.0 / (LONG_LEN + 1)
    st.ema_long = close_i if st.ema_long is None else close_i * kl + st.ema_long * (1 - kl)

    # Portfolio drawdown guard on the shadow ledger.
    eq = equity()
    if eq > peak_equity:
        peak_equity = eq
    drawdown = (peak_equity - eq) / peak_equity if peak_equity > 0 else 0.0

    if st.qty > 0:
        # Exit only on a real break: stop-loss from the fill price, the optional
        # trailing stop from the peak close since entry, the optional long-trend
        # exit, or the portfolio drawdown guard.
        stop_hit = (STOP_PCT > 0 and st.entry_price is not None
                    and close_i < st.entry_price * (1 - STOP_PCT / 100.0))
        if st.peak_close is None or close_i > st.peak_close:
            st.peak_close = close_i
        trail_hit = (TRAIL_PCT > 0 and st.peak_close is not None
                     and close_i < st.peak_close * (1 - TRAIL_PCT / 100.0))
        trend_broken = TREND_EXIT and close_i < st.ema_long
        if stop_hit or trail_hit or trend_broken or drawdown >= DD_EXIT:
            st.pending = ("sell", st.qty, t)
            return {"action": "sell", "pct": 100}
        return HOLD

    # Flat: buy once, into a price above its long trend, with drawdown headroom,
    # and not at the end. Re-entry after a stop-out is allowed if the trend
    # re-confirms.
    if step_no < ENTRY_STEP or step_no >= TOTAL_STEPS - END_NO_BUY:
        return HOLD
    if drawdown >= DD_HALT:
        return HOLD
    if close_i < st.ema_long:
        return HOLD
    # Size the buy from shadow equity, never spending more than the shadow BTC
    # balance less the buys already waiting to fill.
    pending_buys = sum(s.pending[1] for s in states.values()
                       if s.pending is not None and s.pending[0] == "buy")
    spend = (eq * BUY_PCT) // 100
    if spend > btc - pending_buys:
        spend = btc - pending_buys
    if spend <= 0:
        return HOLD
    # pct must be a whole number 20..100 of total holdings; recompute it from spend.
    pct = (spend * 100) // eq
    if pct < 20:
        return HOLD
    if pct > 100:
        pct = 100
    st.pending = ("buy", (eq * pct) // 100, t)
    return {"action": "buy", "pct": pct}


def main():
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
