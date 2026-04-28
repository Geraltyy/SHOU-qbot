from __future__ import annotations

import asyncio

import aiohttp

from app.common.response_account import RESPONSE_ACCOUNTS
from app.config import config
from app.utils.cache import RedisCache
from app.utils.kafka import KafkaConsumer, KafkaEnvelope
from app.utils.logger import logger


class MessageSender:
    def __init__(self):
        self.accounts = [
            {"qq": str(account["qq"]), "port": int(account["port"])}
            for account in RESPONSE_ACCOUNTS
        ]
        self.cache = RedisCache()
        self.kafka_consumer = KafkaConsumer(
            config.OUTBOUND_TOPIC,
            group_id=config.SENDER_GROUP_ID,
            client_id="message-sender",
        )
        self._task: asyncio.Task | None = None
        self._account_index = 0
        self._session: aiohttp.ClientSession | None = None

    async def start(self):
        if not self.accounts:
            raise RuntimeError("No response accounts configured in app/common/response_account.py")

        await self.kafka_consumer.start()
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.HTTP_SEND_TIMEOUT_SECONDS)
        )
        self._task = asyncio.create_task(self._run(), name="message-sender")

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.kafka_consumer.stop()
        if self._session:
            await self._session.close()
            self._session = None

    async def _run(self):
        try:
            async for envelope in self.kafka_consumer.messages():
                await self._handle_envelope_with_retry(envelope)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("MessageSender crashed: %s", exc, exc_info=True)

    async def _handle_envelope_with_retry(self, envelope: KafkaEnvelope):
        task = envelope.value
        task_id = str(task.get("task_id"))

        while True:
            try:
                await self._handle_envelope(envelope)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error(
                    "Failed to send outbound message %s, will retry in %s seconds: %s",
                    task_id,
                    config.SENDER_RETRY_DELAY_SECONDS,
                    exc,
                    exc_info=True,
                )
                await asyncio.sleep(config.SENDER_RETRY_DELAY_SECONDS)

    async def _handle_envelope(self, envelope: KafkaEnvelope):
        task = envelope.value
        task_id = str(task["task_id"])
        sent_key = f"qbot:outbound:sent:{task_id}"

        if await self.cache.exists(sent_key):
            await self.kafka_consumer.commit(envelope)
            return

        account = self._pick_account(task.get("bot_id"))
        await self._send_via_account(account, task)

        await self.cache.set(sent_key, "1", ttl=config.MESSAGE_DEDUP_TTL_SECONDS)
        await self.kafka_consumer.commit(envelope)
        logger.info("Outbound message sent: %s via QQ %s", task_id, account["qq"])

    def _pick_account(self, preferred_bot_id: str | None):
        if preferred_bot_id:
            for account in self.accounts:
                if account["qq"] == str(preferred_bot_id):
                    return account

        account = self.accounts[self._account_index % len(self.accounts)]
        self._account_index += 1
        return account

    async def _send_via_account(self, account: dict, task: dict):
        payload = self._build_payload(task)
        url = f"http://127.0.0.1:{account['port']}/send_group_msg"

        async with self._session.post(url, json=payload) as response:
            if response.status != 200:
                body = await response.text()
                raise RuntimeError(f"HTTP {response.status}: {body}")

    @staticmethod
    def _build_payload(task: dict) -> dict:
        message_segments = []
        user_id = task.get("user_id")
        if user_id:
            message_segments.append({"type": "at", "data": {"qq": str(user_id)}})

        contain_type = task["contain_type"]
        if contain_type == "image":
            message_segments.append({"type": "image", "data": {"file": task["message"]}})
        else:
            message_segments.append({"type": "text", "data": {"text": task["message"]}})

        return {
            "group_id": task["group_id"],
            "message": message_segments,
        }
