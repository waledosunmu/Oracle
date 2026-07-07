"""
Signal Calibration — Brier score tracking and model weight updates.
PRD 1 §3.3 (SI-008)

Logs every prediction to calibration_log.
After market resolution, the resolution daemon calls record_outcome() to
store the actual result and compute Brier score.
Monthly weight recalculation uses rolling 90-day Brier scores.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from oracle.db import get_session
from oracle.logging import get_logger
from oracle.models import CalibrationLog
from oracle.signals.ensemble import ProcessedSignal
from oracle.signals.llm_estimator import LLMEstimate

log = get_logger(__name__)

BRIER_WINDOW_DAYS = 90
MIN_PREDICTIONS_FOR_WEIGHT = 20  # minimum predictions before weight is meaningful


class CalibrationService:
    """
    Persists per-model predictions and computes Brier-score-based weights.

    Brier score: (predicted_probability – actual_outcome)²
    Lower is better.  Perfect score = 0, worst = 1.
    """

    # ------------------------------------------------------------------
    # Logging predictions
    # ------------------------------------------------------------------

    async def log_prediction(self, signal: ProcessedSignal) -> None:
        """
        Write a CalibrationLog row for each model estimate in a ProcessedSignal.
        Called immediately when a signal is processed (before resolution).
        """
        async with get_session() as session:
            for est in signal.estimates:
                row = CalibrationLog(
                    market_id=signal.market_id,
                    signal_id=signal.signal_id,
                    model_name=est.model_name,
                    predicted_probability=est.probability,
                    predicted_at=signal.created_at,
                    # actual_outcome and brier_score set at resolution
                )
                session.add(row)

            log.debug(
                "calibration_logged",
                market_id=signal.market_id,
                models=[e.model_name for e in signal.estimates],
            )

    # ------------------------------------------------------------------
    # Recording resolution outcomes
    # ------------------------------------------------------------------

    async def record_outcome(
        self,
        market_id: str,
        actual_outcome: float,  # 1.0 = YES, 0.0 = NO
        resolved_at: datetime | None = None,
    ) -> None:
        """
        Called after a market resolves.  Updates CalibrationLog rows with the
        actual outcome and computes Brier score.
        """
        resolved_at = resolved_at or datetime.now(UTC)

        async with get_session() as session:
            result = await session.execute(
                select(CalibrationLog).where(
                    CalibrationLog.market_id == market_id,
                    CalibrationLog.actual_outcome.is_(None),
                )
            )
            rows: list[CalibrationLog] = list(result.scalars().all())

            if not rows:
                log.debug("no_pending_calibration_rows", market_id=market_id)
                return

            for row in rows:
                brier = (row.predicted_probability - actual_outcome) ** 2
                row.actual_outcome = actual_outcome
                row.brier_score = brier
                row.resolved_at = resolved_at

            log.info(
                "calibration_outcomes_recorded",
                market_id=market_id,
                actual_outcome=actual_outcome,
                rows_updated=len(rows),
            )

    # ------------------------------------------------------------------
    # Weight computation (monthly)
    # ------------------------------------------------------------------

    async def compute_model_weights(self) -> dict[str, float]:
        """
        Compute normalized inverse-Brier weights for all models over the
        rolling 90-day window.

        Returns a dict {model_name: weight} that sums to 1.0.
        Minimum predictions threshold prevents premature weight assignment.
        """
        cutoff = datetime.now(UTC) - timedelta(days=BRIER_WINDOW_DAYS)

        async with get_session() as session:
            result = await session.execute(
                select(CalibrationLog).where(
                    CalibrationLog.actual_outcome.is_not(None),
                    CalibrationLog.resolved_at >= cutoff,
                )
            )
            rows: list[CalibrationLog] = list(result.scalars().all())

        if not rows:
            log.info("no_calibration_data", window_days=BRIER_WINDOW_DAYS)
            return {}

        # Group by model
        model_scores: dict[str, list[float]] = {}
        for row in rows:
            if row.brier_score is None:
                continue
            model_scores.setdefault(row.model_name, []).append(row.brier_score)

        weights: dict[str, float] = {}
        for model, scores in model_scores.items():
            if len(scores) < MIN_PREDICTIONS_FOR_WEIGHT:
                log.debug(
                    "model_insufficient_predictions",
                    model=model,
                    count=len(scores),
                    minimum=MIN_PREDICTIONS_FOR_WEIGHT,
                )
                continue
            mean_brier = sum(scores) / len(scores)
            # Inverse Brier: better model → higher weight
            # Add small epsilon to avoid div-by-zero for perfect predictions
            weights[model] = 1.0 / (mean_brier + 1e-6)

        # Normalise
        total = sum(weights.values())
        if total > 0:
            weights = {m: w / total for m, w in weights.items()}

        log.info(
            "model_weights_computed",
            models=list(weights.keys()),
            weights={m: f"{w:.3f}" for m, w in weights.items()},
        )
        return weights

    # ------------------------------------------------------------------
    # Summary stats (for dashboards / MEMORY.md updates)
    # ------------------------------------------------------------------

    async def summary_stats(self, days: int = BRIER_WINDOW_DAYS) -> dict:
        """Return per-model mean Brier score and prediction count."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        async with get_session() as session:
            result = await session.execute(
                select(CalibrationLog).where(
                    CalibrationLog.actual_outcome.is_not(None),
                    CalibrationLog.resolved_at >= cutoff,
                )
            )
            rows = list(result.scalars().all())

        if not rows:
            return {}

        stats: dict[str, dict] = {}
        for row in rows:
            if row.brier_score is None:
                continue
            entry = stats.setdefault(row.model_name, {"brier_scores": [], "count": 0})
            entry["brier_scores"].append(row.brier_score)
            entry["count"] += 1

        return {
            model: {
                "mean_brier": sum(v["brier_scores"]) / len(v["brier_scores"]),
                "prediction_count": v["count"],
            }
            for model, v in stats.items()
        }
