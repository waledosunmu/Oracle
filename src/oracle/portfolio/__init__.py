"""
Portfolio Manager — P&L tracking, exposure limits, drawdown monitor.
PRD 2 §4 (PO-001)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PortfolioSnapshot:
    total_usdc: float
    open_positions: int
    unrealised_pnl: float
    realised_pnl: float
    max_drawdown_pct: float
    daily_pnl: float


class PortfolioManager:
    """
    TODO (PRD 2): Tracks live P&L, enforces max-drawdown circuit breaker,
    manages position bookkeeping across all active markets.
    """

    async def get_snapshot(self) -> PortfolioSnapshot:
        raise NotImplementedError("PRD 2 PortfolioManager not yet implemented")

    async def record_fill(self, order_id: str, filled_price: float, filled_size: float) -> None:
        raise NotImplementedError

    async def trigger_circuit_breaker(self, reason: str) -> None:
        raise NotImplementedError
