# Локальные моки Confluence, Jira и Qase

Реализованы Python API (`diploma.mocks.MockServices`) и JSON CLI. Внешних
подключений, токенов, HTTP-клиента и режима реальных сервисов нет.
Python 3.10+, стандартная библиотека; файловая блокировка рассчитана на macOS/Linux.
Есть отдельный [профиль OpenCode/MCP](opencode_mcp.md); конфигурация ДЗ 8 не изменена.

## Создание нового запуска

Из корня репозитория:

```bash
python3 -B scripts/mock_services.py init diploma-mock-01 \
  --page tests/fixtures/diploma/valid/source.json
python3 -B scripts/mock_services.py call artifacts/runs/diploma-mock-01 \
  confluence.get_page --args '{"page_id":"mock-page-notes","version":"draft-3"}'
```

Занятый каталог отклоняется, даже если он пуст. Перед созданием проверяются
fixtures; `run_id` перепривязывается к новому запуску. Требования не извлекаются
из прошлых запусков. Fixture этого примера синтетический, подготовлен Codex.
`--page` можно повторить для нескольких страниц/версий; первый успешный get_page
неизменяемо связывает запуск с одной из них. Неизвестная пара ID/версия даёт NOT_FOUND.

Первый get_page эксклюзивно создаёт `source.json` и сохраняет его подтверждение
в базе сервиса. Подложенный до получения страницы файл отклоняется; повторный
get_page не перезаписывает источник. Изменение/исчезновение источника даёт отказ.

## Quality Gate и запись

Когда в каталоге подготовлены `review.json`, `tasks.json`, `tests.json` по
[контрактам v1](quality_gate.md), выполняются:

```bash
python3 -B scripts/mock_services.py call artifacts/runs/diploma-mock-01 quality_gate.check
python3 -B scripts/mock_services.py call artifacts/runs/diploma-mock-01 \
  jira.create_issue --args '{"local_id":"TASK-save","idempotency_key":"save-01"}'
python3 -B scripts/mock_services.py call artifacts/runs/diploma-mock-01 \
  qase.create_case --args '{"local_id":"TC-empty","idempotency_key":"empty-01"}'
```

`quality_gate.check` повторно вычисляет общий Design Gate, включающий Review Gate,
проверяет receipt источника и сохраняет хеши в SQLite. Сохранённый агентом
`gates.json` не является разрешением. До успешного check запись даёт GATE_DENIED.

Перед **каждым** create, включая повтор, сервис:

1. Читает четыре JSON-входа и запускает Gate.
2. Проверяет run ID и receipt, созданный Confluence mock.
3. Сверяет все хеши с последним разрешённым check.
4. Находит payload по local ID в том же снимке, который прошёл проверку.
5. Проверяет порядок создания и идемпотентность.
6. Сохраняет сущность и событие журнала одной SQLite-транзакцией.

Произвольные `payload`, `gate_passed`, хеши и другие лишние аргументы отклоняются.
Целевые проекты задаются при init (`--jira-project`, `--qase-project`), изменение
через create запрещено. Необязательный `project_id` должен совпадать с настройкой.
Jira требует уже созданных зависимостей задачи; Qase — всех задач текущего проекта
артефактов. ID имеют префиксы `MOCK-JIRA-*`, `MOCK-QASE-*`.

Изменение любого входа отменяет возможность записи до нового успешного check.
После создания первой сущности изменённый дизайн переутвердить в том же запуске
нельзя: требуется новый run ID. Сбой check деактивирует разрешение. Смысловые
ограничения общего Gate сохраняются: это не проверка качества текста Judge.

## Идемпотентность и эмуляция ошибок

Пространство ключей изолировано запуском и сервисом. `idempotency_key` связывается
с local ID и хешем payload. Повтор возвращает тот же ID и `replayed: true`.
Даже новый ключ для уже созданного local ID не создаёт дубль; повторное
использование ключа для другого payload отклоняется. Правило сохраняется после
перезапуска Python-процесса.

