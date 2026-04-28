import redis.asyncio as redis

from app.config import config


class RedisCache:
    def __init__(self):
        self.redis = redis.Redis(
            host=config.REDIS_HOST,
            port=config.REDIS_PORT,
            decode_responses=True,
        )

    async def get(self, key: str):
        return await self.redis.get(key)

    async def set(self, key: str, value: str, ttl: int | None = None):
        await self.redis.set(key, value, ex=ttl)

    async def set_if_absent(self, key: str, value: str, ttl: int | None = None) -> bool:
        return bool(await self.redis.set(key, value, ex=ttl, nx=True))

    async def exists(self, key: str) -> bool:
        return bool(await self.redis.exists(key))

    async def delete(self, key: str):
        await self.redis.delete(key)

    async def increment(self, key: str) -> int:
        return int(await self.redis.incr(key))

    async def expire(self, key: str, ttl: int) -> bool:
        return bool(await self.redis.expire(key, ttl))
