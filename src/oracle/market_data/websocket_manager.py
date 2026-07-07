"""
CLOB WebSocket manager — real-time price and book updates.
PRD 1 §2.1.2

Maintains up to 6 parallel WebSocket connections (Polymarket recommended max).
Each connection subscribes to ~17 markets (100 markets / 6 connections).
Handles reconnection with exponential backoff: 1s, 2s, 4s, 8s, 16s, 30s (cap).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import UTC, datetime
from math import ceil

import websockets
from websockets.exceptions import ConnectionClosed, WebSocketException

from oracle.logging import get_logger
from oracle.market_data.market_state import MarketStateManager

log = get_logger(__name__)

WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
MAX_CONNECTIONS = 6
MAX_MARKETS_PER_CONNECTION = 20
BACKOFF_SEQUENCE = [1, 2, 4, 8, 16, 30]  # seconds


class WebSocketConnection:
    """Single WebSocket connection managing a subset of market token IDs."""

    def __init__(
        self,
        connection_id: int,
        token_ids: list[str],
        state_manager: MarketStateManager,
    ) -> None:
        self.connection_id = connection_id
        self.token_ids = token_ids
        self.state_manager = state_manager
        self._running = False
        self._reconnect_attempts = 0

    async def run(self) -> None:
        """Main loop: connect, subscribe, process messages, reconnect on failure."""
        self._running = True
        while self._running:
            try:
                await self._connect_and_listen()
                self._reconnect_attempts = 0  # reset on clean exit
            except (ConnectionClosed, WebSocketException, OSError) as exc:
                if not self._running:
                    break
                delay = BACKOFF_SEQUENCE[min(self._reconnect_attempts, len(BACKOFF_SEQUENCE) - 1)]
                log.warning(
                    "ws_reconnecting",
                    conn_id=self.connection_id,
                    attempt=self._reconnect_attempts + 1,
                    delay=delay,
                    error=str(exc),
                )
                self._reconnect_attempts += 1
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                self._running = False
                break

    async def _connect_and_listen(self) -> None:
        log.info(
            "ws_connecting",
            conn_id=self.connection_id,
            markets=len(self.token_ids),
        )
        async with websockets.connect(
            WS_URL,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        ) as ws:
            # Market-channel subscribe format (CLOB WSS):
            #   {"assets_ids": [...], "type": "market"}
            subscribe_msg = json.dumps(
                {
                    "assets_ids": self.token_ids,
                    "type": "market",
                }
            )
            await ws.send(subscribe_msg)
            log.info(
                "ws_subscribed",
                conn_id=self.connection_id,
                token_count=len(self.token_ids),
            )

            async for message in ws:
                if not self._running:
                    break
                await self._handle_frame(message)

    async def _handle_frame(self, raw: str | bytes) -> None:
        """A frame may contain a single event object or an array of events."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        events = data if isinstance(data, list) else [data]
        for event in events:
            if isinstance(event, dict):
                self._handle_event(event)

    @staticmethod
    def _parse_timestamp(raw_ts: object) -> datetime | None:
        """Polymarket WSS timestamps are epoch milliseconds (as strings)."""
        if not raw_ts:
            return None
        try:
            value = float(raw_ts)
        except (ValueError, TypeError):
            return None
        if value > 1e11:  # milliseconds (seconds would be ~1.7e9)
            value /= 1000.0
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (ValueError, OSError, OverflowError):
            return None

    def _handle_event(self, data: dict) -> None:
        event_type = data.get("event_type") or data.get("type")
        if event_type is None:
            return

        ts = self._parse_timestamp(data.get("timestamp") or data.get("ts"))
        token_id = data.get("asset_id") or data.get("token_id")

        if event_type == "book":
            # Full book snapshot — drives best bid/ask and the mid-price series.
            if token_id:
                state = self.state_manager.on_book_event(
                    token_id,
                    data.get("bids") or data.get("buys") or [],
                    data.get("asks") or data.get("sells") or [],
                    ts,
                )
                if state is not None and state.bid and state.ask:
                    # state.bid/ask are already YES-normalised, so report the
                    # mid against the YES token to avoid double inversion.
                    mid = round((state.bid + state.ask) / 2, 4)
                    self.state_manager.on_price_event(state.yes_token_id, mid, ts)

        elif event_type == "last_trade_price":
            price_raw = data.get("price")
            if token_id and price_raw is not None:
                with contextlib.suppress(ValueError, TypeError):
                    self.state_manager.on_trade_event(token_id, float(price_raw), ts)

        elif event_type == "price_change":
            # Order-book level changes. Without full book state these can't be
            # applied incrementally; the next `book` snapshot refreshes state.
            pass

    def stop(self) -> None:
        self._running = False

    def update_tokens(self, token_ids: list[str]) -> None:
        """Replace the tracked token list (triggers reconnect on next cycle)."""
        self.token_ids = token_ids


class WebSocketManager:
    """
    Manages up to MAX_CONNECTIONS parallel WebSocket connections.
    Distributes tracked markets across connections evenly.
    """

    def __init__(self, state_manager: MarketStateManager) -> None:
        self.state_manager = state_manager
        self._connections: list[WebSocketConnection] = []
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        """Start WebSocket connections for all currently registered markets.
        No-op if connections are already running (use reload() to resubscribe)."""
        if self._tasks:
            return

        token_ids = self.state_manager.all_token_ids()
        if not token_ids:
            log.warning("ws_no_markets_registered")
            return

        chunks = self._chunk_tokens(token_ids)
        for i, chunk in enumerate(chunks):
            conn = WebSocketConnection(i, chunk, self.state_manager)
            self._connections.append(conn)
            task = asyncio.create_task(conn.run(), name=f"ws-conn-{i}")
            self._tasks.append(task)

        log.info(
            "ws_manager_started",
            connections=len(self._connections),
            total_tokens=len(token_ids),
        )

    async def stop(self) -> None:
        """Gracefully stop all WebSocket connections."""
        for conn in self._connections:
            conn.stop()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._connections.clear()
        self._tasks.clear()
        log.info("ws_manager_stopped")

    async def reload(self) -> None:
        """Restart all connections with updated market list (e.g., after metadata refresh)."""
        await self.stop()
        await self.start()

    def _chunk_tokens(self, token_ids: list[str]) -> list[list[str]]:
        """Split tokens across MAX_CONNECTIONS connections."""
        n = min(MAX_CONNECTIONS, ceil(len(token_ids) / MAX_MARKETS_PER_CONNECTION))
        n = max(n, 1)
        chunk_size = ceil(len(token_ids) / n)
        return [token_ids[i : i + chunk_size] for i in range(0, len(token_ids), chunk_size)]

    @property
    def active_connection_count(self) -> int:
        return len([t for t in self._tasks if not t.done()])
