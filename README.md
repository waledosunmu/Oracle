# Project Oracle

Automated Polymarket prediction market trading system.

Oracle monitors market data, ingests news signals, estimates probabilities with a Claude model ensemble, and (in later phases) executes trades on the Polymarket CLOB.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────┐
│  PRD 1 — Market Data & Signal Intelligence (done)   │
│  ┌───────────────────┐  ┌──────────────────────┐   │
│  │  Market Data      │  │  Signal Intelligence  │   │
│  │  Gamma API        │  │  RSS + FRED feeds     │   │
│  │  CLOB REST/WSS    │  │  Semantic matching    │   │
│  │  Quality scorer   │  │  LLM estimation       │   │
│  │  Price alerts     │  │  Ensemble + calibrate │   │
│  └───────────────────┘  └──────────────────────┘   │
├─────────────────────────────────────────────────────┤
│  PRD 2 — Decision & Execution Engine (stub)         │
│  Kelly sizing · Risk gates · CLOB order placement   │
│  Portfolio tracker · Telegram bot                   │
├─────────────────────────────────────────────────────┤
│  PRD 3 — Wallet Intelligence & Copy Trading (stub)  │
│  Smart-money tracking · Basket consensus            │
│  On-chain monitoring · Wash trade defense           │
└─────────────────────────────────────────────────────┘
         │                          │
   PostgreSQL 16              Redis 7
   + TimescaleDB         (signal queue, cache)
```

**Stack:** Python 3.12 · asyncio · SQLAlchemy (async) · Alembic · structlog · httpx · websockets · sentence-transformers · Claude API (Anthropic) · pydantic-settings

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Docker + Docker Compose | PostgreSQL 16 + TimescaleDB + Redis 7 |
| [uv](https://docs.astral.sh/uv/) | Python package manager |
| Anthropic API key | Claude models for signal probability estimation |
| Python 3.12 | Managed by uv |

---

## Quick Start

```bash
# 1. Clone and enter the project
git clone https://github.com/waledosunmu/Oracle.git && cd Oracle

# 2. Copy and configure environment
cp .env.example .env
# Edit .env — DB/Redis defaults work out of the box with docker-compose.
# Set ANTHROPIC_API_KEY to enable signal probability estimation.

# 3. Install dependencies
uv sync --extra dev

# 4. Start infrastructure
make up

# 5. Run database migrations
make migrate

# 6. Validate setup
uv run python scripts/check_setup.py

# 7. Run
make run
```

---

## Development

```bash
make test       # pytest
make lint       # ruff check
make format     # ruff format
make typecheck  # mypy
make logs       # docker-compose logs -f
make down       # stop infrastructure
```

### Adding a new Alembic migration

```bash
make migrate-new name="describe_the_change"
make migrate
```

---

## Project Structure

```
src/oracle/
├── config.py            # Unified OracleConfig (pydantic-settings)
├── db.py                # Async SQLAlchemy engine + session factory
├── redis_client.py      # Redis connection pool
├── logging.py           # structlog configuration
├── models.py            # All ORM models (PRD 1/2/3)
├── market_data/         # PRD 1 §2 — Market Data Service
│   ├── gamma_client.py
│   ├── clob_client.py
│   ├── websocket_manager.py
│   ├── market_state.py
│   ├── quality_scorer.py
│   ├── alert_engine.py
│   └── scheduler.py
├── signals/             # PRD 1 §3 — Signal Intelligence
│   ├── queue.py
│   ├── rss_fetcher.py
│   ├── economic_calendar.py
│   ├── twitter_monitor.py  # stub — requires X API
│   ├── matcher.py
│   ├── llm_estimator.py   # Claude two-stage estimation
│   ├── ensemble.py
│   └── calibration.py
├── decision/            # PRD 2 — stub
├── execution/           # PRD 2 — stub
├── portfolio/           # PRD 2 — stub
├── telegram/            # PRD 2 — stub
├── wallet_intel/        # PRD 3 — stub
├── baskets/             # PRD 3 — stub
└── defense/             # PRD 3 — stub
```

---

## Configuration

All settings live in `.env` (see `.env.example`). Key variables:

| Variable | Description |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `REDIS_URL` | Redis connection string |
| `ANTHROPIC_API_KEY` | Claude API key for probability estimation |
| `LLM_PRIMARY_MODEL` | Primary estimator (default: `claude-sonnet-5`) |
| `LLM_FAST_MODEL` / `LLM_SECONDARY_MODEL` | Screen + cross-check models (default: `claude-haiku-4-5`) |
| `POLYMARKET_PRIVATE_KEY` | EVM private key for CLOB L2 order signing (PRD 2) |
| `POLYMARKET_API_KEY/SECRET/PASSPHRASE` | CLOB API credentials (PRD 2) |
| `FRED_API_KEY` | FRED API key for economic calendar signals |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token (PRD 2) |
| `TRADING_MODE` | `manual` · `semi_auto` · `full_auto` |
| `BANKROLL_PHASE` | `phase_1` (≥8% edge) · `phase_2` (≥6%) · `phase_3` (≥5%) |

---

## Documentation

`docs/api-reference.md` — condensed Polymarket API reference.

(Internal AI-assisted-development notes — `CONTEXT.md`, `PLAN.md`, `MEMORY.md`,
`LESSONS.md`, `USER_ACTIONS.md`, `docs/roadmap-*.md` — are local-only and
gitignored.)

---

## Implementation Status

- **PRD 1 (Market Data + Signal Intelligence):** ✅ Complete
- **PRD 2 (Decision + Execution):** 🔲 Stubbed — next
- **PRD 3 (Wallet Intelligence + Copy Trading):** 🔲 Stubbed
