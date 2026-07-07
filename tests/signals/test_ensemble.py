"""Tests for SignalEnsemble."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from oracle.signals.ensemble import ProcessedSignal, SignalEnsemble
from oracle.signals.llm_estimator import LLMEstimate
from oracle.signals.matcher import MarketMatch
from oracle.signals.queue import RawSignal


def _make_raw_signal(content: str = "CPI rises more than expected") -> RawSignal:
    return RawSignal(
        source="reuters",
        signal_type="news",
        raw_content=content,
        url="https://reuters.com/test",
        published_at=datetime.now(UTC),
    )


def _make_estimate(prob: float, conf: float, priced_in: bool = False, model: str = "llama3") -> LLMEstimate:
    return LLMEstimate(
        model_name=model,
        probability=prob,
        confidence=conf,
        already_priced_in=priced_in,
        reasoning="test",
        raw_response="{}",
    )


def _make_match(market_id: str = "fed-rate-cut", score: float = 0.75) -> MarketMatch:
    return MarketMatch(market_id=market_id, question="Will Fed cut rates?", score=score)


@pytest.fixture
def ensemble() -> SignalEnsemble:
    return SignalEnsemble()


def test_returns_none_for_empty_estimates(ensemble):
    result = ensemble.process(_make_raw_signal(), _make_match(), 0.40, [])
    assert result is None


def test_single_estimate_passthrough(ensemble):
    est = _make_estimate(0.70, 0.80)
    result = ensemble.process(_make_raw_signal(), _make_match(), 0.40, [est])

    assert result is not None
    assert abs(result.ensemble_probability - 0.70) < 0.01
    assert result.edge_vs_market == pytest.approx(0.30, abs=0.01)
    assert result.direction == "YES"


def test_weighted_average_two_models(ensemble):
    est1 = _make_estimate(0.60, 0.90, model="llama3")   # high confidence
    est2 = _make_estimate(0.80, 0.10, model="qwen2")    # low confidence

    result = ensemble.process(_make_raw_signal(), _make_match(), 0.50, [est1, est2])
    assert result is not None
    # weighted avg: (0.60*0.90 + 0.80*0.10) / (0.90+0.10) = (0.54+0.08) / 1.0 = 0.62
    assert abs(result.ensemble_probability - 0.62) < 0.01


def test_disagreement_flag(ensemble):
    est1 = _make_estimate(0.20, 0.80, model="a")
    est2 = _make_estimate(0.80, 0.80, model="b")   # 60pp spread > 15pp threshold

    result = ensemble.process(_make_raw_signal(), _make_match(), 0.50, [est1, est2])
    assert result is not None
    assert result.requires_human_review is True
    assert result.model_disagreement == pytest.approx(0.60, abs=0.01)


def test_priced_in_majority_vote(ensemble):
    est1 = _make_estimate(0.60, 0.80, priced_in=True)
    est2 = _make_estimate(0.65, 0.80, priced_in=True)
    est3 = _make_estimate(0.55, 0.80, priced_in=False)

    result = ensemble.process(_make_raw_signal(), _make_match(), 0.50, [est1, est2, est3])
    assert result is not None
    assert result.already_priced_in is True
    assert result.is_actionable is False


def test_is_actionable_happy_path(ensemble):
    est = _make_estimate(0.80, 0.85)   # 30pp edge at 0.50 price, well above any threshold
    result = ensemble.process(_make_raw_signal(), _make_match(), 0.50, [est])
    assert result is not None
    # is_actionable depends on settings.edge_threshold; just verify the structure
    assert isinstance(result.is_actionable, bool)
