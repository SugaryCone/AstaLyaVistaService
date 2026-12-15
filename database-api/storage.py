"""Storage interface and its process-local implementation."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import date
from threading import RLock
from typing import Protocol
from uuid import uuid4

from models import (
    Employee, EmployeeCreate, EmployeeRead, EmployeeUpdate, Project, ProjectCreate, ProjectUpdate,
    Stage, TaskCreate, TaskRecord, TaskStatus,
)


class TelegramIdInUse(Exception):
    """The requested Telegram account already belongs to an employee."""


class ProjectCodeInUse(Exception):
    """The requested code already belongs to a project."""


class TaskRepository(Protocol):
    storage_kind: str

    def transaction(self) -> AbstractContextManager[None]: ...

    def check_health(self) -> None: ...

    def close(self) -> None: ...

    def list_projects(self) -> list[Project]: ...

    def list_stages(self) -> list[Stage]: ...

    def create_project(self, payload: ProjectCreate) -> Project: ...

    def update_project(self, project_id: str, payload: ProjectUpdate) -> Project | None: ...

    def list_employees(self) -> list[Employee]: ...

    def get_employee(self, employee_id: str) -> EmployeeRead | None: ...

    def create_employee(self, payload: EmployeeCreate) -> EmployeeRead: ...

    def get_employee_by_telegram_id(self, telegram_user_id: int) -> EmployeeRead | None: ...

    def update_employee(self, employee_id: str, payload: EmployeeUpdate) -> EmployeeRead | None: ...

    def list_tasks(
        self, *, assignee_id: str | None = None, project_id: str | None = None,
        stage_id: str | None = None,
        status: TaskStatus | None = None, overdue: bool | None = None, open_only: bool = False,
        today: date | None = None,
    ) -> list[TaskRecord]: ...

    def get_task(self, task_id: str, *, for_update: bool = False) -> TaskRecord | None: ...

    def create_task(self, payload: TaskCreate) -> TaskRecord: ...

    def save_task(self, task: TaskRecord) -> TaskRecord: ...

    def delete_task(self, task_id: str) -> bool: ...


class MemoryTaskRepository:
    storage_kind = "memory"

    def __init__(
        self, projects: list[Project], employees: list[EmployeeRead], tasks: list[TaskRecord], stages: list[Stage]
    ) -> None:
        self._lock = RLock()
        self._projects = {project.id: project.model_copy(deep=True) for project in projects}
        self._stages = {stage.id: stage.model_copy() for stage in stages}
        self._employees = {e.id: e.model_copy(deep=True) for e in employees}
        self._tasks = {task.id: task.model_copy(deep=True) for task in tasks}
        self._counters = {project.id: 0 for project in projects}
        for task in tasks:
            sequence = int(task.number.rsplit("-", 1)[1])
            self._counters[task.project_id] = max(self._counters[task.project_id], sequence)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            yield

    def check_health(self) -> None:
        pass

    def close(self) -> None:
        pass

    def list_projects(self) -> list[Project]:
        return [project.model_copy(deep=True) for project in self._projects.values()]

    def list_stages(self) -> list[Stage]:
        return [stage.model_copy() for stage in self._stages.values()]

    def create_project(self, payload: ProjectCreate) -> Project:
        if any(project.code == payload.code for project in self._projects.values()):
            raise ProjectCodeInUse
        project = Project(id=str(uuid4()), **payload.model_dump())
        self._projects[project.id] = project
        self._counters[project.id] = 0
        return project.model_copy()

    def update_project(self, project_id: str, payload: ProjectUpdate) -> Project | None:
        project = self._projects.get(project_id)
        if project is None:
            return None
        if payload.name is not None:
            project.name = payload.name
        return project.model_copy()

    def list_employees(self) -> list[Employee]:
        return [
            Employee(id=e.id, name=f"{e.first_name} {e.last_name}") for e in self._employees.values()
        ]

    def get_employee_by_telegram_id(self, telegram_user_id: int) -> EmployeeRead | None:
        for employee in self._employees.values():
            if employee.telegram_user_id == telegram_user_id:
                return employee.model_copy()
        return None

    def get_employee(self, employee_id: str) -> EmployeeRead | None:
        employee = self._employees.get(employee_id)
        return employee.model_copy() if employee is not None else None

    def _ensure_telegram_id_available(self, telegram_user_id: int) -> None:
        if self.get_employee_by_telegram_id(telegram_user_id) is not None:
            raise TelegramIdInUse

    def create_employee(self, payload: EmployeeCreate) -> EmployeeRead:
        self._ensure_telegram_id_available(payload.telegram_user_id)
        employee = EmployeeRead(id=str(uuid4()), **payload.model_dump())
        self._employees[employee.id] = employee
        return employee.model_copy()

    def update_employee(self, employee_id: str, payload: EmployeeUpdate) -> EmployeeRead | None:
        employee = self._employees.get(employee_id)
        if employee is None:
            return None
        if payload.telegram_user_id is not None and employee.telegram_user_id != payload.telegram_user_id:
            self._ensure_telegram_id_available(payload.telegram_user_id)
        employee = employee.model_copy(update=payload.model_dump(exclude_unset=True))
        self._employees[employee_id] = employee
        return employee.model_copy()

    def list_tasks(
        self, *, assignee_id: str | None = None, project_id: str | None = None,
        stage_id: str | None = None,
        status: TaskStatus | None = None, overdue: bool | None = None, open_only: bool = False,
        today: date | None = None,
    ) -> list[TaskRecord]:
        today = today or date.today()
        return [
            task.model_copy(deep=True) for task in self._tasks.values()
            if (assignee_id is None or task.assignee_id == assignee_id)
            and (project_id is None or task.project_id == project_id)
            and (stage_id is None or task.stage_id == stage_id)
            and (status is None or task.status == status)
            and (not open_only or task.status != TaskStatus.CLOSED)
            and (overdue is None or overdue == (
                task.status != TaskStatus.CLOSED and task.due_date is not None and task.due_date < today
            ))
        ]

    def get_task(self, task_id: str, *, for_update: bool = False) -> TaskRecord | None:
        task = self._tasks.get(task_id)
        return task.model_copy(deep=True) if task is not None else None

    def create_task(self, payload: TaskCreate) -> TaskRecord:
        task = TaskRecord(
            **payload.model_dump(), id=str(uuid4()), number=self._next_number(payload.project_id)
        )
        return self.save_task(task)

    def save_task(self, task: TaskRecord) -> TaskRecord:
        original = self._tasks.get(task.id)
        if original is not None and original.project_id != task.project_id:
            task = task.model_copy(update={"number": self._next_number(task.project_id)})
        self._tasks[task.id] = task.model_copy(deep=True)
        return task.model_copy(deep=True)

    def delete_task(self, task_id: str) -> bool:
        if self._tasks.pop(task_id, None) is None:
            return False
        for task in self._tasks.values():
            if task_id in task.linked_task_ids:
                task.linked_task_ids.remove(task_id)
        return True

    def _next_number(self, project_id: str) -> str:
        self._counters[project_id] += 1
        return f"{self._projects[project_id].code}-{self._counters[project_id]}"
