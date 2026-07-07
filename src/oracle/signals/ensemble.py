"""
Signal Ensemble — combines multiple LLM estimates into a single decision.
PRD 1 §3.2.4 (SI-007)

Confidence-weighted average of model probability estimates.
Flags signals for human review when models disagree excessively.
Calculates edge vs the current market price.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from oracle.config import settings
from oracle.logging import get_logger
from oracle.signals.llm_estimator import LLMEstimate
from oracle.signals.matcher import MarketMatch
from oracle.signals.queue import RawSignal

log = get_logger(__name__)


@dataclass
class ProcessedSignal:
    """
    The final output of the signal pipeline for a single (signal, market) pair.
    This is what gets written to the `signals` table and forwarded to PRD 2.
    """

    # Identity
    signal_id: str  # SHA-256 content hash of the raw signal
    market_id: str
    question: str
    current_price: float

    # Source
    raw_signal: RawSignal
    match_score: float  # semantic similarity to this market

    # Estimates from individual models
    estimates: list[LLMEstimate] = field(default_factory=list)

    # Ensemble output
    ensemble_probability: float = 0.0
    ensemble_confidence: float = 0.0
    edge_vs_market: float = 0.0          # ensemble_probability – current_price

    # Review flags
    already_priced_in: bool = False
    requires_human_review: bool = False
    model_disagreement: float = 0.0      # max spread across estimates

    # Metadata
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_actionable(self) -> bool:
        """
        True if:
        - Edge exceeds the configured threshold
        - Not flagged as already priced in
        - Does not require human review
        - Confidence is adequate
        """
        edge_threshold = settings.edge_threshold
        return (
            abs(self.edge_vs_market) >= edge_threshold
            and not self.already_priced_in
            and not self.requires_human_review
            and self.ensemble_confidence >= 0.5
        )

    @property
    def direction(self) -> str:
        if self.edge_vs_market > 0:
            return "YES"
        if self.edge_vs_market < 0:
            return "NO"
        return "FLAT"


class SignalEnsemble:
    """
    Combines LLMEstimate objects using confidence weighting.
    Applies disagreement detection and priced-in heuristics.
    """

    def process(
        self,
        raw_signal: RawSignal,
        market_match: MarketMatch,
        current_price: float,
        estimates: list[LLMEstimate],
    ) -> ProcessedSignal | None:
        """
        Returns a ProcessedSignal or None if there is insufficient data.
        """
        if not estimates:
            return None

        ensemble_prob, ensemble_conf = self._weighted_average(estimates)
        disagreement = self._max_spread(estimates)
        priced_in = self._any_priced_in(estimates)
        requires_review = (
            disagreement > settings.signal_llm_disagreement_threshold
        )

        edge = ensemble_prob - current_price

        ps = ProcessedSignal(
            signal_id=raw_signal.content_hash,
            market_id=market_match.market_id,
            question=market_match.question,
            current_price=current_price,
            raw_signal=raw_signal,
            match_score=market_match.score,
            estimates=estimates,
            ensemble_probability=ensemble_prob,
            ensemble_confidence=ensemble_conf,
            edge_vs_market=edge,
            already_priced_in=priced_in,
            requires_human_review=requires_review,
            model_disagreement=disagreement,
        )

        log.info(
            "signal_processed",
            market_id=market_match.market_id,
            prob=f"{ensemble_prob:.3f}",
            current_price=f"{current_price:.3f}",
            edge=f"{edge:+.3f}",
            confidence=f"{ensemble_conf:.2f}",
            disagreement=f"{disagreement:.3f}",
            actionable=ps.is_actionable,
            priced_in=priced_in,
        )

        return ps

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _weighted_average(estimates: list[LLMEstimate]) -> tuple[float, float]:
        """Confidence-weighted mean probability and mean confidence."""
        total_weight = sum(e.confidence for e in estimates)
        if total_weight == 0:
            probs = [e.probability for e in estimates]
            confs = [e.confidence for e in estimates]
            return sum(probs) / len(probs), sum(confs) / len(confs)

        weighted_prob = sum(e.probability * e.confidence for e in estimates) / total_weight
        mean_conf = total_weight / len(estimates)
        return weighted_prob, mean_conf

    @staticmethod
    def _max_spread(estimates: list[LLMEstimate]) -> float:
        """Maximum pairwise difference in probability estimates."""
        if len(estimates) < 2:
            return 0.0
        probs = sorted(e.probability for e in estimates)
        return probs[-1] - probs[0]

    @staticmethod
    def _any_priced_in(estimates: list[LLMEstimate]) -> bool:
        """True if a majority of models think the signal is priced in."""
        if not estimates:
            return False
        count = sum(1 for e in estimates if e.already_priced_in)
        return count > len(estimates) / 2
