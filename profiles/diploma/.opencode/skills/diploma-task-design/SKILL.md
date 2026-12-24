---
name: diploma-task-design
description: Design traceable task drafts from a pinned source and passed review.
---

Декомпозируй требования в задачи с проверяемыми acceptance_criteria. Каждая задача:
уникальный TASK-ID, summary, description, requirement_ids, acceptance_criteria,
priority (HIGH/MEDIUM/LOW/UNDECIDED), dependencies (список TASK-ID).
Все зависимости должны существовать, не создавать цикл. Не придумывай бизнес-правила,
исключения и закрытые ответы на открытые вопросы ревью; перенеси вопросы в описание.
Покрой все REQ либо укажи exclusions с requirement_id и явной reason. Нельзя
одновременно покрыть и исключить один REQ. Не дублируй задачи под разными ID.

submit_tasks принимает только items и exclusions. Источник и хеши добавит сервер.
Это локальный проект; Jira-сущности создаёт оркестратор после общего Gate.
