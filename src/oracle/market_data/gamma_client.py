"""
Gamma API client — market discovery and metadata.
PRD 1 §2.1.1

Fetches all active markets filtered by our target categories,
handles pagination, and upserts into the markets table.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from oracle.config import settings
from oracle.logging import get_logger

log = get_logger(__name__)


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
        max_pages_per_category: int = 2,
    ) -> list[dict]:
        """
        Fetch the highest-volume active markets per configured category via
        /events, deduplicated by market id (a market may carry several tags).

        Goes through /events because /markets silently ignores `tag_slug`
        (verified live 2026-07-07 — every tag returns the same global list).
        Events respect the tag filter and embed full market objects.
        Ordered server-side by volume descending, so a couple of pages per
        category are enough — the tracked-market cap keeps the top N anyway.
        (Gamma also rejects deep pagination: offsets beyond ~2000 return 422.)
        """
        cats = categories or settings.market_categories
        by_id: dict[str, dict] = {}

        for category in cats:
            offset = 0
            for _ in range(max_pages_per_category):
                params = {
                    "active": "true",
                    "closed": "false",
                    "tag_slug": category,
                    "order": "volume",
                    "ascending": "false",
                    "limit": page_size,
                    "offset": offset,
                }
                try:
                    data = await self._get("/events", params=params)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 422:
                        # Pagination depth cap reached — treat as end of results.
                        log.debug("gamma_pagination_end", category=category, offset=offset)
                    else:
                        log.error(
                            "gamma_fetch_failed",
                            category=category,
                            offset=offset,
                            error=str(exc),
                        )
                    break
                except httpx.HTTPError as exc:
                    log.error(
                        "gamma_fetch_failed",
                        category=category,
                        offset=offset,
                        error=str(exc),
                    )
                    break

                events = data if isinstance(data, list) else (data or {}).get("data", [])
                if not events:
                    break

                new_markets = 0
                for event in events:
                    for market in event.get("markets") or []:
                        market_id = market.get("id")
                        if market_id is not None and str(market_id) not in by_id:
                            # Gamma doesn't echo the tag we queried by — record
                            # it (first tag wins for multi-tagged markets).
                            market["_oracle_category"] = category
                            by_id[str(market_id)] = market
                            new_markets += 1
                log.debug(
                    "gamma_page_fetched",
                    category=category,
                    offset=offset,
                    events=len(events),
                    new_markets=new_markets,
                )

                if len(events) < page_size:
                    break  # last page
                offset += page_size

                # Polite pacing — stay well within 500 req/10s limit on /events
                await asyncio.sleep(0.05)

        log.info("gamma_markets_fetched", total=len(by_id), categories=cats)
        return list(by_id.values())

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
    def _json_list(value: Any) -> list:
        """Gamma encodes some list fields (clobTokenIds, outcomes) as JSON strings."""
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return []
        return value if isinstance(value, list) else []

    @staticmethod
    def _to_float(value: Any) -> float | None:
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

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

        # Extract YES/NO token IDs.
        # Gamma returns `clobTokenIds` + `outcomes`, each as a JSON-encoded
        # string (e.g. '["1234...", "5678..."]' / '["Yes", "No"]').
        # A `tokens` array of {outcome, token_id} objects is the CLOB API
        # shape — accepted here as a fallback for callers that pass it.
        token_ids: dict = {}
        clob_token_ids = GammaClient._json_list(
            raw.get("clobTokenIds") or raw.get("clob_token_ids")
        )
        if clob_token_ids:
            outcomes = [str(o).upper() for o in GammaClient._json_list(raw.get("outcomes"))]
            for i, token_id in enumerate(clob_token_ids):
                outcome = outcomes[i] if i < len(outcomes) else ""
                if outcome in ("YES", "NO"):
                    token_ids[outcome] = str(token_id)
            if not token_ids and len(clob_token_ids) == 2:
                # Binary market with non-Yes/No labels — Polymarket convention
                # is [yes-side, no-side] ordering.
                token_ids = {"YES": str(clob_token_ids[0]), "NO": str(clob_token_ids[1])}
        else:
            for token in raw.get("tokens") or []:
                outcome = str(token.get("outcome", "")).upper()
                if outcome in ("YES", "NO"):
                    token_ids[outcome] = token.get("token_id") or token.get("tokenId")

        return {
            "id": str(raw.get("id") or raw.get("conditionId") or ""),
            "question": raw.get("question", ""),
            "description": raw.get("description"),
            "category": raw.get("_oracle_category") or raw.get("category") or raw.get("tag_slug"),
            "slug": raw.get("slug"),
            "end_date": end_date,
            "volume": GammaClient._to_float(raw.get("volume")),
            "liquidity": GammaClient._to_float(raw.get("liquidity")),
            "neg_risk": bool(raw.get("negRisk") or raw.get("neg_risk")),
            "tick_size": GammaClient._to_float(
                raw.get("orderPriceMinTickSize") or raw.get("minimumTickSize")
            )
            or 0.01,
            "token_ids": token_ids or None,
            "resolution_source": raw.get("resolutionSource") or raw.get("resolution_source"),
            "active": bool(raw.get("active", True)),
            "closed": bool(raw.get("closed", False)),
            "archived": bool(raw.get("archived", False)),
            "accepting_orders": bool(raw.get("acceptingOrders", raw.get("accepting_orders", True))),
            "metadata_": raw,
        }
