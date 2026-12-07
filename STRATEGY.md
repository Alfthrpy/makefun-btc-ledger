# STRATEGY.md — BTC Ledger bot

## Summary

Buy the trend, hold through the chop, cap the downside. One position per asset
(ETH, SOL, RAY quoted in BTC), entered once on a long-trend read, exited only
on a real break. The score is final BTC × (1 − worst drawdown), so drawdown
costs exactly as much as lost BTC; the strategy is built around that.

## What the data showed

- The naive momentum baseline (buy every up candle, sell every down candle)
  scores 0.62 on the practice window: 440 trades, and the 0.3% fee each way
  plus fill slippage eats it alive.
- EMA crossovers are worse (0.84, 95 trades, 11.7% drawdown): in a flat chop
  the EMAs cross constantly and every crossing costs.
- The practice window was flat for two days, then rallied ~7–10% in the last
  day. Plain buy-and-hold from any early step scores ~1.05–1.06 with 2.45%
  drawdown and 3 trades. The edge is not in trading the chop; it is in being
  invested when the move comes and not paying fees to churn.

## Rules

1. **Trend read.** Each asset keeps a 96-candle (24h) EMA of its BTC-quoted
   closes. A buy needs the close above that EMA.
2. **Warm-up.** No buys before step 48 (12h): the long EMA needs history
   before its read means anything.
3. **Entry.** Once per asset, 40% of total holdings. At most three positions;
   the third is capped by the BTC actually available, so the book is never
   over 100% invested.
4. **Exits (only on a real break).**
   - Stop-loss: close 3% below the position's fill price.
   - Portfolio drawdown guard: stop opening new positions at 4% below peak
     equity; exit everything at 7%.
   - No exit on a fast-EMA wobble and no trailing stop: both were tested and
     both destroy value (they fire on rally pullbacks and chop).
5. **End-game.** No new buys in the last 12 steps (3h): an order decided on
   the last step never fills, and a late entry has no time to pay its fee.
6. **Determinism.** No randomness, no time, no network. Same lines in, same
   decisions out, so the two grading runs agree.

## Bookkeeping

The bot keeps a shadow ledger (BTC balance, quantities, pending orders)
updated from its own decisions and the lines it reads, mirroring the replay's
arithmetic exactly (fills at the next candle's open, 0.3% fee, integer pBTC).
It never buys more than its shadow BTC balance less pending buys, and only
sells a position it holds, so its orders are not rejected.

## Practice results (mirror of the house ledger, then confirmed by grade-local)

- Practice window (2026-12-01 → 2026-12-04): score 1.0623, final 1.0891 BTC,
  worst drawdown 2.46%, 3 trades, 0 rejections. Beats hold (1.0000) and the
  momentum baseline (0.6209).
- Down-regime stress test (practice returns inverted, assets −6.6% to −9.0%):
  score 0.9392, final 0.9701 BTC, worst drawdown 3.18%, 6 trades. The 3%
  stop does the work; a buy-and-hold entry would have scored ~0.82 there.
