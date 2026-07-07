"""
Redis-backed signal queue with deduplication and rate limiting.
PRD 1 §3.2.1 (SI-010, SI-011, SI-013, SI-014)

Features:
- Content-hash deduplication (6h TTL)
- Rate limit: max 60 signals/hour (dev), configurable
- FIFO queue backed by Redis List
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from oracle.config import settings
from oracle.logging import get_logger
from oracle.redis_client import get_redis

log = get_logger(__name__)

QUEUE_KEY = "oracle:signal_queue"
DEDUP_PREFIX = "oracle:sig_dedup:"
RATE_LIMIT_KEY = "oracle:sig_rate_hour"
RATE_LIMIT_WINDOW = 3600  # 1 hour in seconds

# Source reliability scores (PRD 1 §3.1 SI-013)
SOURCE_RELIABILITY: dict[str, float] = {
    "reuters": 0.95,
    "bloomberg": 0.95,
    "ap": 0.90,
    "ft": 0.90,
    "wsj": 0.90,
    "nytimes": 0.85,
    "bbc": 0.85,
    "techcrunch": 0.80,
    "theverge": 0.80,
    "wired": 0.75,
    "twitter_verified": 0.70,
    "twitter_journalist": 0.70,
    "telegram": 0.55,
    "twitter_unverified": 0.40,
    "unknown": 0.40,
}


@dataclass
class RawSignal:
    """A signal before processing — straight from a source."""
    source: str
    signal_type: str    # breaking_news | data_release | official_statement | analyst_opinion | rumor | social_sentiment
    raw_content: str
    url: str | None = None
    published_at: datetime | None = None
    extra: dict = field(default_factory=dict)

    @property
    def content_hash(self) -> str:
        """SHA-256 of normalised content for deduplication."""
        normalised = self.raw_content.strip().lower()
        return hashlib.sha256(normalised.encode()).hexdigest()

    @property
    def source_reliability(self) -> float:
        src = self.source.lower()
        for key, score in SOURCE_RELIABILITY.items():
            if key in src:
                return score
        return SOURCE_RELIABILITY["unknown"]

    def to_json(self) -> str:
        d = asdict(self)
        if self.published_at:
            d["published_at"] = self.published_at.isoformat()
        return json.dumps(d)

    @classmethod
    def from_json(cls, data: str) -> "RawSignal":
        d = json.loads(data)
        if d.get("published_at"):
            d["published_at"] = datetime.fromisoformat(d["published_at"])
        return cls(**d)


class SignalQueue:
    """
    Redis-backed signal queue.
    Signals are serialised to JSON and stored in a Redis List.
    Deduplication uses a per-hash key with TTL.
    Rate limiting uses a sliding window counter.
    """

    async def enqueue(self, signal: RawSignal) -> bool:
        """
        Attempt to enqueue a signal.
        Returns True if enqueued, False if duplicate or rate-limited.
        """
        redis = await get_redis()

        # 1. Dedup check
        dedup_key = f"{DEDUP_PREFIX}{signal.content_hash}"
        already_seen = await redis.get(dedup_key)
        if already_seen:
            log.debug("signal_duplicate_skipped", hash=signal.content_hash[:12])
            return False

        # 2. Rate limit check
        current_count = await redis.get(RATE_LIMIT_KEY)
        limit = settings.signal_rate_limit_per_hour
        if current_count and int(current_count) >= limit:
            log.warning(
                "signal_rate_limited",
                current=int(current_count),
                limit=limit,
            )
            return False

        # 3. Mark as seen (with TTL)
        await redis.setex(
            dedup_key, settings.signal_dedup_ttl_seconds, "1"
        )

        # 4. Increment rate counter (expire at end of current 1-hour window)
        pipe = redis.pipeline()
        pipe.incr(RATE_LIMIT_KEY)
        pipe.expireat(
            RATE_LIMIT_KEY,
            int(time.time() // RATE_LIMIT_WINDOW + 1) * RATE_LIMIT_WINDOW,
        )
        await pipe.execute()

        # 5. Push to queue
        await redis.rpush(QUEUE_KEY, signal.to_json())
        log.debug(
            "signal_enqueued",
            source=signal.source,
            type=signal.signal_type,
            hash=signal.content_hash[:12],
        )
        return True

    async def dequeue(self, timeout: int = 1) -> RawSignal | None:
        """
        Blocking pop from queue (BLPOP).
        Returns None if timeout reached with no message.
        """
        redis = await get_redis()
        result = await redis.blpop(QUEUE_KEY, timeout=timeout)
        if result is None:
            return None
        _, raw = result
        try:
            return RawSignal.from_json(raw)
        except Exception as exc:
            log.error("signal_deserialise_error", error=str(exc))
            return None

    async def dequeue_nowait(self) -> RawSignal | None:
        """Non-blocking pop. Returns None if queue is empty."""
        redis = await get_redis()
        raw = await redis.lpop(QUEUE_KEY)
        if raw is None:
            return None
        try:
            return RawSignal.from_json(raw)
        except Exception as exc:
            log.error("signal_deserialise_error", error=str(exc))
            return None

    async def length(self) -> int:
        redis = await get_redis()
        return await redis.llen(QUEUE_KEY)

    async def rate_limit_remaining(self) -> int:
        redis = await get_redis()
        current = await redis.get(RATE_LIMIT_KEY)
        used = int(current) if current else 0
        return max(0, settings.signal_rate_limit_per_hour - used)
