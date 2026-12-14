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

class Task(StatesGroup):
    overview = State()

class TaskNew(StatesGroup):
    overview = State()
    project = State()
    employee = State()
    description = State()
    status = State()
    linked_tasks = State()
    date_due = State()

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
