"""Модуль валидации входящих сообщений и выполнения расчетных операций."""

from __future__ import annotations

import json
import math
import statistics
from typing import Any

MATH_OPERATIONS = frozenset({"add", "sub", "mul", "div", "sqrt"})
STATS_OPERATIONS = frozenset({"mean", "median", "variance"})


class CalculationError(ValueError):
    """Исключение при некорректных входных данных или ошибке вычисления."""


def _is_valid_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _require_number(params: dict[str, Any], key: str) -> float:
    if key not in params:
        raise CalculationError(f"Отсутствует обязательный параметр '{key}'.")
    value = params[key]
    if not _is_valid_number(value):
        raise CalculationError(f"Параметр '{key}' должен быть конечным числом.")
    return float(value)


def _require_number_list(
    params: dict[str, Any],
    key: str,
    min_length: int = 1,
) -> list[float]:
    if key not in params:
        raise CalculationError(f"Отсутствует обязательный параметр '{key}'.")
    raw_values = params[key]
    if not isinstance(raw_values, list):
        raise CalculationError(f"Параметр '{key}' должен быть списком чисел.")
    if len(raw_values) < min_length:
        raise CalculationError(
            f"Параметр '{key}' должен содержать не менее {min_length} элементов."
        )
    numbers: list[float] = []
    for index, item in enumerate(raw_values):
        if not _is_valid_number(item):
            raise CalculationError(
                f"Элемент '{key}[{index}]' должен быть конечным числом."
            )
        numbers.append(float(item))
    return numbers


def parse_and_validate_message(
    raw_body: bytes,
    routing_key: str,
    fallback_task_id: str | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Декодирует JSON-сообщение и проверяет соответствие схеме и маршрутизации."""
    try:
        decoded = raw_body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CalculationError("Тело сообщения не является корректной строкой UTF-8.") from exc

    try:
        payload = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise CalculationError(f"Некорректный JSON: {exc.msg}.") from exc

    if not isinstance(payload, dict):
        raise CalculationError("Тело сообщения должно быть JSON-объектом.")

    task_id_raw = payload.get("task_id") or fallback_task_id or "unknown"
    task_id = str(task_id_raw).strip() or "unknown"

    operation = payload.get("operation")
    if not isinstance(operation, str) or not operation.strip():
        raise CalculationError("Поле 'operation' должно быть непустой строкой.")
    operation = operation.strip().lower()

    params = payload.get("params")
    if not isinstance(params, dict):
        raise CalculationError("Поле 'params' должно быть JSON-объектом.")

    if routing_key.startswith("calc.math.") and operation not in MATH_OPERATIONS:
        raise CalculationError(
            f"Операция '{operation}' не относится к математическому маршруту '{routing_key}'."
        )
    if routing_key.startswith("calc.stats.") and operation not in STATS_OPERATIONS:
        raise CalculationError(
            f"Операция '{operation}' не относится к статистическому маршруту '{routing_key}'."
        )

    return task_id, operation, params


def execute_operation(operation: str, params: dict[str, Any]) -> float:
    """Выполняет запрошенную математическую или статистическую операцию."""
    if not isinstance(params, dict):
        raise CalculationError("Параметры операции должны быть словарем.")

    op = operation.strip().lower()

    if op == "add":
        return round(_require_number(params, "a") + _require_number(params, "b"), 6)

    if op == "sub":
        return round(_require_number(params, "a") - _require_number(params, "b"), 6)

    if op == "mul":
        return round(_require_number(params, "a") * _require_number(params, "b"), 6)

    if op == "div":
        a = _require_number(params, "a")
        b = _require_number(params, "b")
        if b == 0.0:
            raise CalculationError("Деление на ноль запрещено.")
        return round(a / b, 6)

    if op == "sqrt":
        x = _require_number(params, "x")
        if x < 0.0:
            raise CalculationError("Невозможно вычислить квадратный корень из отрицательного числа.")
        return round(math.sqrt(x), 6)

    if op == "mean":
        values = _require_number_list(params, "values", min_length=1)
        return round(statistics.fmean(values), 6)

    if op == "median":
        values = _require_number_list(params, "values", min_length=1)
        return round(float(statistics.median(values)), 6)

    if op == "variance":
        values = _require_number_list(params, "values", min_length=2)
        return round(statistics.variance(values), 6)

    raise CalculationError(f"Неподдерживаемая операция: '{operation}'.")
