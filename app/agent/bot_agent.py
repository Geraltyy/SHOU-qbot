from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agent.tools import init_tools, send_image
from app.config import config
from app.search_service.image_resource_service import ImageResourceService
from app.search_service.teacher_service import TeacherService
from app.utils.logger import logger


PLANNER_SYSTEM_PROMPT = """
You are QBot's tool planner.

Decide whether the user question needs any local tools before you write the final answer.
Available tools:
1. teacher_query(name): query teacher contact information.
2. knowledge_query(question): query campus policies, notices, and guides from the local knowledge base.
3. list_image_resources(): list the available images that can be sent.
4. send_image(image_id_or_name): send one image to the outbound queue. Only use this after list_image_resources.

Return strict JSON only:
{
  "tool_calls": [
    {
      "name": "teacher_query",
      "arguments": {"name": "王春华"}
    }
  ],
  "final_answer": ""
}

Rules:
- If no tool is needed, return an empty tool_calls list and put the direct answer in final_answer.
- If tools are needed, final_answer may be empty until enough information is collected.
- Do not use any tool names outside the JSON.
- Use at most 2 tool calls per round.
- For list_image_resources, use an empty arguments object.
""".strip()

FINAL_SYSTEM_PROMPT = """
You are QBot, a campus group assistant.

Write the final user-facing answer in concise natural Chinese.
Do not mention tool names.
If an image has already been sent, briefly tell the user that the related image has been sent.
""".strip()

JSON_BLOCK_PATTERN = re.compile(r"\{.*\}", re.DOTALL)
TEACHER_NAME_PATTERN = re.compile(r"([\u4e00-\u9fffA-Za-z·]{1,10})老师")
KNOWLEDGE_KEYWORDS = (
    "流程",
    "规定",
    "政策",
    "通知",
    "指南",
    "缓考",
    "体测",
    "校历",
    "学籍",
    "注册",
    "考试",
    "成绩",
    "学分",
    "奖学金",
    "医务室",
    "校医院",
)
IMAGE_KEYWORDS = ("图片", "发图", "发一下图", "校历", "体测标准", "缓考申请")


@dataclass
class PlannedToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolExecution:
    name: str
    arguments: dict[str, Any]
    output: str


