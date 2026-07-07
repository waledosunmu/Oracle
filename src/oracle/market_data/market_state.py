"""
In-memory market state manager.
PRD 1 §2.1.2 — maintains current price, book, and derived metrics for all tracked markets.
Updated on every WebSocket event. Also writes price ticks to TimescaleDB.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from oracle.logging import get_logger

log = get_logger(__name__)


@dataclass
class MarketState:
    """Live state for a single market."""

    market_id: str
    yes_token_id: str
    no_token_id: str | None = None

    # Prices
    yes_price: float | None = None       # latest YES mid price
    no_price: float | None = None
    bid: float | None = None
    ask: float | None = None
    spread: float | None = None
    spread_pct: float | None = None
    last_trade_price: float | None = None

    # Order book depth (at ±2 ticks)
    bid_depth_2t: float = 0.0
    ask_depth_2t: float = 0.0
    bid_depth_5t: float = 0.0
    ask_depth_5t: float = 0.0

    # Historical
    price_1h_ago: float | None = None
    price_4h_ago: float | None = None
    price_24h_ago: float | None = None

    # Timestamps
    last_updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_book_update_at: datetime | None = None

    @property
    def change_1h_pct(self) -> float | None:
        if self.yes_price is None or self.price_1h_ago is None or self.price_1h_ago == 0:
            return None
        return (self.yes_price - self.price_1h_ago) / self.price_1h_ago

    @property
    def change_24h_pct(self) -> float | None:
        if self.yes_price is None or self.price_24h_ago is None or self.price_24h_ago == 0:
            return None
        return (self.yes_price - self.price_24h_ago) / self.price_24h_ago

    def update_price(self, yes_price: float, ts: datetime | None = None) -> None:
        """Update the market's price. `yes_price` must already be YES-normalised
        (callers convert NO-token prices via 1 - price before calling)."""
        self.yes_price = yes_price
        self.no_price = round(1.0 - yes_price, 4) if yes_price is not None else None
        self.last_updated_at = ts or datetime.now(UTC)

    def update_book(self, bid: float, ask: float, ts: datetime | None = None) -> None:
        self.bid = bid
        self.ask = ask
        if bid and ask:
            self.spread = round(ask - bid, 4)
            mid = (bid + ask) / 2
            self.spread_pct = round(self.spread / mid, 4) if mid else None
        self.last_book_update_at = ts or datetime.now(UTC)


# Type alias for price alert callbacks
AlertCallback = Callable[[str, float, float], None]


class MarketStateManager:
    """
    Central in-memory store for all tracked market states.
    Thread-safe via asyncio (single event loop).
    """

    def __init__(self) -> None:
        self._states: dict[str, MarketState] = {}
        # token_id → market_id reverse lookup (WebSocket sends token_id events)
        self._token_to_market: dict[str, str] = {}
        self._alert_callbacks: list[AlertCallback] = []
        self._price_history: dict[str, list[tuple[datetime, float]]] = {}
        self._db_write_queue: asyncio.Queue = asyncio.Queue(maxsize=10_000)

    def register_market(
        self,
        market_id: str,
        yes_token_id: str,
        no_token_id: str | None = None,
    ) -> MarketState:
        """Register a market for tracking."""
        state = self._states.get(market_id)
        if state is None:
            state = MarketState(
                market_id=market_id,
                yes_token_id=yes_token_id,
                no_token_id=no_token_id,
            )
            self._states[market_id] = state
            self._token_to_market[yes_token_id] = market_id
            if no_token_id:
                self._token_to_market[no_token_id] = market_id
            log.debug("market_registered", market_id=market_id)
        return state

    def get(self, market_id: str) -> MarketState | None:
        return self._states.get(market_id)

    def get_by_token(self, token_id: str) -> MarketState | None:
        market_id = self._token_to_market.get(token_id)
        if market_id:
            return self._states.get(market_id)
        return None

    def all_market_ids(self) -> list[str]:
        return list(self._states.keys())

    def all_token_ids(self) -> list[str]:
        return list(self._token_to_market.keys())

    def add_alert_callback(self, cb: AlertCallback) -> None:
        """Register a callback: cb(market_id, old_price, new_price)."""
        self._alert_callbacks.append(cb)

    def _token_side(self, state: MarketState, token_id: str) -> str:
        return "YES" if token_id == state.yes_token_id else "NO"

    def on_price_event(
        self,
        token_id: str,
        price: float,
        ts: datetime | None = None,
    ) -> MarketState | None:
        """
        Handle an incoming price for a token (mid-price derived from book
        snapshots). Normalises NO-token prices to the YES side, updates state,
        records history, fires alert callbacks, and queues a DB tick.
        """
        state = self.get_by_token(token_id)
        if state is None:
            return None

        side = self._token_side(state, token_id)
        yes_price = round(1.0 - price, 4) if side == "NO" else price

        old_price = state.yes_price
        if old_price is not None and yes_price == old_price:
            # No change — refresh the timestamp but skip history/DB/alerts.
            state.last_updated_at = ts or datetime.now(UTC)
            return state

        state.update_price(yes_price, ts)

        now = ts or datetime.now(UTC)

        # Maintain price history ring buffer (keep last 24h, YES-normalised)
        history = self._price_history.setdefault(state.market_id, [])
        history.append((now, yes_price))
        cutoff = now.timestamp() - 86400  # 24h
        self._price_history[state.market_id] = [
            (t, p) for t, p in history if t.timestamp() > cutoff
        ]
        self._update_historical_prices(state)

        # Queue tick for DB persistence (non-blocking; raw token price + side)
        try:
            self._db_write_queue.put_nowait(
                {
                    "market_id": state.market_id,
                    "token_id": token_id,
                    "price": price,
                    "side": side,
                    "timestamp": now,
                }
            )
        except asyncio.QueueFull:
            log.warning("db_write_queue_full", market_id=state.market_id)

        # Fire alert callbacks (YES-normalised prices)
        if old_price is not None:
            for cb in self._alert_callbacks:
                try:
                    cb(state.market_id, old_price, yes_price)
                except Exception as exc:
                    log.error("alert_callback_error", error=str(exc))

        return state

    def on_trade_event(
        self,
        token_id: str,
        price: float,
        ts: datetime | None = None,
    ) -> MarketState | None:
        """Handle a last_trade_price event — updates the YES-normalised
        last trade price without touching the mid-price series."""
        state = self.get_by_token(token_id)
        if state is None:
            return None
        side = self._token_side(state, token_id)
        state.last_trade_price = round(1.0 - price, 4) if side == "NO" else price
        state.last_updated_at = ts or datetime.now(UTC)
        return state

    def on_book_event(
        self,
        token_id: str,
        bids: list[dict],
        asks: list[dict],
        ts: datetime | None = None,
    ) -> MarketState | None:
        """Handle an incoming book snapshot. A NO-token book is converted to
        the YES side (yes_bid = 1 - no_ask, yes_ask = 1 - no_bid)."""
        state = self.get_by_token(token_id)
        if state is None:
            return None

        try:
            best_bid = max((float(b["price"]) for b in bids), default=None)
            best_ask = min((float(a["price"]) for a in asks), default=None)
        except (KeyError, TypeError, ValueError):
            return state

        if best_bid and best_ask:
            if self._token_side(state, token_id) == "NO":
                best_bid, best_ask = round(1.0 - best_ask, 4), round(1.0 - best_bid, 4)
            state.update_book(best_bid, best_ask, ts)

        return state

    def _update_historical_prices(self, state: MarketState) -> None:
        """Update 1h/4h/24h reference prices from ring buffer."""
        history = self._price_history.get(state.market_id, [])
        if not history:
            return
        now = datetime.now(UTC).timestamp()

        def price_at(seconds_ago: float) -> float | None:
            target = now - seconds_ago
            closest = min(history, key=lambda x: abs(x[0].timestamp() - target), default=None)
            if closest and abs(closest[0].timestamp() - target) < seconds_ago * 0.2:
                return closest[1]
            return None

        state.price_1h_ago = price_at(3600)
        state.price_4h_ago = price_at(14400)
        state.price_24h_ago = price_at(86400)

    # ── Tick persistence ──────────────────────────────────────────────────────

    async def run_db_writer(
        self,
        batch_size: int = 500,
        flush_interval_seconds: float = 2.0,
    ) -> None:
        """
        Drain the tick queue and batch-insert into the price_ticks hypertable.
        Runs until cancelled; flushes any buffered ticks on cancellation.
        """
        # Imported here to keep this module importable without DB config.
        from oracle.db import get_session
        from oracle.models import PriceTick

        log.info("db_tick_writer_started")
        buffer: list[dict] = []

        async def flush() -> None:
            nonlocal buffer
            if not buffer:
                return
            batch, buffer = buffer, []
            try:
                async with get_session() as session:
                    session.add_all(PriceTick(**row) for row in batch)
                log.debug("price_ticks_persisted", count=len(batch))
            except Exception as exc:
                log.error(
                    "price_tick_persist_failed", error=str(exc), dropped=len(batch)
                )

        while True:
            try:
                item = await asyncio.wait_for(
                    self._db_write_queue.get(), timeout=flush_interval_seconds
                )
                buffer.append(item)
                while len(buffer) < batch_size:
                    try:
                        buffer.append(self._db_write_queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break
            except TimeoutError:
                pass
            except asyncio.CancelledError:
                await flush()
                log.info("db_tick_writer_stopped")
                raise

            if buffer:
                await flush()
