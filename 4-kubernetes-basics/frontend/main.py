"""Внешний frontend-сервис, проксирующий входящие запросы на backend в Kubernetes."""

from __future__ import annotations

import json
import os
import socket
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

BACKEND_URL = os.getenv("BACKEND_URL", "http://backend-service:8000").rstrip("/")
BACKEND_TIMEOUT = float(os.getenv("BACKEND_TIMEOUT", "5.0"))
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

app = FastAPI(
    title="Kubernetes Frontend Service",
    version="1.0.0",
    description="Внешняя точка входа, перенаправляющая HTTP-запросы во внутренний backend-сервис.",
)


class EchoPayload(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    sender: str = Field(default="external-client", max_length=120)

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
        return cleaned or "external-client"


def frontend_metadata() -> dict[str, str]:
    return {
        "pod_name": POD_NAME,
        "pod_ip": POD_IP,
        "node_name": NODE_NAME,
    }


def forward_to_backend(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Отправляет HTTP-запрос во внутренний backend-сервис с закрытием соединения после ответа."""
    data = None
    headers = {
        "Accept": "application/json",
        "Connection": "close",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = Request(
        f"{BACKEND_URL}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(req, timeout=BACKEND_TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise HTTPException(
            status_code=exc.code if 400 <= exc.code < 500 else status.HTTP_502_BAD_GATEWAY,
            detail=f"Backend вернул ошибку HTTP {exc.code}: {detail}",
        ) from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось получить ответ от backend-сервиса.",
        ) from exc


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "frontend",
        "pod_name": POD_NAME,
        "pod_ip": POD_IP,
        "backend_url": BACKEND_URL,
    }


@app.get("/status")
def cluster_status() -> JSONResponse:
    try:
        backend_health = forward_to_backend("GET", "/health")
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "frontend": frontend_metadata(),
                "backend_url": BACKEND_URL,
                "backend": backend_health,
            },
        )
    except HTTPException:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "degraded",
                "frontend": frontend_metadata(),
                "backend_url": BACKEND_URL,
                "backend": {"status": "unavailable"},
            },
        )


@app.get("/")
def index() -> dict[str, Any]:
    backend_data = forward_to_backend("GET", "/api/info")
    return {
        "service": "frontend",
        "frontend": frontend_metadata(),
        "backend_url": BACKEND_URL,
        "backend": backend_data,
    }


@app.post("/echo")
def echo(payload: EchoPayload) -> dict[str, Any]:
    backend_data = forward_to_backend(
        "POST",
        "/api/echo",
        {"message": payload.message, "sender": payload.sender},
    )
    return {
        "service": "frontend",
        "frontend": frontend_metadata(),
        "backend_url": BACKEND_URL,
        "backend": backend_data,
    }
