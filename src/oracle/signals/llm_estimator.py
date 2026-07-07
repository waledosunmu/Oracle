"""
LLM Probability Estimator — Claude API.
PRD 1 §3.2.2-3 (SI-006)

Two-stage estimation:
  Stage 1 (fast screen): a cheap, fast model scores whether the signal is
           likely to move a market at all.  If score < threshold → skip.
  Stage 2 (full analysis): primary + secondary models each return a
           structured estimate with probability, confidence, reasoning,
           and an already_priced_in flag.  Two models feed the ensemble's
           disagreement check.

Responses are constrained with structured outputs (`messages.parse`), so
no hand-rolled JSON extraction is needed and probabilities are validated
into [0, 1] by the client before they reach the ensemble.
"""

from __future__ import annotations

from dataclasses import dataclass

from anthropic import AsyncAnthropic
from pydantic import BaseModel, Field

from oracle.config import settings
from oracle.logging import get_logger
from oracle.signals.queue import RawSignal

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

FAST_SCREEN_PROMPT = """\
You are a prediction market analyst. A news signal has arrived.
Is this signal likely to move a political/economic prediction market?
Score relevance from 0.0 (irrelevant) to 1.0 (highly relevant).

Signal: {signal}"""

PROBABILITY_ESTIMATION_PROMPT = """\
You are an expert prediction market analyst assessing the probability
that a YES outcome will occur on Polymarket.

Market question: {question}

Current market price (implied probability): {current_price:.1%}

Signal that arrived: {signal}

Relevant context: {context}

Your task:
1. Estimate the TRUE probability of YES given this signal.
2. Assess whether the signal is already priced in.
3. Rate your confidence (0.0 = guessing, 1.0 = very confident).
4. Give one or two concise sentences of reasoning."""


# ---------------------------------------------------------------------------
# Structured output schemas
# ---------------------------------------------------------------------------


class FastScreenResult(BaseModel):
    relevance: float = Field(ge=0.0, le=1.0)


class ProbabilityEstimateResult(BaseModel):
    probability: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    already_priced_in: bool
    reasoning: str


# ---------------------------------------------------------------------------
# Data classes (public interface — consumed by the ensemble and tests)
# ---------------------------------------------------------------------------


@dataclass
class LLMEstimate:
    model_name: str
    probability: float
    confidence: float
    already_priced_in: bool
    reasoning: str
    raw_response: str


@dataclass
class EstimationRequest:
    signal: RawSignal
    market_id: str
    question: str
    current_price: float
    context: str = ""


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class LLMEstimator:
    """
    Calls the Claude API for two-stage probability estimation.

    Uses the configured fast model for screening and the primary/secondary
    models for full analysis. The SDK retries rate limits and server errors
    automatically.
    """

    def __init__(self) -> None:
        self._client = AsyncAnthropic(
            api_key=settings.anthropic_api_key or None,
            timeout=settings.llm_timeout_seconds,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def estimate(self, request: EstimationRequest) -> list[LLMEstimate]:
        """
        Run full two-stage estimation.

        Returns a list of estimates (one per model that succeeded).
        Returns [] if the fast screen says the signal is irrelevant.
        """
        # Stage 1: fast screen
        relevance = await self._fast_screen(request.signal.raw_content)
        if relevance < settings.signal_fast_screen_threshold:
            log.debug(
                "signal_screened_out",
                relevance=relevance,
                signal_preview=request.signal.raw_content[:80],
            )
            return []

        # Stage 2: full analysis with primary + secondary models
        estimates: list[LLMEstimate] = []
        for model in [settings.llm_primary_model, settings.llm_secondary_model]:
            est = await self._estimate_with_model(model, request)
            if est is not None:
                estimates.append(est)

        return estimates

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _fast_screen(self, signal_text: str) -> float:
        """Return relevance score 0-1. Defaults to 1.0 on failure (fail-open)."""
        prompt = FAST_SCREEN_PROMPT.format(signal=signal_text[:500])
        try:
            response = await self._client.messages.parse(
                model=settings.llm_fast_model,
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
                output_format=FastScreenResult,
            )
            result = response.parsed_output
            if result is None:
                raise ValueError("no parsed output (refusal or truncation)")
            return result.relevance
        except Exception as exc:
            log.warning("fast_screen_failed", error=str(exc))
            return 1.0

    async def _estimate_with_model(
        self, model: str, req: EstimationRequest
    ) -> LLMEstimate | None:
        prompt = PROBABILITY_ESTIMATION_PROMPT.format(
            question=req.question,
            current_price=req.current_price,
            signal=req.signal.raw_content[:800],
            context=req.context[:400] if req.context else "None",
        )

        try:
            response = await self._client.messages.parse(
                model=model,
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
                output_format=ProbabilityEstimateResult,
            )
            result = response.parsed_output
            if result is None:
                raise ValueError("no parsed output (refusal or truncation)")
            raw_text = next(
                (b.text for b in response.content if b.type == "text"), ""
            )
            return LLMEstimate(
                model_name=model,
                probability=result.probability,
                confidence=result.confidence,
                already_priced_in=result.already_priced_in,
                reasoning=result.reasoning,
                raw_response=raw_text,
            )
        except Exception as exc:
            log.warning("llm_estimate_failed", model=model, error=str(exc))
            return None
