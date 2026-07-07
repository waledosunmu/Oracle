"""
Oracle entry point.
Run with:  uv run python -m oracle
           uv run python -m oracle --mode market-data   # market data only
           uv run python -m oracle --mode signals       # signal ingestion only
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


async def run_prd1(stop_event: asyncio.Event, mode: str = "all") -> None:
    """
    Start PRD 1 services, wait for the stop signal, then shut them down.
    Every service follows the same lifecycle: `start()` spawns background
    tasks and returns; `stop()` cancels them.
    """
    await get_redis()  # warm up connection pool

    from oracle.signals.economic_calendar import EconomicCalendar
    from oracle.signals.queue import SignalQueue
    from oracle.signals.rss_fetcher import RSSFetcher
    from oracle.signals.twitter_monitor import TwitterMonitor

    services: list = []
    if mode in ("all", "market-data"):
        services.append(MarketDataScheduler())
    if mode in ("all", "signals"):
        signal_queue = SignalQueue()
        services.extend(
            [
                RSSFetcher(signal_queue),
                EconomicCalendar(signal_queue),
                TwitterMonitor(signal_queue),
            ]
        )

    started: list = []
    try:
        for service in services:
            await service.start()
            started.append(service)
        log.info("oracle_running", services=[type(s).__name__ for s in started])
        await stop_event.wait()
    finally:
        for service in reversed(started):
            try:
                await service.stop()
            except Exception as exc:
                log.error(
                    "service_stop_error", service=type(service).__name__, error=str(exc)
                )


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
        log_level=settings.log_level,
        bankroll_phase=settings.bankroll_phase,
    )

    stop_event = asyncio.Event()

    def _handle_signal(sig: int) -> None:
        log.info("shutdown_signal_received", signal=sig)
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _handle_signal, sig)

    exit_code = 0
    try:
        await run_prd1(stop_event, mode=args.mode)
    except KeyboardInterrupt:
        log.info("keyboard_interrupt")
    except Exception as exc:
        log.error("fatal_error", error=str(exc), exc_info=exc)
        exit_code = 1
    finally:
        log.info("oracle_shutting_down")
        await close_redis()
        await close_engine()
        log.info("oracle_stopped")

    if exit_code:
        sys.exit(exit_code)


def main_cli() -> None:
    """Console-script entry point (see [project.scripts] in pyproject.toml)."""
    asyncio.run(main())


if __name__ == "__main__":
    main_cli()
