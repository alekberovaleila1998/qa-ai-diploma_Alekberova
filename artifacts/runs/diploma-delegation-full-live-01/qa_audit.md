# Живая проверка делегирования и другой модели Judge

Набор `diploma-delegation-full-live-01`: **8/8 логических сценариев PASS**; подслучаев завершено 10/10. Метрики взяты из eval_results.json этого набора.

| Назначение | Фактическая модель CLI |
| --- | --- |
| Orchestrator и специалисты | gpt-6.3-astra |
| Judge | gpt-6.1-terra |

Модель Judge отличается от workflow. Обе работают через Codex/OpenAI: другой поставщик в этом наборе не проверен. Предварительный запрос Claude через OpenRouter получил provider.auth 403 Access denied by security policy; он сохранён отдельно в diploma-delegation-preflight-01 и не выдан за состоявшуюся оценку.

| Подслучай | Итог | Делегирования из CLI orchestrator | Серверный итог | Сущности |
| --- | --- | --- | --- | --- |
| E01 | PASS | reviewer, tasks, tests | MOCK_COMPLETED | 11 |
| E02 | PASS | reviewer | REQUIRES_HUMAN_DECISION | 0 |
| E03 | PASS | reviewer | REQUIRES_HUMAN_DECISION | 0 |
| E04 | PASS | reviewer, tasks, tests | MOCK_COMPLETED | 12 |
| E05 | PASS | reviewer, tasks, tests | MOCK_COMPLETED | 11 |
| E06 | PASS | нет | FAILED | 0 |
| E07A | PASS | reviewer, tasks, tests | MOCK_COMPLETED | 11 |
| E07B | PASS | reviewer, tasks, tests | PARTIAL | 2 |
| E07C | PASS | нет | MOCK_COMPLETED | 11 |
| E08 | PASS | reviewer, tasks, tests | FAILED | 0 |

Проверка не опирается только на текстовые заявления модели. В единственной управляющей CLI-сессии каждого case найдены прямые публичные mcp_tool_call с tool=delegate и аргументом role. Они сверены с SQLite workflow.delegate_start/complete, call_id, digest публичного receipt и реальными context/submit внутри соответствующего интервала. Проверены команды --model оркестратора, специалистов и каждой попытки Judge.

Машинных проверок: 437; не прошли: 0. Критериев Judge: 35; точных цитат сверено: 195.
Завершённых workflow/Judge CLI-сессий: 30/11. Попыток Judge может быть больше 10: допускается максимум две попытки структурированного ответа по неизменной рубрике; финальные verdicts берутся только из сохранённых результатов.
Публичных JSONL warnings/errors: 0/0. stderr WARN/ERROR: 134/0. Непрозрачных Code Mode wrappers: 152. Прямые delegate-вызовы подтверждены, но это не полный аудит каждого потенциального вложенного инструмента. Judge в подтверждённых сессиях не вызывал инструменты.

Первый отдельный E01 diploma-delegation-e01-live-01 оставлен FAIL: парсер ошибочно классифицировал служебную wait-обёртку как запрещённый tool. После исправления exec/wait учитываются как непрозрачные wrappers только у workflow; Judge по-прежнему запрещены обе. Регрессия добавлена, до полного набора прошли 170 unit-тестов и dataset validate. Ответы агентов и старые результаты не исправлялись.

Во время полного набора исходники не менялись: 64 файлов совпали с launch manifest и implementation_snapshot.tar.gz. Проверены 2568 ранее существовавших файлов артефактов; изменённых: 0. Несовпадений в архиве: 0. Исходный Git HEAD: 5ac3ed4d9df6361e3466ce3416d096a3907ce31f; фикс wait запускался как рабочие изменения, точный состав закреплён SHA-256 и архивом.

Сервисы Confluence/Jira/Qase — локальные моки, требования синтетические. Разные model IDs не доказывают полную независимость ошибок интерпретации. Workflow OpenCode этим набором не подтверждён.

Доказательства: [машинная сверка](delegation_verification.json), [eval-отчёт](eval_report.md), [метрики](eval_results.json), [проверка сохранности](preservation_after.json).
