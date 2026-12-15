# Solana Hourly Sprint

[![make.fun · u-kestrel-forge-free-solana-hourly-51dd9972](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/Ezreal23/solana-hourly-sprint/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/Ezreal23/solana-hourly-sprint/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)

Cross-sectional momentum rotation over hourly Solana bars (FARTCOIN,
JITOSOL, POPCAT, RAY, SOL, WETH, WIF) for a 72h net-PnL window.

Every 6 bars the bot scores each symbol by weighted 6/12/24h momentum
penalised by realised hourly volatility, keeps only symbols trading above
their 12h EMA with positive momentum, and holds the top 3 with
score/inverse-volatility weights capped at 24% each and 90% invested in
total (cash otherwise). Between rebalances a holding is exited if it falls
more than 8% from its entry reference or breaks 2% below its 12h EMA; a
12% equity drawdown from peak flattens the book for one rebalance cycle.
Buys are sized from current cash only (sell proceeds fill a bar later),
skip orders under 50 USDC, and shrink when estimated pool impact exceeds
80bps. Fully deterministic: no clock, environment or randomness.

## Run

Python 3.13, standard library only:

```sh
python3 main.py
```

It speaks `agent-fun/bars-replay/v1` on stdin/stdout: reads `hello` then
one `batch` JSON line at a time (each batch carries the latest hourly bar
per symbol and the account), and replies with one line of orders per batch.
Orders fill at the next bar open.
