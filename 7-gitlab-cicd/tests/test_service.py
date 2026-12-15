"""Модульные тесты бизнес-логики и валидации сервиса TaskService."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models import TaskCreate, TaskPriority, TaskStatus, TaskUpdate
from app.service import (
    InvalidStatusTransitionError,
    TaskNotFoundError,
    TaskService,
)


def test_create_task_defaults_and_normalization() -> None:
    service = TaskService()
    created = service.create_task(
        TaskCreate(
            title="  Настроить CI pipeline  ",
            description="  Добавить ruff, mypy и pytest  ",
            assignee="  dev-engineer  ",
            tags=["CI", " gitlab ", "ci", "  ", "Docker"],
        )
    )

    assert created.id == 1
    assert created.title == "Настроить CI pipeline"
    assert created.description == "Добавить ruff, mypy и pytest"
    assert created.status == TaskStatus.TODO
    assert created.priority == TaskPriority.MEDIUM
    assert created.assignee == "dev-engineer"
    assert created.tags == ["ci", "gitlab", "docker"]


def test_create_task_validation_errors() -> None:
    with pytest.raises(ValidationError):
        TaskCreate(title="   ")

    with pytest.raises(ValidationError):
        TaskCreate(title="Валидный заголовок", tags=["a" * 33])

    with pytest.raises(ValidationError):
        TaskCreate(title="Валидный заголовок", tags=[f"t{i}" for i in range(11)])


def test_status_transitions_valid_and_invalid() -> None:
    service = TaskService()
    task = service.create_task(TaskCreate(title="Собрать Docker-образ"))

    with pytest.raises(InvalidStatusTransitionError):
        service.update_task(task.id, TaskUpdate(status=TaskStatus.DONE))

    in_progress = service.update_task(task.id, TaskUpdate(status=TaskStatus.IN_PROGRESS))
    assert in_progress.status == TaskStatus.IN_PROGRESS

    done = service.update_task(task.id, TaskUpdate(status=TaskStatus.DONE))
    assert done.status == TaskStatus.DONE

    with pytest.raises(InvalidStatusTransitionError):
        service.update_task(task.id, TaskUpdate(status=TaskStatus.TODO))

    reopened = service.update_task(task.id, TaskUpdate(status=TaskStatus.IN_PROGRESS))
    assert reopened.status == TaskStatus.IN_PROGRESS

    cancelled = service.update_task(task.id, TaskUpdate(status=TaskStatus.CANCELLED))
    assert cancelled.status == TaskStatus.CANCELLED

    restored = service.update_task(task.id, TaskUpdate(status=TaskStatus.TODO))
    assert restored.status == TaskStatus.TODO


def test_list_tasks_filtering() -> None:
    service = TaskService()
    t1 = service.create_task(
        TaskCreate(
            title="Настройка статического анализа",
            description="Подключение ruff и mypy",
            priority=TaskPriority.HIGH,
            assignee="alice",
            tags=["ci", "lint"],
        )
    )
    t2 = service.create_task(
        TaskCreate(
            title="Публикация Docker-образа",
            description="Использование docker:dind в GitLab",
            priority=TaskPriority.CRITICAL,
            assignee="bob",
            tags=["cd", "docker"],
        )
    )
    service.update_task(t2.id, TaskUpdate(status=TaskStatus.IN_PROGRESS))

    assert [t.id for t in service.list_tasks(status=TaskStatus.TODO)] == [t1.id]
    assert [t.id for t in service.list_tasks(priority=TaskPriority.CRITICAL)] == [t2.id]
    assert [t.id for t in service.list_tasks(tag="LINT")] == [t1.id]
    assert [t.id for t in service.list_tasks(assignee="BOB")] == [t2.id]
    assert [t.id for t in service.list_tasks(search="dind")] == [t2.id]


def test_update_clear_assignee_and_delete() -> None:
    service = TaskService()
    task = service.create_task(
        TaskCreate(title="Проверить кэширование", assignee="alice", tags=["ci"])
    )

    updated = service.update_task(
        task.id,
        TaskUpdate(assignee="   ", description="Обновленное описание", tags=["ci", "cache"]),
    )
    assert updated.assignee is None
    assert updated.description == "Обновленное описание"
    assert updated.tags == ["ci", "cache"]

    deleted_id = service.delete_task(task.id)
    assert deleted_id == task.id

    with pytest.raises(TaskNotFoundError):
        service.get_task(task.id)

    with pytest.raises(TaskNotFoundError):
        service.delete_task(task.id)


def test_stats_calculation() -> None:
    service = TaskService()
    empty_stats = service.get_stats()
    assert empty_stats.total == 0
    assert empty_stats.completion_rate == 0.0

    t1 = service.create_task(TaskCreate(title="Задача 1", priority=TaskPriority.HIGH))
    t2 = service.create_task(TaskCreate(title="Задача 2", priority=TaskPriority.LOW))
    t3 = service.create_task(TaskCreate(title="Задача 3", priority=TaskPriority.HIGH))

    service.update_task(t1.id, TaskUpdate(status=TaskStatus.IN_PROGRESS))
    service.update_task(t1.id, TaskUpdate(status=TaskStatus.DONE))
    service.update_task(t3.id, TaskUpdate(status=TaskStatus.CANCELLED))

    stats = service.get_stats()
    assert stats.total == 3
    assert stats.by_status[TaskStatus.DONE.value] == 1
    assert stats.by_status[TaskStatus.TODO.value] == 1
    assert stats.by_status[TaskStatus.CANCELLED.value] == 1
    assert stats.by_priority[TaskPriority.HIGH.value] == 2
    assert stats.by_priority[TaskPriority.LOW.value] == 1
    assert stats.completion_rate == 50.0

    service.clear()
    assert service.get_stats().total == 0
    assert service.create_task(TaskCreate(title="Новая после сброса")).id == 1
    assert t2.id == 2
