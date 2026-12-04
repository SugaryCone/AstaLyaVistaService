"""HTTP setup helpers; expected business results belong in the tests."""

from dataclasses import dataclass
from datetime import date


@dataclass
class Clock:
    value: date = date(2030, 2, 10)

    def __call__(self):
        return self.value


class TaskFactory:
    def __init__(self, client):
        self.client = client
        projects = client.get("/api/v1/projects")
        employees = client.get("/api/v1/employees")
        assert projects.status_code == employees.status_code == 200
        self.projects = projects.json()
        self.employees = employees.json()
        assert len(self.projects) >= 2 and len(self.employees) >= 2
        self.created = 0

    def payload(self, **changes):
        payload = {
            "type": "task",
            "project_id": self.projects[0]["id"],
            "description": "Тестовая задача",
        }
        payload.update(changes)
        return payload

    def create(self, **changes):
        self.created += 1
        payload = self.payload(description=f"Тестовая задача {self.created}")
        payload.update(changes)
        response = self.client.post("/api/v1/tasks", json=payload)
        assert response.status_code == 201, response.text
        return response.json()


def read_task(client, task_id):
    response = client.get(f"/api/v1/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()


def task_ids(client, **params):
    response = client.get("/api/v1/tasks", params=params)
    assert response.status_code == 200, response.text
    ids = [task["id"] for task in response.json()]
    assert len(ids) == len(set(ids)), "The list contains duplicate tasks"
    return set(ids)


def sequence(task):
    return int(task["number"].rsplit("-", 1)[1])
