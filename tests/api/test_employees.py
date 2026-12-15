"""Employee HTTP contract: registration, partial updates, Telegram lookup and validation."""

import pytest

from tests.support import read_task


def employee_payload(**changes):
    return {
        "first_name": "Ирина", "last_name": "Соколова", "telegram_user_id": 9100000001,
        **changes,
    }


def create_employee(client, **changes):
    payload = employee_payload(**changes)
    response = client.post("/api/v1/employees", json=payload)
    assert response.status_code == 201, response.text
    employee = response.json()
    assert isinstance(employee["id"], str) and employee["id"]
    assert employee == {"id": employee["id"], **payload}
    return employee


def lookup_employee(client, telegram_user_id):
    response = client.get(f"/api/v1/employees/by-telegram/{telegram_user_id}")
    assert response.status_code == 200, response.text
    return response.json()


def employee_list(client):
    response = client.get("/api/v1/employees")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len({row["id"] for row in rows}) == len(rows)
    return {row["id"]: row for row in rows}


def test_registered_employee_can_be_found_listed_and_assigned_to_task(client, tasks):
    before = employee_list(client)
    employee = create_employee(client)
    assert employee["id"] not in before
    response = client.get(f"/api/v1/employees/{employee['id']}")
    assert response.status_code == 200, response.text
    assert response.json() == employee
    assert lookup_employee(client, employee["telegram_user_id"]) == employee
    assert employee_list(client) == {
        **before, employee["id"]: {"id": employee["id"], "name": "Ирина Соколова"},
    }
    task = tasks.create(assignee_id=employee["id"])
    assert read_task(client, task["id"])["assignee_id"] == employee["id"]


@pytest.mark.parametrize("changes", [
    pytest.param({"first_name": "Ольга"}, id="first-name-only"),
    pytest.param({"last_name": "Петрова"}, id="last-name-only"),
    pytest.param({"telegram_user_id": 9100000002}, id="telegram-only"),
    pytest.param({"first_name": "Ольга", "last_name": "Петрова", "telegram_user_id": 9100000002},
                 id="all-fields"),
])
def test_employee_patch_changes_only_supplied_fields(client, tasks, changes):
    original = create_employee(client)
    task = tasks.create(assignee_id=original["id"])
    response = client.patch(f"/api/v1/employees/{original['id']}", json=changes)
    assert response.status_code == 200, response.text
    expected = {**original, **changes}
    assert response.json() == expected
    assert lookup_employee(client, expected["telegram_user_id"]) == expected
    assert employee_list(client)[original["id"]] == {
        "id": original["id"], "name": f"{expected['first_name']} {expected['last_name']}",
    }
    if expected["telegram_user_id"] != original["telegram_user_id"]:
        assert client.get(f"/api/v1/employees/by-telegram/{original['telegram_user_id']}").status_code == 404
    assert read_task(client, task["id"]) == task


def test_employee_can_keep_own_telegram_id_while_changing_name(client):
    original = create_employee(client)
    response = client.patch(f"/api/v1/employees/{original['id']}", json={
        "first_name": "Ольга", "telegram_user_id": original["telegram_user_id"],
    })
    assert response.status_code == 200, response.text
    expected = {**original, "first_name": "Ольга"}
    assert response.json() == expected
    assert lookup_employee(client, original["telegram_user_id"]) == expected


def test_duplicate_telegram_registration_does_not_create_or_modify_employees(client):
    original = create_employee(client)
    before = employee_list(client)
    response = client.post("/api/v1/employees", json=employee_payload(first_name="Другой"))
    assert response.status_code == 409, response.text
    assert "detail" in response.json()
    assert employee_list(client) == before
    assert lookup_employee(client, original["telegram_user_id"]) == original


def test_telegram_conflict_rolls_back_every_field_and_keeps_both_accounts(client, tasks):
    original = create_employee(client)
    other = create_employee(client, first_name="Пётр", last_name="Иванов", telegram_user_id=9100000002)
    task = tasks.create(assignee_id=original["id"])
    before = employee_list(client)
    response = client.patch(f"/api/v1/employees/{original['id']}", json={
        "first_name": "Не сохранять", "last_name": "Не сохранять", "telegram_user_id": other["telegram_user_id"],
    })
    assert response.status_code == 409, response.text
    assert employee_list(client) == before
    assert lookup_employee(client, original["telegram_user_id"]) == original
    assert lookup_employee(client, other["telegram_user_id"]) == other
    assert read_task(client, task["id"]) == task


@pytest.mark.parametrize("missing", ["first_name", "last_name", "telegram_user_id"])
def test_registration_requires_each_mandatory_field(client, missing):
    before = employee_list(client)
    payload = employee_payload()
    del payload[missing]
    response = client.post("/api/v1/employees", json=payload)
    assert response.status_code == 422, response.text
    assert any(error["loc"][-1] == missing for error in response.json()["detail"])
    assert employee_list(client) == before


