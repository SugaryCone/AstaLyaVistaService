import os
from contextlib import contextmanager

import pytest
from tests.recording import CURRENT, RecordingTestClient as TestClient, register_app

from tests.database import DatabaseFactory
from tests.support import Clock, TaskFactory

pytest_plugins = ["tests.reporting"]


def pytest_addoption(parser):
    parser.addoption("--postgres", action="store_true", help="Also run against isolated PostgreSQL databases")
    parser.addoption("--smoke-url", help="Run HTTP smoke tests against a disposable running API")


def pytest_generate_tests(metafunc):
    if "backend" in metafunc.fixturenames:
        backends = ["memory"]
        if metafunc.config.getoption("--postgres"):
            backends.append(pytest.param("postgresql", marks=pytest.mark.postgres))
        metafunc.parametrize("backend", backends)


def pytest_collection_modifyitems(config, items):
    selected, deselected = [], []
    for item in items:
        disabled = (
            item.get_closest_marker("postgres") and not config.getoption("--postgres")
        ) or (
            item.get_closest_marker("smoke") and not config.getoption("--smoke-url")
        )
        (deselected if disabled else selected).append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


def pytest_report_header(config):
    return "API: memory; PostgreSQL: {}; live HTTP: {}".format(
        "enabled" if config.getoption("--postgres") else "not selected (use --postgres)",
        "enabled" if config.getoption("--smoke-url") else "not selected (use --smoke-url)",
    )


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    # main.py creates a module-level app. Configure the environment before importing it.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_TIMEZONE", "Europe/Moscow")


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(scope="session")
def database_factory():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.fail("--postgres requires TEST_DATABASE_URL; see docs/testing.md", pytrace=False)
    try:
        factory = DatabaseFactory(url)
    except ValueError as error:
        pytest.fail(str(error), pytrace=False)
    try:
        yield factory
    finally:
        factory.close()


@pytest.fixture
def database_url(database_factory):
    with database_factory.database() as url:
        yield url


@pytest.fixture
def empty_database_url(database_factory):
    with database_factory.database(initialized=False) as url:
        yield url


@pytest.fixture
def app_factory(isolated_environment, clock):
    from main import create_app
    recorder = CURRENT.get()

    def build(database_url=""):
        app = create_app(today=clock, database_url=database_url)
        register_app(app, recorder)
        return app

    return build


@contextmanager
def clean_client(app):
    with TestClient(app) as client:
        response = client.get("/api/v1/tasks")
        assert response.status_code == 200, response.text
        for task in response.json():
            deletion = client.delete(f"/api/v1/tasks/{task['id']}")
            assert deletion.status_code == 204, deletion.text
        yield client


@pytest.fixture
def client(backend, app_factory, request):
    url = request.getfixturevalue("database_url") if backend == "postgresql" else ""
    with clean_client(app_factory(url)) as client:
        yield client


@pytest.fixture
def tasks(client):
    return TaskFactory(client)


@pytest.fixture
def postgres_client(database_url, app_factory):
    with clean_client(app_factory(database_url)) as client:
        yield client


@pytest.fixture
def postgres_tasks(postgres_client):
    return TaskFactory(postgres_client)
