"""Бизнес-логика управления задачами и потокобезопасное хранилище в памяти."""

from __future__ import annotations

from datetime import UTC, datetime
from threading import Lock

from app.models import (
    ALLOWED_TRANSITIONS,
    TaskCreate,
    TaskPriority,
    TaskResponse,
    TaskStatsResponse,
    TaskStatus,
    TaskUpdate,
)


class TaskNotFoundError(KeyError):
    """Исключение при обращении к несуществующей задаче."""


class InvalidStatusTransitionError(ValueError):
    """Исключение при недопустимом переходе между статусами задачи."""


class TaskService:
    """Управляет жизненным циклом задач, фильтрацией и расчетом метрик."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._tasks: dict[int, TaskResponse] = {}
        self._next_id = 1

    def clear(self) -> None:
        """Полностью очищает хранилище и сбрасывает счетчик идентификаторов."""
        with self._lock:
            self._tasks.clear()
            self._next_id = 1

    def create_task(self, payload: TaskCreate) -> TaskResponse:
        """Создает новую задачу в начальном статусе todo."""
        now = datetime.now(UTC)
        with self._lock:
            task = TaskResponse(
                id=self._next_id,
                title=payload.title,
                description=payload.description,
                status=TaskStatus.TODO,
                priority=payload.priority,
                assignee=payload.assignee,
                tags=list(payload.tags),
                created_at=now,
                updated_at=now,
            )
            self._tasks[task.id] = task
            self._next_id += 1
            return task

    def get_task(self, task_id: int) -> TaskResponse:
        """Возвращает задачу по идентификатору или возбуждает TaskNotFoundError."""
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"Задача с id={task_id} не найдена.")
        return task

    def list_tasks(
        self,
        status: TaskStatus | None = None,
        priority: TaskPriority | None = None,
        tag: str | None = None,
        assignee: str | None = None,
        search: str | None = None,
    ) -> list[TaskResponse]:
        """Возвращает список задач с учетом фильтров, отсортированный по id."""
        with self._lock:
            items = list(self._tasks.values())

        normalized_tag = tag.strip().lower() if tag and tag.strip() else None
        normalized_assignee = assignee.strip().lower() if assignee and assignee.strip() else None
        normalized_search = search.strip().lower() if search and search.strip() else None

        filtered: list[TaskResponse] = []
        for task in items:
            if status is not None and task.status != status:
                continue
            if priority is not None and task.priority != priority:
                continue
            if normalized_tag is not None and normalized_tag not in task.tags:
                continue
            if normalized_assignee is not None and (
                task.assignee is None or task.assignee.lower() != normalized_assignee
            ):
                continue
            if normalized_search is not None:
                haystack = f"{task.title} {task.description}".lower()
                if normalized_search not in haystack:
                    continue
            filtered.append(task)

        filtered.sort(key=lambda item: item.id)
        return filtered

    def update_task(self, task_id: int, payload: TaskUpdate) -> TaskResponse:
        """Обновляет поля задачи и проверяет корректность перехода статуса."""
        fields_set = payload.model_fields_set
        with self._lock:
            existing = self._tasks.get(task_id)
            if existing is None:
                raise TaskNotFoundError(f"Задача с id={task_id} не найдена.")

            new_status = existing.status
            if (
                "status" in fields_set
                and payload.status is not None
                and payload.status != existing.status
            ):
                allowed = ALLOWED_TRANSITIONS[existing.status]
                if payload.status not in allowed:
                    raise InvalidStatusTransitionError(
                        f"Переход статуса '{existing.status.value}' -> "
                        f"'{payload.status.value}' запрещен."
                    )
                new_status = payload.status

            updated = existing.model_copy(
                update={
                    "title": payload.title
                    if "title" in fields_set and payload.title is not None
                    else existing.title,
                    "description": payload.description
                    if "description" in fields_set and payload.description is not None
                    else existing.description,
                    "status": new_status,
                    "priority": payload.priority
                    if "priority" in fields_set and payload.priority is not None
                    else existing.priority,
                    "assignee": payload.assignee if "assignee" in fields_set else existing.assignee,
                    "tags": list(payload.tags)
                    if "tags" in fields_set and payload.tags is not None
                    else existing.tags,
                    "updated_at": datetime.now(UTC),
                }
            )
            self._tasks[task_id] = updated
            return updated

    def delete_task(self, task_id: int) -> int:
        """Удаляет задачу по идентификатору и возвращает удаленный id."""
        with self._lock:
            if task_id not in self._tasks:
                raise TaskNotFoundError(f"Задача с id={task_id} не найдена.")
            del self._tasks[task_id]
        return task_id

    def get_stats(self) -> TaskStatsResponse:
        """Вычисляет агрегированную статистику по статусам и приоритетам."""
        with self._lock:
            items = list(self._tasks.values())

        by_status = {item.value: 0 for item in TaskStatus}
        by_priority = {item.value: 0 for item in TaskPriority}

        for task in items:
            by_status[task.status.value] += 1
            by_priority[task.priority.value] += 1

        total = len(items)
        active_total = total - by_status[TaskStatus.CANCELLED.value]
        completion_rate = (
            round((by_status[TaskStatus.DONE.value] / active_total) * 100.0, 2)
            if active_total > 0
            else 0.0
        )
        return TaskStatsResponse(
            total=total,
            by_status=by_status,
            by_priority=by_priority,
            completion_rate=completion_rate,
        )
