"""Внутренний backend-сервис для развертывания в кластере Kubernetes."""

from __future__ import annotations

import os
import socket
import threading
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field, field_validator

BACKEND_MESSAGE = os.getenv("BACKEND_MESSAGE", "Response from backend service")
POD_NAME = os.getenv("POD_NAME") or socket.gethostname()
NODE_NAME = os.getenv("NODE_NAME", "local")


def resolve_pod_ip() -> str:
    """Возвращает IP-адрес пода из переменной окружения или сетевого интерфейса."""
    pod_ip = os.getenv("POD_IP")
    if pod_ip:
        return pod_ip
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


POD_IP = resolve_pod_ip()

_counter_lock = threading.Lock()
_request_count = 0


def next_request_count() -> int:
    """Потокобезопасно увеличивает счетчик обработанных запросов реплики."""
    global _request_count
    with _counter_lock:
        _request_count += 1
        return _request_count


app = FastAPI(
    title="Kubernetes Backend Service",
    version="1.0.0",
    description="Внутренний реплицируемый HTTP-сервис кластера Kubernetes.",
)


class EchoPayload(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    sender: str = Field(default="frontend", max_length=120)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Сообщение не может быть пустым.")
        return cleaned

    @field_validator("sender")
    @classmethod
    def validate_sender(cls, value: str) -> str:
        cleaned = value.strip()
        return cleaned or "frontend"


def build_backend_response(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "service": "backend",
        "message": BACKEND_MESSAGE,
        "pod_name": POD_NAME,
        "pod_ip": POD_IP,
        "node_name": NODE_NAME,
        "request_count": next_request_count(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if extra:
        payload.update(extra)
    return payload


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "backend",
        "pod_name": POD_NAME,
        "pod_ip": POD_IP,
    }


@app.get("/")
@app.get("/api/info")
def info() -> dict[str, Any]:
    return build_backend_response()


@app.post("/api/echo")
def echo(payload: EchoPayload) -> dict[str, Any]:
    return build_backend_response(
        {
            "echo": payload.message,
            "sender": payload.sender,
        }
    )