INVALID_CHANGES = [
    pytest.param({"first_name": ""}, id="empty-first-name"),
    pytest.param({"last_name": "   "}, id="blank-last-name"),
    pytest.param({"first_name": None}, id="null-first-name"),
    pytest.param({"last_name": None}, id="null-last-name"),
    pytest.param({"telegram_user_id": None}, id="null-telegram"),
    pytest.param({"first_name": 12}, id="numeric-first-name"),
    pytest.param({"last_name": "A\x00B"}, id="nul-in-last-name"),
    pytest.param({"first_name": "И" * 256}, id="first-name-over-255"),
    pytest.param({"last_name": "С" * 256}, id="last-name-over-255"),
    pytest.param({"telegram_user_id": 0}, id="zero-telegram"),
    pytest.param({"telegram_user_id": -1}, id="negative-telegram"),
    pytest.param({"telegram_user_id": True}, id="boolean-telegram"),
    pytest.param({"telegram_user_id": "9100000001"}, id="string-telegram"),
    pytest.param({"telegram_user_id": 12.5}, id="fractional-telegram"),
    pytest.param({"telegram_user_id": 2**63}, id="telegram-over-bigint"),
    pytest.param({"unexpected": "value"}, id="unknown-field"),
    pytest.param({"id": "client-assigned"}, id="client-assigned-id"),
]


@pytest.mark.parametrize("changes", INVALID_CHANGES)
@pytest.mark.parametrize("operation", ["create", "patch"])
def test_invalid_employee_request_preserves_stored_data(client, operation, changes):
    original = create_employee(client) if operation == "patch" else None
    before = employee_list(client)
    if operation == "create":
        response = client.post("/api/v1/employees", json=employee_payload(**changes))
    else:
        response = client.patch(f"/api/v1/employees/{original['id']}", json=changes)
    assert response.status_code == 422, response.text
    assert "detail" in response.json()
    assert employee_list(client) == before
    if original:
        assert lookup_employee(client, original["telegram_user_id"]) == original
    else:
        assert client.get("/api/v1/employees/by-telegram/9100000001").status_code == 404


def test_empty_employee_patch_is_rejected_without_changes(client):
    original = create_employee(client)
    before = employee_list(client)
    response = client.patch(f"/api/v1/employees/{original['id']}", json={})
    assert response.status_code == 422, response.text
    assert employee_list(client) == before
    assert lookup_employee(client, original["telegram_user_id"]) == original


@pytest.mark.parametrize("telegram_user_id,name_length", [
    pytest.param(1, 1, id="minimum-values"),
    pytest.param(2**63 - 1, 255, id="maximum-values"),
])
def test_employee_field_boundaries_are_accepted_by_create_and_patch(client, telegram_user_id, name_length):
    boundary = employee_payload(
        first_name="И" * name_length, last_name="С" * name_length, telegram_user_id=telegram_user_id,
    )
    employee = create_employee(client, **boundary)
    assert lookup_employee(client, telegram_user_id) == employee
    # Each endpoint accepts both Telegram bounds; PATCH must actually replace the account.
    replacement_id = 2**63 - 1 if telegram_user_id == 1 else 1
    response = client.patch(f"/api/v1/employees/{employee['id']}", json={
        "last_name": "П" * name_length, "telegram_user_id": replacement_id,
    })
    assert response.status_code == 200, response.text
    expected = {**employee, "last_name": "П" * name_length, "telegram_user_id": replacement_id}
    assert response.json() == expected
    assert lookup_employee(client, replacement_id) == expected
    assert client.get(f"/api/v1/employees/by-telegram/{telegram_user_id}").status_code == 404


def test_employee_names_are_trimmed_on_registration_and_update(client):
    response = client.post("/api/v1/employees", json=employee_payload(first_name="  Ирина ", last_name=" Соколова  "))
    assert response.status_code == 201, response.text
    employee = response.json()
    assert employee == {"id": employee["id"], **employee_payload()}
    response = client.patch(f"/api/v1/employees/{employee['id']}", json={"first_name": " Ольга "})
    assert response.status_code == 200, response.text
    assert lookup_employee(client, employee["telegram_user_id"]) == {**employee, "first_name": "Ольга"}


def test_missing_employee_update_and_lookup_return_404_without_writes(client):
    before = employee_list(client)
    response = client.get("/api/v1/employees/9223372036854775807")
    assert response.status_code == 404, response.text
    assert response.json() == {"detail": "Сотрудник не найден"}
    response = client.patch("/api/v1/employees/9223372036854775807", json={"first_name": "Ольга"})
    assert response.status_code == 404, response.text
    response = client.get("/api/v1/employees/by-telegram/9100000999")
    assert response.status_code == 404, response.text
    assert employee_list(client) == before


@pytest.mark.parametrize("telegram_user_id", [
    pytest.param("0", id="zero"), pytest.param("-1", id="negative"),
    pytest.param(str(2**63), id="over-bigint"), pytest.param("abc", id="not-integer"),
    pytest.param("1.5", id="fractional"),
])
def test_invalid_telegram_lookup_returns_422(client, telegram_user_id):
    response = client.get(f"/api/v1/employees/by-telegram/{telegram_user_id}")
    assert response.status_code == 422, response.text
