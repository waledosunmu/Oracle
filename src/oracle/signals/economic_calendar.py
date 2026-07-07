"""
Economic data calendar — FRED API + scheduled release monitoring.
PRD 1 §3.1 (SI-003)

Polls FRED for upcoming economic releases (CPI, NFP, FOMC, etc.)
and emits signals at the scheduled release time + on actual data publication.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx

from oracle.config import settings
from oracle.logging import get_logger
from oracle.signals.queue import RawSignal, SignalQueue

log = get_logger(__name__)

FRED_BASE = "https://api.stlouisfed.org/fred"

# Key series we monitor (FRED series IDs → human name)
MONITORED_SERIES: dict[str, str] = {
    "CPIAUCSL": "CPI (Consumer Price Index)",
    "UNRATE": "Unemployment Rate",
    "PAYEMS": "Non-Farm Payrolls",
    "FEDFUNDS": "Federal Funds Rate",
    "GDP": "GDP Growth",
    "PCECTPI": "PCE Price Index",
    "T10YIE": "10-Year Inflation Expectation",
    "DFF": "Daily Fed Funds Rate",
}


class EconomicCalendar:
    """
    Monitors FRED for economic data releases relevant to our prediction markets.
    Emits signals when new data is published.
    """

    def __init__(self, queue: SignalQueue) -> None:
        self._queue = queue
        self._running = False
        self._task: asyncio.Task | None = None
        self._last_observation_dates: dict[str, str] = {}

    async def start(self) -> None:
        """Spawn the poll loop as a background task and return."""
        self._running = True
        if not settings.fred_api_key:
            log.info("economic_calendar_disabled", reason="FRED_API_KEY not set")
            return
        self._task = asyncio.create_task(self._poll_loop(), name="economic-calendar")
        log.info("economic_calendar_started", series_count=len(MONITORED_SERIES))

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _poll_loop(self) -> None:
        """Check for new FRED releases every 5 minutes."""
        while self._running:
            try:
                await self._check_all_series()
            except Exception as exc:
                log.warning("fred_poll_error", error=str(exc))
            await asyncio.sleep(300)  # 5 minutes

    async def _check_all_series(self) -> None:
        if not settings.fred_api_key:
            return

        async with httpx.AsyncClient(timeout=15.0) as client:
            for series_id, series_name in MONITORED_SERIES.items():
                try:
                    await self._check_series(client, series_id, series_name)
                    await asyncio.sleep(0.5)  # pace API calls
                except Exception as exc:
                    log.debug("fred_series_error", series=series_id, error=str(exc))

    async def _check_series(
        self,
        client: httpx.AsyncClient,
        series_id: str,
        series_name: str,
    ) -> None:
        """Fetch latest observation for a series, emit signal if new data."""
        resp = await client.get(
            f"{FRED_BASE}/series/observations",
            params={
                "series_id": series_id,
                "api_key": settings.fred_api_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": 2,
            },
        )
        resp.raise_for_status()
        data = resp.json()

        observations = data.get("observations", [])
        if not observations:
            return

        latest = observations[0]
        obs_date = latest.get("date")
        obs_value = latest.get("value")

        if obs_value == "." or not obs_date:
            return

        # Check if this is a new reading we haven't seen
        last_seen = self._last_observation_dates.get(series_id)
        if last_seen == obs_date:
            return

        self._last_observation_dates[series_id] = obs_date

        # Build context-rich signal content
        prev_value = observations[1].get("value") if len(observations) > 1 else None
        change_str = ""
        if prev_value and prev_value != ".":
            try:
                change = float(obs_value) - float(prev_value)
                change_str = f" (prev: {prev_value}, change: {change:+.3f})"
            except ValueError:
                pass

        content = (
            f"{series_name} ({series_id}) released for {obs_date}: "
            f"{obs_value}{change_str}. "
            f"Source: Federal Reserve Economic Data (FRED)."
        )

        signal = RawSignal(
            source="fred",
            signal_type="data_release",
            raw_content=content,
            url=f"https://fred.stlouisfed.org/series/{series_id}",
            published_at=datetime.now(UTC),
            extra={"series_id": series_id, "value": obs_value, "date": obs_date},
        )

        enqueued = await self._queue.enqueue(signal)
        if enqueued:
            log.info(
                "fred_signal_emitted",
                series=series_id,
                value=obs_value,
                date=obs_date,
            )
