"""
Redis connection pool.
Usage:
    from oracle.redis_client import get_redis

    redis = await get_redis()
    await redis.set("key", "value", ex=60)
"""

from __future__ import annotations

import redis.asyncio as aioredis

from oracle.config import settings

_pool: aioredis.ConnectionPool | None = None
_client: aioredis.Redis | None = None


def _get_pool() -> aioredis.ConnectionPool:
    global _pool
    if _pool is None:
        _pool = aioredis.ConnectionPool.from_url(
            settings.redis_url,
            max_connections=20,
            decode_responses=True,
        )
    return _pool


async def get_redis() -> aioredis.Redis:
    """Return the shared async Redis client (lazy init)."""
    global _client
    if _client is None:
        _client = aioredis.Redis(connection_pool=_get_pool())
    return _client


async def close_redis() -> None:
    """Close the Redis connection pool — call on shutdown."""
    global _client, _pool
    if _client is not None:
        await _client.aclose()
        _client = None
    if _pool is not None:
        await _pool.aclose()
        _pool = None
