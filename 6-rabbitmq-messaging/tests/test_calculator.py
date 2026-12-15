"""Модульные тесты расчетных операций и валидации сообщений consumer."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

CONSUMER_DIR = Path(__file__).resolve().parent.parent / "consumer"
if str(CONSUMER_DIR) not in sys.path:
    sys.path.insert(0, str(CONSUMER_DIR))

from calculator import CalculationError, execute_operation, parse_and_validate_message  # noqa: E402


class TestCalculatorOperations(unittest.TestCase):
    def test_math_operations(self) -> None:
        self.assertEqual(execute_operation("add", {"a": 12.5, "b": 7.5}), 20.0)
        self.assertEqual(execute_operation("sub", {"a": 10, "b": 4.25}), 5.75)
        self.assertEqual(execute_operation("mul", {"a": -3, "b": 4.5}), -13.5)
        self.assertEqual(execute_operation("div", {"a": 15, "b": 4}), 3.75)
        self.assertEqual(execute_operation("sqrt", {"x": 81}), 9.0)

    def test_stats_operations(self) -> None:
        self.assertEqual(execute_operation("mean", {"values": [2, 4, 6, 8]}), 5.0)
        self.assertEqual(execute_operation("median", {"values": [10, 2, 6]}), 6.0)
        self.assertEqual(execute_operation("variance", {"values": [2, 4, 4, 4, 5, 5, 7, 9]}), 4.571429)

    def test_invalid_math_inputs_raise_error(self) -> None:
        with self.assertRaises(CalculationError):
            execute_operation("div", {"a": 10, "b": 0})
        with self.assertRaises(CalculationError):
            execute_operation("sqrt", {"x": -4})
        with self.assertRaises(CalculationError):
            execute_operation("add", {"a": True, "b": 1})
        with self.assertRaises(CalculationError):
            execute_operation("mul", {"a": 5})

    def test_invalid_stats_inputs_raise_error(self) -> None:
        with self.assertRaises(CalculationError):
            execute_operation("mean", {"values": []})
        with self.assertRaises(CalculationError):
            execute_operation("median", {"values": []})
        with self.assertRaises(CalculationError):
            execute_operation("variance", {"values": [10]})
        with self.assertRaises(CalculationError):
            execute_operation("mean", {"values": [1, "bad", 3]})

    def test_unknown_operation_raises_error(self) -> None:
        with self.assertRaises(CalculationError):
            execute_operation("pow", {"a": 2, "b": 3})

    def test_parse_and_validate_message(self) -> None:
        body = json.dumps(
            {
                "task_id": "t-001",
                "operation": "add",
                "params": {"a": 1, "b": 2},
            }
        ).encode("utf-8")
        task_id, operation, params = parse_and_validate_message(body, "calc.math.add")
        self.assertEqual(task_id, "t-001")
        self.assertEqual(operation, "add")
        self.assertEqual(params, {"a": 1, "b": 2})

    def test_parse_rejects_malformed_json_and_route_mismatch(self) -> None:
        with self.assertRaises(CalculationError):
            parse_and_validate_message(b"{invalid", "calc.math.add")

        wrong_route_body = json.dumps(
            {
                "task_id": "t-002",
                "operation": "mean",
                "params": {"values": [1, 2, 3]},
            }
        ).encode("utf-8")
        with self.assertRaises(CalculationError):
            parse_and_validate_message(wrong_route_body, "calc.math.mean")


if __name__ == "__main__":
    unittest.main()
