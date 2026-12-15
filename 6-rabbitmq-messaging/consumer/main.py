"""Сервис-потребитель RabbitMQ с выполнением расчетов, журналированием и DLQ."""

from __future__ import annotations

import functools
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pika
from pika.exceptions import AMQPError

from calculator import CalculationError, execute_operation, parse_and_validate_message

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

CONSUMER_NAME = os.getenv("CONSUMER_NAME") or os.getenv("POD_NAME") or socket.gethostname()
CONSUMER_QUEUES = [
    item.strip()
    for item in os.getenv("CONSUMER_QUEUES", f"{MATH_QUEUE_NAME},{STATS_QUEUE_NAME}").split(",")
    if item.strip()
]
PREFETCH_COUNT = int(os.getenv("PREFETCH_COUNT", "10"))
PROCESS_DELAY_MS = int(os.getenv("PROCESS_DELAY_MS", "0"))
RESULTS_LOG_FILE = os.getenv("RESULTS_LOG_FILE", "/var/log/consumer/results.log")
RECONNECT_DELAY_SEC = float(os.getenv("RECONNECT_DELAY_SEC", "3.0"))
HEALTH_FILE = os.getenv("HEALTH_FILE", "/tmp/consumer.healthy")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format=f"%(asctime)s [%(levelname)s] {CONSUMER_NAME}: %(message)s",
    stream=sys.stdout,
)
logging.getLogger("pika").setLevel(logging.WARNING)
logger = logging.getLogger("consumer")

_stop_event = threading.Event()


def _handle_shutdown(signum: int, _frame: Any) -> None:
    logger.info("Получен сигнал %s, завершение работы consumer.", signum)
    _stop_event.set()


def touch_health_file(path: str) -> None:
    Path(path).write_text(f"{time.time():.3f}\n", encoding="utf-8")


def clear_health_file(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def append_journal_record(record: dict[str, Any]) -> None:
    """Записывает структурированную запись о результате обработки в файл журнала."""
    if not RESULTS_LOG_FILE:
        return
    try:
        log_path = Path(RESULTS_LOG_FILE)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError as exc:
        logger.error("Не удалось записать в файл журнала %s: %s", RESULTS_LOG_FILE, exc)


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


def handle_message(
    channel: pika.adapters.blocking_connection.BlockingChannel,
    method: pika.spec.Basic.Deliver,
    properties: pika.spec.BasicProperties,
    body: bytes,
    queue_name: str,
) -> None:
    """Обрабатывает сообщение: подтверждает при успехе или отклоняет в DLQ при ошибке."""
    routing_key = method.routing_key or ""
    fallback_task_id = properties.message_id if properties else None
    timestamp = datetime.now(timezone.utc).isoformat()

    if PROCESS_DELAY_MS > 0:
        time.sleep(PROCESS_DELAY_MS / 1000.0)

    try:
        task_id, operation, params = parse_and_validate_message(
            raw_body=body,
            routing_key=routing_key,
            fallback_task_id=fallback_task_id,
        )
        result = execute_operation(operation, params)
    except CalculationError as exc:
        task_id = fallback_task_id or "unknown"
        try:
            parsed = json.loads(body.decode("utf-8"))
            if isinstance(parsed, dict) and parsed.get("task_id"):
                task_id = str(parsed["task_id"])
        except Exception:
            pass

        record = {
            "timestamp": timestamp,
            "consumer": CONSUMER_NAME,
            "queue": queue_name,
            "routing_key": routing_key,
            "task_id": task_id,
            "status": "rejected_to_dlq",
            "error": str(exc),
        }
        append_journal_record(record)
        logger.warning(
            "REJECTED -> DLQ queue=%s routing_key=%s task_id=%s error=%s",
            queue_name,
            routing_key,
            task_id,
            exc,
        )
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return
    except Exception as exc:
        task_id = fallback_task_id or "unknown"
        record = {
            "timestamp": timestamp,
            "consumer": CONSUMER_NAME,
            "queue": queue_name,
            "routing_key": routing_key,
            "task_id": task_id,
            "status": "rejected_to_dlq",
            "error": f"Unexpected error: {exc}",
        }
        append_journal_record(record)
        logger.exception(
            "UNEXPECTED ERROR -> DLQ queue=%s routing_key=%s task_id=%s",
            queue_name,
            routing_key,
            task_id,
        )
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        return

    record = {
        "timestamp": timestamp,
        "consumer": CONSUMER_NAME,
        "queue": queue_name,
        "routing_key": routing_key,
        "task_id": task_id,
        "operation": operation,
        "params": params,
        "result": result,
        "status": "ok",
    }
    append_journal_record(record)
    logger.info(
        "PROCESSED queue=%s routing_key=%s task_id=%s operation=%s params=%s -> result=%s",
        queue_name,
        routing_key,
        task_id,
        operation,
        params,
        result,
    )
    channel.basic_ack(delivery_tag=method.delivery_tag)


def run_consumer() -> int:
    if not CONSUMER_QUEUES:
        logger.error("Список очередей CONSUMER_QUEUES пуст.")
        return 1

    logger.info(
        "Запуск consumer=%s -> %s:%s (queues=%s, prefetch=%d, log_file=%s)",
        CONSUMER_NAME,
        RABBITMQ_HOST,
        RABBITMQ_PORT,
        ",".join(CONSUMER_QUEUES),
        PREFETCH_COUNT,
        RESULTS_LOG_FILE,
    )

    while not _stop_event.is_set():
        connection: pika.BlockingConnection | None = None
        channel: pika.adapters.blocking_connection.BlockingChannel | None = None
        try:
            connection = create_connection()
            channel = connection.channel()
            declare_topology(channel)
            channel.basic_qos(prefetch_count=PREFETCH_COUNT)

            for queue_name in CONSUMER_QUEUES:
                callback = functools.partial(handle_message, queue_name=queue_name)
                channel.basic_consume(
                    queue=queue_name,
                    on_message_callback=callback,
                    auto_ack=False,
                )

            touch_health_file(HEALTH_FILE)
            logger.info(
                "Подключение к RabbitMQ установлено, ожидание сообщений из %s.",
                ", ".join(CONSUMER_QUEUES),
            )

            while not _stop_event.is_set():
                connection.process_data_events(time_limit=1)
                touch_health_file(HEALTH_FILE)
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
            logger.exception("Неожиданная ошибка в цикле consumer.")
            _stop_event.wait(RECONNECT_DELAY_SEC)
        finally:
            if channel is not None and channel.is_open:
                try:
                    channel.cancel()
                except Exception:
                    pass
            if connection is not None and connection.is_open:
                try:
                    connection.close()
                except Exception:
                    pass

    clear_health_file(HEALTH_FILE)
    logger.info("Работа consumer завершена.")
    return 0


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)
    return run_consumer()


if __name__ == "__main__":
    sys.exit(main())
