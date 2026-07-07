"""
Market data scheduled tasks.
PRD 1 §2.1.1 (MD-004), PRD 1 §2.1.4 (MD-034)

Schedules:
  Every 5 min:  refresh market metadata from Gamma API
  Every 30 min: recompute quality scores for all tracked markets
  On startup:   initial fetch + WebSocket connections
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from oracle.config import settings
from oracle.db import get_session
from oracle.logging import get_logger
from oracle.market_data.alert_engine import AlertEngine
from oracle.market_data.clob_client import ClobClient
from oracle.market_data.gamma_client import GammaClient
from oracle.market_data.market_state import MarketStateManager
from oracle.market_data.quality_scorer import compute_quality_score
from oracle.market_data.websocket_manager import WebSocketManager
from oracle.models import Market

log = get_logger(__name__)


class MarketDataScheduler:
    """
    Orchestrates all PRD 1 Market Data Service scheduled tasks.
    Must be started with `await scheduler.start()` and stopped with `await scheduler.stop()`.
    """

    def __init__(self) -> None:
        self.state_manager = MarketStateManager()
        self.ws_manager = WebSocketManager(self.state_manager)
        self.alert_engine = AlertEngine(self.state_manager)
        self._tasks: list[asyncio.Task] = []
        self._running = False

    async def start(self) -> None:
        """Start all market data tasks. Spawns background tasks and returns."""
        self._running = True
        log.info("market_data_scheduler_starting")

        # Initial market fetch before WebSocket connects
        await self._refresh_markets()

        # Start WebSocket connections and the alert dispatcher
        await self.ws_manager.start()
        await self.alert_engine.start()

        # Schedule recurring tasks + the tick persistence writer
        self._tasks = [
            asyncio.create_task(
                self._run_every(
                    self._refresh_markets,
                    settings.market_metadata_refresh_seconds,
                    "market-metadata-refresh",
                ),
                name="market-metadata-refresh",
            ),
            asyncio.create_task(
                self._run_every(
                    self._refresh_quality_scores,
                    settings.quality_score_refresh_seconds,
                    "quality-score-refresh",
                ),
                name="quality-score-refresh",
            ),
            asyncio.create_task(
                self.state_manager.run_db_writer(), name="db-tick-writer"
            ),
        ]
        log.info("market_data_scheduler_started")

    async def stop(self) -> None:
        """Gracefully stop all tasks and WebSocket connections."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        await self.alert_engine.stop()
        await self.ws_manager.stop()
        log.info("market_data_scheduler_stopped")

    async def _run_every(
        self,
        fn: Callable[[], Awaitable[None]],
        interval_seconds: int,
        name: str,
    ) -> None:
        """Run an async function repeatedly at a fixed interval."""
        while self._running:
            await asyncio.sleep(interval_seconds)
            try:
                await fn()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.error(f"{name}_error", error=str(exc), exc_info=True)

    async def _refresh_markets(self) -> None:
        """
        Fetch all active markets from Gamma API, upsert into DB,
        register new markets with MarketStateManager.
        MD-001, MD-002, MD-003, MD-004
        """
        start = datetime.now(UTC)
        async with GammaClient() as gamma:
            raw_markets = await gamma.fetch_active_markets()

        if not raw_markets:
            log.warning("gamma_no_markets_returned")
            return

        parsed = [GammaClient.parse_market(r) for r in raw_markets if r.get("id")]
        # Track only live, orderable markets with token IDs
        tradeable = [
            m
            for m in parsed
            if m.get("token_ids")
            and m.get("active")
            and not m.get("closed")
            and m.get("accepting_orders")
        ]

        # Cap tracked markets — keep the highest-volume ones. Six WebSocket
        # connections comfortably cover ~100 markets (200 tokens).
        if len(tradeable) > settings.max_tracked_markets:
            tradeable.sort(key=lambda m: m.get("volume") or 0.0, reverse=True)
            tradeable = tradeable[: settings.max_tracked_markets]

        # Upsert into DB
        async with get_session() as session:
            for market_data in tradeable:
                stmt = (
                    insert(Market)
                    .values(
                        id=market_data["id"],
                        question=market_data["question"],
                        description=market_data.get("description"),
                        category=market_data.get("category"),
                        slug=market_data.get("slug"),
                        end_date=market_data.get("end_date"),
                        volume=market_data.get("volume"),
                        liquidity=market_data.get("liquidity"),
                        neg_risk=market_data.get("neg_risk", False),
                        tick_size=market_data.get("tick_size", 0.01),
                        token_ids=market_data.get("token_ids"),
                        resolution_source=market_data.get("resolution_source"),
                        active=market_data.get("active", True),
                        closed=market_data.get("closed", False),
                        archived=market_data.get("archived", False),
                        accepting_orders=market_data.get("accepting_orders", True),
                        metadata_=market_data.get("metadata_"),
                    )
                    .on_conflict_do_update(
                        index_elements=["id"],
                        set_={
                            "volume": market_data.get("volume"),
                            "liquidity": market_data.get("liquidity"),
                            "active": market_data.get("active", True),
                            "closed": market_data.get("closed", False),
                            "accepting_orders": market_data.get("accepting_orders", True),
                            "updated_at": text("now()"),
                        },
                    )
                )
                await session.execute(stmt)

        # Register with state manager (skips already-registered)
        new_count = 0
        for market_data in tradeable:
            token_ids = market_data.get("token_ids") or {}
            yes_token = token_ids.get("YES")
            no_token = token_ids.get("NO")
            if yes_token:
                existing = self.state_manager.get(market_data["id"])
                if existing is None:
                    self.state_manager.register_market(
                        market_data["id"], yes_token, no_token
                    )
                    new_count += 1

        elapsed = (datetime.now(UTC) - start).total_seconds()
        log.info(
            "markets_refreshed",
            total=len(tradeable),
            new_registered=new_count,
            elapsed_s=round(elapsed, 2),
        )

        # If we registered new markets, reload WebSocket connections
        if new_count > 0:
            await self.ws_manager.reload()

    async def _refresh_quality_scores(self) -> None:
        """
        Recompute quality scores for all tracked markets.
        MD-030, MD-034
        """
        async with get_session() as session:
            result = await session.execute(
                select(Market).where(Market.active == True, Market.closed == False)  # noqa: E712
            )
            markets = result.scalars().all()

        if not markets:
            return

        scores: list[tuple[str, int]] = []
        async with ClobClient() as clob:
            for market in markets:
                token_ids = market.token_ids or {}
                yes_token = token_ids.get("YES")
                order_book = None
                if yes_token:
                    order_book = await clob.get_order_book(yes_token)

                components = compute_quality_score(
                    volume=float(market.volume) if market.volume else None,
                    liquidity=float(market.liquidity) if market.liquidity else None,
                    order_book=order_book,
                    end_date=market.end_date,
                    resolution_source=market.resolution_source,
                    description=market.description,
                )
                scores.append((market.id, components.total))

                # Pace CLOB requests
                await asyncio.sleep(0.1)

        async with get_session() as session:
            for market_id, score in scores:
                await session.execute(
                    text(
                        "UPDATE markets SET market_quality_score = :score, "
                        "updated_at = now() WHERE id = :id"
                    ),
                    {"score": score, "id": market_id},
                )

        log.info("quality_scores_refreshed", count=len(scores))
