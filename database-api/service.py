"""Task behavior and validation, independent of HTTP and storage implementation."""

from collections import defaultdict
from collections.abc import Callable
from datetime import date

from models import (
    Employee,
    EmployeeCreate,
    EmployeeRead,
    EmployeeUpdate,
    Project,
    ProjectCreate,
    ProjectUpdate,
    Stage,
    TaskCreate,
    TaskRead,
    TaskRecord,
    TaskStageGroup,
    TaskStatus,
    TaskUpdate,
)
from storage import TaskRepository


class ServiceError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


class TaskService:
    def __init__(self, repository: TaskRepository, today: Callable[[], date]) -> None:
        self.repository = repository
        self.today = today

    def list_projects(self) -> list[Project]:
        with self.repository.transaction():
            return self.repository.list_projects()

    def list_stages(self) -> list[Stage]:
        with self.repository.transaction():
            return self.repository.list_stages()

    def create_project(self, payload: ProjectCreate) -> Project:
        with self.repository.transaction():
            return self.repository.create_project(payload)

    def update_project(self, project_id: str, payload: ProjectUpdate) -> Project:
        with self.repository.transaction():
            project = self.repository.update_project(project_id, payload)
            if project is None:
                raise ServiceError(404, "Проект не найден")
            return project

    def list_employees(self) -> list[Employee]:
        with self.repository.transaction():
            return self.repository.list_employees()

    def get_employee(self, employee_id: str) -> EmployeeRead:
        with self.repository.transaction():
            employee = self.repository.get_employee(employee_id)
            if employee is None:
                raise ServiceError(404, "Сотрудник не найден")
            return employee

    def create_employee(self, payload: EmployeeCreate) -> EmployeeRead:
        with self.repository.transaction():
            return self.repository.create_employee(payload)

    def get_employee_by_telegram_id(self, telegram_user_id: int) -> EmployeeRead:
        with self.repository.transaction():
            employee = self.repository.get_employee_by_telegram_id(telegram_user_id)
            if employee is None:
                raise ServiceError(404, "Сотрудник не найден")
            return employee

    def update_employee(self, employee_id: str, payload: EmployeeUpdate) -> EmployeeRead:
        with self.repository.transaction():
            employee = self.repository.update_employee(employee_id, payload)
            if employee is None:
                raise ServiceError(404, "Сотрудник не найден")
            return employee

    def _read(self, task: TaskRecord, today: date) -> TaskRead:
        is_open = task.status != TaskStatus.CLOSED
        return TaskRead(
            **task.model_dump(),
            is_open=is_open,
            is_overdue=is_open and task.due_date is not None and today > task.due_date,
        )

    def _get(self, task_id: str, *, for_update: bool = False) -> TaskRecord:
        task = self.repository.get_task(task_id, for_update=for_update)
        if task is None:
            raise ServiceError(404, f"Задача {task_id} не найдена")
        return task

    def _validate_references(self, task: TaskCreate, task_id: str | None = None) -> None:
        if task.project_id not in {project.id for project in self.repository.list_projects()}:
            raise ServiceError(422, f"Проект {task.project_id} не найден")
        if task.stage_id is not None and task.stage_id not in {
            stage.id for stage in self.repository.list_stages()
        }:
            raise ServiceError(422, f"Stage {task.stage_id} not found")
        if task.assignee_id is not None and task.assignee_id not in {
            employee.id for employee in self.repository.list_employees()
        }:
            raise ServiceError(422, f"Сотрудник {task.assignee_id} не найден")
        for linked_id in task.linked_task_ids:
            if linked_id == task_id:
                raise ServiceError(422, "Задача не может ссылаться на себя")
            if self.repository.get_task(linked_id) is None:
                raise ServiceError(422, f"Связанная задача {linked_id} не найдена")

    def list_tasks(
        self,
        *,
        assignee_id: str | None = None,
        project_id: str | None = None,
        stage_id: str | None = None,
        status: TaskStatus | None = None,
        overdue: bool | None = None,
        open_only: bool = False,
    ) -> list[TaskRead]:
        with self.repository.transaction():
            today = self.today()
            tasks = self.repository.list_tasks(
                today=today, assignee_id=assignee_id, project_id=project_id, stage_id=stage_id,
                status=status, overdue=overdue, open_only=open_only,
            )
            return [self._read(task, today) for task in tasks]

    def group_tasks_by_stage(
        self,
        *,
        assignee_id: str | None = None,
        project_id: str | None = None,
        stage_id: str | None = None,
        status: TaskStatus | None = None,
        overdue: bool | None = None,
        open_only: bool = False,
    ) -> list[TaskStageGroup]:
        with self.repository.transaction():
            grouped: dict[str | None, list[TaskRead]] = defaultdict(list)
            tasks = self.list_tasks(
                assignee_id=assignee_id, project_id=project_id, stage_id=stage_id,
                status=status, overdue=overdue, open_only=open_only,
            )
            for task in tasks:
                grouped[task.stage_id].append(task)
            groups = [
                TaskStageGroup(stage_id=stage.id, stage_name=stage.name, tasks=grouped[stage.id])
                for stage in self.repository.list_stages() if stage.id in grouped
            ]
            if None in grouped:
                groups.append(TaskStageGroup(stage_id=None, stage_name="No stage", tasks=grouped[None]))
            return groups

    def get_task(self, task_id: str) -> TaskRead:
        with self.repository.transaction():
            return self._read(self._get(task_id), self.today())

    def create_task(self, payload: TaskCreate) -> TaskRead:
        with self.repository.transaction():
            self._validate_references(payload)
            task = self.repository.create_task(payload)
            return self._read(task, self.today())

    def update_task(self, task_id: str, payload: TaskUpdate) -> TaskRead:
        with self.repository.transaction():
            original = self._get(task_id, for_update=True)
            values = original.model_dump()
            values.update(payload.model_dump(exclude_unset=True))
            task = TaskRecord.model_validate(values)
            self._validate_references(task, task_id)
            task = self.repository.save_task(task)
            return self._read(task, self.today())

    def change_status(self, task_id: str, status: TaskStatus) -> TaskRead:
        return self.update_task(task_id, TaskUpdate(status=status))

    def delete_task(self, task_id: str) -> None:
        with self.repository.transaction():
            if not self.repository.delete_task(task_id):
                raise ServiceError(404, f"Задача {task_id} не найдена")
