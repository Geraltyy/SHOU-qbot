from __future__ import annotations

import json
import re
from typing import Any

from app.agent.tools.custom_tools import init_tools, _teacher_service
from app.config import config
from app.search_service.image_resource_service import ImageResourceService
from app.search_service.teacher_service import TeacherService
from app.utils.logger import logger

from app.agent.router.intent_router import IntentRouter
from app.agent.memory.memory_manager import MemoryManager
from app.agent.core.orchestrator import CoreOrchestrator
from app.agent.core.skills import SKILL_REGISTRY
from app.agent.tools.custom_tools import qbot_context

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage

class BotAgent:
    def __init__(
        self,
        teacher_service: TeacherService | None = None,
        rag_kb=None,
        image_resource_service: ImageResourceService | None = None,
    ):
        init_tools(
            teacher_service=teacher_service,
            rag_kb=rag_kb,
            image_resource_service=image_resource_service,
        )
        self.router = IntentRouter()
        self.memory_manager = MemoryManager()
        
        # Instantiate Agents based on Skills
        self.campus_agent = CoreOrchestrator(SKILL_REGISTRY["campus_info"], max_steps=5)
        self.teacher_agent = CoreOrchestrator(SKILL_REGISTRY["teacher_query"], max_steps=3)
        self.plan_execute_agent = CoreOrchestrator(SKILL_REGISTRY["plan_execute"], max_steps=8)
        
        # Simple LLM for chit-chat (no tools)
        self.chit_chat_llm = ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.7,
            max_tokens=800
        )

    async def run(self, question: str) -> str:
        try:
            normalized_question = (question or "").strip()
            if not normalized_question:
                return ""
                
            ctx = qbot_context.get()
            group_id = ctx.get("group_id", "")
            user_id = ctx.get("user_id", "")
            user_name = ctx.get("display_name", str(user_id))

            # 1. Determine Intent
            intent = await self.router.route(normalized_question)
            logger.info(f"Routed intent: {intent} for question: {normalized_question}")

            # 2. Add current message to memory
            await self.memory_manager.add_message(
                group_id=group_id, 
                user_id=user_id, 
                user_name=user_name, 
                content=normalized_question
            )

            # 3. Fetch Memory
            recent_msgs = await self.memory_manager.get_context_for_user(group_id, user_id)
            memory_str = self.memory_manager.format_context_to_string(recent_msgs)

            # 4. Handle by Intent (Skill)
            if intent == "teacher_query":
                # Pure teacher query, no need for complex memory.
                return await self.teacher_agent.run(normalized_question, memory_context="")

            elif intent == "chit_chat":
                # Chit-chat skill uses direct LLM (tools not supported/needed)
                skill = SKILL_REGISTRY["chit_chat"]
                system_prompt = skill.system_prompt.replace("{memory_context}", memory_str)
                
                response = await self.chit_chat_llm.ainvoke([
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=normalized_question)
                ])
                return response.content.strip()

            elif intent == "campus_info":
                return await self.campus_agent.run(normalized_question, memory_context=memory_str)

            elif intent == "plan_execute":
                return await self.plan_execute_agent.run(normalized_question, memory_context=memory_str)

            else:
                return await self.campus_agent.run(normalized_question, memory_context=memory_str)

        except Exception as exc:
            logger.error("BotAgent run failed: %s", exc, exc_info=True)
            return "抱歉，处理请求时出错了，请稍后再试。"
