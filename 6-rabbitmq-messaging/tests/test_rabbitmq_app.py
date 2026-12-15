"""Интеграционные тесты RabbitMQ-приложения через RabbitMQ Management HTTP API."""

from __future__ import annotations

import base64
import json
import os
import time
import unittest
import uuid
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

RABBITMQ_API_URL = os.getenv("RABBITMQ_API_URL", "http://127.0.0.1:15672/api").rstrip("/")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "rmq_user")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "rmq_password")
RABBITMQ_VHOST = os.getenv("RABBITMQ_VHOST", "/")
ENCODED_VHOST = quote(RABBITMQ_VHOST, safe="")

EXCHANGE_NAME = os.getenv("EXCHANGE_NAME", "calc.tasks")
DLX_NAME = os.getenv("DLX_NAME", "calc.dlx")
DLQ_NAME = os.getenv("DLQ_NAME", "calc.dlq")
MATH_QUEUE_NAME = os.getenv("MATH_QUEUE_NAME", "calc.math.queue")
STATS_QUEUE_NAME = os.getenv("STATS_QUEUE_NAME", "calc.stats.queue")


def api_request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    token = base64.b64encode(f"{RABBITMQ_USER}:{RABBITMQ_PASSWORD}".encode("utf-8")).decode("ascii")
    headers = {
        "Authorization": f"Basic {token}",
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = Request(f"{RABBITMQ_API_URL}{path}", data=data, headers=headers, method=method)
    with urlopen(req, timeout=10) as resp:
        body = resp.read().decode("utf-8")
        return resp.status, json.loads(body) if body else None


def publish_to_exchange(
    routing_key: str,
    payload_str: str,
    message_id: str,
    content_type: str = "application/json",
) -> dict[str, Any]:
    status, data = api_request(
        "POST",
        f"/exchanges/{ENCODED_VHOST}/{quote(EXCHANGE_NAME, safe='')}/publish",
        {
            "properties": {
                "delivery_mode": 2,
                "content_type": content_type,
                "message_id": message_id,
            },
            "routing_key": routing_key,
            "payload": payload_str,
            "payload_encoding": "string",
        },
    )
    if status != 200:
        raise AssertionError(f"Ожидался HTTP 200 при публикации, получено {status}.")
    return data


def peek_dlq_messages(count: int = 500) -> list[dict[str, Any]]:
    status, data = api_request(
        "POST",
        f"/queues/{ENCODED_VHOST}/{quote(DLQ_NAME, safe='')}/get",
        {
            "count": count,
            "ackmode": "ack_requeue_true",
            "encoding": "auto",
        },
    )
    if status != 200:
        raise AssertionError(f"Ожидался HTTP 200 при чтении DLQ, получено {status}.")
    return data if isinstance(data, list) else []


def extract_task_id(dlq_item: dict[str, Any]) -> str | None:
    props = dlq_item.get("properties") or {}
    if props.get("message_id"):
        return str(props["message_id"])
    payload = dlq_item.get("payload")
    if isinstance(payload, str):
        try:
            parsed = json.loads(payload)
            if isinstance(parsed, dict) and parsed.get("task_id"):
                return str(parsed["task_id"])
        except json.JSONDecodeError:
            pass
    return None


class TestRabbitMQApplication(unittest.TestCase):
    def test_broker_aliveness(self) -> None:
        status, data = api_request("GET", f"/aliveness-test/{ENCODED_VHOST}")
        self.assertEqual(status, 200)
        self.assertEqual(data.get("status"), "ok")

    def test_topology_exchanges_queues_and_bindings(self) -> None:
        status, main_ex = api_request("GET", f"/exchanges/{ENCODED_VHOST}/{quote(EXCHANGE_NAME, safe='')}")
        self.assertEqual(status, 200)
        self.assertEqual(main_ex["type"], "topic")
        self.assertTrue(main_ex["durable"])

        status, dlx_ex = api_request("GET", f"/exchanges/{ENCODED_VHOST}/{quote(DLX_NAME, safe='')}")
        self.assertEqual(status, 200)
        self.assertEqual(dlx_ex["type"], "direct")
        self.assertTrue(dlx_ex["durable"])

        for queue_name in (MATH_QUEUE_NAME, STATS_QUEUE_NAME):
            status, queue_info = api_request("GET", f"/queues/{ENCODED_VHOST}/{quote(queue_name, safe='')}")
            self.assertEqual(status, 200)
            self.assertTrue(queue_info["durable"])
            args = queue_info.get("arguments") or {}
            self.assertEqual(args.get("x-dead-letter-exchange"), DLX_NAME)
            self.assertEqual(args.get("x-dead-letter-routing-key"), DLQ_NAME)

        status, dlq_info = api_request("GET", f"/queues/{ENCODED_VHOST}/{quote(DLQ_NAME, safe='')}")
        self.assertEqual(status, 200)
        self.assertTrue(dlq_info["durable"])
        self.assertIn("x-max-length", dlq_info.get("arguments") or {})

        status, bindings = api_request("GET", f"/bindings/{ENCODED_VHOST}")
        self.assertEqual(status, 200)
        binding_tuples = {
            (b["source"], b["destination"], b["routing_key"])
            for b in bindings
            if b.get("destination_type") == "queue"
        }
        self.assertIn((EXCHANGE_NAME, MATH_QUEUE_NAME, "calc.math.*"), binding_tuples)
        self.assertIn((EXCHANGE_NAME, STATS_QUEUE_NAME, "calc.stats.*"), binding_tuples)
        self.assertIn((DLX_NAME, DLQ_NAME, DLQ_NAME), binding_tuples)

    def test_consumers_connected(self) -> None:
        for queue_name in (MATH_QUEUE_NAME, STATS_QUEUE_NAME):
            status, queue_info = api_request("GET", f"/queues/{ENCODED_VHOST}/{quote(queue_name, safe='')}")
            self.assertEqual(status, 200)
            self.assertGreaterEqual(
                queue_info.get("consumers", 0),
                1,
                f"На очереди {queue_name} должен быть подключен минимум 1 consumer.",
            )

    def test_valid_messages_routed_and_processed_without_dlq(self) -> None:
        valid_cases = [
            ("calc.math.add", "add", {"a": 14, "b": 28}),
            ("calc.math.div", "div", {"a": 100, "b": 8}),
            ("calc.stats.mean", "mean", {"values": [10, 20, 30, 40]}),
            ("calc.stats.variance", "variance", {"values": [4, 8, 6, 5, 3]}),
        ]
        sent_ids: set[str] = set()

        for routing_key, operation, params in valid_cases:
            task_id = f"valid-{uuid.uuid4().hex[:10]}"
            sent_ids.add(task_id)
            body = json.dumps(
                {
                    "task_id": task_id,
                    "operation": operation,
                    "params": params,
                }
            )
            result = publish_to_exchange(routing_key, body, task_id)
            self.assertTrue(
                result.get("routed"),
                f"Сообщение с routing_key={routing_key} не было маршрутизировано.",
            )

        time.sleep(2.5)

        dlq_items = peek_dlq_messages(count=500)
        dlq_ids = {extract_task_id(item) for item in dlq_items}
        unexpected = sent_ids.intersection(dlq_ids)
        self.assertFalse(
            unexpected,
            f"Корректные задачи ошибочно попали в DLQ: {sorted(unexpected)}",
        )

    def test_invalid_messages_rejected_to_dlq_with_x_death(self) -> None:
        invalid_cases: list[tuple[str, str, str, str]] = []
        raw_specs = [
            ("calc.math.div", MATH_QUEUE_NAME, "application/json", json.dumps({"operation": "div", "params": {"a": 10, "b": 0}})),
            ("calc.math.sqrt", MATH_QUEUE_NAME, "application/json", json.dumps({"operation": "sqrt", "params": {"x": -16}})),
            ("calc.stats.mean", STATS_QUEUE_NAME, "application/json", json.dumps({"operation": "mean", "params": {"values": []}})),
            ("calc.stats.variance", STATS_QUEUE_NAME, "application/json", json.dumps({"operation": "variance", "params": {"values": [7]}})),
            ("calc.math.add", MATH_QUEUE_NAME, "text/plain", "{not-valid-json"),
        ]

        expected_origin: dict[str, str] = {}
        for routing_key, origin_queue, content_type, body_template in raw_specs:
            task_id = f"fail-{uuid.uuid4().hex[:10]}"
            expected_origin[task_id] = origin_queue
            if content_type == "application/json":
                parsed = json.loads(body_template)
                parsed["task_id"] = task_id
                payload_str = json.dumps(parsed)
            else:
                payload_str = body_template
            invalid_cases.append((task_id, routing_key, content_type, payload_str))

        for task_id, routing_key, content_type, payload_str in invalid_cases:
            result = publish_to_exchange(routing_key, payload_str, task_id, content_type=content_type)
            self.assertTrue(
                result.get("routed"),
                f"Тестовое ошибочное сообщение {task_id} ({routing_key}) не было маршрутизировано.",
            )

        found_items: dict[str, dict[str, Any]] = {}
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            for item in peek_dlq_messages(count=500):
                item_id = extract_task_id(item)
                if item_id in expected_origin:
                    found_items[item_id] = item
            if len(found_items) == len(expected_origin):
                break
            time.sleep(0.5)

        missing = set(expected_origin.keys()) - set(found_items.keys())
        self.assertFalse(
            missing,
            f"Не все отклоненные сообщения обнаружены в DLQ ({DLQ_NAME}): {sorted(missing)}",
        )

        for task_id, origin_queue in expected_origin.items():
            headers = (found_items[task_id].get("properties") or {}).get("headers") or {}
            x_death = headers.get("x-death")
            self.assertIsInstance(x_death, list, f"У сообщения {task_id} отсутствует заголовок x-death.")
            self.assertGreaterEqual(len(x_death), 1)
            latest_death = x_death[0]
            self.assertEqual(latest_death.get("reason"), "rejected")
            self.assertEqual(latest_death.get("exchange"), EXCHANGE_NAME)
            self.assertEqual(latest_death.get("queue"), origin_queue)

    def test_periodic_producer_publishes_messages(self) -> None:
        def get_publish_count() -> int:
            status, ex_info = api_request("GET", f"/exchanges/{ENCODED_VHOST}/{quote(EXCHANGE_NAME, safe='')}")
            self.assertEqual(status, 200)
            return int((ex_info.get("message_stats") or {}).get("publish_in", 0))

        initial_count = get_publish_count()
        deadline = time.monotonic() + 14.0
        current_count = initial_count
        while time.monotonic() < deadline:
            time.sleep(1.5)
            current_count = get_publish_count()
            if current_count > initial_count:
                break

        self.assertGreater(
            current_count,
            initial_count,
            "Счетчик публикаций на exchange calc.tasks не увеличился - проверьте работу producer.",
        )


if __name__ == "__main__":
    unittest.main()
