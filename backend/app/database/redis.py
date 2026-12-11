from typing import Optional
import redis.asyncio as aioredis
from app.core.config import get_settings

_redis_client: Optional[aioredis.Redis] = None


async def init_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    settings = get_settings()
    _redis_client = aioredis.from_url(
        settings.REDIS_URL,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=1.5,
    )
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


def set_redis_client(client: Optional[aioredis.Redis]) -> None:
    global _redis_client
    _redis_client = client


async def get_redis() -> aioredis.Redis:
    if _redis_client is None:
        return await init_redis()
    return _redis_client
