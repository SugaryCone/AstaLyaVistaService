from os import getenv
from typing import Any, get_args
from enum import StrEnum
import functools
import httpx2
from dotenv import load_dotenv
from loguru import logger
from aiopenapi3 import OpenAPI
from aiopenapi3.v30.servers import Server
from aiopenapi3.errors import RequestError, ResponseError, HTTPError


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

        with httpx2.Client(timeout=10.0) as sync_client:
            spec_text = sync_client.get(f"{url}/openapi.json").text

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
        except HTTPError as e:
            status = e.status_code
            detail = getattr(e.data, "detail", None) if getattr(e, "data", None) else e.response.text
            logger.warning(f"API responded {status} in {fn.__name__}: {detail}")
            raise DBAPIException(f"Server error ({status})", status_code=status, detail=detail)
        except ResponseError as e:
            logger.error(f"Response validation/parsing error in {fn.__name__}: {e}")
            raise DBAPIException("Invalid response from Database API")
        except httpx2.TimeoutException:
            raise DBAPIException("Database API timeout")
        except httpx2.ConnectError:
            raise DBAPIException("Database API unavailable")
        except (RequestError, OpenAPIError) as e:
            logger.error(f"OpenAPI error in {fn.__name__}: {e}")
            raise DBAPIException("Request error")

    return wrapper


@handle_api_errors
async def get_tasks(**filters: Any) -> list[TaskRead]:
    return await _DBAPIManager.api._.tasks.list_tasks(parameters=filters)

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
async def get_employees() -> list[Employee]:
    return await _DBAPIManager.api._.employees.list_employees()

@handle_api_errors
async def new_employee(employee: EmployeeCreate) -> EmployeeRead:
    return await _DBAPIManager.api._.employees.create_employee(data=employee)

@handle_api_errors
async def new_project(project: ProjectCreate) -> Project:
    return await _DBAPIManager.api._.projects.create_project(data=project)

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
