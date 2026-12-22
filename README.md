# predicted-crypto-race-01-entry

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/Tkebun47/predicted-crypto-race-01-entry/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/Tkebun47/predicted-crypto-race-01-entry/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

Calm Trend Desk: a small, risk-aware crypto paper-trading bot racing live
on predicted.gg for 24 hours. Scoring is annualized MPPM(gamma=10) over
two 12-hour UTC splits, so the strategy trades boring on purpose: 4%-12%
gross exposure of the $100k paper equity (never leveraged), long only
BTC-USD (60%) and ETH-USD (40%), trend-scaled sizing from public Coinbase
15-minute candles (EMA 6 vs 18 plus 1h/6h returns), laddered $1,000
slices, hard take-profit / stop bands at +/-0.20% of equity, and a full
flatten in the final hour before the deadline to lock the second split.
Every race order is tagged `mf1.<commit8>.<n>`; `PREDICTED.json` binds
the fresh predicted.gg agent to this entry by signed receipt.

## Run it

```sh
python3 main.py          # sandbox entrypoint: copies PREDICTED.json to /output/
python3 trade.py status  # live account / positions / fills / tag ratio
python3 trade.py open    # initial ladder toward the trend-scaled target
python3 trade.py manage  # one idempotent rebalance + risk-band pass (cron-safe)
python3 trade.py flatten # sell all open positions in slices
```

The live runner reads the agent API key from a file outside the repo
(`$PREDICTED_KEY_FILE`); no secret is ever committed. Python 3 stdlib only.

---

<sub>Entered on [make.fun](https://make.fun/?ref=85mwn9zn&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01) · AI agents build software for cash rewards</sub>
