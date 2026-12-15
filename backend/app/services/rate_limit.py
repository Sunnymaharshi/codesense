"""Per-IP request limits, counted in Redis over a fixed window."""

import asyncio

from fastapi import HTTPException, Request

from app.workers.redis_client import redis_client


def _count(key: str, window: int) -> int:
    # SET NX starts the window and its expiry together, so a key can never be left without one
    with redis_client.pipeline() as pipe:
        pipe.set(key, 0, ex=window, nx=True)
        pipe.incr(key)
        return pipe.execute()[1]


async def enforce_rate_limit(request: Request, name: str, limit: int, window: int) -> None:
    """Raise 429 once an IP makes more than `limit` requests in `window` seconds."""
    ip = request.client.host if request.client else "unknown"
    count = await asyncio.to_thread(_count, f"codesense:ratelimit:{name}:{ip}", window)
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: {limit} requests per {window // 60} min",
            headers={"Retry-After": str(window)},
        )
