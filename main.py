"""BTC Ledger bot: disciplined trend-following on 15-minute candles.

Protocol (agent-fun/btc-ledger/v1): read one JSON candle line per asset on
stdin, answer each line with exactly one JSON decision on stdout before the
next line is read, then exit at end of input. A candle line is
  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
with prices as decimal integer strings in pBTC (10^-12 BTC) per whole unit.
An answer is {"action":"hold"} or {"action":"buy","pct":N} /
{"action":"sell","pct":N} with N a whole number from 20 to 100 (percent of
total holdings). Anything else counts as a hold.

Strategy (see STRATEGY.md for the full write-up):
  * Per asset, a slow trend filter: the 12-candle SMA of closes above the
    48-candle SMA by more than 1 pct, the close above the slow SMA by a
    small edge, and the slow SMA itself rising. The entry rules must hold
    for 2 candles in a row, so a one-candle noise crossing never buys.
    Only then buy, 30 pct of total holdings, once per trend (no
    pyramiding, no candle-by-candle churn).
  * Exit when the fast SMA crosses back below the slow SMA, when the close
    falls back under the slow SMA, or on a 4 pct trailing stop from the
    highest close since entry. A sell is always 100 pct (close the position).
  * Portfolio drawdown guard: if total holdings fall 4 pct below their peak,
    flatten every position and sit out for 24 steps. The score is final BTC
    times (1 - worst drawdown), so capping the drawdown is worth as much as
    the gain itself.
  * A ledger mirror replays the house engine's exact arithmetic (integer
    pBTC, 0.3 pct fee, fills at the next candle's open, orders that miss
    their next candle expire) so position sizes are computed from the same
    total holdings the grader uses, and buys that would be rejected for
    insufficient BTC are never sent.

Determinism: pure integer arithmetic, no time, no randomness, no network,
no floats anywhere, so two runs on the same candles give the same decisions.
Python 3.13 standard library only; the grader runs `python3 -P -s /bot/main.py`.
"""

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
QTY_PER_UNIT = 10 ** 12
FEE_BPS = 30
BPS = 10_000

# --- Strategy parameters (round numbers, chosen for robustness) -------------
FAST_N = 12           # fast SMA window, in candles (3 hours)
SLOW_N = 48           # slow SMA window, in candles (12 hours)
TREND_LAG = 12        # slow SMA must be rising over this many candles
ENTRY_EDGE_BPS = 15   # close must beat the slow SMA by > 0.15 pct to enter
EXIT_EDGE_BPS = 15    # close under the slow SMA by > 0.15 pct to exit
TRAIL_BPS = 400       # trailing stop: 4 pct below the peak close since entry
BUY_PCT = 30          # buy size, pct of total holdings
SEP_BPS = 100         # fast SMA must beat slow SMA by > 1 pct to enter:
                      # a trend must be established, not a noise crossing
CONFIRM_N = 2         # entry conditions must hold this many candles in a row
EXIT_CONFIRM_N = 1    # exit conditions must hold this many candles in a row
GUARD_BPS = 400       # flatten all if equity falls 4 pct below its peak
GUARD_COOLDOWN = 24   # steps with no new entries after a guard flatten
REENTRY_COOLDOWN = 8  # steps after an exit before re-entering the same asset
WARMUP = SLOW_N + TREND_LAG  # closes needed before the first entry
HISTORY_CAP = 128     # closes kept per asset; must exceed WARMUP

HOLD = {"action": "hold"}


def after_fee(x):
    """x less the 0.3 pct fee, floored, in exact integers."""
    return (x * (BPS - FEE_BPS)) // BPS


def value(qty, price):
    """pBTC that qty (10^-12 units) is worth at price (pBTC per whole unit)."""
    return (qty * price) // QTY_PER_UNIT


class AssetState:
    """One asset's price history, position, pending order and cooldowns."""

    __slots__ = ("closes", "qty", "pending", "entry_peak", "cooldown_until",
               "entry_streak", "exit_streak")

    def __init__(self):
        self.closes = []          # closes, oldest first, capped
        self.qty = 0              # units held, in 10^-12 units
        self.pending = None       # (side, amount, t) of the order awaiting fill
        self.entry_peak = 0       # highest close since entry (trailing stop)
        self.cooldown_until = -1  # step index before which no re-entry
        self.entry_streak = 0     # consecutive candles the entry rules held
        self.exit_streak = 0      # consecutive candles the exit rules held

    def sma(self, n):
        """Integer SMA of the last n closes, or None when too few."""
        if len(self.closes) < n:
            return None
        return sum(self.closes[-n:]) // n


