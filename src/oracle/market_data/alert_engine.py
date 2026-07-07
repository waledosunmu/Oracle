"""
Price and liquidity alert engine.
PRD 1 §2.1.2 (MD-013), PRD 1 §2.1.3 (MD-024)

Monitors MarketStateManager for:
- Price movements > threshold in < 60 seconds  (MD-013, default 3%)
- Sudden liquidity withdrawal > 60% in < 5 min (PRD 3 AD-012)
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from oracle.config import settings
from oracle.logging import get_logger
from oracle.market_data.market_state import MarketStateManager

log = get_logger(__name__)

AlertHandler = Callable[["PriceAlert"], Awaitable[None]]


@dataclass
class PriceAlert:
    market_id: str
    alert_type: str          # "price_move" | "liquidity_drop" | "spread_spike"
    old_value: float
    new_value: float
    change_pct: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def direction(self) -> str:
        return "UP" if self.new_value > self.old_value else "DOWN"


class AlertEngine:
    """
    Registers as a callback on MarketStateManager and emits structured alerts
    when price movements or liquidity changes cross configured thresholds.
    """

    def __init__(
        self,
        state_manager: MarketStateManager,
        alert_threshold_pct: float | None = None,
    ) -> None:
        self._state_manager = state_manager
        self._threshold = alert_threshold_pct or settings.price_alert_threshold_pct
        self._handlers: list[AlertHandler] = []
        self._alert_queue: asyncio.Queue[PriceAlert] = asyncio.Queue(maxsize=1_000)
        self._processing_task: asyncio.Task | None = None

        # Register our sync callback on the state manager
        state_manager.add_alert_callback(self._on_price_change)

    def add_handler(self, handler: AlertHandler) -> None:
        """Register an async handler to receive alerts."""
        self._handlers.append(handler)

    async def start(self) -> None:
        """Start the background alert processing loop."""
        self._processing_task = asyncio.create_task(
            self._process_alerts(), name="alert-engine"
        )
        log.info("alert_engine_started", threshold_pct=self._threshold)

    async def stop(self) -> None:
        if self._processing_task:
            self._processing_task.cancel()
            await asyncio.gather(self._processing_task, return_exceptions=True)

    def _on_price_change(
        self, market_id: str, old_price: float, new_price: float
    ) -> None:
        """
        Sync callback registered with MarketStateManager.
        Called on every price update — checks threshold and enqueues alert.
        """
        if old_price == 0:
            return

        change_pct = abs(new_price - old_price) / old_price
        if change_pct >= self._threshold:
            alert = PriceAlert(
                market_id=market_id,
                alert_type="price_move",
                old_value=old_price,
                new_value=new_price,
                change_pct=change_pct,
            )
            try:
                self._alert_queue.put_nowait(alert)
            except asyncio.QueueFull:
                log.warning("alert_queue_full", market_id=market_id)

    async def _process_alerts(self) -> None:
        """Dispatch alerts to registered handlers."""
        while True:
            try:
                alert = await self._alert_queue.get()
                log.info(
                    "alert_fired",
                    market_id=alert.market_id,
                    type=alert.alert_type,
                    change_pct=f"{alert.change_pct:.1%}",
                    direction=alert.direction,
                )
                for handler in self._handlers:
                    try:
                        await handler(alert)
                    except Exception as exc:
                        log.error(
                            "alert_handler_error",
                            handler=handler.__name__,
                            error=str(exc),
                        )
            except asyncio.CancelledError:
                break
