"""Tests for SignalMatcher (semantic matching)."""

from __future__ import annotations

import pytest

from oracle.signals.matcher import MarketMatch, SignalMatcher


MARKETS = [
    {
        "id": "election-2024",
        "question": "Will Candidate A win the 2024 US presidential election?",
        "description": "Resolves YES if A wins the Electoral College.",
    },
    {
        "id": "btc-100k",
        "question": "Will Bitcoin reach $100,000 by end of 2025?",
        "description": "Resolves YES if BTC/USD spot price hits 100000.",
    },
    {
        "id": "fed-rate-cut",
        "question": "Will the Federal Reserve cut rates in March 2025?",
        "description": "Resolves YES if the FOMC announces ≥25bp cut at March meeting.",
    },
]


@pytest.fixture
def matcher() -> SignalMatcher:
    return SignalMatcher()


@pytest.mark.asyncio
async def test_refresh_does_not_crash(matcher):
    await matcher.refresh_embeddings(MARKETS)
    assert matcher._state.embeddings is not None
    assert len(matcher._state.market_ids) == 3


@pytest.mark.asyncio
async def test_relevant_signal_matches(matcher):
    await matcher.refresh_embeddings(MARKETS)

    results = await matcher.match("Federal Reserve interest rate decision expected next month")
    ids = [r.market_id for r in results]
    assert "fed-rate-cut" in ids, f"Expected fed-rate-cut in matches, got {ids}"


@pytest.mark.asyncio
async def test_irrelevant_signal_no_match(matcher):
    await matcher.refresh_embeddings(MARKETS)
    # Threshold is high; football scores should not match financial markets
    results = await matcher.match(
        "Manchester United beats Arsenal 3-0 in Premier League",
        threshold=0.65,
    )
    assert results == []


@pytest.mark.asyncio
async def test_empty_markets_returns_empty(matcher):
    results = await matcher.match("anything")
    assert results == []


@pytest.mark.asyncio
async def test_scores_are_between_zero_and_one(matcher):
    await matcher.refresh_embeddings(MARKETS)
    results = await matcher.match("inflation CPI data release United States")
    for r in results:
        assert 0.0 <= r.score <= 1.0
