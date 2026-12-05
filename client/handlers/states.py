from aiogram.fsm.state import State, StatesGroup

class Start(StatesGroup):
    name = State()
    surname = State()

class Tasks(StatesGroup):
    overview = State()
    exact_page = State()

class Task(StatesGroup):
    overview = State()
    exact_page = State()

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
    exact_page = State()
    new_project = State()
    select = State()

class Employees(StatesGroup):
    overview = State()
    exact_page = State()
    new_employee = State()
    select = State()