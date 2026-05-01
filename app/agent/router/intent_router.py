import json
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from app.config import config
from app.utils.logger import logger

class IntentRouter:
    """
    Routes user query to the appropriate processing stream:
    1. chit_chat
    2. teacher_query
    3. campus_info
    4. plan_execute
    """
    def __init__(self):
        self.router_llm = ChatOpenAI(
            model=config.ROUTER_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.0,
            max_tokens=100
        )

    async def route(self, question: str) -> str:
        """
        Returns the routed intent as a string.
        """
        system_prompt = (
            "You are an Intent Router for a campus assistant bot. "
            "Analyze the user's question and output exactly ONE of the following intent labels:\n"
            "- chit_chat: General conversation, greetings, or questions without clear entities/tasks.\n"
            "- teacher_query: Specifically asking for a teacher's contact info, phone, or email using their name.\n"
            "- campus_info: Simple/direct questions about campus policies, locations, guides, or short tasks that can be solved in 1-2 steps.\n"
            "- plan_execute: Complex tasks requiring multi-dimensional analysis, comparisons, multi-step reasoning, or long-chain planning (e.g., 'Compare Teacher A and Teacher B', 'Help me plan my course schedule').\n"
            "\n"
            "Return ONLY the label. Do not output anything else."
        )

        try:
            response = await self.router_llm.ainvoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=f"User Question: {question}")
            ])
            intent = response.content.strip().lower()
            
            # Validate output
            valid_intents = {"chit_chat", "teacher_query", "campus_info", "plan_execute"}
            for valid in valid_intents:
                if valid in intent:
                    return valid
                    
            # Default fallback
            return "chit_chat"
        except Exception as e:
            logger.error(f"Routing failed: {e}")
            # Fallback on failure
            return "campus_info"
