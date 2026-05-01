import os
from dotenv import load_dotenv
import json

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))


def _get_env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None:
        return default

    stripped = value.strip()
    return stripped if stripped else default


class Config:

    SILICONFLOW_API_KEY_CHAT = _get_env("SILICONFLOW_API_KEY_chat", "")
    SILICONFLOW_API_KEY_EMBEDDING = _get_env("SILICONFLOW_API_KEY_embedding", "")
    SILICONFLOW_BASE_URL = _get_env("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1")

    ROUTER_MODEL = _get_env("ROUTER_MODEL", default="deepseek-ai/DeepSeek-V3")
    CHAT_MODEL = _get_env("CHAT_MODEL", "Pro/zai-org/GLM-5.1")
    EMBEDDING_MODEL = _get_env("EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-4B")
    RERANKING_MODEL = _get_env("RERANKING_MODEL", "Qwen/Qwen3-Reranker-4B")

    KAFKA_BOOTSTRAP_SERVERS = _get_env("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    INBOUND_TOPIC = _get_env("INBOUND_TOPIC", "qq_messages")
    OUTBOUND_TOPIC = _get_env("OUTBOUND_TOPIC", "qq_send_messages")
    PROCESSOR_GROUP_ID = _get_env("PROCESSOR_GROUP_ID", "qbot_processor_group")
    SENDER_GROUP_ID = _get_env("SENDER_GROUP_ID", "qbot_sender_group")
    PROCESSOR_WORKER_COUNT = int(_get_env("PROCESSOR_WORKER_COUNT", "3"))

    REDIS_HOST = _get_env("REDIS_HOST", "localhost")
    REDIS_PORT = int(_get_env("REDIS_PORT", "6379"))

    APP_HOST = _get_env("APP_HOST", "0.0.0.0")
    APP_PORT = int(_get_env("APP_PORT", "8080"))
    PUBLIC_BASE_URL = _get_env("PUBLIC_BASE_URL", f"http://127.0.0.1:{APP_PORT}")

    BOT_QQ = _get_env("BOT_QQ", "")

    @property
    def RESPONSE_ACCOUNTS(self):
        accounts_str = _get_env("RESPONSE_ACCOUNTS", "")
        if accounts_str:
            try:
                return json.loads(accounts_str)
            except json.JSONDecodeError:
                print(f"Warning: Failed to parse RESPONSE_ACCOUNTS: {accounts_str}")
                return []
        return [{"qq": "", "port": 3000}]  # 默认值

    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    STATIC_DIR = os.path.join(BASE_DIR, "static")
    DATAS_DIR = os.path.join(BASE_DIR, "datas")
    KNOWLEDGE_DIR = _get_env("KNOWLEDGE_DIR", os.path.join(DATAS_DIR, "knowledge"))
    VECTOR_STORE_DIR = _get_env("VECTOR_STORE_DIR", os.path.join(DATAS_DIR, "vector_store"))
    IMAGE_CATALOG_PATH = _get_env("IMAGE_CATALOG_PATH", os.path.join(DATAS_DIR, "image_resources.txt"))
    DB_PATH = _get_env("DB_PATH", os.path.join(DATAS_DIR, "teacher_data.db"))

    MESSAGE_DEDUP_TTL_SECONDS = int(_get_env("MESSAGE_DEDUP_TTL_SECONDS", str(7 * 24 * 3600)))
    PROCESSING_LOCK_TTL_SECONDS = int(_get_env("PROCESSING_LOCK_TTL_SECONDS", "1800"))
    HTTP_SEND_TIMEOUT_SECONDS = int(_get_env("HTTP_SEND_TIMEOUT_SECONDS", "20"))
    SENDER_RETRY_DELAY_SECONDS = float(_get_env("SENDER_RETRY_DELAY_SECONDS", "2"))
    DAILY_REPLY_LIMIT = int(_get_env("DAILY_REPLY_LIMIT", "200"))
    DAILY_REPLY_LIMIT_MESSAGE = _get_env("DAILY_REPLY_LIMIT_MESSAGE", "今日已达次数上限")
    RAG_TOP_K = int(_get_env("RAG_TOP_K", "4"))
    RAG_SCORE_HINT_LIMIT = int(_get_env("RAG_SCORE_HINT_LIMIT", "1200"))
    RAG_BACKEND = _get_env("RAG_BACKEND", "auto").lower()

    IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

    @classmethod
    def ensure_directories(cls) -> None:
        for path in (cls.STATIC_DIR, cls.DATAS_DIR, cls.KNOWLEDGE_DIR, cls.VECTOR_STORE_DIR):
            os.makedirs(path, exist_ok=True)

    @classmethod
    def static_url(cls, filename: str) -> str:
        normalized = filename.replace("\\", "/").lstrip("/")
        return f"{cls.PUBLIC_BASE_URL}/static/{normalized}"


config = Config()
