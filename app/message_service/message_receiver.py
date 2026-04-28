from __future__ import annotations

import hashlib
import re
import time
from typing import Any

from app.config import config
from app.utils.cache import RedisCache
from app.utils.kafka import KafkaProducer
from app.utils.logger import logger


CQ_CODE_PATTERN = re.compile(r"\[CQ:(?P<type>[^,\]]+)(?P<params>(?:,[^\]]*)?)\]")
TRIGGER_PATTERN = re.compile(r"^\s*shou(?:[\s,.:;!?，。：；！？]+)?", re.IGNORECASE)

SEGMENT_PLACEHOLDERS = {
    "image": "[图片]",
    "face": "[表情]",
    "record": "[语音]",
    "video": "[视频]",
    "file": "[文件]",
    "xml": "[XML]",
    "json": "[JSON]",
    "markdown": "[Markdown]",
}


class MessageReceiver:
    def __init__(self):
        self.kafka_producer = KafkaProducer()
        self.cache = RedisCache()
        self._started = False

    async def start(self):
        if not self._started:
            await self.kafka_producer.start()
            self._started = True

    async def stop(self):
        if self._started:
            await self.kafka_producer.stop()
            self._started = False

    async def process(self, data: dict) -> bool:
        if not self._started:
            raise RuntimeError("Kafka producer is not started")

        if not self._is_supported_group_message(data):
            return False

        bot_id = str(data.get("self_id") or config.BOT_QQ or "").strip()
        if not bot_id:
            logger.warning("BOT_QQ is not configured and self_id is missing, skip message.")
            return False

        message_segments = self._get_message_segments(data)

        if not self._is_triggered(data, message_segments):
            return False

        clean_text = self._extract_clean_text(data, message_segments)
        if not clean_text:
            return False

        inbound_id = self._build_inbound_id(data, clean_text)
        received_key = f"qbot:inbound:received:{inbound_id}"
        is_first_seen = await self.cache.set_if_absent(
            received_key,
            "1",
            ttl=config.MESSAGE_DEDUP_TTL_SECONDS,
        )
        if not is_first_seen:
            logger.info("Duplicate inbound message ignored: %s", inbound_id)
            return False

        payload = {
            "inbound_id": inbound_id,
            "source_message_id": data.get("message_id"),
            "group_id": data.get("group_id"),
            "user_id": data.get("user_id"),
            "bot_id": bot_id,
            "raw_message": clean_text,
            "message_type": "group",
            "received_at": int(time.time()),
        }
        await self.kafka_producer.send(config.INBOUND_TOPIC, payload, key=inbound_id)
        logger.info("Inbound message enqueued: %s", inbound_id)
        return True

    @staticmethod
    def _is_supported_group_message(data: dict) -> bool:
        post_type = str(data.get("post_type") or "").strip().lower()
        if post_type and post_type != "message":
            return False

        return str(data.get("message_type") or "").strip().lower() == "group"

    @classmethod
    def _is_triggered(cls, data: dict, message_segments: list[dict[str, Any]]) -> bool:
        message_text = cls._build_message_text(data, message_segments)
        return bool(message_text and TRIGGER_PATTERN.match(message_text))

    @classmethod
    def _extract_clean_text(cls, data: dict, message_segments: list[dict[str, Any]]) -> str:
        message_text = cls._build_message_text(data, message_segments)
        if not message_text:
            return ""
        return TRIGGER_PATTERN.sub("", message_text, count=1).strip()

    @classmethod
    def _build_message_text(cls, data: dict, message_segments: list[dict[str, Any]]) -> str:
        text_parts: list[str] = []

        for segment in message_segments:
            segment_type = str(segment.get("type") or "").strip().lower()
            segment_data = segment.get("data") or {}

            if segment_type == "text":
                text = str(segment_data.get("text", "")).strip()
                if text:
                    text_parts.append(text)
                continue

            placeholder = SEGMENT_PLACEHOLDERS.get(segment_type, "")
            if placeholder:
                text_parts.append(placeholder)

        if text_parts:
            return " ".join(part.strip() for part in text_parts if part.strip()).strip()

        raw_message = cls._get_raw_message_text(data)
        if not raw_message:
            return ""

        return raw_message.strip()

    @staticmethod
    def _build_inbound_id(data: dict, clean_text: str) -> str:
        if data.get("message_id") is not None:
            return f"msg-{data['message_id']}"

        raw = f"{data.get('group_id')}|{data.get('user_id')}|{clean_text}"
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
        return f"hash-{digest}"

    @classmethod
    def _get_message_segments(cls, data: dict) -> list[dict[str, Any]]:
        message = data.get("message")
        if isinstance(message, list):
            segments: list[dict[str, Any]] = []
            for item in message:
                if isinstance(item, dict):
                    segments.append(
                        {
                            "type": str(item.get("type") or "").strip().lower(),
                            "data": item.get("data") or {},
                        }
                    )
                elif isinstance(item, str):
                    segments.extend(cls._parse_cq_string(item))
            return segments

        if isinstance(message, str):
            return cls._parse_cq_string(message)

        raw_message = cls._get_raw_message_text(data)
        if raw_message:
            return cls._parse_cq_string(raw_message)

        return []

    @staticmethod
    def _get_raw_message_text(data: dict) -> str:
        for key in ("raw_message", "original_message", "message"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    @classmethod
    def _parse_cq_string(cls, message: str) -> list[dict[str, Any]]:
        if not message:
            return []

        segments: list[dict[str, Any]] = []
        cursor = 0

        for match in CQ_CODE_PATTERN.finditer(message):
            if match.start() > cursor:
                cls._append_text_segment(segments, message[cursor:match.start()])

            segment_type = match.group("type").strip().lower()
            params_raw = match.group("params").lstrip(",")
            params: dict[str, str] = {}
            if params_raw:
                for item in params_raw.split(","):
                    if "=" not in item:
                        continue
                    key, value = item.split("=", 1)
                    params[key] = cls._decode_cq_text(value)

            segments.append({"type": segment_type, "data": params})
            cursor = match.end()

        if cursor < len(message):
            cls._append_text_segment(segments, message[cursor:])

        if not segments:
            cls._append_text_segment(segments, message)

        return segments

    @classmethod
    def _append_text_segment(cls, segments: list[dict[str, Any]], text: str) -> None:
        decoded = cls._decode_cq_text(text)
        if decoded:
            segments.append({"type": "text", "data": {"text": decoded}})

    @staticmethod
    def _decode_cq_text(text: str) -> str:
        return (
            text.replace("&amp;", "&")
            .replace("&#91;", "[")
            .replace("&#93;", "]")
            .replace("&#44;", ",")
            .strip()
        )
