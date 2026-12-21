from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import subprocess

import pytest

from tests.database import SCRIPTS, connect, run_migrations


pytestmark = pytest.mark.postgres


@pytest.fixture
def migrations(tmp_path):
    directory = tmp_path / "migrations"
    shutil.copytree(SCRIPTS, directory)
    return directory


@pytest.fixture
def current_versions():
    # Keep synthetic migrations after the real ones even when a new release adds SQL files.
    return sorted(int(path.stem.split("_")[0]) for path in SCRIPTS.glob("*.sql"))


@pytest.fixture
def next_version(current_versions):
    return current_versions[-1] + 1


def versions(database_url):
    with connect(database_url) as connection:
        return [row[0] for row in connection.execute(
            "SELECT version FROM public.schema_migrations ORDER BY version",
        )]


def check_names(directory):
    # This mode is used before deployment and must not require DB credentials.
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("PG", "POSTGRES_"))}
    return subprocess.run(
        ["bash", str(SCRIPTS.parent / "migrate.sh"), "--check-names", str(directory)],
        env=env, text=True, capture_output=True, timeout=10,
    )


def test_name_check_accepts_numbered_files_without_database_credentials(tmp_path):
    for name in ("01.sql", "02_description.sql", "10_more_changes.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    result = check_names(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Validated 3 migration names." in result.stdout


@pytest.mark.parametrize("name", [
    pytest.param("future.sql", id="missing-version"),
    pytest.param("04-bad.sql", id="hyphen-instead-of-underscore"),
    pytest.param("04_description.sql.sql", id="repeated-extension"),
])
def test_name_check_rejects_invalid_filenames(tmp_path, name):
    (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    result = check_names(tmp_path)
    assert result.returncode != 0
    assert "Invalid migration name:" in result.stderr
    assert name in result.stderr


@pytest.mark.parametrize("names", [
    pytest.param(("01.sql", "1.sql"), id="same-version-with-different-leading-zeros"),
    pytest.param(("02.sql", "02_other.sql"), id="same-version-with-different-descriptions"),
])
def test_name_check_rejects_duplicate_versions(tmp_path, names):
    for name in names:
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    result = check_names(tmp_path)
    assert result.returncode != 0
    assert "Duplicate migration version" in result.stderr
    assert all(name in result.stderr for name in names)


def test_invalid_filename_stops_run_before_schema_or_data_changes(empty_database_url, migrations):
    (migrations / "04-bad.sql").write_text("SELECT 1;\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "Invalid migration name:" in result.stderr
    with connect(empty_database_url) as connection:
        assert connection.execute(
            "SELECT to_regclass('public.schema_migrations'), to_regclass('public.tasks')",
        ).fetchone() == (None, None)


def test_line_endings_do_not_change_applied_checksums_or_user_data(empty_database_url, migrations):
    for migration in migrations.glob("*.sql"):
        migration.write_bytes(migration.read_bytes().replace(b"\r\n", b"\n"))
    run_migrations(empty_database_url, migrations)
    with connect(empty_database_url) as connection:
        connection.execute("UPDATE tasks SET description = 'Keep after line-ending conversion' WHERE id = 1")
        tasks = connection.execute("SELECT * FROM tasks ORDER BY id").fetchall()
        history = connection.execute("SELECT * FROM public.schema_migrations ORDER BY version").fetchall()

    for migration in migrations.glob("*.sql"):
        migration.write_bytes(migration.read_bytes().replace(b"\n", b"\r\n"))
    run_migrations(empty_database_url, migrations)
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT * FROM public.schema_migrations ORDER BY version").fetchall() == history
        assert connection.execute("SELECT * FROM tasks ORDER BY id").fetchall() == tasks


def test_initial_migrations_and_retry_preserve_user_data(empty_database_url, current_versions):
    run_migrations(empty_database_url)
    assert current_versions[:4] == [1, 2, 3, 4]
    assert versions(empty_database_url) == current_versions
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


def test_new_migration_is_discovered_and_applied_once(empty_database_url, migrations, current_versions, next_version):
    run_migrations(empty_database_url, migrations)
    (migrations / f"{next_version}_future.sql").write_text(
        "CREATE TABLE migration_example (id INTEGER PRIMARY KEY);\n"
        "INSERT INTO migration_example VALUES (1);\n", encoding="utf-8",
    )
    run_migrations(empty_database_url, migrations)
    run_migrations(empty_database_url, migrations)
    assert versions(empty_database_url) == [*current_versions, next_version]
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT * FROM migration_example").fetchall() == [(1,)]


def test_failure_rolls_back_migration_and_stops_following_files(
    empty_database_url, migrations, current_versions, next_version,
):
    failed = migrations / f"{next_version}_failure.sql"
    failed.write_text("CREATE TABLE rolled_back (id INTEGER);\nSELECT 1 / 0;\n", encoding="utf-8")
    (migrations / f"{next_version + 1}_later.sql").write_text("CREATE TABLE later (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "division by zero" in result.stderr
    assert versions(empty_database_url) == current_versions
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT to_regclass('rolled_back'), to_regclass('later')").fetchone() == (None, None)

    failed.write_text("CREATE TABLE rolled_back (id INTEGER);\n", encoding="utf-8")
    run_migrations(empty_database_url, migrations)
    assert versions(empty_database_url) == [*current_versions, next_version, next_version + 1]


def test_editing_applied_migration_fails_before_new_migration(
    empty_database_url, migrations, current_versions, next_version,
):
    run_migrations(empty_database_url, migrations)
    with (migrations / "01.sql").open("a", encoding="utf-8") as migration:
        migration.write("\nSELECT 1;\n")
    (migrations / f"{next_version}_future.sql").write_text("CREATE TABLE future (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "Applied migration was changed: 01.sql" in result.stderr
    assert versions(empty_database_url) == current_versions


def test_out_of_order_migration_is_rejected(empty_database_url, migrations, current_versions):
    run_migrations(empty_database_url, migrations)
    (migrations / "00_old.sql").write_text("CREATE TABLE unexpected (id INTEGER);\n", encoding="utf-8")
    result = run_migrations(empty_database_url, migrations, check=False)
    assert result.returncode != 0
    assert "Migration is out of order" in result.stderr
    assert versions(empty_database_url) == current_versions


def test_concurrent_runs_apply_each_migration_once(empty_database_url, migrations, current_versions, next_version):
    (migrations / f"{next_version}_concurrent.sql").write_text(
        "SELECT pg_sleep(1);\nCREATE TABLE once_only (id INTEGER PRIMARY KEY);\n"
        "INSERT INTO once_only VALUES (1);\n", encoding="utf-8",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(run_migrations, empty_database_url, migrations) for _ in range(2)]
        for run in runs:
            run.result()
    assert versions(empty_database_url) == [*current_versions, next_version]
    with connect(empty_database_url) as connection:
        assert connection.execute("SELECT * FROM once_only").fetchall() == [(1,)]
