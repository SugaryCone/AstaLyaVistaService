"""Readable descriptions in HTML reports; test inputs and assertions stay unchanged."""

from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
from time import perf_counter, sleep
import warnings

import pytest

from tests.recording import CURRENT, Recorder, plain
from tests.scenarios import GROUPS, describe_case

STATE = pytest.StashKey()
CASE = pytest.StashKey()


def pytest_addoption(parser):
    parser.addoption("--case-report", help="Write the readable standalone scenario report")


class CaseReport:
    def __init__(self, config):
        path = config.getoption("--case-report")
        self.path = (Path(config.rootpath) / path).resolve() if path else None
        self.template = Path(__file__).with_name("report_ui.html").read_text(encoding="utf-8") if path else ""
        self.started = perf_counter()
        self.data = {
            "created": datetime.now(timezone.utc).isoformat(), "state": "running", "cases": [],
            "groups": GROUPS, "elapsed": 0, "exit_code": None,
            "scope": {
                "postgres": config.getoption("--postgres"),
                "http": bool(config.getoption("--smoke-url")),
            },
        }
        self.error = None

    def write(self, *, final=False):
        if not self.path:
            return
        self.data["elapsed"] = round(perf_counter() - self.started, 2)
        serialized = json.dumps(plain(self.data), ensure_ascii=False).replace("<", "\\u003c")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".html.tmp")
            temporary.write_text(self.template.replace("__CASE_REPORT_DATA__", serialized), encoding="utf-8")
            # Browser/antivirus readers may briefly hold a Windows file without delete sharing.
            for attempt in range(4):
                try:
                    temporary.replace(self.path)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    sleep(0.03 * (attempt + 1))
            self.error = None
        except OSError as error:
            if final:
                warnings.warn(pytest.PytestWarning(f"Cannot write case report: {error}"))
            self.error = str(error)


def pytest_configure(config):
    config.stash[STATE] = CaseReport(config)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session):
    state = session.config.stash[STATE]
    for item in session.items:
        name = getattr(item, "originalname", None) or item.name.split("[", 1)[0]
        parameters = dict(item.callspec.params) if hasattr(item, "callspec") else {}
        description = describe_case(name, parameters)
        case = {
            **description, "id": item.nodeid, "family": name,
            "backend": parameters.get("backend", "http" if item.get_closest_marker("smoke") else
                                      "postgresql" if item.get_closest_marker("postgres") else "service"),
            "status": "pending", "duration": 0, "events": [], "error": None, "aliases": {},
            "file": str(item.path.relative_to(session.config.rootpath)),
        }
        item.stash[CASE] = case
        state.data["cases"].append(case)
    state.write()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    item._operation_recorder = Recorder()
    CURRENT.set(item._operation_recorder)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item):
    item._operation_recorder.phase = "test"
    case = item.stash[CASE]
    if "filter_data" in item.funcargs:
        ids, _ = item.funcargs["filter_data"]
        case["aliases"] = {identifier: f"Задача {label.upper()}" for label, identifier in ids.items()}


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item):
    item._operation_recorder.phase = "cleanup"


