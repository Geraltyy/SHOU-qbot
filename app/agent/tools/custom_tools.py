from __future__ import annotations

from contextvars import ContextVar
from pydantic import BaseModel, Field
from langchain.tools import tool

from app.config import config
from app.search_service.image_resource_service import ImageResourceService
from app.search_service.teacher_service import TeacherService
from app.utils.logger import logger
from app.agent.tools.mcp_registry import mcp_registry

_teacher_service: TeacherService | None = None
_rag_knowledge_base = None
_image_resource_service: ImageResourceService | None = None

qbot_context: ContextVar[dict | None] = ContextVar("qbot_context", default=None)

def init_tools(
    teacher_service: TeacherService | None = None,
    rag_kb=None,
    image_resource_service: ImageResourceService | None = None,
):
    global _teacher_service, _rag_knowledge_base, _image_resource_service
    _teacher_service = teacher_service or TeacherService()
    _rag_knowledge_base = rag_kb
    _image_resource_service = image_resource_service or ImageResourceService()

def _get_context() -> dict:
    ctx = qbot_context.get()
    if not ctx:
        raise RuntimeError("No active message context.")
    return ctx

async def _enqueue_outbound_message(
    content: str,
    contain_type: str,
    display_name: str | None = None,
) -> str:
    ctx = _get_context()
    producer = ctx.get("kafka_producer")
    if producer is None:
        raise RuntimeError("No outbound producer in current context.")

    sequence = ctx["send_sequence"]
    ctx["send_sequence"] += 1
    task_id = f"{ctx['inbound_id']}:{sequence:03d}:{contain_type}"

    payload = {
        "task_id": task_id,
        "inbound_id": ctx["inbound_id"],
        "group_id": ctx["group_id"],
        "user_id": ctx["user_id"],
        "bot_id": ctx.get("bot_id"),
        "message": content,
        "contain_type": contain_type,
        "display_name": display_name,
    }
    await producer.send(config.OUTBOUND_TOPIC, payload, key=task_id)
    return task_id

class TeacherQueryInput(BaseModel):
    name: str = Field(..., description="Teacher's name to lookup, e.g., '李老师' or '张三'")

@tool("teacher_query", args_schema=TeacherQueryInput)
async def teacher_query(name: str) -> str:
    """Query teacher contact info. Pass only the teacher name."""
    try:
        if _teacher_service is None:
            return "Teacher service is not initialized."
        res = await _teacher_service.query_by_name(name)
        logger.info("teacher_query result length: %d", len(res))
        return res
    except Exception as exc:
        logger.error("teacher_query failed: %s", exc, exc_info=True)
        return "Teacher lookup failed."

class KnowledgeQueryInput(BaseModel):
    question: str = Field(..., description="The query to search in the knowledge base.")

@tool("knowledge_query", args_schema=KnowledgeQueryInput)
async def knowledge_query(question: str) -> str:
    """Query the RAG knowledge base for campus policies, guides, and general info."""
    if _rag_knowledge_base is None:
        return "Knowledge base is not initialized."
    res = _rag_knowledge_base.query(question)
    logger.info("knowledge_query result length: %d", len(res))
    return res

class ImageResourceInput(BaseModel):
    pass

@tool("list_image_resources", args_schema=ImageResourceInput)
async def list_image_resources() -> str:
    """List all available image resources. Use this to find image names before sending."""
    if _image_resource_service is None:
        return "Image service is not initialized."
    return _image_resource_service.list_resources_text()

class SendImageInput(BaseModel):
    image_id_or_name: str = Field(..., description="The numeric ID or the name of the image to send.")

@tool("send_image", args_schema=SendImageInput)
async def send_image(image_id_or_name: str) -> str:
    """Send one image by numeric id or file name."""
    if _image_resource_service is None:
        return "Image service is not initialized."

    resource = _image_resource_service.resolve(image_id_or_name)
    if resource is None:
        return f"Image not found: {image_id_or_name}. Call list_image_resources first."

    await _enqueue_outbound_message(
        content=resource.url,
        contain_type="image",
        display_name=resource.name,
    )
    return f"Image sent: {resource.name}"

class SendStageMessageInput(BaseModel):
    content: str = Field(..., description="The content of the stage message to send to the user.")

@tool("send_stage_message", args_schema=SendStageMessageInput)
async def send_stage_message(content: str) -> str:
    """Send an intermediate progress message to the user during long tasks."""
    await _enqueue_outbound_message(
        content=content,
        contain_type="text"
    )
    return "Stage message sent successfully."

# Register all tools to MCP registry
mcp_registry.register(teacher_query)
mcp_registry.register(knowledge_query)
mcp_registry.register(list_image_resources)
mcp_registry.register(send_image)
mcp_registry.register(send_stage_message)
