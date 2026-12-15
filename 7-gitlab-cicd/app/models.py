"""Pydantic-модели и перечисления для сервиса управления задачами."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskStatus(StrEnum):
    """Допустимые состояния жизненного цикла задачи."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskPriority(StrEnum):
    """Уровни приоритета задачи."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.TODO: frozenset({TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED}),
    TaskStatus.IN_PROGRESS: frozenset({TaskStatus.TODO, TaskStatus.DONE, TaskStatus.CANCELLED}),
    TaskStatus.DONE: frozenset({TaskStatus.IN_PROGRESS}),
    TaskStatus.CANCELLED: frozenset({TaskStatus.TODO}),
}


def _normalize_tags(raw_tags: list[str]) -> list[str]:
    """Очищает список тегов, приводит их к нижнему регистру и удаляет дубликаты."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in raw_tags:
        tag = raw.strip().lower()
        if not tag:
            continue
        if len(tag) > 32:
            raise ValueError("Длина каждого тега не должна превышать 32 символа.")
        if tag not in seen:
            seen.add(tag)
            normalized.append(tag)
    if len(normalized) > 10:
        raise ValueError("Количество тегов не должно превышать 10.")
    return normalized


class TaskCreate(BaseModel):
    """Входные данные для создания новой задачи."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=120)
    description: str = Field(default="", max_length=2000)
    priority: TaskPriority = Field(default=TaskPriority.MEDIUM)
    assignee: str | None = Field(default=None, max_length=64)
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Заголовок должен содержать не менее 3 непробельных символов.")
        return cleaned

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        return value.strip()

    @field_validator("assignee")
    @classmethod
    def validate_assignee(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        return _normalize_tags(value)


class TaskUpdate(BaseModel):
    """Входные данные для частичного обновления задачи."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assignee: str | None = Field(default=None, max_length=64)
    tags: list[str] | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Заголовок должен содержать не менее 3 непробельных символов.")
        return cleaned

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("assignee")
    @classmethod
    def validate_assignee(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _normalize_tags(value)


class TaskResponse(BaseModel):
    """Представление задачи в ответах HTTP API."""

    id: int
    title: str
    description: str
    status: TaskStatus
    priority: TaskPriority
    assignee: str | None
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class TaskListResponse(BaseModel):
    """Список задач с общим количеством найденных записей."""

    total: int
    items: list[TaskResponse]


class TaskStatsResponse(BaseModel):
    """Сводная статистика по задачам."""

    total: int
    by_status: dict[str, int]
    by_priority: dict[str, int]
    completion_rate: float
