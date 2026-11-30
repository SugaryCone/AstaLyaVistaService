import pytest

from tests.support import read_task, task_ids


def test_links_can_be_added_replaced_and_cleared(client, tasks):
    first, second = tasks.create(), tasks.create()
    owner = tasks.create(type="requirement", linked_task_ids=[first["id"]])
    assert read_task(client, owner["id"])["linked_task_ids"] == [first["id"]]
    path = f"/api/v1/tasks/{owner['id']}"
    assert client.patch(path, json={"linked_task_ids": [second["id"]]}).status_code == 200
    assert read_task(client, owner["id"])["linked_task_ids"] == [second["id"]]
    assert client.patch(path, json={"linked_task_ids": []}).status_code == 200
    assert read_task(client, owner["id"])["linked_task_ids"] == []


@pytest.mark.parametrize("operation", ["create", "patch"])
def test_duplicate_links_are_rejected_without_writes(client, tasks, operation):
    linked = tasks.create()
    links = [linked["id"], linked["id"]]
    if operation == "create":
        before = task_ids(client)
        response = client.post("/api/v1/tasks", json=tasks.payload(linked_task_ids=links))
        assert response.status_code == 422
        assert task_ids(client) == before
    else:
        owner = tasks.create()
        response = client.patch(f"/api/v1/tasks/{owner['id']}", json={"linked_task_ids": links})
        assert response.status_code == 422
        assert read_task(client, owner["id"]) == owner


def test_task_cannot_link_to_itself(client, tasks):
    owner = tasks.create()
    response = client.patch(f"/api/v1/tasks/{owner['id']}", json={"linked_task_ids": [owner["id"]]})
    assert response.status_code == 422
    assert read_task(client, owner["id"]) == owner


def test_delete_removes_only_links_to_deleted_task(client, tasks):
    removed, survivor = tasks.create(), tasks.create()
    owner = tasks.create(linked_task_ids=[removed["id"], survivor["id"]])
    another = tasks.create(linked_task_ids=[removed["id"]])
    assert client.delete(f"/api/v1/tasks/{removed['id']}").status_code == 204
    assert read_task(client, owner["id"])["linked_task_ids"] == [survivor["id"]]
    assert read_task(client, another["id"])["linked_task_ids"] == []
    assert client.get(f"/api/v1/tasks/{survivor['id']}").status_code == 200
