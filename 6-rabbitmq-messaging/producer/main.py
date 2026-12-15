"""Сервис-производитель расчетных задач для RabbitMQ с topic-маршрутизацией."""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import signal
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pika
from pika.exceptions import AMQPError

RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "rabbitmq")
RABBITMQ_PORT = int(os.getenv("RABBITMQ_PORT", "5672"))
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "rmq_user")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "rmq_password")
RABBITMQ_VHOST = os.getenv("RABBITMQ_VHOST", "/")

EXCHANGE_NAME = os.getenv("EXCHANGE_NAME", "calc.tasks")
DLX_NAME = os.getenv("DLX_NAME", "calc.dlx")
DLQ_NAME = os.getenv("DLQ_NAME", "calc.dlq")
DLQ_ROUTING_KEY = os.getenv("DLQ_ROUTING_KEY", "calc.dlq")
DLQ_MAX_LENGTH = int(os.getenv("DLQ_MAX_LENGTH", "1000"))

MATH_QUEUE_NAME = os.getenv("MATH_QUEUE_NAME", "calc.math.queue")
STATS_QUEUE_NAME = os.getenv("STATS_QUEUE_NAME", "calc.stats.queue")

PRODUCE_INTERVAL_SEC = float(os.getenv("PRODUCE_INTERVAL_SEC", "2.0"))
FAILURE_RATE = float(os.getenv("FAILURE_RATE", "0.25"))
RECONNECT_DELAY_SEC = float(os.getenv("RECONNECT_DELAY_SEC", "3.0"))
HEALTH_FILE = os.getenv("HEALTH_FILE", "/tmp/producer.healthy")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] producer: %(message)s",
    stream=sys.stdout,
)
logging.getLogger("pika").setLevel(logging.WARNING)
logger = logging.getLogger("producer")

_stop_event = threading.Event()


def _handle_shutdown(signum: int, _frame: Any) -> None:
    logger.info("Получен сигнал %s, завершение работы producer.", signum)
    _stop_event.set()


def touch_health_file(path: str) -> None:
    Path(path).write_text(f"{time.time():.3f}\n", encoding="utf-8")


