"""
Twitter / X signal monitor — STUB.
PRD 1 §3.1 (SI-004)

X API access currently requires a $100/month Basic tier subscription.
This module is intentionally stubbed until that is provisioned.
Swap this stub for the real implementation when X API credentials are available.
"""

from __future__ import annotations

import asyncio

from oracle.logging import get_logger
from oracle.signals.queue import SignalQueue

log = get_logger(__name__)

STUB_MESSAGE = (
    "TwitterMonitor is a stub.  X API Basic tier ($100/mo) is required.  "
    "Set TWITTER_BEARER_TOKEN in .env and replace this file with the real implementation."
)


class TwitterMonitor:
    """
    Stub for real-time Twitter / X monitoring.

    When implemented this will:
    - Stream tweets from influential accounts (politicians, economists, Fed officials)
    - Filter by market-relevant keywords
    - Emit RawSignal objects with source='twitter_verified' or 'twitter'
    - Rate-limit to stay within API quota
    """

    def __init__(self, queue: SignalQueue) -> None:
        self._queue = queue
        self._running = False

    async def start(self) -> None:
        self._running = True
        log.warning("twitter_monitor_stub_active", message=STUB_MESSAGE)

    async def stop(self) -> None:
        self._running = False

    # --------------- placeholder helpers ---------------

    async def _stream_loop(self) -> None:  # pragma: no cover
        """Example implementation skeleton (not active)."""
        while self._running:
            # TODO: Use tweepy.AsyncStreamingClient or httpx SSE to ingest
            # filtered-stream endpoint.  Filter rules should combine
            # from oracle.config import settings → settings.twitter_accounts
            # with market keyword vocabulary.
            await asyncio.sleep(60)
