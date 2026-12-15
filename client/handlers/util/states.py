from aiogram.fsm.state import State, StatesGroup

class Start(StatesGroup):
    welcome = State()
    name = State()
    surname = State()

class Help(StatesGroup):
    overview = State()

class Pager(StatesGroup):
    goto = State()

class Tasks(StatesGroup):
    overview = State()
    select = State()
    filter = State()
    filter_status = State()
    filter_stage = State()

class Task(StatesGroup):
    overview = State()
    edit_status = State()

class NewTask(StatesGroup):
    overview = State()
    edit_type = State()
    edit_status = State()
    edit_stage = State()
    edit_description = State()
    edit_due_date = State()
    edit_spent_minutes = State()

class Projects(StatesGroup):
    overview = State()
    new = State()
    new_code = State()
    select = State()

class Project(StatesGroup):
    overview = State()

class Employees(StatesGroup):
    overview = State()
    new = State()
    new_last_name = State()
    new_telegram_id = State()
    select = State()

class Employee(StatesGroup):
    overview = State()
