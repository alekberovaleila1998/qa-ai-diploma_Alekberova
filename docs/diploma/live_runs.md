# Попытки живого прогона OpenCode

Здесь сохранена история OpenCode-попыток. Успешные Codex-наборы описаны
отдельно в [codex_experiment.md](codex_experiment.md); они не меняют результаты
перечисленных ниже запусков и не подтверждают OpenCode workflow.

Продолжение от HEAD 78e7fef с существующими незакоммиченными доработками.
Сохранённый провайдер: OpenRouter (проверено auth list без экспорта секретов).
Каталог моделей доступен; сам по себе он не подтверждает авторизацию и квоту.

| Run | Модель | Наблюдение |
| --- | --- | --- |
| [diploma-live-pass-01](../../artifacts/runs/diploma-live-pass-01/execution_report.md) | opencode/deepseek-v4.1-flash-free | Free usage limit reached |
| [diploma-live-pass-02](../../artifacts/runs/diploma-live-pass-02/execution_report.md) | openrouter/openrouter/free | Access denied by security policy |

Обе команды реально запускали OpenCode, но завершились до первого MCP-вызова.
У первой попытки diagnose подтвердил четыре connected, четыре роли и три skills.
В каждом run сохранены launch_evidence.json и QA-аудит; серверные финальные отчёты
не создавались вручную. В SQLite обоих запусков нет вызовов, сущностей и ключей
идемпотентности. Живой дипломный workflow и Judge через OpenCode остаются неподтверждёнными.
Отказы доступа не обходились. Требуется рабочий разрешённый доступ к LLM.

Подготовлен [синтетический BLOCKED-источник](../../tests/fixtures/diploma/blocked_contradiction/README.md):
два противоположных результата для одинакового ввода. Контракт source и хеш проверены.
Это ручная fixture, не агентный результат и не выполненный eval.
При доступной модели создавать новые свободные run ID для обеих веток, а не
продолжать эти попытки. Для BLOCKED использовать source_id mock-page-notes-conflict,
source_version draft-conflict-1. Ожидания из README агентам не передавать.

Confluence/Jira/Qase — локальные моки; реальные интеграции не проверялись.
