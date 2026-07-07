"""
Signal → Market Matcher using sentence-transformers.
PRD 1 §3.2.1 (SI-005)

Loads all-MiniLM-L6-v2 once at startup.  Pre-computes embeddings for every
active market question + description.  Uses cosine similarity to map each
incoming signal to the top-N most relevant markets.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import numpy as np
from sentence_transformers import SentenceTransformer

from oracle.logging import get_logger

log = get_logger(__name__)

# Threshold below which a market is considered irrelevant to the signal.
# Calibrated against all-MiniLM-L6-v2: genuinely-related signal↔market pairs
# score ~0.60-0.62; cross-category noise ≤0.36. 0.65 rejected real matches.
# Residual false positives are filtered by the LLM fast screen downstream.
DEFAULT_THRESHOLD = 0.50
TOP_N = 10  # maximum markets returned per signal


@dataclass
class MarketMatch:
    market_id: str
    question: str
    score: float  # cosine similarity 0-1


@dataclass
class MatcherState:
    market_ids: list[str] = field(default_factory=list)
    embeddings: np.ndarray | None = None
    questions: list[str] = field(default_factory=list)
    last_refresh: float = 0.0


class SignalMatcher:
    """
    Semantic matcher that maps a signal's text to the N most-relevant active markets.

    Thread-safety: SentenceTransformer.encode is GIL-bound so we run it in the
    default thread-pool executor to avoid blocking the asyncio event loop.
    """

    _model: SentenceTransformer | None = None  # class-level singleton

    def __init__(self) -> None:
        self._state = MatcherState()
        self._refresh_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Model lifecycle
    # ------------------------------------------------------------------

    @classmethod
    def _load_model(cls) -> SentenceTransformer:
        if cls._model is None:
            log.info("loading_sentence_transformer", model="all-MiniLM-L6-v2")
            cls._model = SentenceTransformer("all-MiniLM-L6-v2")
            log.info("sentence_transformer_loaded")
        return cls._model

    # ------------------------------------------------------------------
    # Embedding refresh
    # ------------------------------------------------------------------

    async def refresh_embeddings(
        self, markets: list[dict]
    ) -> None:
        """
        Called by the scheduler after a market metadata refresh.

        Args:
            markets: list of dicts with keys 'id', 'question', 'description'
        """
        async with self._refresh_lock:
            await asyncio.get_event_loop().run_in_executor(
                None, self._refresh_embeddings_sync, markets
            )

    def _refresh_embeddings_sync(self, markets: list[dict]) -> None:
        model = self._load_model()

        ids = []
        texts = []
        questions = []
        for m in markets:
            ids.append(m["id"])
            q = m.get("question", "")
            desc = m.get("description", "")
            # Concatenate question + first 200 chars of description
            combined = q + (" " + desc[:200] if desc else "")
            texts.append(combined)
            questions.append(q)

        if not texts:
            return

        embeddings = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)

        self._state.market_ids = ids
        self._state.embeddings = embeddings
        self._state.questions = questions
        self._state.last_refresh = time.time()
        log.info("embeddings_refreshed", market_count=len(ids))

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    async def match(
        self,
        signal_text: str,
        threshold: float = DEFAULT_THRESHOLD,
        top_n: int = TOP_N,
    ) -> list[MarketMatch]:
        """
        Returns the top-N markets most semantically similar to signal_text.

        Returns an empty list if no markets have been indexed yet.
        """
        if self._state.embeddings is None or len(self._state.market_ids) == 0:
            return []

        results = await asyncio.get_event_loop().run_in_executor(
            None, self._match_sync, signal_text, threshold, top_n
        )
        return results

    def _match_sync(
        self,
        signal_text: str,
        threshold: float,
        top_n: int,
    ) -> list[MarketMatch]:
        model = self._load_model()
        embeddings = self._state.embeddings
        if embeddings is None:
            return []

        signal_emb = model.encode([signal_text], normalize_embeddings=True)[0]
        scores: np.ndarray = embeddings @ signal_emb  # cosine sim (normalised)

        # Get top-N above threshold
        top_indices = np.argsort(scores)[::-1]
        matches = []
        for idx in top_indices[:top_n]:
            score = float(scores[idx])
            if score < threshold:
                break
            matches.append(
                MarketMatch(
                    market_id=self._state.market_ids[idx],
                    question=self._state.questions[idx],
                    score=score,
                )
            )

        if matches:
            log.debug(
                "signal_matched",
                n=len(matches),
                top_score=f"{matches[0].score:.3f}",
                signal_preview=signal_text[:80],
            )

        return matches
