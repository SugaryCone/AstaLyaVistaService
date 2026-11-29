from datetime import date

import pytest
from tests.recording import RecordingTestClient as TestClient
from sqlalchemy.exc import SQLAlchemyError

from tests.database import apply_scripts, connect


pytestmark = pytest.mark.postgres


def test_fresh_schema_supports_api(database_url, app_factory):
    with TestClient(app_factory(database_url)) as client:
        assert client.get("/health").json() == {"status": "ok", "storage": "postgresql"}
        response = client.get("/api/v1/tasks")
        assert response.status_code == 200
        assert len(response.json()) == 7  # Specifically verifies the seed migration, not general API tests.
        assert {task["type"] for task in response.json()} == {"task", "bug", "requirement"}


def test_upgrade_preserves_records_assigns_numbers_and_converts_moscow_date(empty_database_url):
    apply_scripts(empty_database_url, ["01.sql"])
    with connect(empty_database_url) as connection:
        connection.execute("UPDATE tasks SET deadline_at = '2030-02-10 21:30:00+00' WHERE id = 1")
        before = connection.execute(
            "SELECT id, project_id, employee_id, description, state_id, type_id, created_at FROM tasks ORDER BY id",
        ).fetchall()
    apply_scripts(empty_database_url, ["02_task_numbers.sql", "03_api_storage.sql"])
    with connect(empty_database_url) as connection:
        after = connection.execute(
            "SELECT id, project_id, employee_id, description, state_id, type_id, created_at FROM tasks ORDER BY id",
        ).fetchall()
        assert after == before
        assert connection.execute("SELECT deadline_at FROM tasks WHERE id = 1").fetchone()[0] == date(2030, 2, 11)
        assert connection.execute("SELECT number FROM tasks ORDER BY id").fetchall() == [
            ("API-1",), ("API-2",), ("MOBILE-1",), ("MOBILE-2",), ("WEB-1",), ("WEB-2",), ("API-3",),
        ]
        assert connection.execute("SELECT code, last_task_number FROM projects ORDER BY id").fetchall() == [
            ("API", 3), ("MOBILE", 2), ("WEB", 2),
        ]
        assert connection.execute("SELECT DISTINCT spent_minutes FROM tasks").fetchall() == [(0,)]
        next_number = connection.execute("""
            INSERT INTO tasks (project_id, description, state_id, type_id)
            VALUES (1, 'After upgrade', 1, 1) RETURNING number
        """).fetchone()[0]
        assert next_number == "API-4"


def test_missing_storage_migration_prevents_startup(empty_database_url, app_factory):
    apply_scripts(empty_database_url, ["01.sql", "02_task_numbers.sql"])
    with pytest.raises(SQLAlchemyError):
        with TestClient(app_factory(empty_database_url)):
            pytest.fail("Application started with an incomplete schema")
