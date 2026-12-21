"""Run inside the built client image against the disposable CI API. No Telegram token."""

import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx2
from aiogram.exceptions import TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.utils.keyboard import InlineKeyboardBuilder

# Import the real entry point, including OpenAPI initialization and all bot routers.
from main import api, newtask, projects, task, tasks
from handlers.util.states import Projects, Task
from handlers.util.userscope import UserScopeMiddleware


class BotChecks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        api.start_api_session()
        self.addAsyncCleanup(api.close_api_session)
        self.state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=2, user_id=2))
        self.bot = AsyncMock()
        self.bot.get_chat.return_value.username = None
        self.callback = AsyncMock()

    async def delete_task(self, task_id):
        async with httpx2.AsyncClient(base_url=os.environ["CLIENT_API_URL"], trust_env=False) as client:
            response = await client.delete(f"/api/v1/tasks/{task_id}")
            self.assertEqual(response.status_code, 204, response.text)

    async def save_task(self, assignee_id=None, description="Проверка бота"):
        project = (await api.get_projects())[0]
        self.stage = (await api.get_stages())[0]
        draft = newtask.TaskDraft(
            description=description, project_id=project.id,
            stage_id=self.stage.id, assignee_id=assignee_id,
        )
        await self.state.update_data(newtask_draft=draft.to_dict())
        await newtask._callback_save(self.callback, self.state, self.bot)
        data = await self.state.get_data()
        task_id, = data["entry_stack"]
        self.addAsyncCleanup(self.delete_task, task_id)
        self.assertEqual(await self.state.get_state(), Task.overview.state)
        created = await api.get_task(task_id)
        self.assertEqual(created.assignee_id, assignee_id)
        self.assertEqual(created.stage_id, self.stage.id)
        self.assertEqual(created.description, draft.description)
        return created

    async def test_only_the_assignee_receives_the_saved_task(self):
        employee = (await api.get_employees())[-1]
        created = await self.save_task(employee.id)
        messages = [call.kwargs for call in self.bot.send_message.await_args_list]
        self.assertEqual({message["chat_id"] for message in messages}, {employee.telegram_user_id})
        text = "\n".join(message["text"] for message in messages)
        self.assertIn(created.number, text)
        self.assertIn(created.description, text)

    async def test_employee_list_opens_task_by_id_and_excludes_it_after_closing(self):
        employee = (await api.get_employees())[-1]
        created = await self.save_task(employee.id)
        other = await self.save_task(description="Без исполнителя")
        filters = tasks.TaskFilter(assignee_id=employee.id, stage_id=self.stage.id, open_only=True)
        listing = await tasks._overview(filters)
        buttons = [button for row in listing["reply_markup"].inline_keyboard for button in row]
        self.assertFalse(any(other.description in button.text for button in buttons))
        entry = next(button for button in buttons if created.description in button.text)
        self.assertIn(self.stage.name, entry.text)
        self.assertEqual(tasks.Pager.ControlCallback.unpack(entry.callback_data).entry_id, created.id)

        message = AsyncMock(text=f"/task {created.id}")
        await task.command(message, self.state, self.bot)
        self.assertIn(created.number, message.answer.await_args.kwargs["text"])
        await task._callback_edit_status(self.callback, self.state)
        self.callback.data = "task:set_status:closed"
        await task._callback_set_status(self.callback, self.state, self.bot)
        self.assertEqual((await api.get_task(created.id)).status, "closed")
        groups = await api.get_tasks(**filters.to_api_params())
        self.assertNotIn(created.id, [row.id for group in groups for row in group.tasks])

    async def test_no_assignee_means_no_notification_and_a_readable_card(self):
        with patch.object(api, "get_search_employee", wraps=api.get_search_employee) as lookup:
            created = await self.save_task()
        lookup.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()
        self.bot.get_chat.assert_not_awaited()
        text = self.callback.message.edit_text.await_args.kwargs["text"]
        self.assertIn(created.number, text)
        self.assertIn("Не установлен", text)

    async def test_blocked_bot_does_not_lose_the_saved_task(self):
        employee = (await api.get_employees())[0]
        self.bot.send_message.side_effect = TelegramForbiddenError(
            method=SendMessage(chat_id=employee.telegram_user_id, text="test"), message="Bot blocked",
        )
        created = await self.save_task(employee.id)
        self.bot.send_message.assert_awaited()
        self.assertIn(created.number, self.callback.message.edit_text.await_args.kwargs["text"])

    async def test_restore_with_empty_history_answers_the_message(self):
        message = AsyncMock()
        await task._as_restore(message, self.state, self.bot)
        self.assertIn("недоступен", message.answer.await_args.kwargs["text"])

    async def test_missing_employee_is_reported_as_404_by_the_generated_client(self):
        with self.assertRaises(api.DBAPIException) as error:
            await api.get_search_employee("9223372036854775807")
        self.assertEqual(error.exception.status_code, 404)

    async def test_project_error_returns_to_the_project_list(self):
        project = (await api.get_projects())[0]
        await self.state.set_state(Projects.new_code)
        await self.state.update_data(new_project_name="Тест")
        message = AsyncMock(text="BOT")
        error = api.DBAPIException("Unavailable", status_code=503)
        with (
            patch.object(api, "new_project", side_effect=error),
            patch.object(self.state, "set_state", wraps=self.state.set_state) as change,
        ):
            await projects._message_projects_new_code(message, self.state)
        self.assertEqual(change.call_count, change.await_count)
        self.assertEqual(await self.state.get_state(), Projects.overview.state)
        keyboard = message.answer.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertTrue(any(project.code in button.text for row in keyboard for button in row))


class PagerChecks(unittest.IsolatedAsyncioTestCase):
    async def test_pages_are_user_specific_and_clamp_after_removal(self):
        storage = MemoryStorage()
        middleware = UserScopeMiddleware()
        pager = tasks.pager
        entries = [pager.Entry(id=str(i), content=f"Task {i}") for i in range(1, 12)]

        async def render(page, data):
            if page is not None:
                pager.page_current = page
            markup = pager.render(InlineKeyboardBuilder(), entries).as_markup()
            return [button.text for row in markup.inline_keyboard for button in row]

        async def view(user, page=None):
            state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=user, user_id=user))
            return await middleware(render, page, {"state": state})

        self.assertIn("Task 11", await view(1, page=2))
        self.assertNotIn("Task 11", await view(2))
        self.assertIn("2/2", await view(1))
        entries.pop()
        remaining = await view(1)
        self.assertIn("1/1", remaining)
        self.assertIn("Task 1", remaining)
        self.assertNotIn("Task 11", remaining)


if __name__ == "__main__":
    unittest.main(verbosity=2)
