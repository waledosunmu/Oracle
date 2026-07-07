"""
Gamma API client — market discovery and metadata.
PRD 1 §2.1.1

Fetches all active markets filtered by our target categories,
handles pagination, and upserts into the markets table.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from oracle.config import settings
from oracle.logging import get_logger

log = get_logger(__name__)

# Source reliability by signal source (used in signal processing too)
CATEGORY_TAG_MAP = {
    "technology": "technology",
    "business": "business",
    "economics": "economics",
    "finance": "finance",
    "fed": "fed",
    "crypto": "crypto",
}


class GammaClient:
    """
    Async client for the Polymarket Gamma API.
    Rate limits: 4000 req/10s general; 500/10s for /events; 300/10s for /markets.
    Auth: None required (public API).
    """

    def __init__(self, base_url: str | None = None) -> None:
        self._base_url = (base_url or settings.polymarket_gamma_host).rstrip("/")
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> GammaClient:
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(30.0),
            headers={"User-Agent": "Oracle/1.0 (+https://github.com/oracle)"},
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("GammaClient must be used as async context manager")
        return self._client

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _get(self, path: str, params: dict | None = None) -> Any:
        resp = await self.client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    async def fetch_active_markets(
        self,
        categories: list[str] | None = None,
        page_size: int = 100,
    ) -> list[dict]:
        """
        Fetch all active markets across configured categories.
        Paginates automatically until all markets retrieved.
        Returns list of raw market dicts from the API.
        """
        cats = categories or settings.market_categories
        all_markets: list[dict] = []

        for category in cats:
            offset = 0
            while True:
                params = {
                    "active": "true",
                    "closed": "false",
                    "tag_slug": category,
                    "limit": page_size,
                    "offset": offset,
                }
                try:
                    data = await self._get("/markets", params=params)
                except httpx.HTTPError as exc:
                    log.error(
                        "gamma_fetch_failed",
                        category=category,
                        offset=offset,
                        error=str(exc),
                    )
                    break

                if not data:
                    break

                markets = data if isinstance(data, list) else data.get("data", [])
                if not markets:
                    break

                all_markets.extend(markets)
                log.debug(
                    "gamma_page_fetched",
                    category=category,
                    offset=offset,
                    count=len(markets),
                )

                if len(markets) < page_size:
                    break  # last page
                offset += page_size

                # Polite pacing — stay well within 300 req/10s limit
                await asyncio.sleep(0.05)

        log.info("gamma_markets_fetched", total=len(all_markets), categories=cats)
        return all_markets

    async def fetch_market(self, market_id: str) -> dict | None:
        """Fetch a single market by ID."""
        try:
            return await self._get(f"/markets/{market_id}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise

    async def fetch_events(self, page_size: int = 100) -> list[dict]:
        """
        Fetch all active events (which contain nested markets).
        Useful for getting market context / groupings.
        """
        all_events: list[dict] = []
        offset = 0

        while True:
            params = {"active": "true", "limit": page_size, "offset": offset}
            try:
                data = await self._get("/events", params=params)
            except httpx.HTTPError as exc:
                log.error("gamma_events_failed", offset=offset, error=str(exc))
                break

            events = data if isinstance(data, list) else data.get("data", [])
            if not events:
                break

            all_events.extend(events)
            if len(events) < page_size:
                break
            offset += page_size
            await asyncio.sleep(0.05)

        return all_events

    @staticmethod
    def parse_market(raw: dict) -> dict:
        """
        Normalise a raw Gamma API market dict into our schema shape.
        Returns a dict suitable for upserting into the markets table.
        """
        end_date = raw.get("endDate") or raw.get("end_date")
        if isinstance(end_date, str):
            try:
                end_date = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            except ValueError:
                end_date = None

        # Extract YES/NO token IDs
        tokens = raw.get("tokens", [])
        token_ids: dict = {}
        for token in tokens:
            outcome = token.get("outcome", "").upper()
            if outcome in ("YES", "NO"):
                token_ids[outcome] = token.get("token_id") or token.get("tokenId")

        return {
            "id": raw.get("id") or raw.get("conditionId"),
            "question": raw.get("question", ""),
            "description": raw.get("description"),
            "category": raw.get("category") or raw.get("tag_slug"),
            "slug": raw.get("slug"),
            "end_date": end_date,
            "volume": raw.get("volume"),
            "liquidity": raw.get("liquidity"),
            "neg_risk": bool(raw.get("negRisk") or raw.get("neg_risk")),
            "tick_size": float(raw.get("minimumTickSize") or raw.get("tick_size") or 0.01),
            "token_ids": token_ids or None,
            "resolution_source": raw.get("resolutionSource") or raw.get("resolution_source"),
            "active": bool(raw.get("active", True)),
            "closed": bool(raw.get("closed", False)),
            "archived": bool(raw.get("archived", False)),
            "accepting_orders": bool(raw.get("acceptingOrders", raw.get("accepting_orders", True))),
            "metadata_": raw,
        }
