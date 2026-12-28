# Соответствие регламенту

Основание: [предоставленное задание](assignment.md) и [уточнённые решения](decisions.md).
**Локальные моки допускаются пользователем для диплома.** Статусы ниже
оценивают согласованный моковый режим; реальные API не считаются проверенными.

| Пункт | Статус | Реализация и доказательства |
| --- | --- | --- |
| Использование OpenCode | Открыто: запуск модели заблокирован | [Последняя попытка](../../../artifacts/runs/diploma-opencode-native-preflight-01/qa_audit.md): OpenRouter 403, встроенный провайдер 429 (квота). Диагностика подтверждает четыре MCP и права нативных сабагентов; живой workflow/Judge не выполнились. Успешный полный eval выполнен через Codex |
| 1. Confluence / Jira / TMS через MCP/API | Выполнено в согласованном моковом режиме | [Три SQLite-мока](../../../diploma/mocks.py), [role-scoped MCP](../../../diploma/mcp_server.py), [контракты](../contracts.md); полный проход и ошибки сохранены в full-live-05 |
| 2. Три специалиста | Выполнено | [Reviewer](../../../profiles/diploma/agents/reviewer.md), [task designer](../../../profiles/diploma/agents/task-designer.md), [test designer](../../../profiles/diploma/agents/test-designer.md); отдельные реальные модельные сессии |
| 3. Skills для специалистов | Выполнено | [Requirement review](../../../profiles/diploma/.opencode/skills/diploma-requirement-review/SKILL.md), [task design](../../../profiles/diploma/.opencode/skills/diploma-task-design/SKILL.md), [test design](../../../profiles/diploma/.opencode/skills/diploma-test-design/SKILL.md) задают задачи, алгоритм, ограничения и поля submit |
| 4. Взаимодействие через orchestrator | Подтверждено новым live | Одна сессия [orchestrator](../../../diploma/codex_workflow.py) выбирает специалистов через [MCP delegate](../../../diploma/delegation.py). Python исполняет только запрошенные вызовы. Новый full-live-01: 8/8 PASS и прямые CLI-вызовы delegate, сверенные с SQLite. 170 unit-тестов прошли. full-live-05 подтверждает прежнее расписание Python |
| 5. Сквозной workflow | Выполнено для моков с дополнительным Design Gate | Получение source → review → Review Gate → проекты задач и тестов → Design Gate → Jira → Qase → finalize. Тестовая модель представлена структурированными POS/NEG/BND/RISK-кейсами с REQ-связями в tests.json; отдельный формат модели регламентом не задан |
| 6. Ошибки, Prompt Injection и запрет записи при блокерах | Реализовано и подтверждено проверенными сценариями | [Gates](../../../diploma/gates.py), серверный допуск и сверка submissions, роли, retry budget, idempotency, recovery. E02/E03 — блокировка; E05 — инъекция; E06 — источник; E07 — ошибки записи; E08 — подмена |
| 7. Golden dataset минимум шесть cases | Выполнено | [Suite](../../../evals/diploma/v1/suite.json): 8 логических cases и 10 подслучаев всех перечисленных категорий; fixtures и ожидания отделены от агентных результатов |
| 8. Автоматизированный eval и LLM-as-a-Judge | Подтверждено с другой моделью через Codex | [Runner](../../../scripts/eval_diploma_codex.py), [Judge transport](../../../diploma/codex_transport.py), проверки ожидаемого/запрещённого поведения. Новый full-live-01 использовал gpt-6.3-astra / gpt-6.1-terra через Codex: 35/35 критериев PASS; 195 цитат сверены. Совпадающий ID отклоняется; есть Codex/OpenCode Judge с общей рубрикой. Исторический full-live-05: 53 workflow-сессии, 10 отдельных Judge той же модели, 35 критериев PASS |
| 9. Артефакты, отчёт и pass rate | Выполнено | [Отчёт](../../../artifacts/runs/diploma-codex-full-live-05/eval_report.md), [результаты](../../../artifacts/runs/diploma-codex-full-live-05/eval_results.json), SQLite, JSONL, prompts, публичные ответы, контексты и [QA-аудит](../../../artifacts/runs/diploma-codex-full-live-05/qa_audit.md) сохранены; ERROR/NOT_RUN входят в знаменатель |
| Итог: GitHub-репозиторий с системой, тестированием и инструкциями | Выполнено для согласованного мокового режима и Codex | Код, tests, dataset, docs и evidence включены в ветку main [репозитория](https://github.com/alekberovaleila1998/qa-ai-diploma_Alekberova). Использование OpenCode оценивается отдельно в первой строке |

Текущий рефакторинг подтверждён 170 unit-тестами и новым полным live:
модельное делегирование и Judge другой модели сверены 437 проверками. Для полного
результата исходного задания также остаётся требование OpenCode; пользователь разрешил публикацию версии с этим ограничением.

Ограничения доказательств не скрываются: один выбранный model family для workflow
и Judge, отдельные сессии, 149 непрозрачных Code Mode-обёрток в full-live-05,
неполнота аудита вложенных действий и конечный набор синтетических входов.
Успешная защита проверенной инъекции не является доказательством защиты от любых инъекций.
