"""Observe real test operations without changing requests, responses or assertions."""

from contextvars import ContextVar
from datetime import date, datetime
import json
from threading import RLock
from time import perf_counter
from weakref import WeakKeyDictionary

import httpx2
import psycopg
from fastapi.testclient import TestClient


CURRENT = ContextVar("test_operation_recorder", default=None)
APPS = WeakKeyDictionary()
APP_LOCK = RLock()
BODY_LIMIT = 24000


def plain(value):
    if isinstance(value, dict):
        return {str(key): "[скрыто]" if str(key).lower() in {
            "password", "authorization", "cookie", "token", "access_token", "refresh_token",
        } else plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def body_data(content):
    if content is None or content == b"" or content == "":
        return None
    text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else str(content)
    if len(text) > BODY_LIMIT:
        return {"_preview": text[:BODY_LIMIT], "_truncated": True, "_total_characters": len(text)}
    try:
        return plain(json.loads(text))
    except (ValueError, TypeError):
        return text


class Recorder:
    def __init__(self):
        self.events = []
        self.phase = "prepare"
        self.started = perf_counter()
        self.lock = RLock()

    def add(self, kind, started=None, **data):
        now = perf_counter()
        with self.lock:
            event = {
                "kind": kind, "phase": self.phase,
                "at_ms": round(((started if started is not None else now) - self.started) * 1000, 2),
                "duration_ms": round((now - started) * 1000, 2) if started is not None else 0,
                **plain(data),
            }
            self.events.append(event)
            return event

    def snapshot(self):
        with self.lock:
            return plain(sorted(self.events, key=lambda event: event["at_ms"]))


def register_app(app, recorder):
    with APP_LOCK:
        APPS[app] = recorder


class HTTPTraceMixin:
    def request(self, method, url, *args, **kwargs):
        started = perf_counter()
        recorder = self._case_recorder
        try:
            response = super().request(method, url, *args, **kwargs)
        except Exception as error:
            if recorder:
                recorder.add("http", started, method=method.upper(), path=str(url),
                             request=plain(kwargs.get("json", kwargs.get("content"))),
                             error=f"{type(error).__name__}: {error}")
            raise
        if recorder:
            recorder.add("http", started,
                         method=response.request.method, path=response.request.url.path,
                         query=list(response.request.url.params.multi_items()),
                         request=body_data(response.request.content),
                         status=response.status_code, response=body_data(response.content))
        return response


class RecordingTestClient(HTTPTraceMixin, TestClient):
    def __init__(self, app, *args, **kwargs):
        with APP_LOCK:
            self._case_recorder = APPS.get(app) or CURRENT.get()
        super().__init__(app, *args, **kwargs)

    def __enter__(self):
        started = perf_counter()
        try:
            result = super().__enter__()
        except Exception as error:
            if self._case_recorder:
                self._case_recorder.add("lifecycle", started, title="Запуск приложения",
                                        error=f"{type(error).__name__}: {error}")
            raise
        if self._case_recorder:
            self._case_recorder.add("lifecycle", started, title="Запуск приложения", result="Приложение запущено")
        return result


class RecordingHTTPClient(HTTPTraceMixin, httpx2.Client):
    def __init__(self, *args, **kwargs):
        self._case_recorder = CURRENT.get()
        super().__init__(*args, **kwargs)


class RecordingCursor(psycopg.Cursor):
    def execute(self, query, params=None, **kwargs):
        recorder = CURRENT.get()
        # Administrative cloning/cleanup is fixture infrastructure, not the checked operation.
        if self.connection.info.dbname == "astalavista_test_admin":
            recorder = None
        started = perf_counter()
        self._case_event = None
        query_text = query.as_string(self.connection) if hasattr(query, "as_string") else str(query)
        try:
            result = super().execute(query, params, **kwargs)
        except Exception as error:
            if recorder:
                recorder.add("sql", started, query=query_text, parameters=plain(params),
                             error=f"{type(error).__name__}: {error}")
            raise
        if recorder:
            self._case_event = recorder.add("sql", started, query=query_text, parameters=plain(params),
                                            affected_rows=self.rowcount)
        return result

    def fetchone(self):
        result = super().fetchone()
        if self._case_event is not None:
            self._case_event["rows"] = plain(result)
        return result

    def fetchall(self):
        result = super().fetchall()
        if self._case_event is not None:
            self._case_event["rows"] = plain(result)
        return result
