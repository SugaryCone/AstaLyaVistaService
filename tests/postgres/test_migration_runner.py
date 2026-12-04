from concurrent.futures import ThreadPoolExecutor
import shutil

import pytest

from tests.database import SCRIPTS, connect, run_migrations


pytestmark = pytest.mark.postgres


@pytest.fixture
def migrations(tmp_path):
    directory = tmp_path / "migrations"
    shutil.copytree(SCRIPTS, directory)
    return directory


def versions(database_url):
    with connect(database_url) as connection:
        return [row[0] for row in connection.execute(
            "SELECT version FROM public.schema_migrations ORDER BY version",
        )]


def test_initial_migrations_and_retry_preserve_user_data(empty_database_url):
    run_migrations(empty_database_url)
    assert versions(empty_database_url) == [1, 2, 3]
    with connect(empty_database_url) as connection:
        connection.execute("UPDATE tasks SET description = 'Edited after deployment' WHERE id = 1")
        connection.execute("DELETE FROM tasks WHERE id = 2")
        history = connection.execute("SELECT * FROM public.schema_migrations ORDER BY version").fetchall()

    result = run_migrations(empty_database_url)
    assert "Already applied: 01.sql" in result.stdout
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 6
        assert connection.execute("SELECT description FROM tasks WHERE id = 1").fetchone()[0] == "Edited after deployment"
        assert connection.execute("SELECT * FROM public.schema_migrations ORDER BY version").fetchall() == history


def test_new_migration_is_discovered_and_applied_once(empty_database_url, migrations):
    run_migrations(empty_database_url, migrations)
    (migrations / "04_future.sql").write_text(
        "CREATE TABLE migration_example (id INTEGER PRIMARY KEY);\n"
        "INSERT INTO migration_example VALUES (1);\n", encoding="utf-8",
    )
    run_migrations(empty_database_url, migrations)
    run_migrations(empty_database_url, migrations)
    assert versions(empty_database_url) == [1, 2, 3, 4]
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT * FROM migration_example").fetchall() == [(1,)]


def test_failure_rolls_back_migration_and_stops_following_files(empty_database_url, migrations):
    failed = migrations / "04_failure.sql"
    failed.write_text("CREATE TABLE rolled_back (id INTEGER);\nSELECT 1 / 0;\n", encoding="utf-8")
    (migrations / "05_later.sql").write_text("CREATE TABLE later (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "division by zero" in result.stderr
    assert versions(empty_database_url) == [1, 2, 3]
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT to_regclass('rolled_back'), to_regclass('later')").fetchone() == (None, None)

    failed.write_text("CREATE TABLE rolled_back (id INTEGER);\n", encoding="utf-8")
    run_migrations(empty_database_url, migrations)
    assert versions(empty_database_url) == [1, 2, 3, 4, 5]


def test_editing_applied_migration_fails_before_new_migration(empty_database_url, migrations):
    run_migrations(empty_database_url, migrations)
    with (migrations / "01.sql").open("a", encoding="utf-8") as migration:
        migration.write("\nSELECT 1;\n")
    (migrations / "04_future.sql").write_text("CREATE TABLE future (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "Applied migration was changed: 01.sql" in result.stderr
    assert versions(empty_database_url) == [1, 2, 3]


def test_out_of_order_migration_is_rejected(empty_database_url, migrations):
    run_migrations(empty_database_url, migrations)
    (migrations / "00_old.sql").write_text("CREATE TABLE unexpected (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "Migration is out of order" in result.stderr
    assert versions(empty_database_url) == [1, 2, 3]


def test_concurrent_runs_apply_each_migration_once(empty_database_url, migrations):
    (migrations / "04_concurrent.sql").write_text(
        "SELECT pg_sleep(1);\nCREATE TABLE once_only (id INTEGER PRIMARY KEY);\n"
        "INSERT INTO once_only VALUES (1);\n", encoding="utf-8",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(run_migrations, empty_database_url, migrations) for _ in range(2)]
        for run in runs:
            run.result()
    assert versions(empty_database_url) == [1, 2, 3, 4]
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT * FROM once_only").fetchall() == [(1,)]
