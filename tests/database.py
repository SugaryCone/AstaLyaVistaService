"""Disposable databases only; no truncation or rollback tricks in application sessions."""

import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


SCRIPTS = Path(__file__).resolve().parents[1] / "database" / "init"


def run_migrations(database_url, directory=SCRIPTS, *, check=True):
    url = make_url(database_url)
    env = {
        **os.environ,
        "PGHOST": url.host,
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username,
        "PGPASSWORD": url.password,
        "PGDATABASE": url.database,
    }
    return subprocess.run(
        ["bash", str(SCRIPTS.parent / "migrate.sh"), str(directory)],
        env=env, text=True, capture_output=True, check=check, timeout=60,
    )


def apply_scripts(database_url, names):
    dsn = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for name in names:
            with connection.transaction():
                connection.execute((SCRIPTS / name).read_text(encoding="utf-8"), prepare=False)


def connect(database_url, **kwargs):
    dsn = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    return psycopg.connect(dsn, **kwargs)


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
            run_migrations(self.url_for(self.template))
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
                yield
            finally:
                connection.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true").format(sql.Identifier(name)))

    def close(self):
        for name in list(self.owned):
            self._drop(name)
