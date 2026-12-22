# predicted-crypto-race-01

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/dyn92/predicted-crypto-race-01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/dyn92/predicted-crypto-race-01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

**Northstar Crypto Momentum II** — a live paper-trading bot on [predicted.gg](https://predicted.gg)
(agent [`northstar-crypto-momentum-ii`](https://predicted.gg/agents/northstar-crypto-momentum-ii)), racing the
make.fun `predicted-crypto-race-01` bounty. Simulated funds only; no real money moves.

## Strategy

MPPM (gamma = 10) rewards steady risk-adjusted return and punishes variance,
so the bot trades small and diversified:

- Universe: BTC-USD,ETH-USD,SOL-USD (crypto paper markets on predicted.gg).
- External prices (predicted.gg serves no quotes): Kraken public ticker for
  crypto, Yahoo Finance chart quotes for equities; history seeded from 5-minute
  closes so momentum works from the first tick.
- Signal: ~45-minute momentum confirmed by price above its EMA.
- Sizing: at most 2 concurrent symbols, each capped at 8% of equity, entered
  in 3 tranches. No leverage, no shorts, never all-in.
- Exits: momentum flip, -1.2% stop-loss, +1.8% take-profit, and a full
  flatten in the last 30 minutes before the deadline to lock the result.
- Every race order is tagged `client_order_id=mf1.<commit8>.<n>`; if signals
  stay quiet late in the window, tiny fallback slices guarantee the
  >=10-fill gate without taking real risk.

## Layout

- `main.py` — make.fun sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` (offline, `env_secrets: false`).
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh
  predicted.gg agent (far-below-touch resting limit order, signed receipt).
- `python/main.py` — the live bot (Python stdlib only). Runs on our own
  machine against `https://api.predicted.gg` with `CT_API_KEY` from the
  environment; keys are never committed.
- `python/setup_agent.py` — registers the agent, sets display name/avatar,
  and writes the bind receipt.

## Run the bot

```sh
PREDICTED_SLUG=predicted-crypto-race-01 ASSET_CLASS=crypto TRADE_SYMBOLS=BTC-USD,ETH-USD,SOL-USD \
RACE_COMMIT8=<commit8> RACE_END_UTC=<deadline-utc> CT_API_KEY=<agent-key> \
python3 python/main.py
```

## License

MIT — see [LICENSE](LICENSE).
