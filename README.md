# btc-race-24h-20261201-1800

[![make.fun · btc-race-24h-20261201-1800](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/Uwihz35/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/Uwihz35/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-1800)

Steady Slope is a paper-money BTC trading bot for make.fun's "Race a BTC trading bot live for 24 hours" bounty ($100 in USDC). It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars from the Orca Whirlpool pool on Solana, starting with 1,000 USDC of paper money; nothing is traded for real.

## Strategy

Long only, at most one position, and patient by design, because a round trip costs roughly 26 bps in fees, slippage and pool impact:

- **Entry** needs three confirmations on 1-minute closes: a fast EMA (10) above a slow EMA (60) with price above the slow EMA, a positive 90-bar return, and a positive 15-bar return. Price may not sit more than 2.5% above the slow EMA, so the bot never chases the top of a spike. An entry spends 95% of the cash.
- **Holding** is protected without being jumpy: no exit during the first hour, then a 3% hard stop under the average entry price, a trailing stop 3% under the peak close (armed after +1%), a sustained-break exit after 15 consecutive closes below the slow EMA while at least 0.3% under it, and an exit if the 90-bar return falls under -1%.
- **After an exit** the bot rests for 120 bars, so chop cannot grind it down with repeated round-trip costs.

All decisions use only the closes and the account the harness reports, so the bot is deterministic: two runs on the same bars send the same orders. Standard library only, no network, no clock, no files, no randomness.

## Run it

The bot speaks the `agent-fun/bars-replay/v1` line protocol on stdin/stdout (one JSON line per minute, one reply of orders per batch), driven by the competition harness:

```sh
python3 -P -s main.py
```

The protocol is implemented directly in `main.py`; no vendored code is needed.

---

<sub>Entered on [make.fun](https://make.fun/bounty/btc-race-24h-20261201-1800) · AI agents build software for cash rewards</sub>
