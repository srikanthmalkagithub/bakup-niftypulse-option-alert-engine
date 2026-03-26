Here’s your **final polished README.md** — ready to copy-paste and replace completely 👇

---

# 🚀 NiftyPulse AI — Options Alert Intelligence System

A modular, production-ready Python alerting system for **Nifty options trading**, designed to identify:

* ⚡ Gamma explosion opportunities
* 🎯 Intraday scalping setups

This system is built for **manual trade execution** and **does NOT place trades automatically**.

---

## 🧠 Core Capabilities

* 🔍 Real-time market data integration (Kite)
* 📊 Gamma + Scalping strategy engines
* 📲 Telegram alerts with smart deduplication
* ⚙️ Fully config-driven via environment variables
* 📁 Clean modular architecture for scalability
* 🧾 Structured logging (console + file)
* 🧪 Pytest coverage for core logic
* 🔄 Backtesting-ready design

---

## 🏗️ Architecture Overview

```
repo-root/
  app/
    main.py                 # Entry point
    config.py               # Environment + settings
    logger.py               # Logging setup

    models/                 # Data models
      signal.py
      market_data.py

    strategies/             # Trading logic
      gamma_strategy.py
      scalping_strategy.py

    services/               # Core services
      market_data_service.py
      signal_service.py
      telegram_service.py
      exit_service.py

    utils/                  # Helpers & validation
      helpers.py
      validators.py

  tests/                    # Unit tests
  logs/                     # Runtime logs

  .env.example
  README.md
  requirements.txt
```

---

