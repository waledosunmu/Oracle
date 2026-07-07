"""Tests for market quality scorer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from oracle.market_data.clob_client import OrderBook
from oracle.market_data.quality_scorer import (
    QualityComponents,
    compute_quality_score,
    is_tradeable,
)


def _deep_book() -> OrderBook:
    """Order book with tight spread and good depth."""
    return OrderBook(
        token_id="test",
        bids=[{"price": "0.48", "size": "500"}, {"price": "0.47", "size": "800"}],
        asks=[{"price": "0.52", "size": "500"}, {"price": "0.53", "size": "800"}],
    )


def _thin_book() -> OrderBook:
    """Order book with very wide spread and almost no depth."""
    return OrderBook(
        token_id="test",
        bids=[{"price": "0.20", "size": "10"}],
        asks=[{"price": "0.80", "size": "10"}],
    )


def test_good_market_high_score():
    components = compute_quality_score(
        volume=200_000,
        liquidity=50_000,
        order_book=_deep_book(),
        end_date=datetime.now(UTC) + timedelta(days=30),
        resolution_source="AP News",
        description="Resolves YES if X wins. Official source: AP. Resolves yes if confirmed.",
        recent_trades_count=100,
        price_moving_trades_count=70,
    )
    assert isinstance(components, QualityComponents)
    assert components.total >= 40, f"Expected tradeable score, got {components.total}"


def test_thin_market_low_score():
    components = compute_quality_score(
        volume=500,
        liquidity=200,
        order_book=_thin_book(),
        end_date=datetime.now(UTC) + timedelta(days=5),
        resolution_source=None,
        description="Maybe.",
    )
    assert components.total < 40, f"Expected non-tradeable score, got {components.total}"


def test_is_tradeable_threshold():
    assert is_tradeable(40) is True
    assert is_tradeable(39) is False
    assert is_tradeable(100) is True
    assert is_tradeable(0) is False


def test_score_in_range():
    for fn_args in [
        dict(
            volume=200_000,
            liquidity=50_000,
            order_book=_deep_book(),
            end_date=datetime.now(UTC) + timedelta(days=30),
            resolution_source="AP",
            description="Resolves YES if confirmed.",
        ),
        dict(
            volume=500,
            liquidity=200,
            order_book=_thin_book(),
            end_date=None,
            resolution_source=None,
            description="Maybe.",
        ),
    ]:
        components = compute_quality_score(**fn_args)
        assert 0 <= components.total <= 100, f"Score {components.total} out of range"
