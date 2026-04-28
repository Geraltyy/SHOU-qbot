import aiosqlite


class DatabasePool:
    _pool = None

    @classmethod
    async def create_pool(cls, db_path: str):
        if cls._pool is None:
            cls._pool = await aiosqlite.connect(db_path)

    @classmethod
    async def get_connection(cls):
        if cls._pool is None:
            raise RuntimeError("Database pool is not initialized")
        return cls._pool

    @classmethod
    async def close_pool(cls):
        if cls._pool is not None:
            await cls._pool.close()
            cls._pool = None
