"""HTTP REST API сервиса управления задачами."""

from __future__ import annotations

import os
import socket
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, status

from app.models import (
    TaskCreate,
    TaskListResponse,
    TaskPriority,
    TaskResponse,
    TaskStatsResponse,
    TaskStatus,
    TaskUpdate,
)
from app.service import (
    InvalidStatusTransitionError,
    TaskNotFoundError,
    TaskService,
)

APP_NAME = os.getenv("APP_NAME", "spbu-cicd-tasks")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
GIT_COMMIT_SHA = os.getenv("GIT_COMMIT_SHA", "local")
BUILD_DATE = os.getenv("BUILD_DATE", "unknown")

task_service = TaskService()


def create_app(service: TaskService | None = None) -> FastAPI:
    """Создает и конфигурирует экземпляр приложения FastAPI."""
    active_service = service if service is not None else task_service
    application = FastAPI(
        title="Task Tracker CI/CD API",
        version=APP_VERSION,
        description=(
            "REST API сервис управления задачами с автоматической проверкой "
            "и доставкой через GitLab CI/CD."
        ),
    )

    @application.get("/")
    def root() -> dict[str, Any]:
        return {
            "service": APP_NAME,
            "version": APP_VERSION,
            "commit": GIT_COMMIT_SHA,
            "endpoints": [
                "GET /health",
                "GET /version",
                "GET /tasks",
                "POST /tasks",
                "GET /tasks/stats",
                "GET /tasks/{task_id}",
                "PATCH /tasks/{task_id}",
                "DELETE /tasks/{task_id}",
                "GET /docs",
            ],
        }

    @application.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": APP_NAME,
            "hostname": socket.gethostname(),
            "tasks_count": active_service.get_stats().total,
        }

    @application.get("/version")
    def version() -> dict[str, str]:
        return {
            "service": APP_NAME,
            "version": APP_VERSION,
            "git_commit_sha": GIT_COMMIT_SHA,
            "build_date": BUILD_DATE,
        }

    @application.get("/tasks", response_model=TaskListResponse)
    def list_tasks(
        task_status: Annotated[TaskStatus | None, Query(alias="status")] = None,
        priority: Annotated[TaskPriority | None, Query()] = None,
        tag: Annotated[str | None, Query(max_length=32)] = None,
        assignee: Annotated[str | None, Query(max_length=64)] = None,
        search: Annotated[str | None, Query(max_length=120)] = None,
    ) -> TaskListResponse:
        items = active_service.list_tasks(
            status=task_status,
            priority=priority,
            tag=tag,
            assignee=assignee,
            search=search,
        )
        return TaskListResponse(total=len(items), items=items)

    @application.get("/tasks/stats", response_model=TaskStatsResponse)
    def get_stats() -> TaskStatsResponse:
        return active_service.get_stats()

    @application.post(
        "/tasks",
        response_model=TaskResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_task(payload: TaskCreate) -> TaskResponse:
        return active_service.create_task(payload)

    @application.get("/tasks/{task_id}", response_model=TaskResponse)
    def get_task(task_id: int) -> TaskResponse:
        try:
            return active_service.get_task(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    @application.patch("/tasks/{task_id}", response_model=TaskResponse)
    def update_task(task_id: int, payload: TaskUpdate) -> TaskResponse:
        try:
            return active_service.update_task(task_id, payload)
        except TaskNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except InvalidStatusTransitionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

    @application.delete("/tasks/{task_id}")
    def delete_task(task_id: int) -> dict[str, int]:
        try:
            deleted_id = active_service.delete_task(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        return {"deleted_id": deleted_id}

    return application


app = create_app()
