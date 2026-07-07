"""
Wallet Baskets — copy-trading strategy layer.
PRD 3 §3 (CB-001)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class BasketMemberStatus:
    wallet_address: str
    basket_name: str
    weight: float
    recent_win_rate: float
    is_active: bool


@dataclass
class BasketTradeSignal:
    basket_name: str
    market_id: str
    direction: str
    consensus_size_usdc: float
    participating_wallets: list[str]
    aggregate_confidence: float
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class BasketCopyTrader:
    """
    TODO (PRD 3): Aggregates WalletSignals across basket members to form
    consensus copy-trade signals.  Weighted by per-wallet performance.
    """

    async def start(self) -> None:
        raise NotImplementedError("PRD 3 BasketCopyTrader not yet implemented")

    async def stop(self) -> None:
        raise NotImplementedError

    async def get_basket_signal(
        self, basket_name: str, market_id: str
    ) -> BasketTradeSignal | None:
        raise NotImplementedError

    async def rebalance_weights(self) -> None:
        raise NotImplementedError
