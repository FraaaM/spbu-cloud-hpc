"""Автотесты для Cloud VM Demo (бэкенд, REST API, статика и валидация)."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "app"))

import server  # noqa: E402


class TestPureLogic(unittest.TestCase):
    def test_sieve_primes_small(self) -> None:
        count, largest = server.sieve_primes(10)
        self.assertEqual(count, 4)
        self.assertEqual(largest, [2, 3, 5, 7])

    def test_sieve_primes_100(self) -> None:
        count, largest = server.sieve_primes(100)
        self.assertEqual(count, 25)
        self.assertEqual(largest, [73, 79, 83, 89, 97])

    def test_sieve_primes_100k(self) -> None:
        count, largest = server.sieve_primes(100_000)
        self.assertEqual(count, 9592)
        self.assertEqual(largest[-1], 99991)

    def test_parse_compute_limit_validation(self) -> None:
        self.assertEqual(server.parse_compute_limit("500"), 500)
        with self.assertRaises(ValueError):
            server.parse_compute_limit(5)
        with self.assertRaises(ValueError):
            server.parse_compute_limit(5_000_000)
        with self.assertRaises(ValueError):
            server.parse_compute_limit("not-a-number")
        with self.assertRaises(ValueError):
            server.parse_compute_limit(True)


class TestHttpEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = server.create_server(
            host="127.0.0.1",
            port=0,
            cloud_provider="Yandex Cloud (Test)",
        )
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)

    def _get_json(self, path: str) -> tuple[int, dict]:
        with urlopen(f"{self.base_url}{path}", timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_health_endpoint(self) -> None:
        status, data = self._get_json("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["cloud_provider"], "Yandex Cloud (Test)")

    def test_info_endpoint(self) -> None:
        status, data = self._get_json("/api/info")
        self.assertEqual(status, 200)
        self.assertEqual(data["service_model"], "IaaS (Virtual Machine)")
        self.assertGreaterEqual(data["cpu_cores"], 1)
        self.assertIsNotNone(data["disk"])
        self.assertIsNotNone(data["memory"])
        self.assertGreaterEqual(data["requests_served"], 1)

    def test_compute_get(self) -> None:
        status, data = self._get_json("/api/compute?limit=1000")
        self.assertEqual(status, 200)
        self.assertEqual(data["limit"], 1000)
        self.assertEqual(data["prime_count"], 168)
        self.assertEqual(data["largest_primes"][-1], 997)
        self.assertGreaterEqual(data["duration_ms"], 0.0)

    def test_compute_post(self) -> None:
        req = Request(
            f"{self.base_url}/api/compute",
            data=json.dumps({"limit": 2000}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["prime_count"], 303)

    def test_compute_invalid_limit_returns_400(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            urlopen(f"{self.base_url}/api/compute?limit=999999999", timeout=5)
        self.assertEqual(ctx.exception.code, 400)

    def test_static_pages_and_headers(self) -> None:
        with urlopen(f"{self.base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.headers.get("Content-Type", ""))
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            html = resp.read().decode("utf-8")
            self.assertIn("Облачное решение на виртуальной машине", html)

        for asset in ("/styles.css", "/app.js", "/favicon.svg"):
            with urlopen(f"{self.base_url}{asset}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)

    def test_head_request(self) -> None:
        req = Request(f"{self.base_url}/api/health", method="HEAD")
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read(), b"")

    def test_path_traversal_blocked(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            urlopen(f"{self.base_url}/../server.py", timeout=5)
        self.assertIn(ctx.exception.code, (403, 404))


if __name__ == "__main__":
    unittest.main()
