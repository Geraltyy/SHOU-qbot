import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles

from app.agent.bot_agent import BotAgent
from app.agent.rag.retriever import RAGKnowledgeBase
from app.api import gateway
from app.config import config
from app.message_service.message_processor import MessageProcessorPool
from app.message_service.message_receiver import MessageReceiver
from app.message_service.message_sender import MessageSender
from app.search_service.image_resource_service import ImageResourceService
from app.search_service.teacher_service import TeacherService
from app.utils.database import DatabasePool
from app.utils.logger import logger


config.ensure_directories()

@asynccontextmanager
async def lifespan(app: FastAPI):
    await DatabasePool.create_pool(config.DB_PATH)

    rag_kb = RAGKnowledgeBase()
    rag_loaded = rag_kb.load()

    image_resource_service = ImageResourceService()
    image_resource_service.refresh_catalog()

    teacher_service = TeacherService()
    bot_agent = BotAgent(
        teacher_service=teacher_service,
        rag_kb=rag_kb,
        image_resource_service=image_resource_service,
    )

    message_receiver = MessageReceiver()
    await message_receiver.start()

    processor_pool = MessageProcessorPool(bot_agent=bot_agent)
    await processor_pool.start()

    message_sender = MessageSender()
    await message_sender.start()

    app.state.rag_kb = rag_kb
    app.state.teacher_service = teacher_service
    app.state.image_resource_service = image_resource_service
    app.state.bot_agent = bot_agent
    app.state.message_receiver = message_receiver
    app.state.processor_pool = processor_pool
    app.state.message_sender = message_sender

    logger.info("QBot started. RAG loaded: %s", rag_loaded)
    
    yield

    if hasattr(app.state, "message_sender"):
        await app.state.message_sender.stop()
    if hasattr(app.state, "processor_pool"):
        await app.state.processor_pool.stop()
    if hasattr(app.state, "message_receiver"):
        await app.state.message_receiver.stop()
    await DatabasePool.close_pool()

app = FastAPI(title="QBot Campus Assistant", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
app.include_router(gateway.router)





if __name__ == "__main__":
    uvicorn.run(app, host=config.APP_HOST, port=config.APP_PORT)