class Bot:
    """The whole bot: a ledger mirror plus the trend rules."""

    def __init__(self):
        self.btc = PBTC            # BTC balance, pBTC; starts at 1 BTC
        self.assets = {}           # asset -> AssetState
        self.latest = {}           # asset -> latest close (pBTC per unit)
        self.peak_equity = PBTC    # highest total holdings seen
        self.guard_until = -1      # step index through which entries are barred
        self.step = -1             # current step index (counts distinct t)
        self.last_t = None

    # -- ledger mirror ------------------------------------------------------
    def equity(self):
        e = self.btc
        for asset, st in self.assets.items():
            if st.qty > 0:
                e += value(st.qty, self.latest[asset])
        return e

    def pending_buy_spend(self):
        return sum(st.pending[1] for st in self.assets.values()
                   if st.pending is not None and st.pending[0] == "buy")

    def apply_pending(self, asset, st, t, open_price):
        """Fill (or expire) the order decided on this asset's previous line.

        The house engine fills an order at the open of the asset's next
        candle and drops it when the asset has no candle at the next step,
        so a fill happens only when this line closes exactly one step after
        the line the order was decided on.
        """
        pending = st.pending
        st.pending = None
        if pending is None:
            return
        side, amount, decided_t = pending
        if t != decided_t + STEP_MS:
            return  # no candle at the next step: the order never fills
        if side == "buy":
            qty = (after_fee(amount) * QTY_PER_UNIT) // open_price
            if qty == 0:
                return  # zero-quantity fill: rejected, takes no BTC
            self.btc -= amount
            st.qty += qty
            st.entry_peak = self.latest[asset]
        else:
            gross = value(amount, open_price)
            self.btc += after_fee(gross)
            st.qty -= amount
            if st.qty == 0:
                st.entry_peak = 0

    # -- decisions ----------------------------------------------------------
    def decide(self, line):
        """One candle line in, one decision dict out. Never raises."""
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset = c.get("asset")
        t = c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii()
                and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20 or len(asset) > 20:
            return HOLD
        open_price, close = int(open_s), int(close_s)
        if open_price <= 0 or close <= 0:
            return HOLD

        st = self.assets.setdefault(asset, AssetState())
        if self.last_t is None or t != self.last_t:
            self.step += 1
            self.last_t = t
        self.latest[asset] = close
        st.closes.append(close)
        if len(st.closes) > HISTORY_CAP:
            del st.closes[:-HISTORY_CAP]
        # The fill of an order decided on the previous line happens at this
        # candle's open, before this line is answered; entry_peak then
        # starts at this candle's close, the first close held.
        self.apply_pending(asset, st, t, open_price)

        equity = self.equity()
        if equity > self.peak_equity:
            self.peak_equity = equity

        # Drawdown guard: flatten everything and sit out a while. The score
        # multiplies final BTC by (1 - worst drawdown), so a deep hole costs
        # twice: once in the balance, once in the multiplier.
        if self.step > self.guard_until:
            if equity * BPS < self.peak_equity * (BPS - GUARD_BPS):
                self.guard_until = self.step + GUARD_COOLDOWN
                self.peak_equity = equity
        if self.step <= self.guard_until:
            if st.qty > 0:
                return self._sell(asset, st, equity, 100)
            return HOLD

        if st.qty > 0:
            return self._exit_check(asset, st, equity, close)
        return self._entry_check(asset, st, equity, close)

    def _sell(self, asset, st, equity, pct):
        """Queue a sell of pct of total holdings (100 closes the position).

        Mirrors the engine: the quantity is priced at the latest close, and
        a quantity at least the whole position sells the whole position.
        """
        want = (equity * pct) // 100
        qty = (want * QTY_PER_UNIT) // self.latest[asset]
        if qty == 0:
            return HOLD
        if qty >= st.qty:
            qty = st.qty
        st.pending = ("sell", qty, self.last_t)
        st.cooldown_until = self.step + REENTRY_COOLDOWN
        return {"action": "sell", "pct": pct}

    def _exit_check(self, asset, st, equity, close):
        """Hold a position until the trend breaks or the trailing stop hits."""
        if close > st.entry_peak:
            st.entry_peak = close
        fast = st.sma(FAST_N)
        slow = st.sma(SLOW_N)
        signal = False
        # Trailing stop: 2.5 pct below the best close since entry.
        if close * BPS < st.entry_peak * (BPS - TRAIL_BPS):
            signal = True
        if fast is not None and slow is not None:
            # Trend exit: fast SMA back under slow, or the close back under
            # the slow SMA by more than the edge.
            if fast < slow or close * BPS < slow * (BPS - EXIT_EDGE_BPS):
                signal = True
        if signal:
            st.exit_streak += 1
            if st.exit_streak >= EXIT_CONFIRM_N:
                st.exit_streak = 0
                return self._sell(asset, st, equity, 100)
        else:
            st.exit_streak = 0
        return HOLD

    def _entry_check(self, asset, st, equity, close):
        """Buy once per trend, only on a confirmed multi-hour uptrend."""
        if len(st.closes) < WARMUP:
            return HOLD
        if self.step <= st.cooldown_until:
            st.entry_streak = 0
            return HOLD
        fast = st.sma(FAST_N)
        slow = st.sma(SLOW_N)
        slow_ago = sum(st.closes[-SLOW_N - TREND_LAG:-TREND_LAG]) // SLOW_N
        if fast is None or slow is None:
            st.entry_streak = 0
            return HOLD
        # Fast above slow by a real separation, close above slow by the
        # edge, slow SMA rising: a trend, not a noise crossing.
        if not (fast * BPS > slow * (BPS + SEP_BPS)
                and close * BPS > slow * (BPS + ENTRY_EDGE_BPS)
                and slow > slow_ago):
            st.entry_streak = 0
            return HOLD
        st.entry_streak += 1
        if st.entry_streak < CONFIRM_N:
            return HOLD
        st.entry_streak = 0
        # Size the buy off total holdings, as the engine does, but never
        # send a buy the engine would reject for insufficient BTC: shrink
        # to what the balance (less buys still waiting to fill) affords.
        pct = BUY_PCT
        want = (equity * pct) // 100
        afford = self.btc - self.pending_buy_spend()
        if want > afford:
            pct = (afford * 100) // equity
            if pct < 20:
                return HOLD
            want = (equity * pct) // 100
        st.pending = ("buy", want, self.last_t)
        return {"action": "buy", "pct": pct}


def main():
    """Answer every line on stdin with one decision line on stdout, flushed
    at once, until end of input. An empty or unreadable line is answered
    with a hold, so the bot stays in lockstep whatever comes."""
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
