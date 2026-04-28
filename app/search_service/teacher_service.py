from app.utils.cache import RedisCache
from app.utils.database import DatabasePool
from app.utils.logger import logger


class TeacherService:
    def __init__(self):
        self.cache = RedisCache()

    async def query_by_name(self, name: str) -> str:
        normalized_name = name.strip()
        if not normalized_name:
            return "Teacher name is required."

        cache_key = f"teacher:{normalized_name}"
        cached_result = await self.cache.get(cache_key)
        if cached_result:
            return cached_result

        result = await self._query_database(normalized_name)
        await self.cache.set(cache_key, result, ttl=3600)
        return result

    @staticmethod
    async def _query_database(name: str) -> str:
        try:
            conn = await DatabasePool.get_connection()
            cursor = await conn.cursor()
            await cursor.execute(
                """
                SELECT name, department, telephone, landline, email
                FROM data
                WHERE name = ? OR name LIKE ?
                LIMIT 10
                """,
                (name, f"%{name}%"),
            )
            results = await cursor.fetchall()
        except Exception as exc:
            logger.error("Teacher query failed: %s", exc, exc_info=True)
            return "Teacher lookup failed."

        if not results:
            return f"No teacher information found for {name}."

        messages = []
        for teacher_name, department, telephone, landline, email in results:
            messages.append(
                "\n".join(
                    [
                        "Teacher info:",
                        f"Name: {teacher_name or 'N/A'}",
                        f"Department: {department or 'N/A'}",
                        f"Mobile: {telephone or 'N/A'}",
                        f"Phone: {landline or 'N/A'}",
                        f"Email: {email or 'N/A'}",
                    ]
                )
            )

        return "\n\n".join(messages)
