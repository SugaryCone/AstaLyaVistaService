"""Project API contract from README and the request schemas; no repository calls."""

import pytest

from tests.support import read_task


def project_snapshot(client):
    response = client.get("/api/v1/projects")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert all(isinstance(row["id"], str) and row["id"] for row in rows)
    assert len({row["id"] for row in rows}) == len(rows)
    return {row["id"]: row for row in rows}


def create_project(client, *, code="PROJECTTEST", name="Тестовый проект"):
    payload = {"code": code, "name": name}
    response = client.post("/api/v1/projects", json=payload)
    assert response.status_code == 201, response.text
    project = response.json()
    assert isinstance(project["id"], str) and project["id"]
    assert project == {"id": project["id"], **payload}
    return project


def test_created_projects_have_distinct_ids_and_appear_in_dictionary(client):
    before = project_snapshot(client)
    first = create_project(client)
    second = create_project(client, code="PROJECTTEST2", name="Второй проект")

    assert first["id"] != second["id"]
    assert {first["id"], second["id"]}.isdisjoint(before)
    assert project_snapshot(client) == {
        **before, first["id"]: first, second["id"]: second,
    }


def test_new_project_can_be_used_for_tasks_with_its_own_numbers(client, tasks):
    project = create_project(client)
    first = tasks.create(project_id=project["id"])
    second = tasks.create(project_id=project["id"])

    assert first["number"] == "PROJECTTEST-1"
    assert second["number"] == "PROJECTTEST-2"
    assert read_task(client, first["id"]) == first
    assert read_task(client, second["id"]) == second


def test_rename_preserves_project_identity_tasks_and_number_counter(client, tasks):
    project = create_project(client)
    first = tasks.create(project_id=project["id"])
    second = tasks.create(project_id=project["id"])
    before = project_snapshot(client)

    response = client.patch(f"/api/v1/projects/{project['id']}", json={"name": "Новое название"})
    assert response.status_code == 200, response.text
    renamed = {**project, "name": "Новое название"}
    assert response.json() == renamed
    assert project_snapshot(client) == {**before, project["id"]: renamed}
    assert read_task(client, first["id"]) == first
    assert read_task(client, second["id"]) == second
    third = tasks.create(project_id=project["id"])
    assert third["number"] == "PROJECTTEST-3"


def test_duplicate_project_code_returns_conflict_without_creating_or_renaming(client):
    project = create_project(client)
    before = project_snapshot(client)
    response = client.post("/api/v1/projects", json={
        "code": project["code"], "name": "Не должно сохраниться",
    })

    assert response.status_code == 409, response.text
    assert "detail" in response.json()
    assert project_snapshot(client) == before


@pytest.mark.parametrize("field", ["code", "name"], ids=["missing-code", "missing-name"])
def test_create_requires_project_code_and_name(client, field):
    payload = {"code": "PROJECTTEST", "name": "Тестовый проект"}
    del payload[field]
    before = project_snapshot(client)
    response = client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422, response.text
    assert any(error["loc"][-1] == field for error in response.json()["detail"])
    assert project_snapshot(client) == before


@pytest.mark.parametrize("field,value", [
    pytest.param("name", "", id="name-empty"),
    pytest.param("name", "   ", id="name-whitespace-only"),
    pytest.param("name", None, id="name-null"),
    pytest.param("name", 123, id="name-number"),
    pytest.param("name", "N" * 256, id="name-over-255-characters"),
    pytest.param("name", "Bad\x00name", id="name-nul-character"),
    pytest.param("code", "", id="code-empty"),
    pytest.param("code", "   ", id="code-whitespace-only"),
    pytest.param("code", None, id="code-null"),
    pytest.param("code", 123, id="code-number"),
    pytest.param("code", "C" * 33, id="code-over-32-characters"),
    pytest.param("code", "Bad\x00code", id="code-nul-character"),
    pytest.param("id", "client-assigned", id="id-is-server-assigned"),
    pytest.param("unexpected", "value", id="unknown-field"),
])
def test_invalid_create_leaves_project_dictionary_unchanged(client, field, value):
    before = project_snapshot(client)
    payload = {"code": "PROJECTTEST", "name": "Тестовый проект", field: value}
    response = client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422, response.text
    assert "detail" in response.json()
    assert project_snapshot(client) == before


@pytest.mark.parametrize("name", ["N", "N" * 255], ids=["one-character", "255-characters"])
def test_rename_accepts_name_length_boundaries(client, name):
    project = create_project(client)
    before = project_snapshot(client)
    response = client.patch(f"/api/v1/projects/{project['id']}", json={"name": name})

    assert response.status_code == 200, response.text
    expected = {**project, "name": name}
    assert response.json() == expected
    assert project_snapshot(client) == {**before, project["id"]: expected}


@pytest.mark.parametrize("code,name", [
    pytest.param("C", "N", id="minimum-lengths"),
    pytest.param("C" * 32, "N" * 255, id="maximum-lengths"),
])
def test_create_accepts_project_text_length_boundaries(client, code, name):
    project = create_project(client, code=code, name=name)
    assert project_snapshot(client)[project["id"]] == project


def test_project_text_is_trimmed_before_storage(client):
    response = client.post("/api/v1/projects", json={"code": "  PROJECTTEST  ", "name": "  Название  "})
    assert response.status_code == 201, response.text
    project = response.json()
    assert project == {"id": project["id"], "code": "PROJECTTEST", "name": "Название"}
    assert project_snapshot(client)[project["id"]] == project

    renamed = client.patch(f"/api/v1/projects/{project['id']}", json={"name": "  Новое название  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json() == {**project, "name": "Новое название"}
    assert project_snapshot(client)[project["id"]] == renamed.json()


@pytest.mark.parametrize("changes", [
    pytest.param({"name": ""}, id="name-empty"),
    pytest.param({"name": "   "}, id="name-whitespace-only"),
    pytest.param({"name": None}, id="name-null"),
    pytest.param({"name": 123}, id="name-number"),
    pytest.param({"name": "N" * 256}, id="name-over-255-characters"),
    pytest.param({"name": "Bad\x00name"}, id="name-nul-character"),
    pytest.param({"code": "CHANGED", "name": "Не должно сохраниться"}, id="code-is-immutable"),
    pytest.param({"id": "changed", "name": "Не должно сохраниться"}, id="id-is-immutable"),
    pytest.param({"unexpected": "value", "name": "Не должно сохраниться"}, id="unknown-field"),
])
def test_invalid_rename_leaves_all_projects_unchanged(client, changes):
    project = create_project(client)
    before = project_snapshot(client)
    response = client.patch(f"/api/v1/projects/{project['id']}", json=changes)

    assert response.status_code == 422, response.text
    assert "detail" in response.json()
    assert project_snapshot(client) == before


def test_rename_missing_project_returns_not_found_without_creating_one(client):
    before = project_snapshot(client)
    response = client.patch("/api/v1/projects/9223372036854775807", json={"name": "Не должно сохраниться"})

    assert response.status_code == 404, response.text
    assert "detail" in response.json()
    assert project_snapshot(client) == before
