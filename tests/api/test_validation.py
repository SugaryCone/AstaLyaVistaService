import pytest

from tests.support import read_task, task_ids


def test_openapi_task_patch_distinguishes_omitted_and_clearable_fields(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200, response.text
    spec = response.json()
    patch = spec["paths"]["/api/v1/tasks/{task_id}"]["patch"]
    ref = patch["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    schema = spec["components"]["schemas"][ref.split("/")[-1]]
    assert not schema.get("required")
    nullable = {
        name for name, field in schema["properties"].items()
        if any(option.get("type") == "null" for option in field.get("anyOf", []))
    }
    assert nullable == {"assignee_id", "due_date", "stage_id"}
    for name, field in schema["properties"].items():
        if name not in nullable:
            assert "default" not in field or field["default"] is not None, name


@pytest.mark.parametrize("missing", ["type", "project_id", "description"])
def test_create_requires_mandatory_fields(client, tasks, missing):
    payload = tasks.payload()
    del payload[missing]
    response = client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 422
    assert any(error["loc"][-1] == missing for error in response.json()["detail"])
    assert task_ids(client) == set()


INVALID_FIELDS = [
    ("type", "unknown"), ("type", None), ("status", "unknown"), ("status", None),
    ("project_id", ""), ("project_id", None), ("project_id", 1),
    ("stage_id", ""), ("stage_id", "   "), ("stage_id", 1),
    ("assignee_id", ""), ("description", ""), ("description", "   "),
    ("description", None), ("spent_minutes", -1), ("spent_minutes", 1.5),
    ("spent_minutes", "15"), ("spent_minutes", True), ("spent_minutes", None),
    ("due_date", "2030-02-30"), ("due_date", "not-a-date"),
    ("linked_task_ids", None), ("linked_task_ids", "1"), ("linked_task_ids", [1]),
    ("id", "client-assigned"), ("number", "CUSTOM-1"), ("unexpected", "value"),
]


@pytest.mark.parametrize("field,value", INVALID_FIELDS)
def test_invalid_create_does_not_create_task(client, tasks, field, value):
    response = client.post("/api/v1/tasks", json=tasks.payload(**{field: value}))
    assert response.status_code == 422, response.text
    assert "detail" in response.json()
    assert task_ids(client) == set()


@pytest.mark.parametrize("field,value", INVALID_FIELDS)
def test_invalid_patch_leaves_task_unchanged(client, tasks, field, value):
    original = tasks.create()
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={field: value})
    assert response.status_code == 422, response.text
    assert read_task(client, original["id"]) == original


def test_empty_patch_succeeds_and_preserves_data(client, tasks):
    original = tasks.create()
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={})
    assert response.status_code == 200, response.text
    assert response.json() == original
    assert read_task(client, original["id"]) == original


@pytest.mark.parametrize("field", ["project_id", "stage_id", "assignee_id", "linked_task_ids"])
@pytest.mark.parametrize("operation", ["create", "patch"])
def test_unknown_reference_is_rejected_atomically(client, tasks, field, operation):
    missing = "9223372036854775807"
    value = [missing] if field == "linked_task_ids" else missing
    if operation == "create":
        response = client.post("/api/v1/tasks", json=tasks.payload(**{field: value}))
        assert response.status_code == 422
        assert task_ids(client) == set()
    else:
        original = tasks.create()
        response = client.patch(f"/api/v1/tasks/{original['id']}", json={
            "description": "Не должно сохраниться", field: value,
        })
        assert response.status_code == 422
        assert read_task(client, original["id"]) == original


@pytest.mark.parametrize("body", [{}, {"status": None}, {"status": "unknown"}, {"status": "closed", "extra": 1}])
def test_invalid_status_request_preserves_task(client, tasks, body):
    original = tasks.create()
    response = client.patch(f"/api/v1/tasks/{original['id']}/status", json=body)
    assert response.status_code == 422
    assert read_task(client, original["id"]) == original


@pytest.mark.parametrize("params", [
    {"status": "unknown"}, {"overdue": "unknown"}, {"open_only": "unknown"},
])
def test_invalid_filters_are_rejected(client, params):
    for path in ("/api/v1/tasks", "/api/v1/tasks/grouped-by-stage"):
        response = client.get(path, params=params)
        assert response.status_code == 422, (path, response.text)


def test_malformed_json_is_rejected_without_writes(client):
    response = client.post("/api/v1/tasks", content='{"type":', headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert task_ids(client) == set()


def test_description_whitespace_is_trimmed(client, tasks):
    task = tasks.create(description="  Описание задачи  ")
    assert read_task(client, task["id"])["description"] == "Описание задачи"
