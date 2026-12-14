from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from psycopg.errors import UniqueViolation
from sqlalchemy import and_, create_engine, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import sessionmaker, Session
from models import (
    Employee, EmployeeCreate, EmployeeRead, EmployeeUpdate, Project, ProjectCreate, ProjectUpdate,
    Stage, TaskCreate, TaskRecord, TaskStatus, TaskType,
)
from db_models import TaskDB, ProjectDB, EmployeeDB, StageDB, task_links
from storage import ProjectCodeInUse, TelegramIdInUse

# IDs of the read-only dictionaries seeded by 01.sql.
TASK_TYPES = {TaskType.TASK: 1, TaskType.BUG: 2, TaskType.REQUIREMENT: 3}
TASK_STATUSES = {
    TaskStatus.REGISTERED: 1, TaskStatus.IN_PROGRESS: 2, TaskStatus.IN_REVIEW: 3,
    TaskStatus.REWORK: 4, TaskStatus.CLOSED: 5,
}
TYPES_BY_ID = {value: key for key, value in TASK_TYPES.items()}
STATUSES_BY_ID = {value: key for key, value in TASK_STATUSES.items()}


def _database_id(value: str) -> int | None:
    if not value.isascii() or not value.isdecimal() or len(value) > 19 or value.startswith("0"):
        return None
    identifier = int(value)
    return identifier if identifier <= 2**63 - 1 else None

