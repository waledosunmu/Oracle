"""
Execution Layer — CLOB order placement and position tracking.
PRD 2 §3 (EX-001)

Stubs for the Execution Engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class OrderStatus(StrEnum):
    PENDING = "pending"
    OPEN = "open"
    MATCHED = "matched"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass
class PlacedOrder:
    order_id: str
    market_id: str
    token_id: str
    side: str           # "BUY" (YES) or "SELL" (BUY NO)
    size: float
    limit_price: float
    status: OrderStatus = OrderStatus.PENDING
    filled_size: float = 0.0
    placed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class ExecutionEngine:
    """
    TODO (PRD 2): Implements CLOB L2 order placement, fill monitoring,
    position reconciliation, and emergency position closure.
    """

    async def place_order(self, trade) -> PlacedOrder:  # type: ignore[type-arg]
        raise NotImplementedError("PRD 2 ExecutionEngine not yet implemented")

    async def cancel_order(self, order_id: str) -> bool:
        raise NotImplementedError

    async def get_positions(self) -> list[dict]:
        raise NotImplementedError

    async def close_all_positions(self, reason: str) -> int:
        raise NotImplementedError
