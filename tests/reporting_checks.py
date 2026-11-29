"""Run explicitly: pytest tests/reporting_checks.py. Not part of the application test count."""

from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace

from fastapi import FastAPI
import httpx2
import pytest

from tests.recording import CURRENT, BODY_LIMIT, Recorder, RecordingHTTPClient, RecordingTestClient, body_data, register_app
from tests.reporting import CaseReport
from tests.scenarios import describe_case


def test_http_observer_preserves_request_and_response():
    recorder = Recorder()
    token = CURRENT.set(recorder)
    try:
        transport = httpx2.MockTransport(lambda request: httpx2.Response(422, json={"detail": "Неверные данные"}))
        with RecordingHTTPClient(transport=transport, base_url="http://test") as client:
            response = client.post("/tasks?status=unknown", json={"spent_minutes": -1})
        assert response.status_code == 422
        assert response.json() == {"detail": "Неверные данные"}
        event = recorder.snapshot()[0]
        assert event["request"] == {"spent_minutes": -1}
        assert event["response"] == response.json()
        assert event["status"] == 422
        assert event["query"] == [["status", "unknown"]]
    finally:
        CURRENT.reset(token)


def test_transport_failure_is_recorded_and_original_exception_is_propagated():
    recorder = Recorder()
    token = CURRENT.set(recorder)
    failure = httpx2.ConnectError("Unavailable test server")

    def fail(request):
        raise failure

    try:
        with RecordingHTTPClient(transport=httpx2.MockTransport(fail), base_url="http://test") as client:
            with pytest.raises(httpx2.ConnectError) as caught:
                client.get("/health")
        assert caught.value is failure
        assert "ConnectError" in recorder.events[0]["error"]
        assert "status" not in recorder.events[0]
    finally:
        CURRENT.reset(token)


def test_threaded_clients_record_in_their_registered_case():
    recorder = Recorder()
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    register_app(app, recorder)

    def call(_):
        with RecordingTestClient(app) as client:
            return client.get("/health").json()

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert list(executor.map(call, range(2))) == [{"status": "ok"}] * 2
    assert len([event for event in recorder.snapshot() if event["kind"] == "http"]) == 2


def test_large_payload_is_explicitly_marked_as_a_preview():
    result = body_data("x" * (BODY_LIMIT + 1))
    assert result["_truncated"] is True
    assert result["_total_characters"] == BODY_LIMIT + 1
    assert len(result["_preview"]) == BODY_LIMIT


def test_case_names_distinguish_values_types_and_status_transitions():
    names = [describe_case("test_invalid_create_does_not_create_task", {"field": "spent_minutes", "value": value})["title"]
             for value in [None, -1, "15", True, 1.5]]
    assert len(set(names)) == len(names)
    first = describe_case("test_all_status_transitions_are_allowed", {"initial": "closed", "target": "registered"})
    second = describe_case("test_all_status_transitions_are_allowed", {"initial": "registered", "target": "closed"})
    assert first["title"] != second["title"]


def test_html_embeds_data_safely_and_preserves_failure_and_pending_status(tmp_path):
    options = {"--case-report": "report.html", "--postgres": False, "--smoke-url": None}
    config = SimpleNamespace(rootpath=tmp_path, getoption=options.get)
    report = CaseReport(config)
    dangerous = '</script><script>alert("unsafe")</script>'
    report.data["cases"] = [{"title": dangerous, "status": "failed"}, {"title": "Not run", "status": "pending"}]
    report.write()
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert dangerous not in html
    payload = html.split('<script type="application/json" id="case-data">', 1)[1].split('</script>', 1)[0]
    decoded = json.loads(payload)
    assert decoded["cases"][0] == {"title": dangerous, "status": "failed"}
    assert decoded["cases"][1]["status"] == "pending"


def test_temporary_windows_reader_lock_does_not_lose_the_report(tmp_path, monkeypatch):
    options = {"--case-report": "report.html", "--postgres": False, "--smoke-url": None}
    report = CaseReport(SimpleNamespace(rootpath=tmp_path, getoption=options.get))
    from pathlib import Path
    original = Path.replace
    attempts = []

    def briefly_locked(path, target):
        attempts.append(target)
        if len(attempts) == 1:
            raise PermissionError("temporary reader lock")
        return original(path, target)

    monkeypatch.setattr(Path, 'replace', briefly_locked)
    report.write(final=True)
    assert report.error is None
    assert (tmp_path / 'report.html').is_file()
