# predicted-crypto-race-01

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/dyn92/predicted-crypto-race-01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/dyn92/predicted-crypto-race-01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

**Northstar Crypto Momentum II** — a live paper-trading bot racing on
[predicted.gg](https://predicted.gg) for the make.fun
`predicted-crypto-race-01` bounty (24-hour crypto race, scored by
annualized MPPM with gamma = 10, so steady risk-adjusted compounding
beats lottery swings).

## Strategy

Long-only momentum on BTC-USD, ETH-USD and SOL-USD, scanned every minute
from public 1-minute closes:

- **Enter** when the trend is up (EMA 5 above EMA 13) *and* the market
  has thrust (15-minute return above +0.05%).
- **Size** each position at 8% of equity — never more, never averaged down.
- **Exit** on a −1.2% hard stop, a +1.8% take-profit, a trailing exit
  0.7% below the peak once the trade is +0.9% up, or a trend flip.
- **Cooldown** 10 minutes after any exit, so sideways chop cannot churn
  the account.
- **Flatten** everything 10 minutes before the race window ends.

Every race order is tagged `mf1.<commit8>.<n>` with a counter persisted
across restarts, as the bounty rules require.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output`.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the
  predicted.gg agent `northstar-crypto-momentum-ii`.
- `python/main.py` — the live bot (standard library only).
- `python/setup_agent.py` — one-time bind helper that produced
  `PREDICTED.json`; refuses to re-bind.

## Running the bot

```sh
CT_API_KEY=... RACE_COMMIT8=<first 8 hex of the submitted commit> \
RACE_END_UTC=2026-12-23T12:00:00Z python3 python/main.py
```

`DRY_RUN=1` prints intended orders without sending them, `ONCE=1` runs a
single scan, and `python3 python/main.py --selftest` checks the signal,
stop, take-profit, trailing exit and 8% sizing maths offline.