DESCRIPTIONS = {
    "test_health_identifies_the_actual_storage": "Проверка доступности API и фактического хранилища",
    "test_dictionaries_have_unique_string_ids": "Справочники: поля заполнены, строковые ID уникальны",
    "test_create_minimal_task_and_read_defaults": "Создание задачи с минимальным запросом и чтение значений по умолчанию",
    "test_create_full_task": "Создание и сохранение всех полей задачи для каждого типа",
    "test_patch_preserves_omitted_fields": "Изменение одного поля сохраняет значения остальных полей",
    "test_patch_can_clear_nullable_fields": "Очистка исполнителя или срока явным null",
    "test_patch_can_change_assignee": "Переназначение задачи другому сотруднику",
    "test_all_status_transitions_are_allowed": "Разрешённый переход статуса, включая повторное открытие",
    "test_delete_returns_no_content_and_removes_task": "Удаление: ответ 204 без тела и последующее отсутствие задачи",
    "test_missing_task_is_not_found": "Операции с отсутствующей задачей возвращают 404",
    "test_project_counters_are_independent_and_numbers_are_not_reused": "Независимые счётчики проектов; удалённый номер не используется повторно",
    "test_moving_task_preserves_id_and_assigns_destination_number": "Перенос в другой проект сохраняет ID и назначает новый номер",
    "test_create_requires_mandatory_fields": "Отсутствие обязательного поля отклоняется без создания задачи",
    "test_invalid_create_does_not_create_task": "Некорректное значение при создании: отказ без записи данных",
    "test_invalid_patch_leaves_task_unchanged": "Некорректное изменение отклоняется; исходная задача сохраняется",
    "test_empty_patch_is_rejected_and_preserves_data": "Пустой PATCH отклоняется с 422 и не меняет значения задачи",
    "test_unknown_reference_is_rejected_atomically": "Несуществующая ссылка отклоняется без частичных изменений",
    "test_invalid_status_request_preserves_task": "Ошибка в запросе смены статуса не меняет задачу",
    "test_invalid_filters_are_rejected": "Некорректный параметр фильтра возвращает ошибку валидации",
    "test_malformed_json_is_rejected_without_writes": "Повреждённый JSON отклоняется без записи данных",
    "test_description_whitespace_is_trimmed": "Удаление пробелов по краям описания",
    "test_open_and_overdue_flags": "Открытость и просроченность: статус, срок вчера/сегодня/завтра или без срока",
    "test_deadline_flags_are_recalculated_without_restarting_app": "Пересчёт просроченности при смене дня и закрытии задачи",
    "test_filters_return_exact_task_sets": "Фильтры возвращают точный состав задач независимо от порядка",
    "test_links_can_be_added_replaced_and_cleared": "Добавление, замена и очистка списка связанных задач",
    "test_duplicate_links_are_rejected_without_writes": "Повторяющиеся связи отклоняются",
    "test_task_cannot_link_to_itself": "Запрет ссылки задачи на саму себя",
    "test_delete_removes_only_links_to_deleted_task": "Удаление задачи очищает ссылки на неё и сохраняет остальные связи",
    "test_data_survives_new_application_instance": "PostgreSQL сохраняет данные при новом экземпляре приложения",
    "test_database_cascades_links_when_api_is_bypassed": "SQL-каскад удаляет связи без участия API",
    "test_database_constraints_and_rollback": "Нарушение ограничения PostgreSQL откатывает всю транзакцию",
    "test_trigger_protects_number_and_project_code": "БД защищает выданный номер и код проекта",
    "test_project_code_cannot_be_blank_or_padded": "БД отклоняет пустой код проекта и пробелы по краям",
    "test_project_code_must_be_unique": "Коды проектов должны быть уникальны",
    "test_new_project_starts_its_own_sequence": "Первой задаче нового проекта назначается номер 1",
    "test_parallel_creates_have_unique_persisted_numbers": "Параллельные запросы создают все задачи с уникальными номерами",
    "test_database_loss_returns_503_without_fallback_and_recovers": "Потеря БД даёт 503; после восстановления данные сохраняются",
    "test_unavailable_database_prevents_startup": "Приложение не запускается с недоступной настроенной БД",
    "test_malformed_database_ids_return_404": "Некорректные ID PostgreSQL обрабатываются ответом 404",
    "test_fresh_schema_supports_api": "Полная последовательность SQL-скриптов создаёт рабочую схему",
    "test_upgrade_preserves_records_assigns_numbers_and_converts_moscow_date": "Обновление БД сохраняет данные, назначает номера и преобразует срок по Москве",
    "test_missing_storage_migration_prevents_startup": "Приложение не запускается с неполной схемой БД",
    "test_running_postgres_api_lifecycle": "Настоящий HTTP: создание, изменение, закрытие и удаление задачи",
}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    case = item.stash[CASE]
    case["duration"] += report.duration
    if report.failed:
        case["status"] = "failed"
        case["error"] = {"phase": report.when, "text": report.longreprtext}
    elif report.skipped and case["status"] != "failed":
        case["status"] = "skipped"
        case["error"] = {"phase": report.when, "text": report.longreprtext}
    elif report.when == "call" and case["status"] != "failed":
        case["status"] = "passed"
    case["events"] = item._operation_recorder.snapshot()
    report.description = case["title"]
    report.case_payload = case
    if report.when == "teardown":
        item.config.stash[STATE].write()
        CURRENT.set(None)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    state = session.config.stash[STATE]
    pending = any(case["status"] == "pending" for case in state.data["cases"])
    state.data["state"] = "completed" if int(exitstatus) in (0, 1) and not pending else "interrupted"
    state.data["exit_code"] = int(exitstatus)
    state.write(final=True)
    if state.error and int(session.exitstatus) == 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, config):
    state = config.stash[STATE]
    if state.path:
        terminalreporter.write_line(f"Scenario report: {state.path}")
    if state.error:
        terminalreporter.write_line(f"Report generation failed: {state.error}", red=True)


@pytest.hookimpl(optionalhook=True)
def pytest_html_report_title(report):
    report.title = "AstaLyaVista — результаты тестирования"


@pytest.hookimpl(optionalhook=True)
def pytest_html_results_table_header(cells):
    cells.insert(2, "<th>Что проверяется</th>")


@pytest.hookimpl(optionalhook=True)
def pytest_html_results_table_row(report, cells):
    cells.insert(2, f"<td>{escape(getattr(report, 'description', ''))}</td>")


@pytest.hookimpl(optionalhook=True)
def pytest_html_results_table_html(report, data):
    case = getattr(report, "case_payload", None)
    if case is None:
        return
    pieces = [f"<h3>{escape(case['title'])}</h3><p>{escape(case['purpose'])}</p>",
              "<h4>Ожидалось</h4><ul>" + "".join(f"<li>{escape(value)}</li>" for value in case["expected"]) + "</ul>"]
    if case["error"]:
        pieces.append("<pre>" + escape(case["error"]["text"]) + "</pre>")
    pieces.append("<h4>Фактические действия и ответы</h4>")
    pieces.append("<pre>" + escape(json.dumps(case["events"], ensure_ascii=False, indent=2)) + "</pre>")
    data[:] = pieces


@pytest.hookimpl(optionalhook=True)
def pytest_html_results_summary(prefix, summary, postfix, session):
    config = session.config
    if config.getoption("--smoke-url"):
        scope = "Проверки запущенного API по настоящему HTTP."
    elif config.getoption("--postgres"):
        scope = "Включены проверки памяти и настоящего PostgreSQL. Конкретные случаи можно выбрать маркерами."
    else:
        scope = "Только хранилище в памяти. PostgreSQL и запущенный HTTP-сервис этим прогоном не проверялись."
    prefix.append(f"<p><strong>Область проверки:</strong> {scope}</p>")
    prefix.append("<p>В таблице указаны результат, сценарий, параметры и длительность каждой проверки. "
                  "Детали строки можно раскрыть; результаты можно фильтровать и сортировать. "
                  "Во время выполнения отчёт обновляется после каждого теста — обновите страницу браузера.</p>")
