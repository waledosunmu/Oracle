"""
Decision Engine — Position sizing & risk checks.
PRD 2 §2 (DE-001)

Stubs for the Decision & Execution Engine.
Full implementation follows PRD 1 completion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class RejectionReason(StrEnum):
    EDGE_TOO_SMALL = "edge_too_small"
    LOW_CONFIDENCE = "low_confidence"
    MARKET_QUALITY_LOW = "market_quality_low"
    POSITION_LIMIT = "position_limit"
    BANKROLL_LIMIT = "bankroll_limit"
    MARKET_CLOSED = "market_closed"
    ALREADY_PRICED_IN = "already_priced_in"
    COOLDOWN_ACTIVE = "cooldown_active"


@dataclass
class PositionSizeResult:
    market_id: str
    recommended_size_usdc: float
    fraction_of_bankroll: float
    kelly_fraction: float
    edge: float
    probability: float
    current_price: float
    notes: str = ""


@dataclass
class RiskCheckResult:
    passed: bool
    rejection_reason: RejectionReason | None = None
    details: str = ""


@dataclass
class ApprovedTrade:
    market_id: str
    direction: str          # "YES" or "NO"
    size_usdc: float
    limit_price: float
    probability: float
    edge: float
    signal_id: str
    approved_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class DecisionEngine:
    """
    TODO (PRD 2): Implements Kelly criterion sizing, multi-layer risk checks,
    exposure limits, and trade approval workflow.
    """

    async def evaluate(self, signal) -> ApprovedTrade | None:  # type: ignore[type-arg]
        raise NotImplementedError("PRD 2 DecisionEngine not yet implemented")

    async def size_position(self, edge: float, prob: float, bankroll: float) -> PositionSizeResult:
        raise NotImplementedError

    async def check_risk(self, trade: ApprovedTrade) -> RiskCheckResult:
        raise NotImplementedError