class BotAgent:
    def __init__(
        self,
        teacher_service: TeacherService | None = None,
        rag_kb=None,
        image_resource_service: ImageResourceService | None = None,
    ):
        self.teacher_service = teacher_service or TeacherService()
        self.rag_kb = rag_kb
        self.image_resource_service = image_resource_service or ImageResourceService()

        self.planner_llm = ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.0,
            max_tokens=600,
            use_responses_api=False,
        )
        self.answer_llm = ChatOpenAI(
            model=config.CHAT_MODEL,
            api_key=config.SILICONFLOW_API_KEY_CHAT,
            base_url=config.SILICONFLOW_BASE_URL,
            temperature=0.2,
            max_tokens=800,
            use_responses_api=False,
        )

        init_tools(
            teacher_service=self.teacher_service,
            rag_kb=self.rag_kb,
            image_resource_service=self.image_resource_service,
        )

    async def run(self, question: str) -> str:
        try:
            normalized_question = (question or "").strip()
            if not normalized_question:
                return ""

            tool_results: list[ToolExecution] = []
            executed_signatures: set[str] = set()

            for _ in range(3):
                tool_calls, direct_answer = await self._plan(normalized_question, tool_results)
                if not tool_calls:
                    if direct_answer:
                        return direct_answer.strip()
                    break

                new_results = await self._execute_tool_calls(tool_calls, executed_signatures)
                if not new_results:
                    break
                tool_results.extend(new_results)

            final_answer = await self._compose_final_answer(normalized_question, tool_results)
            return final_answer.strip()
        except Exception as exc:
            logger.error("BotAgent run failed: %s", exc, exc_info=True)
            return "抱歉，处理请求时出错了，请稍后再试。"

    async def _plan(
        self,
        question: str,
        tool_results: list[ToolExecution],
    ) -> tuple[list[PlannedToolCall], str]:
        planner_input = self._build_planner_input(question, tool_results)
        response = await self.planner_llm.ainvoke(
            [
                SystemMessage(content=PLANNER_SYSTEM_PROMPT),
                HumanMessage(content=planner_input),
            ]
        )
        content = self._extract_text_content(response.content)
        parsed = self._parse_planner_output(content)

        if parsed is None:
            return self._fallback_plan(question, tool_results), ""

        tool_calls = [
            PlannedToolCall(
                name=str(item.get("name") or "").strip(),
                arguments=item.get("arguments") or {},
            )
            for item in parsed.get("tool_calls", [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        final_answer = str(parsed.get("final_answer") or "").strip()

        if not tool_calls and not final_answer:
            tool_calls = self._fallback_plan(question, tool_results)

        return tool_calls[:2], final_answer

    async def _execute_tool_calls(
        self,
        tool_calls: list[PlannedToolCall],
        executed_signatures: set[str],
    ) -> list[ToolExecution]:
        results: list[ToolExecution] = []

        for call in tool_calls:
            signature = self._tool_signature(call)
            if signature in executed_signatures:
                continue

            output = await self._call_tool(call)
            executed_signatures.add(signature)
            results.append(ToolExecution(name=call.name, arguments=call.arguments, output=output))

        return results

    async def _call_tool(self, call: PlannedToolCall) -> str:
        name = call.name
        arguments = call.arguments or {}

        if name == "teacher_query":
            teacher_name = str(arguments.get("name") or "").strip()
            if not teacher_name:
                return "Teacher name is required."
            return await self.teacher_service.query_by_name(teacher_name)

        if name == "knowledge_query":
            query = str(arguments.get("question") or "").strip()
            if not query:
                return "Question is required."
            if self.rag_kb is None:
                return "Knowledge base is not initialized."
            return self.rag_kb.query(query)

        if name == "list_image_resources":
            return self.image_resource_service.list_resources_text()

        if name == "send_image":
            image_id_or_name = str(arguments.get("image_id_or_name") or "").strip()
            if not image_id_or_name:
                return "Image identifier is required."
            return await send_image.ainvoke(image_id_or_name)

        return f"Unsupported tool: {name}"

    async def _compose_final_answer(self, question: str, tool_results: list[ToolExecution]) -> str:
        if not tool_results:
            response = await self.answer_llm.ainvoke(
                [
                    SystemMessage(content=FINAL_SYSTEM_PROMPT),
                    HumanMessage(content=question),
                ]
            )
            return self._extract_text_content(response.content).strip()

        tool_context = self._format_tool_results(tool_results)
        response = await self.answer_llm.ainvoke(
            [
                SystemMessage(content=FINAL_SYSTEM_PROMPT),
                HumanMessage(
                    content=(
                        f"用户问题：\n{question}\n\n"
                        f"工具结果：\n{tool_context}\n\n"
                        "请根据这些结果给用户最终答复。"
                    )
                ),
            ]
        )
        return self._extract_text_content(response.content).strip()

    @staticmethod
    def _build_planner_input(question: str, tool_results: list[ToolExecution]) -> str:
        if not tool_results:
            return f"User question:\n{question}\n\nExisting tool results:\n(none)"

        return f"User question:\n{question}\n\nExisting tool results:\n{BotAgent._format_tool_results(tool_results)}"

    @staticmethod
    def _format_tool_results(tool_results: list[ToolExecution]) -> str:
        sections = []
        for index, result in enumerate(tool_results, start=1):
            sections.append(
                f"{index}. {result.name} {json.dumps(result.arguments, ensure_ascii=False)}\n{result.output}"
            )
        return "\n\n".join(sections)

    @staticmethod
    def _parse_planner_output(content: str) -> dict[str, Any] | None:
        text = content.strip()
        if not text:
            return None

        if text.startswith("```"):
            text = text.strip("`")
            if text.startswith("json"):
                text = text[4:].strip()

        candidate = text
        if not candidate.startswith("{"):
            match = JSON_BLOCK_PATTERN.search(text)
            if not match:
                return None
            candidate = match.group(0)

        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            return None

        if not isinstance(parsed, dict):
            return None

        return parsed

    @staticmethod
    def _extract_text_content(content: Any) -> str:
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            text_parts = []
            for item in content:
                if isinstance(item, str):
                    text_parts.append(item)
                elif isinstance(item, dict) and item.get("type") == "text":
                    text_parts.append(str(item.get("text", "")))
            return "\n".join(part.strip() for part in text_parts if part.strip())

        return str(content or "")

    @staticmethod
    def _tool_signature(call: PlannedToolCall) -> str:
        return f"{call.name}:{json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)}"

    @staticmethod
    def _fallback_plan(question: str, tool_results: list[ToolExecution]) -> list[PlannedToolCall]:
        existing_tools = {result.name for result in tool_results}
        planned_calls: list[PlannedToolCall] = []

        teacher_match = TEACHER_NAME_PATTERN.search(question)
        if teacher_match and "teacher_query" not in existing_tools:
            planned_calls.append(
                PlannedToolCall(name="teacher_query", arguments={"name": teacher_match.group(1)})
            )

        if any(keyword in question for keyword in KNOWLEDGE_KEYWORDS) and "knowledge_query" not in existing_tools:
            planned_calls.append(
                PlannedToolCall(name="knowledge_query", arguments={"question": question})
            )

        if any(keyword in question for keyword in IMAGE_KEYWORDS) and "list_image_resources" not in existing_tools:
            planned_calls.append(PlannedToolCall(name="list_image_resources", arguments={}))

        return planned_calls[:2]
