"""Интеграционные тесты HTTP точки входа и взаимодействия с PostgreSQL."""

from __future__ import annotations

import json
import os
import unittest
import uuid
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def request_json(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    with urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestEntryPointApi(unittest.TestCase):
    def test_root_endpoint(self) -> None:
        status_code, data = request_json("GET", "/")
        self.assertEqual(status_code, 200)
        self.assertEqual(data["service"], "entry-point-api")
        self.assertEqual(data["db_host"], "db")

    def test_health_endpoint(self) -> None:
        status_code, data = request_json("GET", "/health")
        self.assertEqual(status_code, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["database"]["status"], "connected")
        self.assertIn("PostgreSQL", data["database"]["version"])
        self.assertGreaterEqual(data["database"]["notes_count"], 2)

    def test_seeded_notes_exist(self) -> None:
        status_code, data = request_json("GET", "/notes")
        self.assertEqual(status_code, 200)
        self.assertGreaterEqual(data["count"], 2)
        self.assertEqual(data["count"], len(data["items"]))

    def test_full_crud_cycle(self) -> None:
        marker = uuid.uuid4().hex[:8]
        title = f"Тестовая запись {marker}"
        content = "Проверка записи и чтения через точку входа."

        status_code, created = request_json(
            "POST",
            "/notes",
            {"title": title, "content": content},
        )
        self.assertEqual(status_code, 201)
        note_id = created["id"]
        self.assertEqual(created["title"], title)
        self.assertEqual(created["content"], content)

        try:
            status_code, fetched = request_json("GET", f"/notes/{note_id}")
            self.assertEqual(status_code, 200)
            self.assertEqual(fetched["id"], note_id)
            self.assertEqual(fetched["title"], title)

            query = urlencode({"search": marker})
            status_code, search_result = request_json("GET", f"/notes?{query}")
            self.assertEqual(status_code, 200)
            self.assertEqual(search_result["count"], 1)
            self.assertEqual(search_result["items"][0]["id"], note_id)

            updated_title = f"Обновленная запись {marker}"
            status_code, updated = request_json(
                "PUT",
                f"/notes/{note_id}",
                {"title": updated_title, "content": "Обновленный текст."},
            )
            self.assertEqual(status_code, 200)
            self.assertEqual(updated["title"], updated_title)
            self.assertEqual(updated["content"], "Обновленный текст.")
        finally:
            status_code, deleted = request_json("DELETE", f"/notes/{note_id}")
            self.assertEqual(status_code, 200)
            self.assertEqual(deleted["deleted_id"], note_id)

        with self.assertRaises(HTTPError) as ctx:
            request_json("GET", f"/notes/{note_id}")
        self.assertEqual(ctx.exception.code, 404)

    def test_validation_rejects_empty_title(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            request_json("POST", "/notes", {"title": "   ", "content": "text"})
        self.assertEqual(ctx.exception.code, 422)

    def test_missing_note_returns_404(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            request_json("GET", "/notes/999999999")
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