class PostgresTaskRepository:
    storage_kind = "postgresql"

    def __init__(self, database_url: str):
        self.engine = create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self._session: ContextVar[Session] = ContextVar("database_session")

    @contextmanager
    def transaction(self):
        if self._session.get(None) is not None:
            yield
            return
        with self.SessionLocal.begin() as db:
            token = self._session.set(db)
            try:
                yield
            finally:
                self._session.reset(token)

    def check_health(self) -> None:
        with self.transaction():
            db = self._session.get()
            db.query(TaskDB).limit(0).all()
            db.query(task_links).limit(0).all()
            db.query(StageDB).limit(0).all()

    def close(self) -> None:
        self.engine.dispose()

    def list_stages(self) -> list[Stage]:
        with self.transaction():
            stages = self._session.get().query(StageDB).order_by(StageDB.id).all()
            return [Stage(id=str(stage.id), name=stage.name) for stage in stages]

    def list_projects(self) -> list[Project]:
        with self.transaction():
            db = self._session.get()
            projects = db.query(ProjectDB).order_by(ProjectDB.id).all()
            return [Project(id=str(p.id), code=p.code, name=p.name) for p in projects]

    def create_project(self, payload: ProjectCreate) -> Project:
        statement = (
            insert(ProjectDB).values(**payload.model_dump())
            .on_conflict_do_nothing(index_elements=[ProjectDB.code])
            .returning(ProjectDB.id)
        )
        with self.transaction():
            project_id = self._session.get().execute(statement).scalar_one_or_none()
            if project_id is None:
                raise ProjectCodeInUse
            return Project(id=str(project_id), **payload.model_dump())

    def update_project(self, project_id: str, payload: ProjectUpdate) -> Project | None:
        identifier = _database_id(project_id)
        if identifier is None:
            return None
        with self.transaction():
            db = self._session.get()
            project = db.get(ProjectDB, identifier, with_for_update=True)
            if project is None:
                return None
            if payload.name is not None:
                project.name = payload.name
            return Project(id=str(project.id), code=project.code, name=project.name)

    def list_employees(self) -> list[Employee]:
        with self.transaction():
            db = self._session.get()
            employees = db.query(EmployeeDB).order_by(EmployeeDB.id).all()
            return [Employee(id=str(e.id), name=f"{e.name} {e.surname}") for e in employees]

    def create_employee(self, payload: EmployeeCreate) -> EmployeeRead:
        statement = (
            insert(EmployeeDB)
            .values(name=payload.first_name, surname=payload.last_name, telegram_user_id=payload.telegram_user_id)
            .on_conflict_do_nothing(index_elements=[EmployeeDB.telegram_user_id])
            .returning(EmployeeDB.id)
        )
        with self.transaction():
            employee_id = self._session.get().execute(statement).scalar_one_or_none()
            if employee_id is None:
                raise TelegramIdInUse
            return EmployeeRead(id=str(employee_id), **payload.model_dump())

    @staticmethod
    def _read_employee(employee: EmployeeDB) -> EmployeeRead:
        return EmployeeRead(
            id=str(employee.id), first_name=employee.name, last_name=employee.surname,
            telegram_user_id=employee.telegram_user_id,
        )

    def get_employee_by_telegram_id(self, telegram_user_id: int) -> EmployeeRead | None:
        with self.transaction():
            db = self._session.get()
            employee = db.query(EmployeeDB).filter_by(telegram_user_id=telegram_user_id).one_or_none()
            return self._read_employee(employee) if employee is not None else None

    def get_employee(self, employee_id: str) -> EmployeeRead | None:
        identifier = _database_id(employee_id)
        if identifier is None:
            return None
        with self.transaction():
            employee = self._session.get().get(EmployeeDB, identifier)
            return self._read_employee(employee) if employee is not None else None

    def update_employee(self, employee_id: str, payload: EmployeeUpdate) -> EmployeeRead | None:
        identifier = _database_id(employee_id)
        if identifier is None:
            return None
        with self.transaction():
            db = self._session.get()
            employee = db.get(EmployeeDB, identifier, with_for_update=True)
            if employee is None:
                return None
            if payload.first_name is not None:
                employee.name = payload.first_name
            if payload.last_name is not None:
                employee.surname = payload.last_name
            if payload.telegram_user_id is not None:
                employee.telegram_user_id = payload.telegram_user_id
            try:
                db.flush()
            except IntegrityError as exc:
                if isinstance(exc.orig, UniqueViolation):
                    raise TelegramIdInUse from exc
                raise
            return self._read_employee(employee)

    def _map_to_task_record(self, task_db: TaskDB, db: Session) -> TaskRecord:
        # Map DB IDs to API Enum strings
        state = STATUSES_BY_ID[task_db.state_id]
        task_type = TYPES_BY_ID[task_db.type_id]
        
        status_str = state.value
        type_str = task_type.value

        return TaskRecord(
            id=str(task_db.id),
            number=task_db.number,
            project_id=str(task_db.project_id),
            stage_id=str(task_db.stage_id) if task_db.stage_id is not None else None,
            assignee_id=str(task_db.employee_id) if task_db.employee_id is not None else None,
            description=task_db.description,
            status=TaskStatus(status_str),
            type=TaskType(type_str),
            linked_task_ids=[str(t.id) for t in sorted(task_db.links, key=lambda t: t.id)],
            due_date=task_db.deadline_at,
            spent_minutes=task_db.spent_minutes
        )

    def list_tasks(
        self, *, assignee_id: str | None = None, project_id: str | None = None,
        stage_id: str | None = None,
        status: TaskStatus | None = None, overdue: bool | None = None, open_only: bool = False,
        today: date | None = None,
    ) -> list[TaskRecord]:
        with self.transaction():
            db = self._session.get()
            query = db.query(TaskDB)
            for value, column in (
                (project_id, TaskDB.project_id), (assignee_id, TaskDB.employee_id), (stage_id, TaskDB.stage_id),
            ):
                if value is not None:
                    identifier = _database_id(value)
                    if identifier is None:
                        return []
                    query = query.filter(column == identifier)
            if status is not None:
                query = query.filter(TaskDB.state_id == TASK_STATUSES[status])
            is_open = TaskDB.state_id != TASK_STATUSES[TaskStatus.CLOSED]
            if open_only:
                query = query.filter(is_open)
            if overdue is not None:
                is_overdue = and_(is_open, TaskDB.deadline_at.is_not(None), TaskDB.deadline_at < (today or date.today()))
                query = query.filter(is_overdue if overdue else ~is_overdue)
            tasks = query.order_by(TaskDB.id).all()
            return [self._map_to_task_record(t, db) for t in tasks]

    def get_task(self, task_id: str, *, for_update: bool = False) -> TaskRecord | None:
        identifier = _database_id(task_id)
        if identifier is None:
            return None
        with self.transaction():
            db = self._session.get()
            query = db.query(TaskDB).filter(TaskDB.id == identifier)
            if for_update:
                query = query.with_for_update()
            task = query.first()
            return self._map_to_task_record(task, db) if task else None

    def create_task(self, payload: TaskCreate) -> TaskRecord:
        return self._save_task(payload)

    def save_task(self, task: TaskRecord) -> TaskRecord:
        return self._save_task(task, task.id)

    def _save_task(self, task: TaskCreate, task_id: str | None = None) -> TaskRecord:
        with self.transaction():
            db = self._session.get()
            # Check if it's an update or a create
            existing = db.query(TaskDB).filter(TaskDB.id == int(task_id)).one() if task_id is not None else None
            
            # We need to map the string status/type back to IDs
            state_id = TASK_STATUSES[task.status]
            type_id = TASK_TYPES[task.type]
            stage_id = int(task.stage_id) if task.stage_id is not None else None

            if existing:
                existing.project_id = int(task.project_id)
                existing.stage_id = stage_id
                existing.employee_id = int(task.assignee_id) if task.assignee_id is not None else None
                existing.description = task.description
                existing.state_id = state_id
                existing.type_id = type_id
                existing.deadline_at = task.due_date
                existing.spent_minutes = task.spent_minutes
                
                # Handle links (delete old, add new)
                existing.links = []
                for link_id in task.linked_task_ids:
                    linked_task = db.query(TaskDB).filter(TaskDB.id == int(link_id)).first()
                    if linked_task:
                        existing.links.append(linked_task)
                    else:
                        db.execute(task_links.insert().values(task_id=existing.id, linked_task_id=int(link_id)))
            else:
                new_task = TaskDB(
                    project_id=int(task.project_id),
                    stage_id=stage_id,
                    employee_id=int(task.assignee_id) if task.assignee_id is not None else None,
                    description=task.description,
                    state_id=state_id,
                    type_id=type_id,
                    deadline_at=task.due_date,
                    spent_minutes=task.spent_minutes
                )
                db.add(new_task)
                # We flush here so the DB trigger assigns the number and ID
                db.flush() 
                
                for link_id in task.linked_task_ids:
                    linked_task = db.query(TaskDB).filter(TaskDB.id == int(link_id)).first()
                    if linked_task:
                        new_task.links.append(linked_task)
                    else:
                        db.execute(task_links.insert().values(task_id=new_task.id, linked_task_id=int(link_id)))
            
            saved_task = existing or new_task
            db.flush()
            db.refresh(saved_task)
            return self._map_to_task_record(saved_task, db)

    def delete_task(self, task_id: str) -> bool:
        identifier = _database_id(task_id)
        if identifier is None:
            return False
        statement = delete(TaskDB).where(TaskDB.id == identifier).returning(TaskDB.id)
        with self.transaction():
            return self._session.get().execute(statement).scalar_one_or_none() is not None
