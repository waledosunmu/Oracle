"""
Wallet Intelligence — on-chain smart money tracker.
PRD 3 §2 (WI-001)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class WalletProfile:
    address: str
    display_name: str
    win_rate_30d: float
    roi_30d: float
    total_volume_30d: float
    active_positions: list[dict] = field(default_factory=list)
    last_updated: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class WalletSignal:
    """A trade action by a tracked smart-money wallet."""
    wallet_address: str
    market_id: str
    direction: str      # "YES" or "NO"
    size_usdc: float
    price: float
    confidence_multiplier: float  # based on wallet tier
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class WalletIntelligenceService:
    """
    TODO (PRD 3): Monitors on-chain CLOB activity for designated smart-money
    wallets.  Scores wallet performance and emits WalletSignal events.
    """

    async def start(self) -> None:
        raise NotImplementedError("PRD 3 WalletIntelligenceService not yet implemented")

    async def stop(self) -> None:
        raise NotImplementedError

    async def get_wallet_profile(self, address: str) -> WalletProfile | None:
        raise NotImplementedError

    async def get_active_signals(self) -> list[WalletSignal]:
        raise NotImplementedError
