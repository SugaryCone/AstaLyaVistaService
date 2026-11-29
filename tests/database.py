"""Disposable databases only; no truncation or rollback tricks in application sessions."""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url
from tests.recording import CURRENT, RecordingCursor


SCRIPTS = Path(__file__).resolve().parents[1] / "database" / "init"


def apply_scripts(database_url, names):
    dsn = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for name in names:
            recorder = CURRENT.get()
            try:
                connection.execute((SCRIPTS / name).read_text(encoding="utf-8"), prepare=False)
            except Exception as error:
                if recorder:
                    recorder.add("migration", title=f"Применение {name}", error=f"{type(error).__name__}: {error}")
                raise
            if recorder:
                recorder.add("migration", title=f"Применение {name}", result="SQL-скрипт выполнен")


def connect(database_url, **kwargs):
    dsn = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    return psycopg.connect(dsn, cursor_factory=RecordingCursor, **kwargs)


class DatabaseFactory:
    def __init__(self, admin_url):
        self.url = make_url(admin_url)
        if self.url.get_backend_name() != "postgresql" or self.url.database != "astalavista_test_admin":
            raise ValueError("TEST_DATABASE_URL must point to the dedicated astalavista_test_admin database")
        self.owned = set()
        self.template = None

    def _create(self, template="template0"):
        name = f"astalavista_test_{uuid4().hex}"
        with connect(self.url, autocommit=True, connect_timeout=3) as connection:
            connection.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                sql.Identifier(name), sql.Identifier(template),
            ))
        self.owned.add(name)
        return name

    def _drop(self, name):
        if name not in self.owned:
            raise ValueError("Refusing to drop a database not created by this test run")
        with connect(self.url, autocommit=True, connect_timeout=3) as connection:
            connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        self.owned.remove(name)

    def url_for(self, name):
        return self.url.set(drivername="postgresql+psycopg", database=name).render_as_string(hide_password=False)

    @contextmanager
    def database(self, *, initialized=True):
        if initialized and self.template is None:
            self.template = self._create()
            apply_scripts(self.url_for(self.template), ["01.sql", "02_task_numbers.sql", "03_api_storage.sql"])
        name = self._create(self.template if initialized else "template0")
        try:
            yield self.url_for(name)
        finally:
            self._drop(name)

    @contextmanager
    def unavailable(self, database_url):
        name = make_url(database_url).database
        if name not in self.owned or name == self.template:
            raise ValueError("Refusing to disconnect a database not owned by this test")
        with connect(self.url, autocommit=True) as connection:
            connection.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS false").format(sql.Identifier(name)))
            try:
                connection.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,))
                if CURRENT.get():
                    CURRENT.get().add("database", title="Отключение тестовой БД", result="Новые подключения запрещены, текущие закрыты")
                yield
            finally:
                connection.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true").format(sql.Identifier(name)))
                if CURRENT.get():
                    CURRENT.get().add("database", title="Восстановление тестовой БД", result="Подключения снова разрешены")

    def close(self):
        for name in list(self.owned):
            self._drop(name)
