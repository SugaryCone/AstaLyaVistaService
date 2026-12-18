from os import getenv
import time
from typing import Any, get_args
from enum import StrEnum
import functools
import httpx2
from dotenv import load_dotenv
from loguru import logger
from aiopenapi3 import OpenAPI
from aiopenapi3.v30.servers import Server
from aiopenapi3.errors import (
    HTTPStatusIndicatedError,
    HTTPStatusError,
    RequestError,
    ResponseError,
    HTTPError
)


class _PersistentAsyncClient(httpx2.AsyncClient):
    async def __aexit__(self, exc_type=None, exc_val=None, exc_tb=None) -> None:
        pass

    async def force_close(self) -> None:
        await super().aclose()


class DBAPIException(Exception):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        detail: Any = None,
    ):
        self.message = message
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class _DBAPIManager:
    _client: _PersistentAsyncClient | None = None
    api: OpenAPI | None = None

    @classmethod
    def get_client(cls, **kwargs: Any) -> httpx2.AsyncClient:
        if cls._client is None or cls._client.is_closed:
            cls._client = _PersistentAsyncClient(timeout=httpx2.Timeout(10.0))
        return cls._client

    @classmethod
    def start(cls, api_url: str | None = None) -> None:
        if cls.api is not None:
            return

        load_dotenv()
        url = api_url or getenv("CLIENT_API_URL")
        if not url:
            raise RuntimeError("CLIENT_API_URL is not set")

        NUM_RETRIES = 5
        with httpx2.Client(timeout=10.0) as sync_client:
            for attempt in range(1, NUM_RETRIES + 1):
                try:
                    spec_text = sync_client.get(f"{url}/openapi.json").text
                    break
                except:
                    logger.error(f"Unable to connect to database API (attempt {attempt})")
                time.sleep(3.0 * (attempt))
            else:
                raise RuntimeError(f"All attempts to get {url}/openapi.json failed")

        cls.api = OpenAPI.loads(
            url=url,
            data=spec_text,
            session_factory=cls.get_client,
            use_operation_tags=True,
        )
        if not cls.api._root.servers:
            logger.warning("No root servers in spec, adding default")
            cls.api._root.servers = [Server(url=url)]

        # Inject dynamic schemas into module globals for direct imports
        for name, schema in cls.api.components.schemas.items():
            schema_type = schema.get_type()
            if name in ("TaskStatus", "TaskType"):
                enum_vals = get_args(schema_type.model_fields["root"].annotation)
                globals()[name] = StrEnum(name, {v: v for v in enum_vals})
            else:
                globals()[name] = schema_type

    @classmethod
    async def close(cls) -> None:
        if cls._client and not cls._client.is_closed:
            await cls._client.force_close()
            cls._client = None
        cls.api = None


start_api_session = _DBAPIManager.start
close_api_session = _DBAPIManager.close

# Initialize immediately on import so schemas are available for routers
start_api_session()


def handle_api_errors(fn):
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)

        # 4xx/5xx documented in openapi.json (HTTPClientError, HTTPServerError)
        except HTTPStatusIndicatedError as e:
            detail = getattr(e.data, "detail", None)
            logger.warning(f"API responded {e.status_code} in {fn.__name__}: {detail}")
            raise DBAPIException(
                f"Server error ({e.status_code})",
                status_code=e.status_code,
                detail=detail,
            )

        # undocumented HTTP status code (e.g. 502 Bad Gateway from proxy)
        except HTTPStatusError as e:
            logger.warning(f"API responded undocumented {e.http_status} in {fn.__name__}: {e.message}")
            raise DBAPIException(
                f"Server error ({e.http_status})",
                status_code=e.http_status,
                detail=e.message,
            )

        # timeouts, connect errors, etc.
        except RequestError as e:
            cause = e.__cause__
            if isinstance(cause, httpx2.TimeoutException):
                raise DBAPIException("Database API timeout")
            if isinstance(cause, httpx2.ConnectError):
                raise DBAPIException("Database API unavailable")
            logger.error(f"Request error in {fn.__name__}: {e}")
            raise DBAPIException("Database API connection error")

        # o valid status handling
        except (ResponseError, HTTPError) as e:
            logger.error(f"Response/OpenAPI error in {fn.__name__}: {e}")
            raise DBAPIException("Database API communication error")

    return wrapper


@handle_api_errors
async def get_stages() -> list[Stage]:
    return await _DBAPIManager.api._.stages.list_stages()

@handle_api_errors
async def get_tasks(**filters: Any) -> list[TaskStageGroup]:
    params = {k: v for k, v in filters.items() if v is not None}
    return await _DBAPIManager.api._.tasks.group_tasks_by_stage(parameters=params)

@handle_api_errors
async def get_task(task_id: str) -> TaskRead:
    return await _DBAPIManager.api._.tasks.get_task(parameters={"task_id": task_id})

@handle_api_errors
async def get_projects() -> list[Project]:
    return await _DBAPIManager.api._.projects.list_projects()

@handle_api_errors
async def get_employee_telegram(telegram_id: int) -> EmployeeRead:
    return await _DBAPIManager.api._.employees.get_employee_by_telegram_id(
        parameters={"telegram_user_id": telegram_id}
    )

async def get_employee_telegram_registered(telegram_id: int) -> bool:
    try:
        await get_employee_telegram(telegram_id)
        return True
    except DBAPIException as e:
        if e.status_code == 404:
            return False
        raise

@handle_api_errors
async def get_employees() -> list[EmployeeRead]:
    employees_short = await _DBAPIManager.api._.employees.list_employees()
    employees = []
    for employee_short in employees_short:
        employee = await get_search_employee(employee_short.id)
        employees.append(employee)
    return employees

@handle_api_errors
async def new_employee(employee: EmployeeCreate) -> EmployeeRead:
    return await _DBAPIManager.api._.employees.create_employee(data=employee)

@handle_api_errors
async def new_project(project: ProjectCreate) -> Project:
    return await _DBAPIManager.api._.projects.create_project(data=project)

@handle_api_errors
async def new_task(task: TaskCreate) -> TaskRead:
    return await _DBAPIManager.api._.tasks.create_task(data=task)

@handle_api_errors
async def change_task_status(task_id: str, status: TaskStatus) -> TaskRead:
    return await _DBAPIManager.api._.tasks.change_status(
        parameters={"task_id": task_id},
        data=StatusUpdate(status=status),
    )

@handle_api_errors
async def get_search_employee(employee_id: str) -> EmployeeRead:
    return await _DBAPIManager.api._.employees.get_employee(
        parameters={"employee_id": employee_id}
    )

async def get_search_project(project_id: str) -> Project:
    projects = await get_projects()
    for project in projects:
        if project.id == project_id:
            return project
    raise DBAPIException("No such project", status_code=404)
