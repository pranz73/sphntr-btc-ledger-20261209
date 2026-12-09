# Backtest log

Simulator: `sim.py` implements the RULES.txt ledger exactly (integer pBTC,
next-open fills, 0.3% fee, score = floor(F · e_w / peak_w)). BTC-quoted
practice candles are derived from the kit's USD dataset as the rules
describe. Evaluation: full 288-step practice window, 4 contiguous 72-step
folds (fresh 1 BTC each), 3 overlapping 144-step windows, and a mirrored
(downtrend) stress series. Strategies were ranked by median/worst fold and
drawdown, not by the single best window. A bot that never trades scores
1.000000 but is prize-ineligible.

## Strategy families tried (full window)

| family | score | final BTC | worst DD | trades | verdict |
|---|---|---|---|---|---|
| Buy & hold strongest (24-step) | 1.0598 | 1.0801 | 1.88% | 1 | best raw score, but folds 0.967–1.029: pure trend luck, no protection if the final window falls |
| Trend EMA cross + trailing stop | 0.8167 | 0.9436 | 13.45% | 43 | whipsaw + fees destroy it |
| Mean reversion (dip vs 24-mean) | 0.9823 | 1.0018 | 1.95% | 16 | robust folds (median 0.998) but buys falling knives without a trend filter |
| Momentum + equity guard (naive) | 0.6488 | 0.8090 | 19.80% | 149 | guard whipsaws; overtrading |
| Volatility-scaled trend | 0.8596 | 0.9578 | 10.26% | 46 | sizing helps, entries still whipsaw |
| Single-position trend (best params) | 0.9493 | 0.9865 | 3.77% | 29 | folds median 0.991, still < 1 |
| Pullback from 12-step high | 0.9813 | 1.0009 | 1.95% | 26 | fires too often; mirror stress 0.9666 |
| **Dip-in-uptrend (chosen)** | **1.0183** | **1.0217** | **0.34%** | **14** | only family > 1 with shallow DD and mirror ≥ 0.998 |

## Chosen strategy progression

| version | change | full score | final BTC | worst DD | trades | folds (72-step) | mirror |
|---|---|---|---|---|---|---|---|
| v1 | dip ≥0.85% below 12-mean, above EMA40, take +0.3%, trail 1%, size 50%, guard 2%, forced trade at step 170 | 1.014281 | 1.019631 | 0.525% | 14 | 1.000 / 1.000 / 1.000 / 1.016 | 0.998938 |
| v2 (final) | + volatility-adaptive selectivity: dip must also exceed 1.2× recent return sigma | **1.018251** | **1.021691** | **0.337%** | 14 | 1.000 / 1.000 / 1.000 / 1.019 | 0.998938 |

Rejected refinements (all worse on full window): progressive dip
relaxation after step 100 (1.0027), depth-scaled sizing (1.0076),
bounce confirmation (0.9933), 3-step re-entry cooldown (1.0084),
half-take-profit trend riding (0.9895).

## Final bot, per fold (subprocess run of main.py via backtest.py)

| window | score | final BTC | worst DD | trades |
|---|---|---|---|---|
| full 288 | 1.018251 | 1.021691 | 0.337% | 14 |
| fold 1 (steps 0–71) | 1.000000 | 1.000000 | 0.000% | 0 |
| fold 2 (steps 72–143) | 1.000000 | 1.000000 | 0.000% | 0 |
| fold 3 (steps 144–215) | 1.000000 | 1.000000 | 0.000% | 0 |
| fold 4 (steps 216–287) | 1.018758 | 1.022200 | 0.337% | 10 |
| window 144 #1 (0–143) | 1.000000 | 1.000000 | 0.000% | 0 |
| window 144 #2 (72–215) | 1.000000 | 1.000000 | 0.000% | 0 |
| window 144 #3 (144–287) | 1.018758 | 1.022200 | 0.337% | 10 |
| mirrored downtrend | 0.998938 | 0.999689 | 0.075% | 2 |

Honest weaknesses: folds 1–3 standalone show zero trades — qualifying
dips are rare (EMA40 warmup plus a 0.85% dip that also clears 1.2σ), so in
the full run the first order is the step-170 eligibility buy and all
profit comes from the last quarter. The final window may offer few dips;
the fallback then yields a near-1.0 score with a tiny drawdown rather than
a loss. Runtime: one full 288-step backtest ≈ 0.05 s. Determinism: two
runs produce byte-identical decisions.
