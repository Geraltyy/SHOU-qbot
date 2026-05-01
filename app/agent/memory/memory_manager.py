import time
from typing import List, Dict, Any
from app.agent.memory.redis_store import RedisMemoryStore
from app.utils.logger import logger

class MemoryManager:
    def __init__(self):
        self.store = RedisMemoryStore()
        self.user_time_window = 600  # 10 minutes
        self.max_user_msgs = 10
        self.background_msgs_count = 3

    async def add_message(self, group_id: str, user_id: str, user_name: str, content: str, msg_type: str = "text") -> None:
        logger.info("Adding message to memory for group %s, user %s", group_id, user_name or user_id)
        await self.store.add_message(group_id, user_id, user_name, content, msg_type)

    async def get_context_for_user(self, group_id: str, current_user_id: str) -> List[Dict[str, Any]]:
        """
        Get contextual memory for a specific user.
        Logic:
        1. Scan the latest 100 messages of the group.
        2. Find if the user spoke in the last 10 minutes.
        3. If yes, extract their last 10 messages within this timeframe.
           Also get the most recent 2-3 group messages as background.
        4. If no, just return the recent 5 group messages.
        """
        all_msgs = await self.store.get_group_messages(group_id, count=100)
        if not all_msgs:
            return []

        current_time = time.time()
        
        # Find user messages in the time window
        user_msgs = []
        for msg in all_msgs:
            if str(msg.get("user_id")) == str(current_user_id):
                if current_time - msg.get("timestamp", 0) <= self.user_time_window:
                    user_msgs.append(msg)

        # We take the most recent ones if there are more than max_user_msgs
        user_msgs = user_msgs[-self.max_user_msgs:]

        context_msgs = []
        
        if user_msgs:
            # Add user's specific context
            context_msgs.extend(user_msgs)
            
            # Add background messages (most recent ones excluding the user's just added ones to avoid exact duplicates)
            # Actually, it's fine to just append the last `background_msgs_count` messages
            # We use a set to avoid duplicates if they overlap
            added_timestamps = {m.get("timestamp") for m in context_msgs}
            
            recent_background = all_msgs[-self.background_msgs_count:]
            for bg_msg in recent_background:
                if bg_msg.get("timestamp") not in added_timestamps:
                    context_msgs.append(bg_msg)
        else:
            # Fallback: just return the latest 5 messages
            context_msgs = all_msgs[-5:]

        # Sort by timestamp to ensure chronological order
        context_msgs.sort(key=lambda x: x.get("timestamp", 0))
        
        logger.info("Fetched %d context messages for user %s in group %s", len(context_msgs), current_user_id, group_id)
        return context_msgs

    def format_context_to_string(self, msgs: List[Dict[str, Any]]) -> str:
        """Format the memory context into a string suitable for LLM injection."""
        if not msgs:
            return ""
        
        lines = ["【群聊上下文记录】"]
        for msg in msgs:
            # Formatting as "UserA: Hello"
            name = msg.get("user_name") or msg.get("user_id", "Unknown")
            lines.append(f"{name}: {msg.get('content', '')}")
            
        return "\n".join(lines)