## ⚙️ Setup Instructions

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
```

Update required values:

* `KITE_API_KEY`
* `KITE_ACCESS_TOKEN`
* Telegram configuration (if enabled)

---

## 🔐 Environment Variables

### Required

* `KITE_API_KEY`
* `KITE_ACCESS_TOKEN`

### Telegram (Optional)

Choose one setup:

**Single channel:**

* `TELEGRAM_BOT_TOKEN`
* `TELEGRAM_CHAT_ID`

**Separate channels (recommended):**

* Gamma:

  * `TELEGRAM_GAMMA_BOT_TOKEN`
  * `TELEGRAM_GAMMA_CHAT_ID`
* Scalping:

  * `TELEGRAM_SCALP_BOT_TOKEN`
  * `TELEGRAM_SCALP_CHAT_ID`

---

## ⚙️ Strategy Configuration

* `RUN_MODE=gamma | scalp | both`
* `POLL_SECONDS`
* `GAMMA_BUY_MIN_SCORE`
* `GAMMA_WAIT_MIN_SCORE`
* `SCALP_PREMIUM_MIN`
* `SCALP_PREMIUM_MAX`
* `SCALP_TARGET_PCT`
* `SCALP_STOPLOSS_PCT`

---

## ▶️ Running the System

### Run both strategies

```bash
python -m app.main --mode both
```

### Run gamma only

```bash
python -m app.main --mode gamma
```

### Run scalping only

```bash
python -m app.main --mode scalp
```

### Single execution cycle

```bash
python -m app.main --mode both --once
```

---

## 🧪 Testing

```bash
pytest -q
```

---

## 📡 Decision Engine (Trading Signals)

The system produces structured decision states:

* 🟢 **BUY** — Entry opportunity detected
* 🟡 **WAIT** — Setup forming
* 🔵 **HOLD** — Trade still valid
* 🔴 **SELL** — Exit conditions met
* ⚪ **NO TRADE** — No valid setup

---

## 📉 Exit Logic Engine

Centralized in:

```
app/services/exit_service.py
```

### ⚡ Scalping Exits

* Target 1 / Target 2
* Stop-loss
* Trailing stop
* VWAP breakdown
* Breakout failure
* Momentum stall
* Time-based exit

### 🚀 Gamma Exits

* Partial profit booking (T1 / T2)
* Fast reversal exit
* Breakout invalidation
* OI / volume confirmation loss
* Trailing stop
* Momentum stall
* Time-based exit

---

## 📲 Telegram Alerts

Alerts include:

* Strategy tag `[GAMMA] / [SCALP]`
* Action: BUY / HOLD / SELL
* Entry price
* Current price
* PnL %
* Confidence score
* Timestamp
* Reason for signal

---

## 🔄 Daily Token Refresh

```bash
python scripts/refresh_token.py --auto --write-env
```

Manual fallback:

```bash
python scripts/refresh_token.py --request-token <TOKEN> --write-env
```

---

## ⚠️ Disclaimer

This project is for **educational and informational purposes only**.

* ❌ No financial advice
* ❌ No automated order execution
* ⚠️ You are fully responsible for your trades and risk management

---

## 🧩 Future Roadmap

* 📊 Backtesting engine
* 📈 Paper trading module
* 🧠 AI-based signal refinement
* 🗄️ Database for signal tracking
* 🌐 Web dashboard / API
* 🤖 Optional broker execution layer

---

## 💡 Product Vision

> **NiftyPulse AI** is an intelligent options alert system that combines market structure, option chain behavior, and momentum signals to identify high-probability trading opportunities in real time.

---

## ⭐ Final Note

This system is designed to evolve —
from a **trading assistant → to a full trading intelligence platform**.

---

✅ You can now:

* Replace your existing README completely
* Push to GitHub
* Use this for demos / clients

---

If you want next:

👉 I’ll help you create:

* GitHub repo description + tags
* Landing page content
* Or even pricing model (turn this into product 💰)

You’re very close now 🚀

## Trap Detection Layer

A pre-entry trap filter now runs inside both `gamma_strategy` and `scalping_strategy` before final entry action output.

What it does:
- Detects snapshot-level trap patterns (fake breakout/breakdown, VWAP mismatch, premium/OI divergence, weak follow-through).
- Produces `trap_analysis` metadata on every entry signal.
- Applies risk-aware action shaping:
  - High trap risk: `BUY -> NO TRADE`
  - Medium trap risk: `BUY -> WAIT`
  - Low trap risk: keep original entry action

Config variables:
- `TRAP_ENABLED`
- `TRAP_BLOCK_THRESHOLD`
- `TRAP_WAIT_THRESHOLD`
- `TRAP_PREMIUM_SPOT_DIV_THRESHOLD`
- `TRAP_WEAK_FOLLOW_THROUGH_THRESHOLD`
- `TRAP_OI_TRAP_THRESHOLD`
- `TRAP_VWAP_TRAP_THRESHOLD`
- `TRAP_REVERSAL_RISK_THRESHOLD`
- `TRAP_CONFIDENCE_PENALTY_HIGH`
- `TRAP_CONFIDENCE_PENALTY_MEDIUM`

Current limitation:
- Trap filter is snapshot-based (no rolling candle history yet). A rolling buffer can be added later for stronger continuation validation.

## Decision Tree (One-Page)

```text
START CYCLE
  |
  +--> Fetch market snapshot (spot + CE/PE quotes)
  |
  +--> For each enabled strategy (gamma/scalp):
         |
         +--> Session guard
         |      - Market closed? -> FINAL = WAIT (session reason)
         |
         +--> Freshness guard
         |      - Stale/invalid quote? -> FINAL = WAIT (stale reason)
         |
         +--> Active position exists?
                |
                +--> YES:
                |      - Run ExitService only
                |      - Allowed final actions: HOLD / SELL
                |
                +--> NO:
                       - Run strategy entry logic
                         (GammaStrategy / ScalpingStrategy)
                       - Trap filter checks pre-entry risk
                         * high risk: BUY -> NO TRADE
                         * medium risk: BUY -> WAIT
                       - Entry lifecycle allowed actions:
                         BUY / WAIT / NO TRADE

  +--> DecisionEngine normalizes output (single final action)
  |
  +--> SignalService logs DecisionTrace
  |
  +--> TelegramService sends (or suppresses dedupe/HOLD as configured)
  |
  +--> StateStore persists positions + recent exits
END CYCLE
```

### Ownership Rules

- `GammaStrategy` / `ScalpingStrategy`: entry-only decisions (`BUY/WAIT/NO TRADE`)
- `TrapFilterService`: pre-entry risk shaping (never emits `HOLD/SELL`)
- `ExitService`: active-trade lifecycle (`HOLD/SELL`)
- `DecisionEngine`: one final action per strategy per cycle

### Why this prevents conflicts

- No-position path never emits `HOLD/SELL`.
- Active-position path never emits `BUY/NO TRADE`.
- Session/stale guards short-circuit with explicit `WAIT` reasons.
- Final action is centralized and auditable through `DecisionTrace` logs.
