#!/usr/bin/env python
"""
Environment readiness checker.
Run:  uv run python scripts/check_setup.py

Validates:
  - PostgreSQL connection + TimescaleDB extension + migrated schema
  - Redis connection
  - Anthropic (Claude) API access
  - Polymarket Gamma API (unauthenticated)
  - Polymarket CLOB API (L1 unauthenticated)
  - FRED API key (if set)
  - sentence-transformers model import
"""

from __future__ import annotations

import asyncio
import sys

import httpx
from sqlalchemy import text

# Make sure the src package is on sys.path when run as a script
sys.path.insert(0, __file__.replace("/scripts/check_setup.py", "/src"))

from oracle.config import settings
from oracle.db import close_engine, engine
from oracle.logging import configure_logging
from oracle.redis_client import close_redis, get_redis

configure_logging("INFO", "console")

OK = "\033[92m✓\033[0m"
FAIL = "\033[91m✗\033[0m"
WARN = "\033[93m⚠\033[0m"
SKIP = "\033[90m–\033[0m"


def _status(symbol: str, label: str, detail: str = "") -> None:
    suffix = f"  {detail}" if detail else ""
    print(f"  {symbol}  {label}{suffix}")


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


EXPECTED_TABLES = {
    "markets", "price_ticks", "signals", "calibration_log", "base_rates",
    "trading_wallets", "positions", "tracked_wallets", "wallet_baskets",
    "basket_members", "basket_signals",
}


async def check_postgres() -> bool:
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT version()"))
            version = result.scalar()

            # Check TimescaleDB
            ts_result = await conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname='timescaledb'")
            )
            ts_version = ts_result.scalar()

            # Check the schema actually exists (a stamped-but-empty migration
            # once passed this script — assert on real tables, not the stamp).
            tables_result = await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            )
            tables = {row[0] for row in tables_result}
            missing = EXPECTED_TABLES - tables

            hypertable_result = await conn.execute(
                text(
                    "SELECT count(*) FROM timescaledb_information.hypertables "
                    "WHERE hypertable_name = 'price_ticks'"
                )
            )
            is_hypertable = bool(hypertable_result.scalar())

        _status(OK, "PostgreSQL", version.split(",")[0] if version else "")
        if ts_version:
            _status(OK, "TimescaleDB", f"v{ts_version}")
        else:
            _status(WARN, "TimescaleDB", "extension not installed — run: make migrate")

        if missing:
            _status(FAIL, "Schema", f"missing tables {sorted(missing)} — run: make migrate")
            return False
        if not is_hypertable:
            _status(FAIL, "Schema", "price_ticks is not a hypertable — run: make migrate")
            return False
        _status(OK, "Schema", f"{len(EXPECTED_TABLES)} tables, price_ticks hypertable")
        return True
    except Exception as exc:
        _status(FAIL, "PostgreSQL", str(exc))
        return False


async def check_redis() -> bool:
    try:
        redis = await get_redis()
        await redis.ping()  # type: ignore[misc]
        info = await redis.info("server")
        version = info.get("redis_version", "?")
        _status(OK, "Redis", f"v{version}  ping=pong")
        return True
    except Exception as exc:
        _status(FAIL, "Redis", str(exc))
        return False


async def check_anthropic() -> bool:
    import os

    key_configured = bool(
        settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
    )
    try:
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(
            api_key=settings.anthropic_api_key or None, timeout=15.0
        )
        model = await client.models.retrieve(settings.llm_primary_model)
        _status(OK, "Anthropic API", f"primary model: {model.id}")
        return True
    except Exception as exc:
        if not key_configured:
            _status(
                WARN,
                "Anthropic API",
                "no ANTHROPIC_API_KEY set — signal estimation disabled "
                "(market data still works)",
            )
            return True
        _status(FAIL, "Anthropic API", str(exc))
        return False


async def check_polymarket_gamma() -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://gamma-api.polymarket.com/markets",
                params={"limit": 1, "active": "true"},
                headers={"User-Agent": "Oracle/0.1"},
            )
            resp.raise_for_status()
            data = resp.json()
            count = len(data) if isinstance(data, list) else 0
        _status(OK, "Polymarket Gamma API", f"returned {count} market(s)")
        return True
    except Exception as exc:
        _status(FAIL, "Polymarket Gamma API", str(exc))
        return False


async def check_polymarket_clob() -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://clob.polymarket.com/markets",
                headers={"User-Agent": "Oracle/0.1"},
            )
            resp.raise_for_status()
        _status(OK, "Polymarket CLOB API (L1)")
        return True
    except Exception as exc:
        _status(FAIL, "Polymarket CLOB API", str(exc))
        return False


async def check_fred() -> bool:
    if not settings.fred_api_key:
        _status(SKIP, "FRED API", "FRED_API_KEY not set — economic calendar disabled")
        return True
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://api.stlouisfed.org/fred/series",
                params={
                    "series_id": "CPIAUCSL",
                    "api_key": settings.fred_api_key,
                    "file_type": "json",
                },
            )
            resp.raise_for_status()
        _status(OK, "FRED API")
        return True
    except Exception as exc:
        _status(FAIL, "FRED API", str(exc))
        return False


def check_sentence_transformers() -> bool:
    try:
        from sentence_transformers import SentenceTransformer  # noqa: F401
        _status(OK, "sentence-transformers importable")
        return True
    except ImportError as exc:
        _status(FAIL, "sentence-transformers", str(exc))
        return False


def check_env_file() -> bool:
    from pathlib import Path

    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        _status(OK, ".env file present")
        return True
    else:
        _status(WARN, ".env file", "not found — copy .env.example to .env and fill in values")
        return False


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


async def run_checks() -> int:
    print("\n🔍  Oracle Environment Check\n")

    results: list[bool] = []

    print("Infrastructure:")
    results.append(await check_postgres())
    results.append(await check_redis())

    print("\nAI / LLM:")
    results.append(await check_anthropic())
    results.append(check_sentence_transformers())

    print("\nExternal APIs:")
    results.append(await check_polymarket_gamma())
    results.append(await check_polymarket_clob())
    results.append(await check_fred())

    print("\nProject setup:")
    results.append(check_env_file())

    await close_redis()
    await close_engine()

    passed = sum(results)
    total = len(results)
    print(f"\n{'✅' if passed == total else '⚠️ '}  {passed}/{total} checks passed\n")
    return 0 if passed == total else 1


if __name__ == "__main__":
    exit_code = asyncio.run(run_checks())
    sys.exit(exit_code)
