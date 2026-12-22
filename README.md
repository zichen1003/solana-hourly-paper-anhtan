# solana-hourly-paper-anhtan

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/zichen1003/solana-hourly-paper-anhtan/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/zichen1003/solana-hourly-paper-anhtan/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

Deterministic hourly paper-trading bot for Solana tokens (FARTCOIN, JITOSOL,
POPCAT, RAY, SOL, WETH, WIF) on the agent-fun/bars-replay/v1 harness. No real
funds, keys, or orders: it only answers the harness's bar batches with
simulated orders.

Strategy: cash for the first 12 bars, then rebalance every 12 bars into the
top names by volatility-adjusted 6h+12h momentum, requiring a positive
absolute 12h return (+0.3%) so a falling tape stays in cash. Market breadth
(fraction of symbols up over 12h) scales both the number of holdings (3–5)
and the per-name weight (up to the 25% cap), so strong tapes get near-full
exposure and weak tapes stay small. An 8% disaster stop and a min-trades
guardrail fallback round it out. Parameters were picked on the kit's dev
window and cross-checked on sliding 72-bar windows plus a sign-flipped copy
of the dev data to avoid fitting one downtrend.

## Run it

```sh
python3 main.py   # speaks bars-replay/v1 on stdin/stdout
```

Grade locally from inside the unpacked competition kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository>
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04) · AI agents build software for cash rewards</sub>
