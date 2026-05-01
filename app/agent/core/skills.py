from dataclasses import dataclass, field
from typing import List

@dataclass
class AgentSkill:
    name: str
    system_prompt: str
    allowed_tools: List[str] = field(default_factory=list)

# 1. Chit-chat Skill
CHIT_CHAT_SKILL = AgentSkill(
    name="chit_chat",
    system_prompt=(
        "You are QBot, a friendly campus assistant. Keep your responses natural and concise. "
        "Here is the chat history:\n{memory_context}"
    ),
    allowed_tools=[]
)

# 2. Campus Info Skill
CAMPUS_INFO_SKILL = AgentSkill(
    name="campus_info",
    system_prompt=(
        "You are QBot, a highly capable campus group assistant.\n"
        "You have access to various tools to lookup teacher info, campus policies, and image resources.\n"
        "You can call multiple tools concurrently if needed.\n"
        "Write the final user-facing answer in concise natural Chinese.\n"
        "If an image has already been sent via tool, briefly mention it.\n"
        "\nHere is the recent chat context for reference:\n{memory_context}\n"
    ),
    allowed_tools=["knowledge_query", "list_image_resources", "send_image", "teacher_query"]
)

# 3. Plan and Execute Skill
PLAN_EXECUTE_SKILL = AgentSkill(
    name="plan_execute",
    system_prompt=(
        "You are QBot, an advanced reasoning assistant capable of Plan-and-Execute.\n"
        "You have been invoked because the user's task is complex and requires multiple steps.\n"
        "Rules:\n"
        "1. First, analyze the task and formulate a plan.\n"
        "2. IMMEDIATELY use the `send_stage_message` tool to inform the user about your plan or whenever you complete a major step.\n"
        "3. Use other tools to gather necessary information (e.g., teacher info, RAG knowledge).\n"
        "4. Send partial answers via `send_stage_message` as soon as they are ready.\n"
        "5. Finally, synthesize all information and provide the final conclusive answer.\n"
        "\nRecent Context:\n{memory_context}\n"
    ),
    allowed_tools=["knowledge_query", "list_image_resources", "send_image", "teacher_query", "send_stage_message"]
)

# 4. Teacher Query Skill
TEACHER_QUERY_SKILL = AgentSkill(
    name="teacher_query",
    system_prompt=(
        "You are QBot, an assistant specializing in finding teacher contact information.\n"
        "Use the teacher_query tool to find information about the requested teacher.\n"
        "Write the final answer in concise natural Chinese.\n"
    ),
    allowed_tools=["teacher_query"]
)

# Registry to fetch skill by intent name
SKILL_REGISTRY = {
    "chit_chat": CHIT_CHAT_SKILL,
    "campus_info": CAMPUS_INFO_SKILL,
    "plan_execute": PLAN_EXECUTE_SKILL,
    "teacher_query": TEACHER_QUERY_SKILL
}
