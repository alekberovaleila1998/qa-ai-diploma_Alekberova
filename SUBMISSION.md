# Диплом: мультиагентная система работы с требованиями

После замечаний преподавателя выполнен [рефакторинг оркестрации и Judge](docs/diploma/orchestration_refactor.md).
Теперь специалистов выбирает модельный orchestrator через MCP delegate,
а оценка требует другой модели. [Новый живой набор](artifacts/runs/diploma-delegation-full-live-01/qa_audit.md) —
**8/8 логических сценариев и 10/10 подслучаев PASS**: workflow gpt-6.3-astra,
Judge gpt-6.1-terra. До него прошли 170 unit-тестов; выполнены 437 проверок
доказательств. Метрики full-live-05 ниже относятся к прежней версии.

Комплект для проверки и сдачи. **Confluence, Jira и Qase заменены
SQLite-моками; пользователь подтвердил, что моки допустимы для диплома.**
Workflow выполнен через Codex CLI. Требование использовать OpenCode пока не закрыто.

## Исторический результат full-live-05

- Последний модельный набор `diploma-codex-full-live-05`: **8/8 логических cases,
  10/10 подслучаев PASS, pass rate 100%**.
- 53 workflow-сессии, 10 отдельных Judge, **35/35 критериев PASS** с первой попытки.
- До этого набора прошли 153 unit-теста; после локальной правки только сводки
  попыток/завершений CLI актуальный набор — **157/157 PASS**. Нового live для
  последней правки не было; workflow-модули, профили, схемы и dataset не менялись.
- 637 послепрогонных проверок согласованности full-live-05 прошли.
  Его stderr содержит 822 WARN/WARNING и 10 ERROR обновления каталога CLI;
  все выбранные модельные сессии завершились успешно. Диагностика сохранена.

100% — результат указанного набора, а не утверждение о полном соответствии
всем требованиям или гарантированной защите от произвольных инъекций.

## Что читать

1. [Итоговый отчёт](docs/diploma/submission/report.md).
2. [Соответствие всем пунктам регламента](docs/diploma/submission/compliance.md).
3. [Порядок просмотра и воспроизведения](docs/diploma/submission/reproduce.md).
4. [Принятые решения и оставшиеся действия](docs/diploma/submission/decisions.md).
5. [Исходное задание](docs/diploma/submission/assignment.md).

Основные доказательства:

- [Полный модельный прогон и QA-аудит](artifacts/runs/diploma-codex-full-live-05/qa_audit.md).
- [Машинные результаты eval](artifacts/runs/diploma-codex-full-live-05/eval_results.json).
- [Последние 157 unit-тестов и проверка счётчиков](artifacts/runs/diploma-reporting-unit-01/qa_audit.md).
- [История неуспешной инфраструктурной попытки](artifacts/runs/diploma-codex-full-live-04/qa_audit.md).

Репозиторий, ветка `main`:
[qa-ai-diploma_Alekberova](https://github.com/alekberovaleila1998/qa-ai-diploma_Alekberova).
Текущую ревизию определяет Git-коммит этой версии. Архивы в
`artifacts/submission/` сохраняют состояние до публикации; их манифесты
не переписываются при обновлении документов и размещении кода на GitHub.
