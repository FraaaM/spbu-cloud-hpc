"""Интеграционные тесты HTTP REST API через FastAPI TestClient."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.service import TaskService


@pytest.fixture()
def client() -> TestClient:
    service = TaskService()
    return TestClient(create_app(service))


def test_root_health_and_version_endpoints(client: TestClient) -> None:
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    root_data = root_resp.json()
    assert root_data["service"]
    assert "GET /health" in root_data["endpoints"]

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["status"] == "ok"
    assert health_data["tasks_count"] == 0

    version_resp = client.get("/version")
    assert version_resp.status_code == 200
    version_data = version_resp.json()
    assert "version" in version_data
    assert "git_commit_sha" in version_data


def test_task_crud_lifecycle_and_filters(client: TestClient) -> None:
    create_resp = client.post(
        "/tasks",
        json={
            "title": "Настроить CD публикацию",
            "description": "Отправка образа в Docker Hub",
            "priority": "high",
            "assignee": "devops",
            "tags": ["cd", "docker"],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    task_id = created["id"]
    assert created["status"] == "todo"
    assert created["priority"] == "high"

    get_resp = client.get(f"/tasks/{task_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["title"] == "Настроить CD публикацию"

    list_resp = client.get("/tasks", params={"tag": "docker", "priority": "high"})
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    patch_resp = client.patch(f"/tasks/{task_id}", json={"status": "in_progress"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "in_progress"

    done_resp = client.patch(f"/tasks/{task_id}", json={"status": "done"})
    assert done_resp.status_code == 200
    assert done_resp.json()["status"] == "done"

    stats_resp = client.get("/tasks/stats")
    assert stats_resp.status_code == 200
    stats_data = stats_resp.json()
    assert stats_data["total"] == 1
    assert stats_data["completion_rate"] == 100.0

    delete_resp = client.delete(f"/tasks/{task_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted_id": task_id}

    missing_resp = client.get(f"/tasks/{task_id}")
    assert missing_resp.status_code == 404


def test_error_responses(client: TestClient) -> None:
    bad_payload = client.post("/tasks", json={"title": "ab"})
    assert bad_payload.status_code == 422

    extra_field = client.post(
        "/tasks",
        json={"title": "Тест лишнего поля", "unexpected": "value"},
    )
    assert extra_field.status_code == 422

    created = client.post("/tasks", json={"title": "Проверка переходов"}).json()
    task_id = created["id"]

    invalid_transition = client.patch(f"/tasks/{task_id}", json={"status": "done"})
    assert invalid_transition.status_code == 409

    not_found_patch = client.patch("/tasks/9999", json={"title": "Несуществующая"})
    assert not_found_patch.status_code == 404

    not_found_delete = client.delete("/tasks/9999")
    assert not_found_delete.status_code == 404
