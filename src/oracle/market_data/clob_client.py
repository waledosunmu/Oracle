"""
CLOB REST client — order books, prices, trade history.
PRD 1 §2.1.3, PRD 2 §3.1

Auth levels:
  L1 (API key): read — order books, prices, trades
  L2 (EIP-712 signing): write — order placement (used in PRD 2)

This module handles L1 reads. L2 order placement is in execution/order_manager.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from oracle.config import settings
from oracle.logging import get_logger

log = get_logger(__name__)


@dataclass
class OrderBook:
    token_id: str
    bids: list[dict]   # [{"price": float, "size": float}]
    asks: list[dict]
    timestamp: float | None = None

    @property
    def best_bid(self) -> float | None:
        if not self.bids:
            return None
        return max(float(b["price"]) for b in self.bids)

    @property
    def best_ask(self) -> float | None:
        if not self.asks:
            return None
        return min(float(a["price"]) for a in self.asks)

    @property
    def mid_price(self) -> float | None:
        bid = self.best_bid
        ask = self.best_ask
        if bid is None or ask is None:
            return None
        return (bid + ask) / 2

    @property
    def spread(self) -> float | None:
        bid = self.best_bid
        ask = self.best_ask
        if bid is None or ask is None:
            return None
        return ask - bid

    @property
    def spread_pct(self) -> float | None:
        """Spread as a fraction of mid price."""
        mid = self.mid_price
        s = self.spread
        if mid is None or s is None or mid == 0:
            return None
        return s / mid

    def depth_at(self, ticks: int = 2, tick_size: float = 0.01) -> dict[str, float]:
        """Calculate total bid/ask depth within N ticks of mid price."""
        mid = self.mid_price
        if mid is None:
            return {"bid_depth": 0.0, "ask_depth": 0.0}

        window = ticks * tick_size
        bid_depth = sum(
            float(b["size"]) * float(b["price"])
            for b in self.bids
            if float(b["price"]) >= mid - window
        )
        ask_depth = sum(
            float(a["size"]) * float(a["price"])
            for a in self.asks
            if float(a["price"]) <= mid + window
        )
        return {"bid_depth": bid_depth, "ask_depth": ask_depth}


class ClobClient:
    """
    Async CLOB REST client for L1 (read) operations.
    Order placement (L2) is handled by execution/order_manager.py.
    """

    def __init__(self, base_url: str | None = None) -> None:
        self._base_url = (base_url or settings.polymarket_clob_host).rstrip("/")
        self._client: httpx.AsyncClient | None = None

    def _auth_headers(self) -> dict[str, str]:
        """L1 API key headers."""
        if not settings.polymarket_api_key:
            return {}
        return {
            "POLY_ADDRESS": "",  # filled by py-clob-client in L2 context
            "POLY_SIGNATURE": "",
            "POLY-API-KEY": settings.polymarket_api_key,
            "POLY-API-SECRET": settings.polymarket_api_secret,
            "POLY-API-PASSPHRASE": settings.polymarket_api_passphrase,
        }

    async def __aenter__(self) -> ClobClient:
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(15.0),
            headers={"User-Agent": "Oracle/1.0"},
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("ClobClient must be used as async context manager")
        return self._client

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    async def _get(self, path: str, params: dict | None = None) -> Any:
        resp = await self.client.get(
            path, params=params, headers=self._auth_headers()
        )
        resp.raise_for_status()
        return resp.json()

    async def get_order_book(self, token_id: str) -> OrderBook | None:
        """Fetch current order book snapshot for a token (YES or NO side)."""
        try:
            data = await self._get("/book", params={"token_id": token_id})
            return OrderBook(
                token_id=token_id,
                bids=data.get("bids", []),
                asks=data.get("asks", []),
                timestamp=data.get("timestamp"),
            )
        except httpx.HTTPError as exc:
            log.warning("clob_book_failed", token_id=token_id, error=str(exc))
            return None

    async def get_last_trade_price(self, token_id: str) -> float | None:
        """Get the last traded price for a token."""
        try:
            data = await self._get("/last-trade-price", params={"token_id": token_id})
            price = data.get("price")
            return float(price) if price is not None else None
        except httpx.HTTPError as exc:
            log.warning("clob_price_failed", token_id=token_id, error=str(exc))
            return None

    async def get_midpoint(self, token_id: str) -> float | None:
        """Get the current mid price for a token."""
        try:
            data = await self._get("/midpoint", params={"token_id": token_id})
            mid = data.get("mid")
            return float(mid) if mid is not None else None
        except httpx.HTTPError as exc:
            log.warning("clob_mid_failed", token_id=token_id, error=str(exc))
            return None

    async def get_spread(self, token_id: str) -> float | None:
        """Get the current spread for a token."""
        try:
            data = await self._get("/spread", params={"token_id": token_id})
            spread = data.get("spread")
            return float(spread) if spread is not None else None
        except httpx.HTTPError as exc:
            log.warning("clob_spread_failed", token_id=token_id, error=str(exc))
            return None

    async def get_trades(
        self,
        market_id: str | None = None,
        token_id: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Fetch recent trade history for a market or token."""
        params: dict = {"limit": limit}
        if market_id:
            params["market"] = market_id
        if token_id:
            params["token_id"] = token_id
        try:
            data = await self._get("/trades", params=params)
            return data if isinstance(data, list) else data.get("data", [])
        except httpx.HTTPError as exc:
            log.warning("clob_trades_failed", error=str(exc))
            return []
