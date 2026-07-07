"""
Market quality scorer.
PRD 1 §2.1.4

Computes a composite quality score (0–100) for each tracked market.
Markets scoring < 40 are excluded from all strategies.

Score components:
  authentic_volume  30%
  book_depth        25%
  spread            20%
  resolution_clarity 15%
  time_to_expiry    10%
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from oracle.logging import get_logger
from oracle.market_data.clob_client import OrderBook

log = get_logger(__name__)

MIN_QUALITY_SCORE = 40
MIN_AUTHENTICATED_VOLUME = 50_000   # $50K for deep liquidity (PRD 3 WD-001)


@dataclass
class QualityComponents:
    authentic_volume_score: float  # 0-30
    book_depth_score: float        # 0-25
    spread_score: float            # 0-20
    resolution_clarity_score: float  # 0-15
    time_to_expiry_score: float    # 0-10
    total: int

    def as_dict(self) -> dict:
        return {
            "authentic_volume": self.authentic_volume_score,
            "book_depth": self.book_depth_score,
            "spread": self.spread_score,
            "resolution_clarity": self.resolution_clarity_score,
            "time_to_expiry": self.time_to_expiry_score,
            "total": self.total,
        }


def compute_quality_score(
    volume: float | None,
    liquidity: float | None,
    order_book: OrderBook | None,
    end_date: datetime | None,
    resolution_source: str | None,
    description: str | None,
    recent_trades_count: int = 0,
    price_moving_trades_count: int = 0,
) -> QualityComponents:
    """
    Score 0–100. Markets below MIN_QUALITY_SCORE (40) are excluded.

    Args:
        volume: 24h trading volume in USDC
        liquidity: current liquidity in USDC
        order_book: current order book snapshot
        end_date: market resolution date
        resolution_source: resolution source description
        description: market description text
        recent_trades_count: total trades in last 24h
        price_moving_trades_count: trades that actually moved the price
    """

    # ── 1. Authentic volume score (30 pts) ────────────────────────────────────
    auth_vol_score = 0.0
    v = volume or 0.0
    if v >= 500_000:
        auth_vol_score = 30.0
    elif v >= 100_000:
        auth_vol_score = 20.0 + (v - 100_000) / 400_000 * 10
    elif v >= 50_000:
        auth_vol_score = 10.0 + (v - 50_000) / 50_000 * 10
    elif v >= 10_000:
        auth_vol_score = (v / 50_000) * 10

    # Penalise if low price-moving ratio (wash trade signal)
    if recent_trades_count > 10 and price_moving_trades_count > 0:
        ratio = price_moving_trades_count / recent_trades_count
        if ratio < 0.5:
            auth_vol_score *= ratio / 0.5  # scale down proportionally

    # ── 2. Book depth score (25 pts) ──────────────────────────────────────────
    depth_score = 0.0
    if order_book is not None:
        depth = order_book.depth_at(ticks=2)
        total_depth = depth["bid_depth"] + depth["ask_depth"]
        if total_depth >= 20_000:
            depth_score = 25.0
        elif total_depth >= 10_000:
            depth_score = 15.0 + (total_depth - 10_000) / 10_000 * 10
        elif total_depth >= 5_000:
            depth_score = 5.0 + (total_depth - 5_000) / 5_000 * 10
        else:
            depth_score = (total_depth / 5_000) * 5
    elif liquidity:
        # Fall back to liquidity if no book available
        depth_score = min(25.0, (liquidity / 20_000) * 25)

    # ── 3. Spread score (20 pts) ──────────────────────────────────────────────
    spread_score = 0.0
    if order_book is not None and order_book.spread_pct is not None:
        s = order_book.spread_pct
        if s <= 0.01:       # ≤ 1%
            spread_score = 20.0
        elif s <= 0.02:     # ≤ 2%
            spread_score = 15.0
        elif s <= 0.03:     # ≤ 3%
            spread_score = 10.0
        elif s <= 0.05:     # ≤ 5%
            spread_score = 5.0
        # > 5% = 0

    # ── 4. Resolution clarity score (15 pts) ──────────────────────────────────
    clarity_score = 7.5  # default: uncertain
    if resolution_source and description:
        lower = (resolution_source + description).lower()
        # Penalise vague resolution
        vague_terms = ["unclear", "discretion", "may", "might", "subjective"]
        clear_terms = ["resolves yes if", "resolves no if", "official", "announced", "reported by"]

        vague_count = sum(1 for t in vague_terms if t in lower)
        clear_count = sum(1 for t in clear_terms if t in lower)

        if vague_count == 0 and clear_count >= 2:
            clarity_score = 15.0
        elif vague_count == 0 and clear_count >= 1:
            clarity_score = 12.0
        elif vague_count >= 2:
            clarity_score = 3.0
        elif vague_count == 1:
            clarity_score = 5.0

    # ── 5. Time to expiry score (10 pts) ──────────────────────────────────────
    expiry_score = 5.0  # default: no date
    if end_date is not None:
        now = datetime.now(UTC)
        days_remaining = (end_date - now).total_seconds() / 86400
        if days_remaining < 0:
            expiry_score = 0.0    # already expired
        elif days_remaining <= 1:
            expiry_score = 2.0    # expiring imminently — avoid
        elif days_remaining <= 7:
            expiry_score = 8.0    # sweet spot: enough time to trade
        elif days_remaining <= 30:
            expiry_score = 10.0   # ideal window
        elif days_remaining <= 90:
            expiry_score = 7.0
        else:
            expiry_score = 5.0    # too far out — limited signal

    total = int(
        auth_vol_score
        + depth_score
        + spread_score
        + clarity_score
        + expiry_score
    )
    total = min(total, 100)

    return QualityComponents(
        authentic_volume_score=round(auth_vol_score, 1),
        book_depth_score=round(depth_score, 1),
        spread_score=round(spread_score, 1),
        resolution_clarity_score=round(clarity_score, 1),
        time_to_expiry_score=round(expiry_score, 1),
        total=total,
    )


def is_tradeable(score: int) -> bool:
    """True if market meets minimum quality threshold."""
    return score >= MIN_QUALITY_SCORE
