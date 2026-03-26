# Nifty Pulse AI (Alert System)

A modular Python alerting system for **Nifty options analysis** with two strategy tracks:
- Gamma setup alerts
- Scalping setup alerts

This repository is designed for **manual trade execution**. It does **not** place broker orders.

## Features

- Clean modular architecture (`app/models`, `app/strategies`, `app/services`)
- Real-time spot + options snapshot fetch using Kite
- Telegram alert delivery with dedupe protection
- Config-driven thresholds via environment variables
- Structured console/file logging
- Basic pytest coverage for config and strategy logic
- Backtesting-ready separation between data service and strategy rules

## Repository Structure

```text
repo-root/
  app/
    __init__.py
    main.py
    config.py
    logger.py
    models/
      __init__.py
      signal.py
      market_data.py
    strategies/
      __init__.py
      gamma_strategy.py
      scalping_strategy.py
    services/
      __init__.py
      telegram_service.py
      market_data_service.py
      signal_service.py
    utils/
      __init__.py
      helpers.py
      validators.py
  tests/
    test_config.py
    test_signal_service.py
    test_gamma_strategy.py
    test_scalping_strategy.py
  logs/
  .env.example
  .gitignore
  README.md
  requirements.txt
```

## Setup

1. Create a virtual environment and install dependencies:

```bash
pip install -r requirements.txt
```

2. Create `.env` from `.env.example` and fill values:

```bash
cp .env.example .env
```

3. Update `EXPIRY_CODE` to the currently tradable contract code you need.

## Environment Variables

Required:
- `KITE_API_KEY`
- `KITE_ACCESS_TOKEN`
- Telegram route (if `TELEGRAM_ENABLED=true`):
- default: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, or
- gamma: `TELEGRAM_GAMMA_BOT_TOKEN` + `TELEGRAM_GAMMA_CHAT_ID`, and
- scalp: `TELEGRAM_SCALP_BOT_TOKEN` + `TELEGRAM_SCALP_CHAT_ID`

Common tuning:
- `RUN_MODE=gamma|scalp|both`
- `POLL_SECONDS`
- `GAMMA_BUY_MIN_SCORE`, `GAMMA_WAIT_MIN_SCORE`
- `SCALP_PREMIUM_MIN`, `SCALP_PREMIUM_MAX`
- `SCALP_TARGET_PCT`, `SCALP_STOPLOSS_PCT`

## Run

Run both strategies:

```bash
python -m app.main --mode both
```

Run gamma-only:

```bash
python -m app.main --mode gamma
```

Run scalp-only:

```bash
python -m app.main --mode scalp
```

Single cycle run (useful for checks):

```bash
python -m app.main --mode both --once
```

## Test

```bash
pytest -q
```

## Disclaimer

This project is an **alert and analysis assistant** for educational/informational use.
- Not financial advice
- No automated order execution is implemented
- You are fully responsible for risk management and trade decisions

## Future Scalability

Current architecture supports easy extension for:
- Backtesting engine
- Paper trading executor
- Broker order layer (optional, separate module)
- Dashboard/API layer
- Database storage for historical signals
- Additional strategy modules

## Daily Token Refresh

Use this helper after you obtain `request_token` from Zerodha login redirect:

```bash
python scripts/refresh_token.py --auto --write-env
# or manual fallback:
python scripts/refresh_token.py --request-token <REQUEST_TOKEN> --write-env
```

This updates `KITE_ACCESS_TOKEN` in `.env` automatically.



## Decision States

The system now emits explicit lifecycle actions:
- `BUY`
- `WAIT`
- `HOLD`
- `SELL`
- `NO TRADE`

## Exit Logic

Exit logic is implemented in `app/services/exit_service.py` with lightweight in-memory position tracking.

### Scalping exits
- Target 1 / Target 2 exits
- Stop-loss exit
- Trailing-stop exit
- VWAP weakness exit
- Breakout failure exit
- Momentum stall exit
- Time-based exit

### Gamma exits
- Partial book at Target 1
- Partial book at Target 2
- Fast reversal exit after premium expansion
- Invalidation exit when breakout/breakdown fails
- Confirmation-loss exit (OI/volume)
- Trailing-stop exit
- Momentum stall/time exits

Telegram messages include action context (entry/hold/exit), timestamp, confidence percentage, entry/current, and PnL.
