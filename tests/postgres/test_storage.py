from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from tests.database import connect
from tests.support import read_task


pytestmark = pytest.mark.postgres


def test_data_survives_new_application_instance(database_url, app_factory, postgres_tasks):
    related = postgres_tasks.create()
    original = postgres_tasks.create(
        type="requirement", description="Сохранить после перезапуска",
        linked_task_ids=[related["id"]], due_date="2030-03-01", spent_minutes=45,
    )
    with TestClient(app_factory(database_url)) as other_client:
        assert read_task(other_client, original["id"]) == original


def test_database_cascades_links_when_api_is_bypassed(database_url, postgres_tasks, postgres_client):
    removed, survivor = postgres_tasks.create(), postgres_tasks.create()
    owner = postgres_tasks.create(linked_task_ids=[removed["id"], survivor["id"]])
    outgoing = postgres_tasks.create(linked_task_ids=[owner["id"]])
    with connect(database_url) as connection:
        connection.execute("DELETE FROM tasks WHERE id IN (%s, %s)", (int(removed["id"]), int(outgoing["id"])))
    with connect(database_url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM task_links WHERE task_id = ANY(%s) OR linked_task_id = ANY(%s)",
            ([int(removed["id"]), int(outgoing["id"])],) * 2,
        ).fetchone()[0] == 0
    assert read_task(postgres_client, owner["id"])["linked_task_ids"] == [survivor["id"]]


@pytest.mark.parametrize("violation", ["negative_time", "self_link", "duplicate_link", "unknown_employee"])
def test_database_constraints_and_rollback(database_url, postgres_tasks, postgres_client, violation):
    original = postgres_tasks.create()
    linked = postgres_tasks.create()
    with pytest.raises(psycopg.IntegrityError):
        with connect(database_url) as connection:
            connection.execute("UPDATE tasks SET description = 'must roll back' WHERE id = %s", (int(original["id"]),))
            if violation == "negative_time":
                connection.execute("UPDATE tasks SET spent_minutes = -1 WHERE id = %s", (int(original["id"]),))
            elif violation == "self_link":
                connection.execute("INSERT INTO task_links VALUES (%s, %s)", (int(original["id"]),) * 2)
            elif violation == "duplicate_link":
                connection.execute("INSERT INTO task_links VALUES (%s, %s), (%s, %s)",
                                   (int(original["id"]), int(linked["id"])) * 2)
            else:
                connection.execute("UPDATE tasks SET employee_id = 9223372036854775807 WHERE id = %s", (int(original["id"]),))
    assert read_task(postgres_client, original["id"]) == original


def test_trigger_protects_number_and_project_code(database_url, postgres_tasks, postgres_client):
    original = postgres_tasks.create()
    with connect(database_url) as connection:
        connection.execute("UPDATE tasks SET number = 'CLIENT-999' WHERE id = %s", (int(original["id"]),))
    assert read_task(postgres_client, original["id"])["number"] == original["number"]
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(database_url) as connection:
            connection.execute("UPDATE projects SET code = 'CHANGED' WHERE id = %s", (int(original["project_id"]),))


@pytest.mark.parametrize("code", ["", "  ", " PADDED", "PADDED "])
def test_project_code_cannot_be_blank_or_padded(database_url, code):
    with pytest.raises(psycopg.errors.CheckViolation):
        with connect(database_url) as connection:
            connection.execute("INSERT INTO projects (name, code) VALUES ('Invalid project', %s)", (code,))


def test_project_code_must_be_unique(database_url):
    with pytest.raises(psycopg.errors.UniqueViolation):
        with connect(database_url) as connection:
            connection.execute("INSERT INTO projects (name, code) VALUES ('First', 'TEST'), ('Second', 'TEST')")


def test_new_project_starts_its_own_sequence(database_url, postgres_client):
    with connect(database_url) as connection:
        project_id = connection.execute(
            "INSERT INTO projects (name, code) VALUES ('Numbering test', 'FRESH') RETURNING id",
        ).fetchone()[0]
    response = postgres_client.post("/api/v1/tasks", json={
        "type": "task", "project_id": str(project_id), "description": "First task",
    })
    assert response.status_code == 201
    assert response.json()["number"] == "FRESH-1"


def test_parallel_creates_have_unique_persisted_numbers(database_url, app_factory, postgres_client):
    project_id = postgres_client.get("/api/v1/projects").json()[0]["id"]
    count = 8
    barrier = Barrier(count, timeout=20)

    def create(index):
        # Independent application/session per worker; real database transactions and locks.
        barrier.wait()
        response = workers[index].post("/api/v1/tasks", json={
            "type": "task", "project_id": project_id, "description": f"Concurrent {index}",
        })
        assert response.status_code == 201, response.text
        return response.json()

    with ExitStack() as stack:
        # Avoid concurrent framework schema initialization during test setup.
        workers = [stack.enter_context(TestClient(app_factory(database_url))) for _ in range(count)]
        for worker in workers:
            # Included routes are initialized lazily on the first API request.
            ready = worker.get("/api/v1/tasks")
            assert ready.status_code == 200, ready.text
        with ThreadPoolExecutor(max_workers=count) as executor:
            created = list(executor.map(create, range(count)))
    assert len({task["id"] for task in created}) == count
    assert len({task["number"] for task in created}) == count
    response = postgres_client.get("/api/v1/tasks")
    assert response.status_code == 200
    assert {task["id"] for task in response.json()} == {task["id"] for task in created}
    for task in created:
        assert read_task(postgres_client, task["id"]) == task


def test_database_loss_returns_503_without_fallback_and_recovers(
    database_factory, database_url, postgres_client, postgres_tasks,
):
    original = postgres_tasks.create()
    with database_factory.unavailable(database_url):
        for endpoint in ("/health", "/api/v1/tasks"):
            response = postgres_client.get(endpoint)
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": "База данных недоступна"}
    health = postgres_client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "storage": "postgresql"}
    assert read_task(postgres_client, original["id"]) == original


def test_unavailable_database_prevents_startup(database_factory, database_url, app_factory):
    with database_factory.unavailable(database_url):
        with pytest.raises(OperationalError):
            with TestClient(app_factory(database_url)):
                pytest.fail("Application started without its configured database")


@pytest.mark.parametrize("identifier", ["0", "-1", "01", "not-a-number", "9223372036854775808"])
def test_malformed_database_ids_return_404(postgres_client, identifier):
    response = postgres_client.get(f"/api/v1/tasks/{identifier}")
    assert response.status_code == 404
