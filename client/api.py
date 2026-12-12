import aiohttp
from loguru import logger
from os import getenv
from typing import Any

class _SessionManager:
    _session: aiohttp.ClientSession | None = None

    @classmethod
    def get_session(cls) -> aiohttp.ClientSession:
        if cls._session is None or cls._session.closed:
            cls._session = aiohttp.ClientSession(
                getenv("CLIENT_API_URL"),
                timeout=aiohttp.ClientTimeout(total=10)
            )
        return cls._session

    @classmethod
    async def close(cls):
        if cls._session and not cls._session.closed:
            await cls._session.close()

close_api_session = _SessionManager.close

async def get_tasks() -> list[dict]:
    session = _SessionManager.get_session()
    async with session.get("api/v1/tasks") as response:
        response.raise_for_status()
        return await response.json()

async def get_task(task_id: str) -> dict:
    session = _SessionManager.get_session()
    async with session.get("api/v1/tasks/" + task_id) as response:
        response.raise_for_status()
        return await response.json()

async def get_projects() -> list[dict]:
    session = _SessionManager.get_session()
    async with session.get("api/v1/projects") as response:
        response.raise_for_status()
        return await response.json()

async def get_employee_telegram_registered(telegram_id: int) -> bool:
    session = _SessionManager.get_session()
    async with session.get("api/v1/employees/by-telegram/" + str(telegram_id)) as response:
        return (response.status == 200)

async def get_employee_telegram(telegram_id: int) -> dict:
    session = _SessionManager.get_session()
    async with session.get("api/v1/employees/by-telegram/" + str(telegram_id)) as response:
        response.raise_for_status()
        return await response.json()

async def new_employee(telegram_id: int, first_name: str, last_name: str) -> str:
    """Returns the ID of the new employee"""
    session = _SessionManager.get_session()
    async with session.post("api/v1/employees", json={
        "first_name": first_name,
        "last_name": last_name,
        "telegram_user_id": telegram_id
    }) as response:
        response.raise_for_status()
        return (await response.json())["id"]

async def new_project(code: str, name: str) -> str:
    """Returns the ID of the created project"""
    session = _SessionManager.get_session()
    async with session.post("api/v1/projects", json={"code": code, "name": name}) as response:
        response.raise_for_status()
        return (await response.json())["id"]

async def get_search_employee(employee_id: str) -> dict:
    session = _SessionManager.get_session()
    async with session.get("api/v1/employees") as response:
        response.raise_for_status()
        for employee in await response.json():
            if employee["id"] == employee_id:
                return employee
        raise aiohttp.web.HTTPNotFound(reason=f"Employee id={employee_id} not found")

async def get_search_project(project_id: str) -> dict:
    session = _SessionManager.get_session()
    async with session.get("api/v1/projects") as response:
        response.raise_for_status()
        for project in await response.json():
            if project["id"] == project_id:
                return project
        raise aiohttp.web.HTTPNotFound(reason=f"Project id={project_id} not found")