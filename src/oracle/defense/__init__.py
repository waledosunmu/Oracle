"""
Defense — adversarial protection layer.
PRD 3 §4 (DF-001)

Detects wash trading, spoofing, soft front-running, and pump-and-dump
patterns in the order book and wallet activity streams.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ThreatType(StrEnum):
    WASH_TRADE = "wash_trade"
    SPOOFING = "spoofing"
    FRONT_RUN = "front_run"
    PUMP_AND_DUMP = "pump_and_dump"
    COORDINATED_WALLETS = "coordinated_wallets"


@dataclass
class ThreatSignal:
    market_id: str
    threat_type: ThreatType
    severity: float     # 0.0 – 1.0
    evidence: str
    recommend_pause: bool


class DefenseEngine:
    """
    TODO (PRD 3): Real-time adversarial detection.  Emits ThreatSignal events
    that can pause or reduce position sizing for affected markets.
    """

    async def start(self) -> None:
        raise NotImplementedError("PRD 3 DefenseEngine not yet implemented")

    async def stop(self) -> None:
        raise NotImplementedError

    async def assess_market(self, market_id: str) -> ThreatSignal | None:
        raise NotImplementedError

    async def is_market_safe(self, market_id: str) -> bool:
        raise NotImplementedError
