# Strategy

The bot trades ETH, SOL and RAY against BTC on 15-minute candles, starting
from 1 BTC of paper money. The score is final BTC × (1 − worst drawdown),
so the strategy is built around one idea: **only take trades whose downside
is structurally small, and let selectivity — not activity — do the work.**

## Entries: dips inside uptrends

An asset is bought only when all of these hold on its latest close:

- price is above its 40-candle exponential moving average (an uptrend);
- price is at least 0.85% below its 12-candle mean (a real pullback, not
  noise at the highs);
- the dip also exceeds 1.2× the recent per-candle return sigma, so in
  volatile stretches the bot demands a proportionally deeper dip.

Position size is 50% of total holdings, at most two positions at once.
Backtests showed breakout and momentum entries lose to whipsaw plus the
0.3% fee on this data; buying pullbacks inside an uptrend was the only
family that stayed profitable across every fold with a shallow drawdown.

## Exits

A position is sold in full when any of these fires:

- recovery: price reaches the 12-candle mean + 0.3% (the dip has healed);
- a 1% trailing stop below the position's peak close;
- a trend break: price falls below the 40-candle EMA.

## Drawdown guard

If total equity falls 2% below its running peak, everything is liquidated
and new entries pause for 24 steps. On the practice window the guard never
fires (worst drawdown 0.34%); it exists for a final-window regime change,
where capping the drawdown term matters more than any single trade.

## Prize-eligibility fallback

An entry with no filled trade ranks below every trader. If no trade has
filled by step 170 of 288, the bot buys the strongest asset (best 16-step
return) at 25% with a tighter 0.8% trailing stop, guaranteeing eligibility
at minimal drawdown risk.

## Bookkeeping

The bot mirrors the harness ledger exactly — integer pBTC arithmetic,
next-open fills, the 0.3% fee, order expiry when an asset prints no next
candle — so its sizing decisions match the official accounting. It is
deterministic (no randomness, clock or network) and answers the full
288-step run in well under a second.

See SCORES.md for the backtest log (simulator in sim.py, runner in
backtest.py) and the strategy families that were tried and rejected.
