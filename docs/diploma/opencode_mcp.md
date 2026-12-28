# Дипломный профиль OpenCode и MCP

Этот документ описывает маршрут OpenCode. Подключение MCP и конфигурация
проверены без LLM; успешный дипломный workflow/Judge OpenCode не подтверждены.
Сохранённый полный модельный набор выполнен через [Codex CLI](codex_experiment.md).
Его 100% относятся к мокам и Python-harness и не закрывают требование OpenCode.

## Последняя попытка и ограничения

В `diploma-opencode-native-preflight-01` выполнены два коротких запроса без
данных проекта. OpenRouter с `openrouter/openai/gpt-6.3-astra` вернул
`provider.auth`, HTTP 403: `Access denied by security policy`. Встроенный
провайдер с `opencode/deepseek-v4.1-flash-free` вернул `provider.free-limit`,
HTTP 429: бесплатная квота исчерпана. Модельного ответа в обеих пробах нет.

Отдельная диагностика `diploma-opencode-native-mcp-check-01` подтвердила четыре
MCP-соединения, четыре дипломных агента, четыре навыка и 28 запретов файловых/
исполняемых действий. Загруженные права оркестратора разрешают нативные вызовы
трёх специалистов. MCP-операций и созданных сущностей в этом run нет.

Это готовность конфигурации, а не живой workflow. Самостоятельное нативное
делегирование OpenCode и Judge другой модели по этому маршруту не проверены;
требование OpenCode остаётся открытым. Для продолжения нужен авторизованный
провайдер с доступной квотой и две разные доступные модели. Подключение
выполняется штатно через `opencode auth login`, после чего нужен новый E01
с новым run ID. Подписки, оплата и смена авторизации не выполнялись.

[Аудит попытки](../../artifacts/runs/diploma-opencode-native-preflight-01/qa_audit.md),
[машинные факты и отказы](../../artifacts/runs/diploma-opencode-native-preflight-01/readiness_checks.json).
Успешный Codex-набор с разными моделями остаётся отдельным доказательством:
`diploma-delegation-full-live-01`, 8/8 логических сценариев PASS. Модели в нём
одного поставщика; сервисы Confluence/Jira/Qase — локальные моки, а аудит
потенциальных вложенных действий Code Mode неполон. Его PASS не переносится
на OpenCode или реальные API.

Проверено на установленном OpenCode v2.4.5. Отдельный профиль:
`profiles/diploma/.opencode/opencode.jsonc`. Корневой `opencode.jsonc`, агенты,
skills, Gates и исторические артефакты ДЗ 8 сохранены без изменений.

## Подготовка и запуск

Из корня репозитория выберите новый run ID:

```bash
python3 -B scripts/diploma_mode.py init diploma-live-01 \
  --page tests/fixtures/diploma/valid/source.json
python3 -B scripts/diploma_mode.py diagnose diploma-live-01
python3 -B scripts/diploma_mode.py launch diploma-live-01
```

`init` создаёт новый managed-каталог в `artifacts/runs/`; занятый ID отклоняется.
Требования в примере синтетические, подготовлены Codex для контрактных тестов;
это не golden dataset. `--page` можно повторить; поддерживается `--faults` для
локальной конфигурации ошибок. Реальные Confluence/Jira/Qase не используются.

После выбора доступной модели в новой сессии задайте:

> Обработай mock-страницу mock-page-notes, версия draft-3, через дипломный MCP workflow.

Для CLI-вызова модели, если она уже настроена:

```bash
python3 -B scripts/diploma_mode.py launch diploma-live-01 -- run \
  --model provider/model \
  'Обработай mock-страницу mock-page-notes, версия draft-3, через дипломный MCP workflow.'
```

`provider/model` — заменяемый пример, модель и ключи не закреплены в репозитории.
Вызов модели требует действующего доступа к провайдеру. Мокируются только
предметные системы; OpenCode и реализованный транспорт Judge не подменяются заготовками.

Launcher запускает отдельный OpenCode API-сервер на случайном loopback-порту
с одноразовым паролем в памяти. Ждёт `connected` у всех четырёх MCP-серверов и
только затем открывает UI или `run`. Сервер останавливается при выходе. Не
используется фоновый сервер, который мог сохранить переменные другого запуска.
Пароль не записывается в артефакты. Model warming отключён в профиле.

Launcher задаёт `QA_DIPLOMA_ROOT`, `QA_DIPLOMA_RUN_DIR`, `QA_DIPLOMA_PYTHON` для
подстановки в конфигурацию. Запускать OpenCode напрямую из профиля без этих
переменных не следует: отсутствие пути не заменяется произвольным старым run.
Возобновление старой сессии и переопределение server/agent/worktree через launcher
запрещены. Для независимого нового workflow нужен новый run ID.

## Роли и границы доступа

| Агент | MCP-сервер | Доступные tools |
| --- | --- | --- |
| `diploma-orchestrator` | `diploma_orchestrator` | confluence_get_page, review_gate, design_gate, jira_create_issue, qase_create_case, status, finalize |
| `diploma-requirement-reviewer` | `diploma_reviewer` | context, submit_review |
| `diploma-task-designer` | `diploma_tasks` | context, submit_tasks |
| `diploma-test-designer` | `diploma_tests` | context, submit_tests |

OpenCode добавляет имя сервера к tool: например,
`diploma_reviewer_submit_review`. Каждый сервер запускается отдельным stdio
процессом с фиксированной `--role`. Модель не передаёт role или run directory.
Tools другой роли не публикуются и отклоняются сервером даже при попытке вызова
по имени; отказ попадает в журнал.

