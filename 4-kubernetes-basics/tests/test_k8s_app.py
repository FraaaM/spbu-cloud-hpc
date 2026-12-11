"""Интеграционные тесты backend-frontend приложения в кластере Kubernetes."""

from __future__ import annotations

import json
import os
import unittest
import uuid
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
MIN_BACKEND_REPLICAS = int(os.getenv("MIN_BACKEND_REPLICAS", "2"))


def request_json(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = None
    headers = {
        "Accept": "application/json",
        "Connection": "close",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    with urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestKubernetesApp(unittest.TestCase):
    def test_frontend_health(self) -> None:
        status_code, data = request_json("GET", "/health")
        self.assertEqual(status_code, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "frontend")
        self.assertTrue(data["pod_name"])

    def test_frontend_backend_status(self) -> None:
        status_code, data = request_json("GET", "/status")
        self.assertEqual(status_code, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["backend"]["status"], "ok")
        self.assertEqual(data["backend"]["service"], "backend")

    def test_root_forwards_to_backend(self) -> None:
        status_code, data = request_json("GET", "/")
        self.assertEqual(status_code, 200)
        self.assertEqual(data["service"], "frontend")
        self.assertIn("frontend", data)
        self.assertIn("backend", data)
        self.assertEqual(data["backend"]["service"], "backend")
        self.assertTrue(data["backend"]["pod_name"].startswith("backend-deployment-"))
        self.assertGreaterEqual(data["backend"]["request_count"], 1)

    def test_echo_forwards_payload_to_backend(self) -> None:
        marker = uuid.uuid4().hex[:10]
        message = f"Kubernetes check {marker}"
        status_code, data = request_json(
            "POST",
            "/echo",
            {"message": message, "sender": "integration-test"},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(data["backend"]["echo"], message)
        self.assertEqual(data["backend"]["sender"], "integration-test")
        self.assertTrue(data["backend"]["pod_name"].startswith("backend-deployment-"))

    def test_echo_rejects_empty_message(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            request_json("POST", "/echo", {"message": "   ", "sender": "integration-test"})
        self.assertEqual(ctx.exception.code, 422)

    def test_backend_replication_load_balancing(self) -> None:
        seen_pods: set[str] = set()
        for _ in range(20):
            status_code, data = request_json("GET", "/")
            self.assertEqual(status_code, 200)
            seen_pods.add(data["backend"]["pod_name"])

        self.assertGreaterEqual(
            len(seen_pods),
            MIN_BACKEND_REPLICAS,
            f"Ожидались ответы минимум от {MIN_BACKEND_REPLICAS} реплик backend, получено: {sorted(seen_pods)}",
        )


if __name__ == "__main__":
    unittest.main()
