# Project Oracle

Automated Polymarket prediction market trading system.

Oracle monitors market data, ingests news signals, estimates probabilities with local LLMs, and (in later phases) executes trades autonomously on the Polymarket CLOB.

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

**Stack:** Python 3.12 · asyncio · SQLAlchemy (async) · Alembic · structlog · httpx · websockets · sentence-transformers · Ollama (local LLMs) · pydantic-settings

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Docker + Docker Compose | PostgreSQL 16 + TimescaleDB + Redis 7 |
| [uv](https://docs.astral.sh/uv/) | Python package manager |
| [Ollama](https://ollama.com) | Local LLM inference |
| Python 3.12 | Managed by uv |

---

## Quick Start

```bash
# 1. Clone and enter the project
cd /Users/waledosunmu/Documents/personal_projects/oracle

# 2. Copy and configure environment
cp .env.example .env
# Edit .env — DB/Redis defaults work out of the box with docker-compose

# 3. Install dependencies
uv sync --extra dev

# 4. Start infrastructure
make up

# 5. Run database migrations
make migrate

# 6. Pull Ollama models
ollama pull llama3.3:70b-instruct-q4_K_M
ollama pull qwen2.5:32b
ollama pull llama3.1:8b

# 7. Validate setup
uv run python scripts/check_setup.py

# 8. Run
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
│   ├── llm_estimator.py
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
| `POLYMARKET_PRIVATE_KEY` | EVM private key for CLOB L2 order signing (PRD 2) |
| `POLYMARKET_API_KEY/SECRET/PASSPHRASE` | CLOB API credentials |
| `OLLAMA_HOST` | Ollama base URL (default: `http://localhost:11434`) |
| `FRED_API_KEY` | FRED API key for economic calendar signals |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token (PRD 2) |
| `TRADING_MODE` | `manual` · `semi_auto` · `full_auto` |
| `BANKROLL_PHASE` | `phase_1` (≥8% edge) · `phase_2` (≥6%) · `phase_3` (≥5%) |

---

## Knowledge Base

Cross-session documentation lives in the repo root:

| File | Purpose |
|---|---|
| `CONTEXT.md` | Permanent project context — Polymarket API summary, design decisions, risk parameters |
| `PLAN.md` | Implementation roadmap with checked-off progress |
| `MEMORY.md` | Session state — what's done, what's next, blockers |
| `LESSONS.md` | Design decisions and gotchas captured as they're discovered |
| `USER_ACTIONS.md` | Manual steps required from the user, organised by phase |
| `docs/api-reference.md` | Condensed Polymarket API reference |

---

## Implementation Status

- **PRD 1 (Market Data + Signal Intelligence):** ✅ Complete
- **PRD 2 (Decision + Execution):** 🔲 Stubbed — next
- **PRD 3 (Wallet Intelligence + Copy Trading):** 🔲 Stubbed
