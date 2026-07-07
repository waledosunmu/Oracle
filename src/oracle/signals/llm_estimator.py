"""
LLM Probability Estimator — Ollama.
PRD 1 §3.2.2-3 (SI-006)

Two-stage estimation:
  Stage 1 (fast screen): llama3.1:8b — determines if the signal is likely to
           move the market at all.  If score < 0.3 → skip full analysis.
  Stage 2 (full analysis): primary model (llama3.3:70b or qwen2.5:32b) —
           returns a structured JSON with probability, confidence, reasoning,
           and already_priced_in flag.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from oracle.config import settings
from oracle.logging import get_logger
from oracle.signals.queue import RawSignal

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

FAST_SCREEN_PROMPT = """\
You are a prediction market analyst.  A news signal has arrived.
Is this signal likely to move a political/economic prediction market?
Score relevance from 0.0 (irrelevant) to 1.0 (highly relevant).

Signal: {signal}

Respond with ONLY a JSON object: {{"relevance": <float>}}"""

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

Respond with ONLY a valid JSON object in this exact format:
{{
  "probability": <float between 0.0 and 1.0>,
  "confidence": <float between 0.0 and 1.0>,
  "already_priced_in": <true|false>,
  "reasoning": "<one or two concise sentences>"
}}

No other text. No markdown. Only the JSON object."""


# ---------------------------------------------------------------------------
# Data classes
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
    Calls Ollama for two-stage probability estimation.

    Uses the configured fast model for screening and primary/secondary
    models for full analysis.  Falls back to secondary if primary times out.
    """

    def __init__(self) -> None:
        self._ollama_base = settings.ollama_host.rstrip("/")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def estimate(
        self, request: EstimationRequest
    ) -> list[LLMEstimate]:
        """
        Run full two-stage estimation.

        Returns a list of estimates (one per model that succeeded).
        Returns [] if fast-screen says the signal is irrelevant.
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

        # Stage 2: full analysis — try primary then secondary
        estimates: list[LLMEstimate] = []
        for model in [settings.ollama_primary_model, settings.ollama_secondary_model]:
            est = await self._estimate_with_model(model, request)
            if est is not None:
                estimates.append(est)

        return estimates

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _fast_screen(self, signal_text: str) -> float:
        """Return relevance score 0-1.  Defaults to 1.0 on failure (pass through)."""
        prompt = FAST_SCREEN_PROMPT.format(signal=signal_text[:500])
        try:
            raw = await self._generate(settings.ollama_fast_model, prompt, max_tokens=50)
            data = self._extract_json(raw)
            return float(data.get("relevance", 1.0))
        except Exception as exc:
            log.debug("fast_screen_failed", error=str(exc))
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
            raw = await self._generate(model, prompt, max_tokens=300)
            data = self._extract_json(raw)
            return LLMEstimate(
                model_name=model,
                probability=float(data["probability"]),
                confidence=float(data["confidence"]),
                already_priced_in=bool(data.get("already_priced_in", False)),
                reasoning=str(data.get("reasoning", "")),
                raw_response=raw,
            )
        except Exception as exc:
            log.warning("llm_estimate_failed", model=model, error=str(exc))
            return None

    @retry(
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _generate(self, model: str, prompt: str, max_tokens: int = 300) -> str:
        async with httpx.AsyncClient(
            timeout=settings.ollama_timeout_seconds
        ) as client:
            resp = await client.post(
                f"{self._ollama_base}/api/generate",
                json={
                    "model": model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "num_predict": max_tokens,
                        "temperature": 0.1,  # low temp for factual probability estimates
                    },
                },
            )
            resp.raise_for_status()
            return resp.json()["response"]

    @staticmethod
    def _extract_json(text: str) -> dict:
        """Extract the first JSON object from a possibly-noisy LLM response."""
        # Try the whole string first
        stripped = text.strip()
        if stripped.startswith("{"):
            return json.loads(stripped)

        # Find JSON inside response
        match = re.search(r"\{[^{}]+\}", text, re.DOTALL)
        if match:
            return json.loads(match.group())

        raise ValueError(f"No JSON found in LLM response: {text[:200]!r}")
