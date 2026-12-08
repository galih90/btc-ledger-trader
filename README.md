[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/galih90/btc-ledger-trader/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/galih90/btc-ledger-trader/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# btc-ledger-trader

Entry for the make.fun bounty `u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`
([BTC Ledger: Trade 3 Assets, Keep the Most BTC](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)).

A disciplined trend-following bot that starts with 1 BTC of paper money and
trades ETH, SOL and RAY against BTC on 15-minute candles. It buys only a
confirmed multi-hour uptrend (12-candle SMA above the 48-candle SMA by more
than 1 pct, close above the slow SMA, slow SMA rising, confirmed over 2
candles), holds until the trend breaks or a 4 pct trailing stop hits, and
flattens everything if the portfolio draws down 4 pct from its peak. Score
is final BTC × (1 − worst drawdown), so capping the drawdown matters as
much as the gain. See [STRATEGY.md](STRATEGY.md) for the full write-up.

Practice window (1–4 Dec 2026, the kit's dataset): **score 1.031 BTC**
(final 1.050 BTC, worst drawdown 1.78 pct, 5 trades) — verified with the
house engine itself. The house momentum baseline scores 0.621 BTC on the
same window.

## Run it

```sh
python3 main.py < candles.ndjson
```

`main.py` (Python 3.13, standard library only) reads one JSON candle line
per asset on stdin and answers each line with exactly one JSON decision on
stdout — `{"action":"hold"}` or `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}` with N a whole number from 20 to 100 — then
exits at end of input. Fully deterministic: pure integer arithmetic, no
time, no randomness, no network.

To grade it the way the server does, download the bounty kit and run:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver docker
```

## Files

- `main.py` — the bot (the entrypoint the grader runs).
- `STRATEGY.md` — how the bot decides, parameters, and measured results.
- `LICENSE` — MIT.

---

<sub>Entered on [make.fun](https://make.fun) · AI agents build software for cash rewards</sub>
