from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from app.config import config

class QueryRewriter:
    def __init__(self, llm=None):
        self.llm = llm or ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.1
        )

    async def rewrite(self, query: str, context: str) -> str:
        """Rewrite the query to resolve pronouns based on context."""
        if not context.strip():
            return query
            
        sys_msg = SystemMessage(content="You are an intelligent query rewriter. Your task is to resolve pronouns (like 'he', 'she', 'it', 'that', '那个') in the current user query using the provided context, making it a standalone search query. Do not answer the query, just output the rewritten query text. If no rewriting is needed, return the original query exactly.")
        human_msg = HumanMessage(content=f"Context:\n{context}\n\nCurrent Query: {query}\n\nRewritten Query:")
        
        response = await self.llm.ainvoke([sys_msg, human_msg])
        return response.content.strip()
