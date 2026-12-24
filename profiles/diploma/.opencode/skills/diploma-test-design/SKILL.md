---
name: diploma-test-design
description: Design test cases with explicit data, steps and traceability.
---

Построй POS/NEG/BND/RISK-сценарии по рискам и правилам источника. Проверяй границы
и соседние значения, расчёты и негативные ветки, когда они следуют из требований.
Не придумывай ограничения, неразрешённые вопросы и действия продукта.
Каждый тест: уникальный TC-ID, title, requirement_ids, type, priority
(HIGH/MEDIUM/LOW/UNDECIDED), непустые массивы preconditions, data, steps.
Каждый шаг содержит action и expected. Для неприменимых специальных данных явно
укажи «Специальные данные не требуются». Расчёты распиши с конкретными входами.
Покрывай все REQ либо обоснуй exclusions; не скрывай неполноту исключениями.

submit_tests принимает только items и exclusions. Metadata/хеши добавит сервер.
Отправка проекта не подтверждает полноту качества и не означает создания Qase-кейсов.
