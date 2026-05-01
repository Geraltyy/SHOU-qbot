from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from app.agent.bot_agent import BotAgent
from app.agent.tools.custom_tools import qbot_context
from app.config import config
from app.utils.cache import RedisCache
from app.utils.kafka import KafkaConsumer, KafkaEnvelope, KafkaProducer
from app.utils.logger import logger


class MessageProcessorWorker:
    def __init__(self, worker_id: int, bot_agent: BotAgent):
        self.worker_id = worker_id
        self.bot_agent = bot_agent
        self.kafka_consumer = KafkaConsumer(
            config.INBOUND_TOPIC,
            group_id=config.PROCESSOR_GROUP_ID,
            client_id=f"processor-{worker_id}",
        )
        self.kafka_producer = KafkaProducer()
        self.cache = RedisCache()
        self._task: asyncio.Task | None = None

    async def start(self):
        await self.kafka_consumer.start()
        await self.kafka_producer.start()
        self._task = asyncio.create_task(self._run(), name=f"message-processor-{self.worker_id}")

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.kafka_consumer.stop()
        await self.kafka_producer.stop()

    async def _run(self):
        try:
            async for envelope in self.kafka_consumer.messages():
                await self._handle_envelope(envelope)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Processor worker %s crashed: %s", self.worker_id, exc, exc_info=True)

    async def _handle_envelope(self, envelope: KafkaEnvelope):
        data = envelope.value
        inbound_id = str(data["inbound_id"])

        if await self.cache.exists(self._processed_key(inbound_id)):
            await self.kafka_consumer.commit(envelope)
            return

        processing_lock_acquired = await self.cache.set_if_absent(
            self._processing_key(inbound_id),
            str(self.worker_id),
            ttl=config.PROCESSING_LOCK_TTL_SECONDS,
        )
        if not processing_lock_acquired:
            return

        ctx = {
            "inbound_id": inbound_id,
            "group_id": data["group_id"],
            "user_id": data.get("user_id"),
            "bot_id": data.get("bot_id"),
            "kafka_producer": self.kafka_producer,
            "send_sequence": 0,
        }
        token = qbot_context.set(ctx)

        try:
            if await self._is_daily_limit_exceeded():
                final_reply = config.DAILY_REPLY_LIMIT_MESSAGE.strip()
            else:
                final_reply = await self.bot_agent.run(data["raw_message"])
                final_reply = (final_reply or "").strip()

            if final_reply:
                final_task_id = f"{inbound_id}:final"
                await self.kafka_producer.send(
                    config.OUTBOUND_TOPIC,
                    {
                        "task_id": final_task_id,
                        "inbound_id": inbound_id,
                        "group_id": data["group_id"],
                        "user_id": data.get("user_id"),
                        "bot_id": data.get("bot_id"),
                        "message": final_reply,
                        "contain_type": "text",
                        "display_name": None,
                    },
                    key=final_task_id,
                )

            await self.cache.set(
                self._processed_key(inbound_id),
                "1",
                ttl=config.MESSAGE_DEDUP_TTL_SECONDS,
            )
            await self.kafka_consumer.commit(envelope)
            logger.info("Inbound message processed: %s", inbound_id)
        except Exception as exc:
            logger.error("Failed to process inbound message %s: %s", inbound_id, exc, exc_info=True)
        finally:
            qbot_context.reset(token)
            await self.cache.delete(self._processing_key(inbound_id))

    async def _is_daily_limit_exceeded(self) -> bool:
        limit = config.DAILY_REPLY_LIMIT
        if limit <= 0:
            return False

        counter_key = self._daily_limit_key()
        counter = await self.cache.increment(counter_key)
        if counter == 1:
            await self.cache.expire(counter_key, self._seconds_until_next_day())

        if counter > limit:
            logger.info("Daily reply limit exceeded: %s/%s", counter, limit)
            return True

        return False

    @staticmethod
    def _processed_key(inbound_id: str) -> str:
        return f"qbot:inbound:processed:{inbound_id}"

    @staticmethod
    def _processing_key(inbound_id: str) -> str:
        return f"qbot:inbound:processing:{inbound_id}"

    @staticmethod
    def _daily_limit_key() -> str:
        return f"qbot:daily_reply_count:{datetime.now().strftime('%Y%m%d')}"

    @staticmethod
    def _seconds_until_next_day() -> int:
        now = datetime.now().astimezone()
        next_day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return max(1, int((next_day - now).total_seconds()))


class MessageProcessorPool:
    def __init__(self, bot_agent: BotAgent, worker_count: int | None = None):
        total_workers = worker_count or config.PROCESSOR_WORKER_COUNT
        self.workers = [
            MessageProcessorWorker(worker_id=index + 1, bot_agent=bot_agent)
            for index in range(total_workers)
        ]

    async def start(self):
        for worker in self.workers:
            await worker.start()
        logger.info("MessageProcessorPool started with %s workers.", len(self.workers))

    async def stop(self):
        for worker in self.workers:
            await worker.stop()
