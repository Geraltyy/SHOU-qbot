import json
from dataclasses import dataclass
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.structs import OffsetAndMetadata, TopicPartition

from app.config import config


@dataclass
class KafkaEnvelope:
    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: dict[str, Any]


class KafkaProducer:
    def __init__(self):
        self.producer = AIOKafkaProducer(bootstrap_servers=config.KAFKA_BOOTSTRAP_SERVERS)
        self._started = False

    async def start(self):
        if not self._started:
            await self.producer.start()
            self._started = True

    async def send(self, topic: str, message: dict[str, Any], key: str | None = None):
        if not self._started:
            raise RuntimeError("Kafka producer not started")

        await self.producer.send_and_wait(
            topic,
            value=json.dumps(message, ensure_ascii=False).encode("utf-8"),
            key=key.encode("utf-8") if key else None,
        )

    async def stop(self):
        if self._started:
            await self.producer.stop()
            self._started = False


class KafkaConsumer:
    def __init__(
        self,
        topic: str,
        group_id: str,
        client_id: str | None = None,
        auto_offset_reset: str = "earliest",
    ):
        self.topic = topic
        self.consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=config.KAFKA_BOOTSTRAP_SERVERS,
            group_id=group_id,
            client_id=client_id,
            enable_auto_commit=False,
            auto_offset_reset=auto_offset_reset,
        )
        self._started = False

    async def start(self):
        if not self._started:
            await self.consumer.start()
            self._started = True

    async def stop(self):
        if self._started:
            await self.consumer.stop()
            self._started = False

    async def messages(self):
        await self.start()
        async for msg in self.consumer:
            yield KafkaEnvelope(
                topic=msg.topic,
                partition=msg.partition,
                offset=msg.offset,
                key=msg.key,
                value=json.loads(msg.value.decode("utf-8")),
            )

    async def commit(self, envelope: KafkaEnvelope):
        topic_partition = TopicPartition(envelope.topic, envelope.partition)
        await self.consumer.commit({topic_partition: OffsetAndMetadata(envelope.offset + 1, "")})
