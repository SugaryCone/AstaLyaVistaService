from tests.support import read_task, task_ids


def groups(client, **params):
    response = client.get("/api/v1/tasks/grouped-by-stage", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_stage_dictionary_has_unique_ordered_ids_and_initial_stages(stages):
    ids = [stage["id"] for stage in stages]
    assert all(isinstance(value, str) and value.isdecimal() for value in ids)
    assert ids == sorted(set(ids), key=int)
    assert [stage["name"] for stage in stages] == [
        "Analysis", "Design", "Development", "Testing", "Deployment",
    ]


def test_groups_preserve_full_cards_across_projects_and_put_unstaged_last(client, tasks, stages):
    assert groups(client) == []
    first, last = stages[0], stages[-1]
    unstaged = tasks.create(stage_id=None)
    later = tasks.create(stage_id=last["id"], status="closed")
    local = tasks.create(stage_id=first["id"], linked_task_ids=[later["id"]], spent_minutes=15)
    other = tasks.create(stage_id=first["id"], project_id=tasks.projects[1]["id"])

    result = groups(client)
    assert [(group["stage_id"], group["stage_name"]) for group in result] == [
        (first["id"], first["name"]), (last["id"], last["name"]), (None, "No stage"),
    ]
    # Group order is documented. Task order within a group is not.
    assert sorted(result[0]["tasks"], key=lambda row: row["id"]) == sorted(
        [local, other], key=lambda row: row["id"],
    )
    assert result[1]["tasks"] == [later]
    assert result[2]["tasks"] == [unstaged]
    assert groups(client, project_id=other["project_id"]) == [
        {"stage_id": first["id"], "stage_name": first["name"], "tasks": [other]},
    ]


def test_stage_can_be_assigned_preserved_replaced_and_cleared(client, tasks, stages):
    original = tasks.create()
    task_id = original["id"]
    first, second = stages[:2]
    expected = original.copy()
    for patch, stage in [
        ({"stage_id": first["id"]}, first),
        ({"description": "Сохранить этап"}, first),
        ({"stage_id": second["id"]}, second),
        ({"stage_id": None}, {"id": None, "name": "No stage"}),
    ]:
        response = client.patch(f"/api/v1/tasks/{task_id}", json=patch)
        assert response.status_code == 200, response.text
        expected.update(patch)
        assert response.json() == expected
        assert read_task(client, task_id) == expected
        assert groups(client) == [
            {"stage_id": stage["id"], "stage_name": stage["name"], "tasks": [expected]},
        ]
    assert task_ids(client, stage_id=second["id"]) == set()