def clear_health_file(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def create_connection() -> pika.BlockingConnection:
    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    params = pika.ConnectionParameters(
        host=RABBITMQ_HOST,
        port=RABBITMQ_PORT,
        virtual_host=RABBITMQ_VHOST,
        credentials=credentials,
        heartbeat=30,
        blocked_connection_timeout=30,
        connection_attempts=3,
        retry_delay=2,
    )
    return pika.BlockingConnection(params)


def declare_topology(channel: pika.adapters.blocking_connection.BlockingChannel) -> None:
    """Идемпотентно объявляет обменники, очереди, привязки и контур DLQ."""
    channel.exchange_declare(
        exchange=DLX_NAME,
        exchange_type="direct",
        durable=True,
    )
    channel.queue_declare(
        queue=DLQ_NAME,
        durable=True,
        arguments={
            "x-max-length": DLQ_MAX_LENGTH,
            "x-overflow": "drop-head",
        },
    )
    channel.queue_bind(
        queue=DLQ_NAME,
        exchange=DLX_NAME,
        routing_key=DLQ_ROUTING_KEY,
    )

    channel.exchange_declare(
        exchange=EXCHANGE_NAME,
        exchange_type="topic",
        durable=True,
    )

    dlq_arguments = {
        "x-dead-letter-exchange": DLX_NAME,
        "x-dead-letter-routing-key": DLQ_ROUTING_KEY,
    }
    channel.queue_declare(
        queue=MATH_QUEUE_NAME,
        durable=True,
        arguments=dlq_arguments,
    )
    channel.queue_bind(
        queue=MATH_QUEUE_NAME,
        exchange=EXCHANGE_NAME,
        routing_key="calc.math.*",
    )

    channel.queue_declare(
        queue=STATS_QUEUE_NAME,
        durable=True,
        arguments=dlq_arguments,
    )
    channel.queue_bind(
        queue=STATS_QUEUE_NAME,
        exchange=EXCHANGE_NAME,
        routing_key="calc.stats.*",
    )


def generate_valid_task() -> tuple[str, dict[str, Any]]:
    """Генерирует корректную задачу расчета с ключом маршрутизации."""
    task_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    choice = random.choice(["add", "sub", "mul", "div", "sqrt", "mean", "median", "variance"])

    if choice in {"add", "sub", "mul"}:
        a = round(random.uniform(-50, 50), 2)
        b = round(random.uniform(-50, 50), 2)
        return (
            f"calc.math.{choice}",
            {
                "task_id": task_id,
                "category": "math",
                "operation": choice,
                "params": {"a": a, "b": b},
                "created_at": created_at,
            },
        )

    if choice == "div":
        a = round(random.uniform(-100, 100), 2)
        b = random.choice([-1, 1]) * round(random.uniform(1, 25), 2)
        return (
            "calc.math.div",
            {
                "task_id": task_id,
                "category": "math",
                "operation": "div",
                "params": {"a": a, "b": b},
                "created_at": created_at,
            },
        )

    if choice == "sqrt":
        x = round(random.uniform(0, 200), 2)
        return (
            "calc.math.sqrt",
            {
                "task_id": task_id,
                "category": "math",
                "operation": "sqrt",
                "params": {"x": x},
                "created_at": created_at,
            },
        )

    sample_size = random.randint(3, 7)
    values = [round(random.uniform(1, 100), 2) for _ in range(sample_size)]
    return (
        f"calc.stats.{choice}",
        {
            "task_id": task_id,
            "category": "stats",
            "operation": choice,
            "params": {"values": values},
            "created_at": created_at,
        },
    )


def generate_invalid_task() -> tuple[str, dict[str, Any]]:
    """Генерирует некорректную задачу для проверки маршрутизации ошибок в DLQ."""
    task_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    fault_case = random.choice(
        [
            "div_by_zero",
            "negative_sqrt",
            "empty_mean",
            "single_value_variance",
            "unsupported_operation",
        ]
    )

    if fault_case == "div_by_zero":
        return (
            "calc.math.div",
            {
                "task_id": task_id,
                "category": "math",
                "operation": "div",
                "params": {"a": round(random.uniform(1, 100), 2), "b": 0},
                "created_at": created_at,
            },
        )

    if fault_case == "negative_sqrt":
        return (
            "calc.math.sqrt",
            {
                "task_id": task_id,
                "category": "math",
                "operation": "sqrt",
                "params": {"x": -round(random.uniform(1, 50), 2)},
                "created_at": created_at,
            },
        )

    if fault_case == "empty_mean":
        return (
            "calc.stats.mean",
            {
                "task_id": task_id,
                "category": "stats",
                "operation": "mean",
                "params": {"values": []},
                "created_at": created_at,
            },
        )

    if fault_case == "single_value_variance":
        return (
            "calc.stats.variance",
            {
                "task_id": task_id,
                "category": "stats",
                "operation": "variance",
                "params": {"values": [round(random.uniform(1, 50), 2)]},
                "created_at": created_at,
            },
        )

    return (
        "calc.math.unknown",
        {
            "task_id": task_id,
            "category": "math",
            "operation": "unsupported_op",
            "params": {"a": 1, "b": 2},
            "created_at": created_at,
        },
    )


def generate_task(failure_rate: float) -> tuple[str, dict[str, Any]]:
    if random.random() < failure_rate:
        return generate_invalid_task()
    return generate_valid_task()


def publish_raw_message(
    channel: pika.adapters.blocking_connection.BlockingChannel,
    routing_key: str,
    body: bytes,
    message_id: str,
    content_type: str = "application/json",
) -> None:
    properties = pika.BasicProperties(
        delivery_mode=pika.DeliveryMode.Persistent,
        content_type=content_type,
        message_id=message_id,
        timestamp=int(time.time()),
    )
    channel.basic_publish(
        exchange=EXCHANGE_NAME,
        routing_key=routing_key,
        body=body,
        properties=properties,
        mandatory=True,
    )


def sleep_with_heartbeat(
    connection: pika.BlockingConnection,
    duration_sec: float,
) -> None:
    deadline = time.monotonic() + max(duration_sec, 0.1)
    while not _stop_event.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        connection.sleep(min(1.0, remaining))
        touch_health_file(HEALTH_FILE)


def run_once(args: argparse.Namespace) -> int:
    connection = create_connection()
    try:
        channel = connection.channel()
        declare_topology(channel)
        channel.confirm_delivery()

        if args.raw_body is not None:
            task_id = args.task_id or uuid.uuid4().hex[:12]
            routing_key = args.routing_key or "calc.math.raw"
            publish_raw_message(
                channel=channel,
                routing_key=routing_key,
                body=args.raw_body.encode("utf-8"),
                message_id=task_id,
                content_type="text/plain",
            )
            logger.info(
                "Отправлено сырое сообщение task_id=%s routing_key=%s",
                task_id,
                routing_key,
            )
            return 0

        if args.routing_key and args.operation:
            params = json.loads(args.params)
            task_id = args.task_id or uuid.uuid4().hex[:12]
            category = args.routing_key.split(".")[1] if "." in args.routing_key else "math"
            payload = {
                "task_id": task_id,
                "category": category,
                "operation": args.operation,
                "params": params,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            routing_key = args.routing_key
        else:
            routing_key, payload = generate_task(FAILURE_RATE)
            task_id = payload["task_id"]

        publish_raw_message(
            channel=channel,
            routing_key=routing_key,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            message_id=task_id,
        )
        logger.info(
            "Отправлена задача task_id=%s routing_key=%s operation=%s params=%s",
            task_id,
            routing_key,
            payload["operation"],
            payload["params"],
        )
        return 0
    finally:
        if connection.is_open:
            connection.close()


def run_periodic() -> int:
    logger.info(
        "Запуск producer -> %s:%s (exchange=%s, interval=%.1fs, failure_rate=%.2f)",
        RABBITMQ_HOST,
        RABBITMQ_PORT,
        EXCHANGE_NAME,
        PRODUCE_INTERVAL_SEC,
        FAILURE_RATE,
    )

    while not _stop_event.is_set():
        connection: pika.BlockingConnection | None = None
        try:
            connection = create_connection()
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()
            touch_health_file(HEALTH_FILE)
            logger.info("Подключение к RabbitMQ установлено, топология проверена.")

            while not _stop_event.is_set():
                routing_key, payload = generate_task(FAILURE_RATE)
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                publish_raw_message(
                    channel=channel,
                    routing_key=routing_key,
                    body=body,
                    message_id=payload["task_id"],
                )
                touch_health_file(HEALTH_FILE)
                logger.info(
                    "PUBLISHED exchange=%s routing_key=%s task_id=%s operation=%s params=%s",
                    EXCHANGE_NAME,
                    routing_key,
                    payload["task_id"],
                    payload["operation"],
                    payload["params"],
                )
                sleep_with_heartbeat(connection, PRODUCE_INTERVAL_SEC)
        except AMQPError as exc:
            clear_health_file(HEALTH_FILE)
            if not _stop_event.is_set():
                logger.warning(
                    "Ошибка соединения с RabbitMQ: %s. Повтор через %.1f с.",
                    exc,
                    RECONNECT_DELAY_SEC,
                )
                _stop_event.wait(RECONNECT_DELAY_SEC)
        except Exception:
            clear_health_file(HEALTH_FILE)
            logger.exception("Неожиданная ошибка в цикле producer.")
            _stop_event.wait(RECONNECT_DELAY_SEC)
        finally:
            if connection is not None and connection.is_open:
                try:
                    connection.close()
                except Exception:
                    pass

    clear_health_file(HEALTH_FILE)
    logger.info("Работа producer завершена.")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RabbitMQ calculation task producer")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Отправить одно сообщение и завершить работу.",
    )
    parser.add_argument(
        "--routing-key",
        default=None,
        help="Ключ маршрутизации для режима --once (например, calc.math.div).",
    )
    parser.add_argument(
        "--operation",
        default=None,
        help="Имя операции для режима --once (например, div).",
    )
    parser.add_argument(
        "--params",
        default="{}",
        help="JSON-словарь параметров операции для режима --once.",
    )
    parser.add_argument(
        "--task-id",
        default=None,
        help="Пользовательский идентификатор задачи для режима --once.",
    )
    parser.add_argument(
        "--raw-body",
        default=None,
        help="Отправить произвольную строку (для проверки обработки невалидного JSON).",
    )
    return parser.parse_args()


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)
    args = parse_args()
    if args.once:
        return run_once(args)
    return run_periodic()


if __name__ == "__main__":
    sys.exit(main())
