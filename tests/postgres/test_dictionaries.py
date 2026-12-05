"""Persistence and database uniqueness for projects and employees."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from tests.support import read_task


pytestmark = pytest.mark.postgres


def test_edited_dictionaries_survive_new_application_and_remain_usable(
    database_url, app_factory, postgres_client, postgres_tasks,
):
    project_payload = {"code": "PERSIST", "name": "Original project"}
    employee_payload = {
        "first_name": "Ivan", "last_name": "Petrov", "telegram_user_id": 9000000101,
    }
    project_response = postgres_client.post("/api/v1/projects", json=project_payload)
    employee_response = postgres_client.post("/api/v1/employees", json=employee_payload)
    assert project_response.status_code == employee_response.status_code == 201
    project_id, employee_id = project_response.json()["id"], employee_response.json()["id"]
    original = postgres_tasks.create(project_id=project_id, assignee_id=employee_id)
    assert original["number"] == "PERSIST-1"

    project_change = postgres_client.patch(
        f"/api/v1/projects/{project_id}", json={"name": "Renamed project"},
    )
    employee_change = postgres_client.patch(f"/api/v1/employees/{employee_id}", json={
        "first_name": "Petr", "telegram_user_id": 9000000102,
    })
    assert project_change.status_code == employee_change.status_code == 200

    with TestClient(app_factory(database_url)) as other:
        projects = other.get("/api/v1/projects")
        employees = other.get("/api/v1/employees")
        assert projects.status_code == employees.status_code == 200
        assert {"id": project_id, "code": "PERSIST", "name": "Renamed project"} in projects.json()
        assert {"id": employee_id, "name": "Petr Petrov"} in employees.json()
        lookup = other.get("/api/v1/employees/by-telegram/9000000102")
        assert lookup.status_code == 200
        assert lookup.json() == {
            "id": employee_id, "first_name": "Petr", "last_name": "Petrov",
            "telegram_user_id": 9000000102,
        }
        assert other.get("/api/v1/employees/by-telegram/9000000101").status_code == 404
        assert read_task(other, original["id"]) == original
        following = other.post("/api/v1/tasks", json={
            "type": "task", "project_id": project_id, "assignee_id": employee_id,
            "description": "Created by another application",
        })
        assert following.status_code == 201, following.text
        assert following.json()["number"] == "PERSIST-2"
        assert read_task(other, following.json()["id"]) == following.json()


@pytest.mark.parametrize("endpoint,key,payload", [
    pytest.param("projects", "code", {"code": "UNIQUE", "name": "Concurrent project"}, id="project-code"),
    pytest.param("employees", "telegram_user_id", {
        "first_name": "Ivan", "last_name": "Petrov", "telegram_user_id": 9000000201,
    }, id="employee-telegram-id"),
])
def test_concurrent_dictionary_creation_has_one_winner(
    database_url, app_factory, postgres_client, endpoint, key, payload,
):
    path = f"/api/v1/{endpoint}"
    before = postgres_client.get(path)
    assert before.status_code == 200
    before_by_id = {row["id"]: row for row in before.json()}
    barrier = Barrier(2, timeout=20)

    def create(worker):
        barrier.wait()
        response = worker.post(path, json=payload)
        # The application must keep serving requests after a conflict.
        assert worker.get(path).status_code == 200
        return response

    with ExitStack() as stack:
        # Build framework schemas sequentially; only the HTTP writes must race.
        workers = [stack.enter_context(TestClient(app_factory(database_url))) for _ in range(2)]
        for worker in workers:
            # Included routes are initialized lazily on the first API request.
            ready = worker.get("/api/v1/tasks")
            assert ready.status_code == 200, ready.text
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = [pool.submit(create, worker) for worker in workers]
            responses = [run.result(timeout=30) for run in runs]
    assert sorted(response.status_code for response in responses) == [201, 409]
    winner = next(response.json() for response in responses if response.status_code == 201)
    conflict = next(response for response in responses if response.status_code == 409)
    assert "detail" in conflict.json()
    assert winner[key] == payload[key]

    after = postgres_client.get(path)
    assert after.status_code == 200
    after_by_id = {row["id"]: row for row in after.json()}
    assert len(after.json()) == len(after_by_id)
    assert set(after_by_id) == set(before_by_id) | {winner["id"]}
    assert {identifier: after_by_id[identifier] for identifier in before_by_id} == before_by_id
    if endpoint == "projects":
        assert after_by_id[winner["id"]] == {"id": winner["id"], **payload}
    else:
        lookup = postgres_client.get(f"/api/v1/employees/by-telegram/{payload[key]}")
        assert lookup.status_code == 200
        assert lookup.json() == {"id": winner["id"], **payload}
        assert after_by_id[winner["id"]] == {"id": winner["id"], "name": "Ivan Petrov"}
