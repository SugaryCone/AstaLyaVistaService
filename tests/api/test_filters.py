from datetime import date

import pytest

from tests.support import read_task, task_ids


# Explicit expectations from the assignment: deadline is inclusive; closed is never overdue.
@pytest.mark.parametrize("status,is_open", [
    ("registered", True), ("in_progress", True), ("in_review", True),
    ("rework", True), ("closed", False),
])
@pytest.mark.parametrize("due_date,open_overdue", [
    ("2030-02-09", True), ("2030-02-10", False), ("2030-02-11", False), (None, False),
])
def test_open_and_overdue_flags(client, tasks, status, is_open, due_date, open_overdue):
    task = tasks.create(status=status, due_date=due_date)
    expected_overdue = open_overdue if is_open else False
    assert task["is_open"] is is_open
    assert task["is_overdue"] is expected_overdue
    assert read_task(client, task["id"]) == task


def test_deadline_flags_are_recalculated_without_restarting_app(client, tasks, clock):
    task = tasks.create(due_date="2030-02-10")
    assert task["is_overdue"] is False
    clock.value = date(2030, 2, 11)
    assert read_task(client, task["id"])["is_overdue"] is True
    assert task_ids(client, overdue=True) == {task["id"]}
    assert client.patch(f"/api/v1/tasks/{task['id']}/status", json={"status": "closed"}).status_code == 200
    assert read_task(client, task["id"])["is_overdue"] is False


@pytest.fixture
def filter_data(tasks, stages):
    p0, p1 = [row["id"] for row in tasks.projects[:2]]
    e0, e1 = [row["id"] for row in tasks.employees[:2]]
    rows = [
        ("a", p0, e0, "registered", "2030-02-09"),
        ("b", p0, e0, "in_progress", "2030-02-10"),
        ("c", p0, e1, "in_review", "2030-02-11"),
        ("d", p1, e1, "closed", "2030-02-09"),
        ("e", p1, None, "rework", None),
        ("f", p1, e0, "closed", "2030-02-10"),
        ("g", p0, None, "registered", None),
    ]
    stage_id = stages[0]["id"]
    ids = {}
    for label, project, assignee, status, due in rows:
        ids[label] = tasks.create(
            project_id=project, assignee_id=assignee, status=status, due_date=due,
            stage_id=stage_id if label in "abde" else None,
        )["id"]
    return ids, {"p0": p0, "p1": p1, "e0": e0, "e1": e1, "stage": stage_id}


@pytest.mark.parametrize("params,expected", [
    ({}, "abcdefg"), ({"project_id": "$p0"}, "abcg"),
    ({"project_id": "$p1"}, "def"), ({"assignee_id": "$e0"}, "abf"),
    ({"assignee_id": "$e1"}, "cd"), ({"status": "registered"}, "ag"),
    ({"status": "closed"}, "df"), ({"overdue": True}, "a"),
    ({"overdue": False}, "bcdefg"), ({"open_only": True}, "abceg"),
    ({"open_only": False}, "abcdefg"),
    ({"open_only": True, "overdue": False}, "bceg"),
    ({"project_id": "$p1", "status": "registered"}, ""),
    ({"assignee_id": "$e0", "open_only": True}, "ab"),
    ({"project_id": "$p1", "overdue": True}, ""),
    ({"status": "closed", "open_only": True}, ""),
    ({"project_id": "9223372036854775807"}, ""),
    ({"assignee_id": "9223372036854775807"}, ""),
    ({"stage_id": "$stage"}, "abde"),
    ({"stage_id": "$stage", "project_id": "$p1"}, "de"),
    ({"stage_id": "$stage", "assignee_id": "$e0", "overdue": False}, "b"),
    ({"stage_id": "9223372036854775807"}, ""),
    ({"stage_id": "not-a-stage"}, ""),
])
def test_filters_return_exact_task_sets(client, filter_data, params, expected):
    ids, references = filter_data
    resolved = {key: references[value[1:]] if isinstance(value, str) and value.startswith("$") else value
                for key, value in params.items()}
    expected_ids = {ids[label] for label in expected}
    assert task_ids(client, **resolved) == expected_ids

    response = client.get("/api/v1/tasks/grouped-by-stage", params=resolved)
    assert response.status_code == 200, response.text
    grouped_ids = []
    for group in response.json():
        assert group["tasks"], "Filtered-out groups must be omitted"
        for task in group["tasks"]:
            assert task["stage_id"] == group["stage_id"]
            grouped_ids.append(task["id"])
    assert sorted(grouped_ids) == sorted(expected_ids)
