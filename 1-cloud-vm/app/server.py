"""
Веб-сервис мониторинга и облачных вычислений для виртуальной машины (IaaS).
Курс «Облачные и высокопроизводительные вычисления» (СПбГУ), Тема 1.

Работает на стандартной библиотеке Python 3 (без внешних зависимостей).
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import math
import os
import platform
import shutil
import signal
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

MIN_COMPUTE_LIMIT = 10
MAX_COMPUTE_LIMIT = 1_000_000
DEFAULT_COMPUTE_LIMIT = 100_000
MAX_BODY_BYTES = 4096

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class AppState:
    """Потокобезопасное состояние экземпляра веб-сервиса."""

    def __init__(self, cloud_provider: str = "Yandex Cloud") -> None:
        self.cloud_provider = cloud_provider
        self.started_monotonic = time.monotonic()
        self.started_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self._lock = threading.Lock()
        self._requests_served = 0

    def increment_requests(self) -> int:
        with self._lock:
            self._requests_served += 1
            return self._requests_served

    @property
    def requests_served(self) -> int:
        with self._lock:
            return self._requests_served

    @property
    def app_uptime_seconds(self) -> int:
        return int(time.monotonic() - self.started_monotonic)


def sieve_primes(limit: int) -> tuple[int, list[int]]:
    """
    Решето Эратосфена: находит количество простых чисел до limit (включительно)
    и возвращает 5 наибольших простых чисел в этом диапазоне.
    """
    if limit < 2:
        return 0, []

    is_prime = bytearray(b"\x01") * (limit + 1)
    is_prime[0:2] = b"\x00\x00"

    upper = math.isqrt(limit)
    for num in range(2, upper + 1):
        if is_prime[num]:
            start = num * num
            step = num
            count = ((limit - start) // step) + 1
            is_prime[start : limit + 1 : step] = b"\x00" * count

    total = is_prime.count(1)
    largest: list[int] = []
    for candidate in range(limit, 1, -1):
        if is_prime[candidate]:
            largest.append(candidate)
            if len(largest) == 5:
                break
    largest.reverse()
    return total, largest


def get_os_pretty_name() -> str:
    """Возвращает читаемое название ОС (на Linux читает /etc/os-release)."""
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        try:
            for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("PRETTY_NAME="):
                    value = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if value:
                        return value
        except OSError:
            pass
    return f"{platform.system()} {platform.release()}"


def get_memory_info() -> dict[str, Any] | None:
    """Возвращает статистику RAM (Linux /proc/meminfo или Windows API)."""
    meminfo_path = Path("/proc/meminfo")
    if meminfo_path.is_file():
        try:
            values: dict[str, int] = {}
            for line in meminfo_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ":" not in line:
                    continue
                key, rest = line.split(":", 1)
                parts = rest.strip().split()
                if parts and parts[0].isdigit():
                    values[key] = int(parts[0])  # в килобайтах

            total_kb = values.get("MemTotal")
            if total_kb and total_kb > 0:
                avail_kb = values.get("MemAvailable")
                if avail_kb is None:
                    avail_kb = (
                        values.get("MemFree", 0)
                        + values.get("Buffers", 0)
                        + values.get("Cached", 0)
                    )
                used_kb = max(0, total_kb - avail_kb)
                return {
                    "total_mb": round(total_kb / 1024, 1),
                    "used_mb": round(used_kb / 1024, 1),
                    "available_mb": round(avail_kb / 1024, 1),
                    "used_percent": round((used_kb / total_kb) * 100, 1),
                }
        except OSError:
            return None

    if os.name == "nt":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = stat.ullTotalPhys / (1024 * 1024)
                avail_mb = stat.ullAvailPhys / (1024 * 1024)
                used_mb = max(0.0, total_mb - avail_mb)
                return {
                    "total_mb": round(total_mb, 1),
                    "used_mb": round(used_mb, 1),
                    "available_mb": round(avail_mb, 1),
                    "used_percent": round((used_mb / total_mb) * 100, 1) if total_mb else 0.0,
                }
        except Exception:
            return None

    return None


def get_disk_info() -> dict[str, Any] | None:
    """Возвращает статистику корневого раздела диска."""
    try:
        anchor = Path(__file__).resolve().anchor if os.name == "nt" else "/"
        usage = shutil.disk_usage(anchor)
        total_gb = usage.total / (1024**3)
        used_gb = usage.used / (1024**3)
        free_gb = usage.free / (1024**3)
        used_percent = (usage.used / usage.total) * 100 if usage.total else 0.0
        return {
            "total_gb": round(total_gb, 2),
            "used_gb": round(used_gb, 2),
            "free_gb": round(free_gb, 2),
            "used_percent": round(used_percent, 1),
        }
    except OSError:
        return None


def get_system_uptime_seconds() -> int | None:
    """Возвращает аптайм операционной системы в секундах."""
    uptime_path = Path("/proc/uptime")
    if uptime_path.is_file():
        try:
            first_token = uptime_path.read_text(encoding="utf-8").strip().split()[0]
            return int(float(first_token))
        except (OSError, ValueError, IndexError):
            return None

    if os.name == "nt":
        try:
            get_tick = ctypes.windll.kernel32.GetTickCount64
            get_tick.restype = ctypes.c_ulonglong
            return int(get_tick() // 1000)
        except Exception:
            return None

    return None


def get_load_average() -> list[float] | None:
    """Возвращает Load Average (1m, 5m, 15m) на POSIX-системах."""
    if hasattr(os, "getloadavg"):
        try:
            return [round(v, 2) for v in os.getloadavg()]
        except OSError:
            return None
    return None


def collect_system_info(state: AppState) -> dict[str, Any]:
    """Собирает безопасный срез телеметрии виртуальной машины."""
    now_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "service": "cloud-vm-demo",
        "cloud_provider": state.cloud_provider,
        "service_model": "IaaS (Virtual Machine)",
        "hostname": socket.gethostname(),
        "os": get_os_pretty_name(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_cores": os.cpu_count() or 1,
        "load_average": get_load_average(),
        "memory": get_memory_info(),
        "disk": get_disk_info(),
        "system_uptime_seconds": get_system_uptime_seconds(),
        "app_uptime_seconds": state.app_uptime_seconds,
        "requests_served": state.requests_served,
        "server_time_utc": now_utc,
    }


def parse_compute_limit(raw_value: Any) -> int:
    """Валидирует параметр limit для вычислительной задачи."""
    if isinstance(raw_value, bool):
        raise ValueError("Параметр limit должен быть целым числом.")
    try:
        limit = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Параметр limit должен быть целым числом.") from exc

    if limit < MIN_COMPUTE_LIMIT or limit > MAX_COMPUTE_LIMIT:
        raise ValueError(
            f"Параметр limit должен быть в диапазоне от {MIN_COMPUTE_LIMIT} до {MAX_COMPUTE_LIMIT}."
        )
    return limit


class CloudDemoServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        state: AppState,
    ) -> None:
        self.app_state = state
        super().__init__(server_address, CloudDemoHandler)


class CloudDemoHandler(BaseHTTPRequestHandler):
    server: CloudDemoServer  # type: ignore[assignment]
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        sys.stdout.write(f"[{timestamp}] {self.address_string()} - {format % args}\n")
        sys.stdout.flush()

    def _send_common_headers(self, content_type: str, content_length: int, cache_control: str) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(content_length))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any], head_only: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        try:
            self.send_response(status)
            self._send_common_headers(
                "application/json; charset=utf-8",
                len(body),
                "no-store",
            )
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_static(self, rel_path: str, head_only: bool = False) -> None:
        target = (STATIC_DIR / rel_path).resolve()
        static_root = STATIC_DIR.resolve()
        try:
            target.relative_to(static_root)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Доступ запрещён."}, head_only=head_only)
            return

        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Ресурс не найден."}, head_only=head_only)
            return

        content = target.read_bytes()
        mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        cache = "no-cache" if target.suffix.lower() == ".html" else "public, max-age=300"

        try:
            self.send_response(HTTPStatus.OK)
            self._send_common_headers(mime, len(content), cache)
            self.end_headers()
            if not head_only:
                self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_compute(self, limit: int, head_only: bool = False) -> None:
        started = time.perf_counter()
        prime_count, largest_primes = sieve_primes(limit)
        duration_ms = round((time.perf_counter() - started) * 1000, 3)

        self._send_json(
            HTTPStatus.OK,
            {
                "algorithm": "Sieve of Eratosthenes",
                "limit": limit,
                "prime_count": prime_count,
                "largest_primes": largest_primes,
                "duration_ms": duration_ms,
                "computed_on": socket.gethostname(),
                "cloud_provider": self.server.app_state.cloud_provider,
                "cpu_cores": os.cpu_count() or 1,
                "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
            head_only=head_only,
        )

    def _route_get_or_head(self, head_only: bool) -> None:
        self.server.app_state.increment_requests()
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "service": "cloud-vm-demo",
                    "cloud_provider": self.server.app_state.cloud_provider,
                    "uptime_seconds": self.server.app_state.app_uptime_seconds,
                    "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                },
                head_only=head_only,
            )
            return

        if route == "/api/info":
            self._send_json(
                HTTPStatus.OK,
                collect_system_info(self.server.app_state),
                head_only=head_only,
            )
            return

        if route == "/api/compute":
            query = parse_qs(parsed.query)
            raw_limit = query.get("limit", [str(DEFAULT_COMPUTE_LIMIT)])[0]
            try:
                limit = parse_compute_limit(raw_limit)
            except ValueError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)}, head_only=head_only)
                return
            self._handle_compute(limit, head_only=head_only)
            return

        if route in ("/", "/index.html"):
            self._send_static("index.html", head_only=head_only)
            return

        clean_rel = route.lstrip("/")
        if clean_rel and "/" not in clean_rel:
            self._send_static(clean_rel, head_only=head_only)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Маршрут не найден."}, head_only=head_only)

    def do_GET(self) -> None:
        self._route_get_or_head(head_only=False)

    def do_HEAD(self) -> None:
        self._route_get_or_head(head_only=True)

    def do_POST(self) -> None:
        self.server.app_state.increment_requests()
        parsed = urlparse(self.path)
        if parsed.path != "/api/compute":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Маршрут не найден."})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректный Content-Length."})
            return

        if content_length < 0 or content_length > MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Размер тела запроса превышает {MAX_BODY_BYTES} байт."},
            )
            return

        raw_body = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            data = json.loads(raw_body.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Ожидался JSON-объект.")
            limit = parse_compute_limit(data.get("limit", DEFAULT_COMPUTE_LIMIT))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректный формат JSON."})
            return
        except ValueError as err:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            return

        self._handle_compute(limit, head_only=False)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    cloud_provider: str = "Yandex Cloud",
) -> CloudDemoServer:
    state = AppState(cloud_provider=cloud_provider)
    return CloudDemoServer((host, port), state)


def main() -> None:
    parser = argparse.ArgumentParser(description="Cloud VM Demo Web Service")
    parser.add_argument("--host", default=os.environ.get("APP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("APP_PORT", "8000")))
    parser.add_argument("--provider", default=os.environ.get("CLOUD_PROVIDER", "Yandex Cloud"))
    args = parser.parse_args()

    httpd = create_server(host=args.host, port=args.port, cloud_provider=args.provider)

    def _shutdown_handler(signum: int, _frame: Any) -> None:
        sys.stdout.write(f"\nПолучен сигнал {signum}, останавливаем сервер...\n")
        sys.stdout.flush()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown_handler)

    actual_host, actual_port = httpd.server_address
    sys.stdout.write(
        f"Cloud VM Demo запущен на http://{actual_host}:{actual_port} "
        f"(провайдер: {args.provider})\n"
    )
    sys.stdout.flush()

    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
