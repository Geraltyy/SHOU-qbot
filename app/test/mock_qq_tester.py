from __future__ import annotations

import argparse
import json
import queue
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import requests

from app.common.response_account import RESPONSE_ACCOUNTS
from app.config import config


DEFAULT_APP_URL = "http://127.0.0.1:8080/message"
DEFAULT_TRIGGER_KEYWORD = "shou"


@dataclass
class ReceivedMessage:
    path: str
    payload: dict[str, Any]
    received_at: float


class _MockQQHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str, port: int):
        super().__init__((host, port), _MockQQRequestHandler)
        self.events: queue.Queue[ReceivedMessage] = queue.Queue()
        self.history: list[ReceivedMessage] = []
        self._history_lock = threading.Lock()

    def record(self, path: str, payload: dict[str, Any]) -> None:
        message = ReceivedMessage(path=path, payload=payload, received_at=time.time())
        with self._history_lock:
            self.history.append(message)
        self.events.put(message)
        _print_outbound_message(message)


class _MockQQRequestHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path not in {"/send_group_msg", "/send"}:
            self._write_json(404, {"status": "not_found"})
            return

        content_length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_length)

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            self._write_json(400, {"status": "bad_json", "detail": str(exc)})
            return

        self.server.record(self.path, payload)
        self._write_json(200, {"status": "ok"})

    def log_message(self, format: str, *args) -> None:
        return

    def _write_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MockQQListener:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self._server = _MockQQHTTPServer(host, port)
        self._thread = threading.Thread(target=self._server.serve_forever, name="mock-qq-listener", daemon=True)

    def start(self) -> None:
        self._thread.start()
        print(f"Mock QQ listener started at http://{self.host}:{self.port}")
        print("Listening on /send_group_msg and /send")

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=3)

    def wait_for_messages(self, expected_count: int, timeout: float) -> list[ReceivedMessage]:
        deadline = time.time() + timeout
        collected: list[ReceivedMessage] = []

        while len(collected) < expected_count:
            remaining = deadline - time.time()
            if remaining <= 0:
                break

            try:
                collected.append(self._server.events.get(timeout=remaining))
            except queue.Empty:
                break

        return collected


def build_group_message(
    text: str,
    bot_qq: str,
    group_id: int,
    user_id: int,
    message_id: int,
    message_format: str = "array",
) -> dict[str, Any]:
    clean_text = text.strip()
    trigger_message = f"{DEFAULT_TRIGGER_KEYWORD} {clean_text}".strip()
    if message_format == "string":
        message: Any = trigger_message
    else:
        message = [{"type": "text", "data": {"text": trigger_message}}]

    return {
        "time": int(time.time()),
        "post_type": "message",
        "message_type": "group",
        "sub_type": "normal",
        "message_id": message_id,
        "group_id": group_id,
        "user_id": user_id,
        "self_id": int(bot_qq),
        "font": 14,
        "message": message,
        "raw_message": trigger_message,
        "sender": {
            "user_id": user_id,
            "nickname": "MockUser",
            "card": "",
            "role": "member",
        },
    }


def send_to_qbot(app_url: str, payload: dict[str, Any], timeout: float) -> requests.Response:
    response = requests.post(app_url, json=payload, timeout=timeout)
    response.raise_for_status()
    return response


def run_listener(host: str, port: int) -> None:
    listener = MockQQListener(host=host, port=port)
    listener.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping mock QQ listener...")
    finally:
        listener.stop()


def run_send(
    app_url: str,
    bot_qq: str,
    group_id: int,
    user_id: int,
    texts: list[str],
    timeout: float,
    message_format: str,
) -> None:
    for index, text in enumerate(texts, start=1):
        payload = build_group_message(
            text=text,
            bot_qq=bot_qq,
            group_id=group_id,
            user_id=user_id,
            message_id=int(time.time() * 1000) + index,
            message_format=message_format,
        )
        print(f"\nSending case {index}: {text}")
        response = send_to_qbot(app_url=app_url, payload=payload, timeout=timeout)
        print(f"HTTP {response.status_code}: {response.text}")