У специалистов есть отдельные skills в `.opencode/skills` профиля. Каждый может
загрузить свой профессиональный skill и общий diploma-natural-writing.
Оркестратор может вызывать только трёх дипломных
специалистов. Старые рабочие агенты ДЗ 8 и build/plan/general/explore отключены
только в этом профиле. Служебные title/summary/compaction могут оставаться в
каталоге OpenCode; файловые операции для них также закрыты политикой.

## Прямые изменения запрещены

В профиле `permissions` по умолчанию deny; разрешены только scoped MCP tools,
вызовы трёх специалистов, их skills и вопросы оркестратора. Дополнительно
`policies.tool.use` запрещает все прочие действия. В частности закрыты read,
edit/write/patch, shell, execute/Code Mode, glob/grep, браузер и web tools.
Не разрешены сторонние MCP-серверы и внешние плагины. Эти правила не меняют
обычный режим ДЗ 8, запускаемый из корня репозитория.

Таким образом у агентов нет прямого файлового маршрута к SQLite, журналу,
Gates, fixtures, схемам, конфигурации, отчётам или исходным JSON. Даже свои
проекты они отправляют через submit, а не файловым edit tool. Это ограничение
инструментов OpenCode, не системная песочница для произвольного процесса того
же пользователя. Локальный владелец проекта по-прежнему может менять файлы вручную.

## Managed-артефакты и Gates

Reviewer передаёт только `reviewed_requirement_ids`, `proposed_status`, `findings`;
дизайнеры — `items`, `exclusions`. Сервер добавляет run/source identity, producer,
source/review hashes и сохраняет JSON вместе с серверной копией в SQLite.
При повторной проверке и записи содержимое файлов должно совпадать с серверными
submissions. Подложенный вручную `PASS` или изменённый проект не переутверждается
через MCP. Metadata, хеши, пути и флаг Gate не принимаются от модели.

Контекст и submit дизайнеров требуют фактического Review PASS. Лимит каждого
артефакта — первоначальная попытка и два исправления; schema-invalid попытка
с допустимыми полями также расходует лимит. После появления mock-сущностей
изменять проекты нельзя. При BLOCKED дизайнеры не получают контекст, Jira/Qase
не создают записи. Все попытки вызовов журналируются, включая отклонённые.

`design_gate` выполняет оба Gate и сохраняет доверенный допуск. Перед каждым
create сервер заново проверяет Gate, receipt, копии submissions и хеши. Payload
берётся из того же снимка. Порядок Jira/dependencies → Qase и идемпотентность
сохраняются. Автоматических retries внутри сервиса нет; инструкция оркестратора
ограничивает временные ошибки тремя попытками с одним ключом. Реализованный
[eval runner](eval_runner.md) независимо проверяет журнал попыток.
Работа полного OpenCode-маршрута с моделью остаётся неподтверждённой.

`finalize` не принимает придуманный итог или текст отчёта. Он генерирует
`run_state.json`, `final_report.md` по фактическим Gates и SQLite:
BLOCKED → REQUIRES_HUMAN_DECISION; часть результатов → PARTIAL; полный
проверенный набор mock-сущностей → MOCK_COMPLETED; отсутствие обязательных
данных/нарушение целостности → FAILED. Отчёт не подтверждает смысловое качество.

## Протокол и проверки

Сервер реализует ограниченное классическое MCP JSON-RPC по stdio: initialize,
notifications/initialized, tools/list, tools/call, ping. В OpenCode указан
`protocol: legacy`, `codemode: false`. Рабочие данные идут в content и
structuredContent; ошибки tools имеют isError. stdout содержит только сообщения
протокола, диагностика идёт в stderr. Произвольные HTTP endpoint, shell,
resources, prompts, remote OAuth и динамическая смена роли не поддерживаются.

`diagnose` проверяет четыре соединения, фактически загруженных агентов, deny-правила
семи файловых/исполняемых действий у четырёх рабочих ролей и каталог четырёх skills
(три профессиональных и один общий).
Каждый вызов сохраняет новый `opencode-diagnostics-*.json`. Это проверка
подключения и загруженной конфигурации, **не** выполнение workflow моделью и не
живой тест попытки редактирования через LLM.

Unit/integration-тесты проверяют handshake, настоящий stdio subprocess flow,
BLOCKED, разграничение ролей, подмену файлов, генерацию отчёта, лимит submissions
и матрицу доступа профиля. Они используют синтетические данные без LLM.

Подтверждение установленным OpenCode: [диагностика diploma-mcp-check-01](../../artifacts/runs/diploma-mcp-check-01/connection_report.md).
Golden dataset и оба runner реализованы. Codex-прогоны и отдельные Judge
сохранены; успешный дипломный модельный прогон OpenCode — следующий этап.

Конфигурация сверена с официальными описаниями
[MCP](https://opencode.ai/docs/mcp-servers/),
[permissions](https://opencode.ai/docs/permissions/),
[policies](https://opencode.ai/docs/policies/) и
[агентов](https://opencode.ai/docs/agents/).

## Восстановление и eval checkpoint

Команда `diploma_mode.py recover NEW --from-run PARENT` переносит утверждённый
снимок завершённого PARTIAL и подтверждённые mock ID/ключи. Оркестратор
получает status.recovery, заново проверяет Gates и создаёт только отсутствующее.
Специалисты не запускаются, submissions запрещены сервером.
E08 включает административную подмену до первой записи, недоступную как MCP tool.
[Подробности и ограничения](eval_runner.md).
