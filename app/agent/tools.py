from __future__ import annotations

from contextvars import ContextVar

from langchain.tools import tool

from app.config import config
from app.search_service.image_resource_service import ImageResourceService
from app.search_service.teacher_service import TeacherService
from app.utils.logger import logger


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


@tool
async def teacher_query(name: str) -> str:
    """Query teacher contact info. Pass only the teacher name."""
    try:
        return await _teacher_service.query_by_name(name)
    except Exception as exc:
        logger.error("teacher_query failed: %s", exc, exc_info=True)
        return "Teacher lookup failed."


@tool
async def knowledge_query(question: str) -> str:
    """Query the RAG knowledge base for campus policies and guides."""
    if _rag_knowledge_base is None:
        return "Knowledge base is not initialized."
    return _rag_knowledge_base.query(question)


@tool
async def list_image_resources() -> str:
    """List all available image resources. This tool takes no arguments."""
    if _image_resource_service is None:
        return "Image service is not initialized."
    return _image_resource_service.list_resources_text()


@tool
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


def get_all_tools():
    return [teacher_query, knowledge_query, list_image_resources, send_image]