def run_roundtrip(
    listener_host: str,
    listener_port: int,
    app_url: str,
    bot_qq: str,
    group_id: int,
    user_id: int,
    texts: list[str],
    timeout: float,
    wait_seconds: float,
    message_format: str,
) -> int:
    listener = MockQQListener(host=listener_host, port=listener_port)
    listener.start()

    try:
        run_send(
            app_url=app_url,
            bot_qq=bot_qq,
            group_id=group_id,
            user_id=user_id,
            texts=texts,
            timeout=timeout,
            message_format=message_format,
        )

        received = listener.wait_for_messages(expected_count=len(texts), timeout=wait_seconds)
        print(f"\nReceived {len(received)}/{len(texts)} outbound message(s).")
        return 0 if len(received) == len(texts) else 1
    finally:
        listener.stop()


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mock QQ bot tester for QBot. It can listen on the QQ HTTP API port, "
        "send webhook messages to QBot, or do both in one roundtrip test.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    listen_parser = subparsers.add_parser("listen", help="Listen on the mock QQ HTTP API port.")
    listen_parser.add_argument("--host", default="127.0.0.1")
    listen_parser.add_argument("--port", type=int, default=_default_qq_port())

    send_parser = subparsers.add_parser("send", help="Send one or more webhook messages to QBot.")
    _add_send_arguments(send_parser)

    roundtrip_parser = subparsers.add_parser(
        "roundtrip",
        help="Start the mock QQ listener, send webhook messages to QBot, and wait for replies.",
    )
    _add_send_arguments(roundtrip_parser)
    roundtrip_parser.add_argument("--listener-host", default="127.0.0.1")
    roundtrip_parser.add_argument("--listener-port", type=int, default=_default_qq_port())
    roundtrip_parser.add_argument("--wait-seconds", type=float, default=20.0)

    return parser


def _add_send_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--app-url", default=DEFAULT_APP_URL)
    parser.add_argument("--bot-qq", default=_default_bot_qq())
    parser.add_argument("--group-id", type=int, default=123456789)
    parser.add_argument("--user-id", type=int, default=987654321)
    parser.add_argument(
        "--text",
        action="append",
        dest="texts",
        help="Group message text. Repeat this option to send multiple cases.",
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--message-format", choices=("array", "string"), default="array")


def _default_bot_qq() -> str:
    if config.BOT_QQ:
        return str(config.BOT_QQ)

    if RESPONSE_ACCOUNTS:
        return str(RESPONSE_ACCOUNTS[0]["qq"])

    return "你的qq号"


def _default_qq_port() -> int:
    if RESPONSE_ACCOUNTS:
        return int(RESPONSE_ACCOUNTS[0]["port"])
    return 3000


def _default_texts() -> list[str]:
    return [
        "\u5e2e\u6211\u67e5\u8be2\u738b\u6625\u534e\u8001\u5e08\u7684\u8054\u7cfb\u65b9\u5f0f",
        "\u5b66\u6821\u7f13\u8003\u6d41\u7a0b\u662f\u4ec0\u4e48\uff1f",
    ]


def _print_outbound_message(message: ReceivedMessage) -> None:
    payload = message.payload
    print("\n" + "=" * 48)
    print(f"Received QQ API call: {message.path}")
    print(f"Group ID: {payload.get('group_id')}")
    print("Segments:")
    for segment in payload.get("message", []):
        segment_type = segment.get("type")
        data = segment.get("data") or {}
        if segment_type == "at":
            print(f"  [at] {data.get('qq')}")
        elif segment_type == "text":
            print(f"  [text] {data.get('text')}")
        elif segment_type == "image":
            print(f"  [image] {data.get('file')}")
        else:
            print(f"  [{segment_type}] {json.dumps(data, ensure_ascii=False)}")
    print("=" * 48)


def legacy_mock_receiver_main() -> None:
    parser = argparse.ArgumentParser(description="Backward-compatible mock QQ listener.")
    parser.add_argument("port", nargs="?", type=int, default=_default_qq_port())
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    run_listener(host=args.host, port=args.port)


def legacy_test_one_main() -> None:
    texts = _default_texts()
    run_send(
        app_url=DEFAULT_APP_URL,
        bot_qq=_default_bot_qq(),
        group_id=123456789,
        user_id=987654321,
        texts=texts,
        timeout=10.0,
        message_format="array",
    )


def main() -> int:
    parser = build_argument_parser()
    args = parser.parse_args()

    if args.command == "listen":
        run_listener(host=args.host, port=args.port)
        return 0

    texts = args.texts or _default_texts()

    if args.command == "send":
        run_send(
            app_url=args.app_url,
            bot_qq=str(args.bot_qq),
            group_id=args.group_id,
            user_id=args.user_id,
            texts=texts,
            timeout=args.timeout,
            message_format=args.message_format,
        )
        return 0

    return run_roundtrip(
        listener_host=args.listener_host,
        listener_port=args.listener_port,
        app_url=args.app_url,
        bot_qq=str(args.bot_qq),
        group_id=args.group_id,
        user_id=args.user_id,
        texts=texts,
        timeout=args.timeout,
        wait_seconds=args.wait_seconds,
        message_format=args.message_format,
    )


if __name__ == "__main__":
    raise SystemExit(main())
