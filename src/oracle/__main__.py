"""
Oracle entry point.
Run with:  uv run python -m oracle
           uv run python -m oracle --mode signals   # PRD 1 only
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys

from oracle.config import settings
from oracle.db import close_engine
from oracle.logging import configure_logging, get_logger
from oracle.market_data.scheduler import MarketDataScheduler
from oracle.redis_client import close_redis, get_redis

log = get_logger(__name__)


async def run_prd1(stop_event: asyncio.Event) -> None:
    """Start all PRD 1 (Market Data + Signal Intelligence) services."""
    await get_redis()  # warm up connection pool

    from oracle.signals.economic_calendar import EconomicCalendar
    from oracle.signals.queue import SignalQueue
    from oracle.signals.rss_fetcher import RSSFetcher
    from oracle.signals.twitter_monitor import TwitterMonitor

    signal_queue = SignalQueue()
    scheduler = MarketDataScheduler()
    rss = RSSFetcher(signal_queue)
    econ = EconomicCalendar(signal_queue)
    twitter = TwitterMonitor(signal_queue)

    async with asyncio.TaskGroup() as tg:
        tg.create_task(scheduler.start(), name="market-data-scheduler")
        tg.create_task(rss.start(), name="rss-fetcher")
        tg.create_task(econ.start(), name="economic-calendar")
        tg.create_task(twitter.start(), name="twitter-monitor")
        tg.create_task(stop_event.wait(), name="stop-signal")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Oracle Polymarket Trader")
    parser.add_argument(
        "--mode",
        choices=["all", "signals", "market-data"],
        default="all",
        help="Which subsystems to start",
    )
    args = parser.parse_args()

    configure_logging(settings.log_level, settings.log_format)
    log.info(
        "oracle_starting",
        mode=args.mode,
        env=settings.log_level,
        bankroll_phase=settings.bankroll_phase,
    )

    stop_event = asyncio.Event()

    def _handle_signal(sig: int, _frame) -> None:  # type: ignore[type-arg]
        log.info("shutdown_signal_received", signal=sig)
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _handle_signal, sig, None)

    try:
        await run_prd1(stop_event)
    except* KeyboardInterrupt:
        log.info("keyboard_interrupt")
    except* Exception as eg:
        for exc in eg.exceptions:
            log.error("fatal_error", error=str(exc), exc_info=exc)
        sys.exit(1)
    finally:
        log.info("oracle_shutting_down")
        await close_redis()
        await close_engine()
        log.info("oracle_stopped")


if __name__ == "__main__":
    asyncio.run(main())
