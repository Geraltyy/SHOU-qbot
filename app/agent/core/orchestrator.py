import json
from typing import List, Dict, Any
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from langchain_openai import ChatOpenAI
from app.config import config
from app.agent.tools.mcp_registry import mcp_registry
from app.agent.core.skills import AgentSkill
from app.utils.logger import logger

class CoreOrchestrator:
    """
    Core Agent that uses AgentSkills to define its behavior and tool constraints.
    """
    def __init__(self, skill: AgentSkill, max_steps: int = 5):
        self.skill = skill
        self.max_steps = max_steps
        self.llm = ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.1,
            max_tokens=800
        )
        
        # Load only allowed tools for this skill
        self.tools = []
        for tool_name in self.skill.allowed_tools:
            t = mcp_registry.get_tool(tool_name)
            if t:
                self.tools.append(t)
                
        if self.tools:
            self.llm_with_tools = self.llm.bind_tools(self.tools)
        else:
            self.llm_with_tools = self.llm

    async def run(self, question: str, memory_context: str = "") -> str:
        # Format the system prompt with memory
        system_prompt = self.skill.system_prompt.replace("{memory_context}", memory_context)

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=question)
        ]

        # Basic ReAct Loop
        for step in range(self.max_steps):
            response = await self.llm_with_tools.ainvoke(messages)
            logger.info(f"[{self.skill.name}] Step {step+1}: LLM response metadata: {response.response_metadata}")
            messages.append(response)

            if not getattr(response, "tool_calls", None):
                # No more tools to call, we have the final answer
                logger.info(f"[{self.skill.name}] Step {step+1}: Final answer reached.")
                return response.content

            # Concurrent Tool Execution
            tool_outputs = []
            for tool_call in response.tool_calls:
                tool_name = tool_call["name"]
                tool_args = tool_call["args"]
                tool_id = tool_call["id"]
                
                tool_instance = mcp_registry.get_tool(tool_name)
                if tool_instance:
                    try:
                        logger.info(f"[{self.skill.name}] Executing tool: {tool_name} with args {tool_args}")
                        # Execute tool asynchronously
                        output = await tool_instance.ainvoke(tool_args)
                        logger.info(f"[{self.skill.name}] Tool {tool_name} returned {len(str(output))} chars.")
                        tool_outputs.append(ToolMessage(content=str(output), tool_call_id=tool_id))
                    except Exception as e:
                        logger.error(f"Error executing tool {tool_name}: {e}")
                        tool_outputs.append(ToolMessage(content=f"Error: {e}", tool_call_id=tool_id))
                else:
                    tool_outputs.append(ToolMessage(content=f"Tool {tool_name} not found.", tool_call_id=tool_id))
            
            # Append tool outputs to messages to continue the loop
            messages.extend(tool_outputs)

        return "抱歉，处理逻辑过于复杂，未能得出最终结论。"
