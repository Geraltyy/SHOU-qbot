import json
import time
from typing import List, Dict, Any
from app.utils.cache import RedisCache

class RedisMemoryStore:
    def __init__(self):
        self.cache = RedisCache()
        self.redis = self.cache.redis
        self.max_history = 100

    def _get_group_key(self, group_id: str) -> str:
        return f"qbot:memory:group:{group_id}"

    async def add_message(self, group_id: str, user_id: str, user_name: str, content: str, msg_type: str = "text") -> None:
        """Add a message to the group's memory history."""
        key = self._get_group_key(group_id)
        
        # Clean up non-text content
        if msg_type != "text" and not content:
            content = f"[{msg_type}]"
            
        msg_data = {
            "group_id": group_id,
            "user_id": user_id,
            "user_name": user_name,
            "content": content,
            "timestamp": time.time(),
            "type": msg_type
        }
        
        # We push to the right (append)
        await self.redis.rpush(key, json.dumps(msg_data))
        # Keep only the latest max_history messages. We keep from -max_history to -1
        await self.redis.ltrim(key, -self.max_history, -1)
        # Set expiry for 7 days
        await self.redis.expire(key, 7 * 24 * 3600)

    async def get_group_messages(self, group_id: str, count: int = 100) -> List[Dict[str, Any]]:
        """Get the latest N messages from a group."""
        key = self._get_group_key(group_id)
        # lrange from -count to -1 to get the most recent ones
        raw_msgs = await self.redis.lrange(key, -count, -1)
        
        msgs = []
        for rm in raw_msgs:
            try:
                msgs.append(json.loads(rm))
            except json.JSONDecodeError:
                continue
        return msgs
