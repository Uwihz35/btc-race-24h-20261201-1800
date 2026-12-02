"""Steady Slope -- a BTC trend bot for the bars-replay/v1 harness.

Strategy, written for this race:
  * Follow confirmed up-trends only. The bot stays in cash while the
    market is falling or chopping, because a round trip costs roughly
    26 bps in fees, slippage and pool impact, so weak signals lose and
    frequent in-and-out trading grinds the account down.
  * Entry needs three independent confirmations on 1-minute closes:
    a fast EMA above a slow EMA with price above the slow EMA, a
    positive medium-window (90 bar) return, and a positive short
    window (15 bar) return. Price must not be stretched too far above
    the slow EMA, which avoids chasing the top of a spike.
  * Positions are given room to work: no exit at all during the
    first hour, then protection from a wide hard stop under the
    average entry price, a wide trailing stop under the highest
    close since entry, a sustained-break exit (many consecutive
    closes below the slow EMA and clearly under it), and a deep
    medium-trend reversal exit. Ordinary one-minute noise and brief
    EMA wiggles never close a position on their own.
  * After any exit the bot rests for two hours, so a choppy market
    cannot drag it through repeated round-trip costs.
  * Position size is 95% of the cash on an entry, sized against the
    account the harness reports, never more.

The bot speaks agent-fun/bars-replay/v1 directly on stdin/stdout:
one JSON line in (hello, batch, done), exactly one reply per batch.
It is deterministic: no clock, no network, no files, no randomness.
Only the Python standard library is used.
"""

import json
import sys

SYMBOL = "CBBTC"

# --- strategy constants -------------------------------------------------
FAST_SPAN = 10          # fast EMA, in bars
SLOW_SPAN = 60          # slow EMA, in bars
MEDIUM_LOOKBACK = 90    # bars for the medium trend return
SHORT_LOOKBACK = 15     # bars for the short trend return
ENTRY_STRETCH_MAX = 0.025   # price may sit at most 2.5% above slow EMA
MIN_HOLD_BARS = 60      # no exit during the first hour of a position
HARD_STOP = 0.03        # exit if price falls 3% under average entry
TRAIL_ARM = 0.01        # trailing stop arms after +1% from entry
TRAIL_GAP = 0.03        # ... and fires 3% under the peak close
BREAK_BARS = 15         # consecutive closes below slow EMA for a break
BREAK_DEPTH = 0.003     # ... while at least 0.3% under it
MEDIUM_EXIT = -0.01     # exit if the 90-bar return falls under -1%
SPEND_BPS = 9500        # spend 95% of cash on an entry
COOLDOWN_BARS = 120     # bars to rest after an exit
SLIPPAGE_BPS = 120      # max_slippage_bps sent with every order


def ema_last(values, span):
    """Exponential moving average of a series, returning its last value."""
    alpha = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = alpha * v + (1.0 - alpha) * out
    return out


class SlopeBot:
    """Stateful decision maker: one instance per run."""

    def __init__(self):
        self.closes = []          # every close, as float dollars
        self.order_count = 0
        self.cooldown_until = -1  # seq after which entries are allowed
        self.peak_close = 0.0     # highest close since the position opened
        self.hold_bars = 0        # batches seen while holding
        self.below_slow = 0       # consecutive closes below the slow EMA
        self.was_holding = False

    # -- helpers ---------------------------------------------------------
    def _next_id(self):
        self.order_count += 1
        return "s%d" % self.order_count

    def _buy(self, cash_units):
        spend = cash_units * SPEND_BPS // 10000
        if spend < 1_000_000:  # below the 1 USDC minimum notional
            return []
        return [{
            "side": "buy",
            "client_id": self._next_id(),
            "symbol": SYMBOL,
            "notional_quote_units": str(spend),
            "max_slippage_bps": SLIPPAGE_BPS,
        }]

    def _sell_all(self, qty_units):
        if qty_units <= 0:
            return []
        return [{
            "side": "sell",
            "client_id": self._next_id(),
            "symbol": SYMBOL,
            "qty": str(qty_units),
            "max_slippage_bps": SLIPPAGE_BPS,
        }]

    # -- main decision ----------------------------------------------------
    def decide(self, seq, batch):
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        holding = None
        for pos in account["positions"]:
            if pos["symbol"] == SYMBOL and int(pos["qty"]) > 0:
                holding = pos

        for bar in batch["bars"]:
            if bar["symbol"] == SYMBOL:
                self.closes.append(int(bar["c"]) / 100000.0)

        if len(self.closes) < SLOW_SPAN + 5:
            self.was_holding = holding is not None
            return []

        price = self.closes[-1]
        fast = ema_last(self.closes, FAST_SPAN)
        slow = ema_last(self.closes, SLOW_SPAN)
        medium_ret = price / self.closes[-1 - MEDIUM_LOOKBACK] - 1.0 \
            if len(self.closes) > MEDIUM_LOOKBACK else 0.0
        short_ret = price / self.closes[-1 - SHORT_LOOKBACK] - 1.0 \
            if len(self.closes) > SHORT_LOOKBACK else 0.0

        if holding is not None:
            qty = int(holding["qty"])
            if not self.was_holding:
                self.hold_bars = 0
                self.peak_close = price
                self.below_slow = 0
            self.hold_bars += 1
            self.peak_close = max(self.peak_close, price)
            if price < slow:
                self.below_slow += 1
            else:
                self.below_slow = 0
            self.was_holding = True

            if self.hold_bars < MIN_HOLD_BARS:
                return []

            # Average entry price in dollars, from the position's cost.
            # cost is in micro-USDC; price scale 5, qty scale 8, quote 6,
            # so price_units = cost * 10**7 // qty, dollars = / 10**5.
            entry_price = (int(holding["cost_quote_units"]) * 10**7 // qty) / 100000.0
            stop_hit = price <= entry_price * (1.0 - HARD_STOP)
            trail_hit = (
                self.peak_close >= entry_price * (1.0 + TRAIL_ARM)
                and price <= self.peak_close * (1.0 - TRAIL_GAP)
            )
            break_hit = (
                self.below_slow >= BREAK_BARS
                and price < slow * (1.0 - BREAK_DEPTH)
            )
            trend_hit = medium_ret < MEDIUM_EXIT
            if stop_hit or trail_hit or break_hit or trend_hit:
                self.cooldown_until = seq + COOLDOWN_BARS
                self.peak_close = 0.0
                self.hold_bars = 0
                self.below_slow = 0
                return self._sell_all(qty)
            return []

        # Flat: a position that disappeared since the last batch (for
        # example a rejected exit retry) still starts the cooldown.
        if self.was_holding:
            self.cooldown_until = max(self.cooldown_until, seq + COOLDOWN_BARS)
            self.peak_close = 0.0
            self.hold_bars = 0
            self.below_slow = 0
        self.was_holding = False

        if seq < self.cooldown_until:
            return []
        if fast <= slow:
            return []
        if price <= slow:
            return []
        if price > slow * (1.0 + ENTRY_STRETCH_MAX):
            return []
        if medium_ret <= 0.0:
            return []
        if short_ret <= 0.0:
            return []
        return self._buy(cash)


def main():
    bot = SlopeBot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "batch":
            orders = bot.decide(msg["seq"], msg)
            reply = {"type": "reply", "seq": msg["seq"], "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
