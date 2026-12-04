"""Real HTTP against the built API; creates and removes only this test's tasks."""

import pytest
import httpx2


pytestmark = pytest.mark.smoke


def test_running_postgres_api_lifecycle(pytestconfig):
    base_url = pytestconfig.getoption("--smoke-url")
    owned = []
    with httpx2.Client(base_url=base_url, timeout=10, trust_env=False) as client:
        try:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "storage": "postgresql"}
            projects = client.get("/api/v1/projects")
            employees = client.get("/api/v1/employees")
            assert projects.status_code == employees.status_code == 200
            payload = {
                "type": "task", "project_id": projects.json()[0]["id"],
                "assignee_id": employees.json()[0]["id"], "description": "HTTP smoke task",
            }
            response = client.post("/api/v1/tasks", json=payload)
            assert response.status_code == 201, response.text
            task = response.json()
            owned.append(task["id"])
            path = f"/api/v1/tasks/{task['id']}"
            assert client.get(path).json() == task
            unchanged = client.patch(path, json={})
            assert unchanged.status_code == 200
            assert unchanged.json() == task
            assert client.get(path).json() == task
            changed = client.patch(path, json={"description": "Updated HTTP smoke task"})
            assert changed.status_code == 200
            assert client.get(path).json() == {**task, "description": "Updated HTTP smoke task"}
            closed = client.patch(path + "/status", json={"status": "closed"})
            assert closed.status_code == 200
            assert closed.json()["status"] == "closed"
            assert closed.json()["is_open"] is False
            listing = client.get("/api/v1/tasks", params={"project_id": payload["project_id"]})
            assert listing.status_code == 200
            assert task["id"] in {row["id"] for row in listing.json()}
            deleted = client.delete(path)
            assert deleted.status_code == 204 and deleted.content == b""
            assert client.get(path).status_code == 404
        finally:
            for task_id in owned:
                cleanup = client.delete(f"/api/v1/tasks/{task_id}")
                assert cleanup.status_code in {204, 404}, cleanup.text
