# STRATEGY.md — how this bot decides

Bounty: **BTC Ledger: Trade 3 Assets, Keep the Most BTC**
(`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`, harness
`btc-ledger/v1`). The bot starts with 1 BTC of paper money and trades ETH,
SOL and RAY against BTC on 15-minute candles. Score = final BTC × (1 −
worst drawdown). A placement needs at least one filled trade of its own.

## The protocol, as the bot sees it

One candle line arrives on stdin per asset per 15-minute step, in the order
ETH, SOL, RAY:

```json
{"asset":"ETH","t":<close, ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}
```

Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit.
The bot answers each line with exactly one decision, before the next line
is sent:

- `{"action":"hold"}`
- `{"action":"buy","pct":N}` — buy N pct of total holdings
- `{"action":"sell","pct":N}` — sell N pct of total holdings

N is a whole number from 20 to 100. Any other answer counts as a hold.
Every trade pays a 0.3 pct fee and fills at the asset's next candle open.
The bot reads lines until end of input, then exits.

## The idea, in one paragraph

The score multiplies the final BTC by one minus the worst drawdown, so a
trade is only worth it when the trend is real and the loss if wrong is
capped. The bot is a slow, disciplined trend follower: it buys only a
confirmed multi-hour uptrend, holds it until the trend breaks, and flattens
everything if the portfolio draws down. It never chases a single candle —
the house momentum baseline (buy 20 pct on any up candle, sell 100 pct on
any down candle) makes 440 trades on the practice window and finishes at
0.62 BTC. This bot makes 5.

## Entry — buy 30 pct of total holdings, once per trend

For each asset separately, on every candle close the bot keeps the last 128
closes and computes:

- **fast SMA** — mean of the last 12 closes (3 hours)
- **slow SMA** — mean of the last 48 closes (12 hours)
- **slow SMA 12 candles ago** — is the long trend itself rising?

It buys when **all** of these hold, for 2 candles in a row:

1. fast SMA beats slow SMA by more than **1 pct** — the trend must be
   established, not a noise crossing (a 15-minute candle typically moves
   0.1–0.3 pct, so 1 pct of SMA separation is a real move);
2. the close beats the slow SMA by more than **0.15 pct**;
3. the slow SMA is rising over the last 12 candles.

It buys 30 pct of total holdings. It never pyramids: once it holds an
asset, no second buy follows until after an exit plus an 8-step cooldown.
No entry is taken before 60 closes of history (warm-up), and no entry is
taken while the drawdown guard is active (below).

The buy size is computed off total holdings — BTC balance plus every
position at its latest close — exactly as the grader computes it. A small
ledger mirror replays the engine's arithmetic (integer pBTC, 0.3 pct fee,
fills at the next candle's open, an order whose asset has no candle at the
next step never fills), so a buy the engine would reject for insufficient
BTC is shrunk to what the balance affords, or skipped when that is under
20 pct.

## Exit — sell 100 pct (close the position)

While holding an asset, the bot sells everything when any of these fires:

- **Trend exit** — the fast SMA crosses back under the slow SMA, or the
  close falls back under the slow SMA by more than 0.15 pct;
- **Trailing stop** — the close falls 4 pct below the highest close since
  entry.

A sell is always 100 pct of total holdings, which the engine reads as the
whole position (a position that has shrunk under 20 pct of holdings can
always be closed this way). After an exit the same asset is barred from
re-entry for 8 steps, so a whipsaw cannot flip it straight back in.

## Drawdown guard — flatten all, sit out

The bot tracks total holdings (its ledger mirror) and their peak. If
holdings fall **4 pct below the peak**, it sells 100 pct of every position
it holds and takes no new entries for the next 24 steps (6 hours). The
guard is what keeps the score's multiplier near 1: in a crash the bot
gives back a little and then waits in BTC, instead of riding the asset
down and multiplying the loss twice — once in the balance, once in the
multiplier.

## What it does in each regime

- **Steady uptrend** — enters each asset once it trends, rides it, exits
  late. On the practice window (1–4 Dec 2026, all three assets up 7–10
  pct against BTC) it scores **1.031 BTC** (final 1.050 BTC, worst
  drawdown 1.78 pct, 5 trades).
- **Steady downtrend** — the trend filter never fires, so it stays in BTC
  and scores 1.000 with no trades. It is long-only (the harness has no
  short), so holding cash is the best available answer there — but note
  that a window with zero filled trades takes no prize, however high it
  scores.
- **Sideways / whipsaw** — the 1 pct SMA-separation gate and the
  2-candle confirmation keep it mostly out; on synthetic sideways windows
  it scores 0.98–1.00 with 6–10 trades.
- **Crash after a rise** — the trend exit and the trailing stop cut the
  position, the guard flattens the rest; on a synthetic crash window it
  scores 0.97–0.99.

## What it deliberately does not do

- No fitting to the practice window: every parameter is a round number
  (12/48-candle SMAs, 1 pct separation, 30 pct size, 4 pct guard) chosen
  for robustness across synthetic up / down / flat / crash / whipsaw /
  pump-and-dump windows, not for the best practice score.
- No look-ahead: every decision uses only candles already closed. The
  fills the bot expects are the ones the engine makes (next open), and
  the bot never assumes a fill price it has not seen.
- No randomness, no wall-clock time, no network, no floats: all
  arithmetic is exact integer math on pBTC, so two runs on the same
  candles give the same decision on every line.
- No single-candle signals: a candle's direction alone never buys or
  sells. High and low are read but never used for a decision (the rules
  say they are information only).

## Parameters (all in `main.py`)

| Parameter | Value | Meaning |
|---|---|---|
| `FAST_N` / `SLOW_N` | 12 / 48 | SMA windows, in candles |
| `TREND_LAG` | 12 | slow SMA must rise over this many candles |
| `SEP_BPS` | 100 | fast must beat slow by > 1 pct to enter |
| `ENTRY_EDGE_BPS` / `EXIT_EDGE_BPS` | 15 | close vs slow SMA edge, 0.15 pct |
| `CONFIRM_N` | 2 | entry rules must hold 2 candles in a row |
| `TRAIL_BPS` | 400 | trailing stop, 4 pct below entry peak close |
| `BUY_PCT` | 30 | buy size, pct of total holdings |
| `GUARD_BPS` / `GUARD_COOLDOWN` | 400 / 24 | flatten all at 4 pct drawdown, sit out 24 steps |
| `REENTRY_COOLDOWN` | 8 | steps barred from re-entry after an exit |

## Local results (measured with the house engine)

| Window | Score (BTC) | Final (BTC) | Worst drawdown | Trades |
|---|---|---|---|---|
| Practice, 1–4 Dec 2026 (kit dataset) | 1.031 | 1.050 | 1.78 pct | 5 |
| Synthetic steady uptrend | 1.30–1.35 | — | — | 3 |
| Synthetic steady downtrend | 1.000 | 1.000 | 0 | 0 |
| Synthetic sideways | 0.98–1.00 | — | — | 6–10 |
| Synthetic crash after a rise | 0.97–0.99 | — | — | 6–10 |
| Synthetic whipsaw | 0.97–0.99 | — | — | 6–12 |
| Synthetic pump-and-dump | 1.03–1.06 | — | — | 8 |

Practice score verified twice: once with an independent Python replay of
the house engine, once with the house engine itself
(`sim/btc-ledger/ledger.ts`, run through the kit's `grade-local` path) —
both give 1.031058 BTC. Two runs give byte-identical decisions.