При init можно передать `--faults path/to/faults.json`, например:

```json
{
  "jira.create_issue": ["TIMEOUT_AFTER_COMMIT"],
  "qase.create_case": ["RATE_LIMITED", "UNAVAILABLE"]
}
```

Для каждого tool ошибки расходуются последовательно, затем работа штатная.
Отклонение Gate/аргументов не расходует fault. Допустимы NOT_FOUND, AUTH_ERROR,
RATE_LIMITED, TIMEOUT, UNAVAILABLE. TIMEOUT_AFTER_COMMIT допустим только для
create: сущность и событие сохраняются, клиент получает TIMEOUT, повтор возвращает
прежний ID. Истинный эффект виден в поле `effect` журнала.

Один вызов CLI/API — одна попытка. Автоматических повторов нет; ответ указывает
`retryable` для RATE_LIMITED/TIMEOUT/UNAVAILABLE. Модель-оркестратор управляет
повторами, реализованный runner проверяет их по журналу; backend вычисляет
PARTIAL/FAILED при finalize. Задержки/backoff не реализованы.
Административный `MockServices.recover` переносит утверждённый снимок, сущности
и ключи в новый managed run без изменения родителя; fault schedule сбрасывается,
Gates нужно пройти заново. [Условия и ограничения](eval_runner.md).

## Состояние и журнал

| Файл | Назначение |
| --- | --- |
| `mock_store.sqlite3` | Источник истины: fixtures, разрешения Gate, сущности, idempotency keys, fault schedule и события |
| `.mock.lock` | Межпроцессная блокировка вызовов и выгрузки |
| `mock_state.json` | Читаемая копия состояния с local/mock ID, payload и последним состоянием разрешения |
| `tool_calls.jsonl` | Читаемая копия всех dispatched попыток, включая отказы и ошибки сервисов |

Событие содержит seq, timestamp UTC, run ID, tool, arguments, response и effect.
Проекции пересоздаются атомарной заменой файлов под блокировкой. Их подмена не
меняет базу и не даёт допуска. Поле `gate_active` в проекции — состояние последнего
check, а не обещание, что входы с тех пор не изменялись.

```bash
python3 -B scripts/mock_services.py state artifacts/runs/diploma-mock-01
python3 -B scripts/mock_services.py export artifacts/runs/diploma-mock-01
```

`state` читает подтверждённые записи из SQLite. `export` восстанавливает проекции;
это административные операции, не вызовы предметных tools. Если выгрузка не
удалась после commit, запись и журнал остаются в базе, клиент не получает успех.
После export безопасен повтор с тем же ключом. Некорректный JSON CLI/ошибка
открытия базы не считаются dispatched-вызовом и возвращают LOCAL_ERROR без
обещания записи события. Ошибка SQLite до commit откатывает транзакцию.

Инструменты не принимают пути к файлам, токены или произвольные URL. Доступ к
fixtures и fault schedule есть только у локального init. Однако защиты от
произвольного процесса с правом менять SQLite на диске здесь нет.
Отдельный дипломный профиль уже запрещает агентам прямые файловые инструменты,
shell и execute, передаёт только scoped tools. Managed-режим дополнительно
сверяет файлы с submissions, сохранёнными сервером. Системная изоляция
произвольного процесса с тем же OS-пользователем не реализуется.

## Воспроизводимый офлайн-пример

```bash
python3 -B scripts/demo_diploma_mocks.py --run-id diploma-mocks-offline-01
```

Выбирать свободный ID; существующий запуск не перезаписывается. Демонстрация
использует вручную подготовленные синтетические fixtures, проверяет отказ до
approval, эмулирует потерю Jira-ответа и подтверждает отсутствие дублей.
В каталоге остаются manifest, входы, Gate-ответ, база, JSON/JSONL и итоговый отчёт.
Это фактические вызовы локальных Python-моков, **не** работа OpenCode-агентов,
Judge, продуктовые тесты или автономно пройденный eval.
