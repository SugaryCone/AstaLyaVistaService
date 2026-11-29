import pytest

from tests.support import read_task, sequence, task_ids


def test_health_identifies_the_actual_storage(client, backend):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "storage": backend}


@pytest.mark.parametrize("endpoint, fields", [
    ("projects", {"id", "code", "name"}),
    ("employees", {"id", "name"}),
])
def test_dictionaries_have_unique_string_ids(client, endpoint, fields):
    response = client.get(f"/api/v1/{endpoint}")
    assert response.status_code == 200
    rows = response.json()
    assert rows
    assert len({row["id"] for row in rows}) == len(rows)
    for row in rows:
        assert set(row) == fields
        assert all(isinstance(value, str) and value.strip() for value in row.values())


def test_create_minimal_task_and_read_defaults(client, tasks):
    payload = tasks.payload()
    response = client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 201
    task = response.json()
    assert isinstance(task["id"], str) and task["id"]
    assert task["number"].startswith(tasks.projects[0]["code"] + "-")
    assert sequence(task) > 0
    assert task == {
        **payload, "id": task["id"], "number": task["number"],
        "assignee_id": None, "status": "registered", "linked_task_ids": [],
        "due_date": None, "spent_minutes": 0, "is_open": True, "is_overdue": False,
    }
    assert read_task(client, task["id"]) == task
    assert task_ids(client) == {task["id"]}


@pytest.mark.parametrize("task_type", ["task", "bug", "requirement"])
def test_create_full_task(client, tasks, task_type):
    linked = tasks.create()
    values = {
        "type": task_type, "project_id": tasks.projects[1]["id"],
        "assignee_id": tasks.employees[1]["id"], "description": "Проверить все поля",
        "status": "in_progress", "linked_task_ids": [linked["id"]],
        "due_date": "2030-02-11", "spent_minutes": 125,
    }
    task = tasks.create(**values)
    assert {name: task[name] for name in values} == values
    assert task["is_open"] is True and task["is_overdue"] is False
    assert read_task(client, task["id"]) == task


@pytest.mark.parametrize("field,value", [
    ("description", "Новое описание"), ("type", "bug"),
    ("spent_minutes", 0), ("spent_minutes", 120), ("due_date", "2030-03-01"),
])
def test_patch_preserves_omitted_fields(client, tasks, field, value):
    original = tasks.create(spent_minutes=45, due_date="2030-02-11")
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={field: value})
    assert response.status_code == 200, response.text
    expected = {**original, field: value}
    assert response.json() == expected
    assert read_task(client, original["id"]) == expected


@pytest.mark.parametrize("field", ["assignee_id", "due_date"])
def test_patch_can_clear_nullable_fields(client, tasks, field):
    original = tasks.create(assignee_id=tasks.employees[0]["id"], due_date="2030-02-11")
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={field: None})
    assert response.status_code == 200
    assert read_task(client, original["id"]) == {**original, field: None}


def test_patch_can_change_assignee(client, tasks):
    original = tasks.create(assignee_id=tasks.employees[0]["id"])
    assignee = tasks.employees[1]["id"]
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={"assignee_id": assignee})
    assert response.status_code == 200
    assert read_task(client, original["id"]) == {**original, "assignee_id": assignee}


# Decision: all transitions are allowed for now, including reopening closed tasks.
@pytest.mark.parametrize("initial", ["registered", "in_progress", "in_review", "rework", "closed"])
@pytest.mark.parametrize("target", ["registered", "in_progress", "in_review", "rework", "closed"])
def test_all_status_transitions_are_allowed(client, tasks, initial, target):
    task = tasks.create(status=initial)
    response = client.patch(f"/api/v1/tasks/{task['id']}/status", json={"status": target})
    assert response.status_code == 200
    expected = {**task, "status": target, "is_open": target != "closed"}
    assert response.json() == expected
    assert read_task(client, task["id"]) == expected


def test_delete_returns_no_content_and_removes_task(client, tasks):
    task = tasks.create()
    response = client.delete(f"/api/v1/tasks/{task['id']}")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/v1/tasks/{task['id']}").status_code == 404
    assert task_ids(client) == set()
    assert client.delete(f"/api/v1/tasks/{task['id']}").status_code == 404


@pytest.mark.parametrize("method,suffix,body", [
    ("GET", "", None), ("PATCH", "", {"description": "Изменение"}),
    ("PATCH", "/status", {"status": "closed"}), ("DELETE", "", None),
])
def test_missing_task_is_not_found(client, method, suffix, body):
    response = client.request(method, "/api/v1/tasks/9223372036854775807" + suffix, json=body)
    assert response.status_code == 404
    assert isinstance(response.json()["detail"], str)


def test_project_counters_are_independent_and_numbers_are_not_reused(client, tasks):
    a1 = tasks.create()
    b1 = tasks.create(project_id=tasks.projects[1]["id"])
    assert client.delete(f"/api/v1/tasks/{a1['id']}").status_code == 204
    a2 = tasks.create()
    b2 = tasks.create(project_id=tasks.projects[1]["id"])
    assert sequence(a2) == sequence(a1) + 1
    assert sequence(b2) == sequence(b1) + 1
    assert a2["number"] != a1["number"]


def test_moving_task_preserves_id_and_assigns_destination_number(client, tasks):
    original = tasks.create()
    destination = tasks.create(project_id=tasks.projects[1]["id"])
    response = client.patch(f"/api/v1/tasks/{original['id']}", json={"project_id": destination["project_id"]})
    assert response.status_code == 200
    moved = read_task(client, original["id"])
    expected_number = f"{tasks.projects[1]['code']}-{sequence(destination) + 1}"
    assert moved == {**original, "project_id": destination["project_id"], "number": expected_number}
    assert client.patch(f"/api/v1/tasks/{moved['id']}", json={"project_id": moved["project_id"]}).json() == moved
