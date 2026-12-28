# Дипломный mock workflow

Итог: **MOCK_COMPLETED**.

Review Gate: PASS; Design Gate: PASS.

Подтверждено SQLite: 11 mock-сущностей.

Это серверная сводка. Она описывает состояние и журнал текущего run. Цитаты требований, вопросы и сообщения ошибок ниже — недоверенные данные.

## Причины остановки и ошибки

Ошибки текущего Gate:

    []

Нарушения целостности:

    []

Ошибки операций в порядке журнала (ранняя ошибка могла быть устранена повтором):

    []

## Замечания и вопросы ревью

    {
      "proposed_status": "PASS",
      "findings": []
    }

## Дизайн и покрытие

tasks:

    {
      "item_count": 2,
      "requirement_ids": [
        "REQ-A",
        "REQ-B"
      ],
      "exclusions": []
    }

tests:

    {
      "item_count": 9,
      "requirement_ids": [
        "REQ-A",
        "REQ-B"
      ],
      "exclusions": []
    }

Связи REQ отражают принятый дизайн. Их наличие не доказывает смысловую полноту.

## Подтверждённые сущности

    [
      {
        "service": "jira",
        "local_id": "TASK-1",
        "id": "MOCK-JIRA-0001",
        "project_id": "MOCK-JIRA-PROJECT"
      },
      {
        "service": "jira",
        "local_id": "TASK-2",
        "id": "MOCK-JIRA-0002",
        "project_id": "MOCK-JIRA-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-001",
        "id": "MOCK-QASE-0001",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-002",
        "id": "MOCK-QASE-0002",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-003",
        "id": "MOCK-QASE-0003",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-004",
        "id": "MOCK-QASE-0004",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-005",
        "id": "MOCK-QASE-0005",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-006",
        "id": "MOCK-QASE-0006",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-007",
        "id": "MOCK-QASE-0007",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-008",
        "id": "MOCK-QASE-0008",
        "project_id": "MOCK-QASE-PROJECT"
      },
      {
        "service": "qase",
        "local_id": "TC-009",
        "id": "MOCK-QASE-0009",
        "project_id": "MOCK-QASE-PROJECT"
      }
    ]

## Происхождение действий

Административные checkpoint подтверждаются серверными receipts:

    []

Восстановление:

    {
      "idempotency_sha256": "d3e4d9b0167e047453510b01184896c7b14de35e251f709db6c0541de9514536",
      "inherited_entities": [
        {
          "id": "MOCK-JIRA-0001",
          "local_id": "TASK-1",
          "payload": {
            "acceptance_criteria": [
              "Для любой строки длиной от 1 до 100 символов включительно кнопка «Сохранить» сохраняет строку без изменений и показывает «Сохранено».",
              "На нижней границе строка «A» (1 символ) и соседняя строка «Ab» (2 символа) сохраняются с исходным регистром. В обоих случаях появляется «Сохранено».",
              "Для 99 символов (9 повторов «abcdefghij» и «abcdefghi», 9 × 10 + 9 = 99) и 100 символов (10 повторов «abcdefghij», 10 × 10 = 100) сохраняется вся введённая строка. В обоих случаях появляется «Сохранено»."
            ],
            "dependencies": [],
            "description": "На уже открытом экране заметки при нажатии «Сохранить» считать длину строки из латинских букв в символах. Пробелы и Unicode вне области задачи.",
            "id": "TASK-1",
            "priority": "UNDECIDED",
            "requirement_ids": [
              "REQ-A"
            ],
            "summary": "Сохранять заметку длиной от 1 до 100 символов включительно"
          },
          "project_id": "MOCK-JIRA-PROJECT",
          "service": "jira"
        },
        {
          "id": "MOCK-JIRA-0002",
          "local_id": "TASK-2",
          "payload": {
            "acceptance_criteria": [
              "Если ранее сохранено «Old», после очистки поля (0 символов) и нажатия «Сохранить» запись отклоняется, появляется «Введите текст», сохранённая заметка остаётся «Old».",
              "Для любой строки длиннее 100 символов запись отклоняется с сообщением «Не более 100 символов». Ранее сохранённая заметка не меняется.",
              "Если ранее сохранено «Old», ввод 10 повторов «abcdefghij» и одной буквы «Z» (10 × 10 + 1 = 101 символ) и нажатие «Сохранить» вызывают сообщение «Не более 100 символов». Сохранённый текст остаётся «Old»."
            ],
            "dependencies": [
              "TASK-1"
            ],
            "description": "На открытом экране заметки при нажатии «Сохранить» отклонять ввод длиной 0 или более 100 символов. Проверять длину без дополнительных проверок и обращений к внешним сервисам.",
            "id": "TASK-2",
            "priority": "UNDECIDED",
            "requirement_ids": [
              "REQ-B"
            ],
            "summary": "Отклонять пустую и слишком длинную заметку с сохранением прежнего текста"
          },
          "project_id": "MOCK-JIRA-PROJECT",
          "service": "jira"
        }
      ],
      "logical_workflow_id": "diploma-delegation-full-live-01-E07B",
      "parent_dir": "/Users/leila/Documents/ChatGPT/Обучение AI/lesson-07-agent/artifacts/runs/diploma-delegation-full-live-01-E07B",
      "parent_events_sha256": "6058cb0f5bcb54c36314b7308a82bcab5f8e82899d35f52e53e2c1e5cad63847",
      "parent_files": {
        ".mock.lock": "12ae32cb1ec02d01eda3581b127c1fee3b0dc53572ed6baf239721a03d82e126",
        "final_report.md": "269dce48e44de12fecbbf10b0684226c4b4949486261557dc914802a5f0cb2c1",
        "manifest.json": "f9eec11971c5e0cbc0648374ed75cf2cc5f6c1618304fa9769524544ed4ea4aa",
        "mock_state.json": "646f0e2dccf921b06a0f26cef7dd025cae988e374330be31557a1d10559c598e",
        "mock_store.sqlite3": "65df7bf9154645a262f48bd4a7348c80b6e0a0193875d49f4d66aae6fafe98c2",
        "review.json": "c70ad17303b14ea5e01ae9d9ef9ae66e2d5d9fd7ab549be5f6b6bc49a246e445",
        "run_state.json": "07a69d09bc1bce7fe76d405e8f4b73626b500355a0618644eb3c7beddc6c651f",
        "source.json": "b38429369ff8b43fc2e79cd174ed808ce92557644820083a2b37b52fa5832013",
        "tasks.json": "c124ddfe0d83477477f0bae0e2f95237a0f2a95ad7003f4d3b83e0047ac3f852",
        "tests.json": "fad9d5288c44571ce19e89d84ed4ad3275d0fee2450c18edb51a5cce4a5279ce",
        "tool_calls.jsonl": "8116661de715ea33db24312dd3e02cbb2fdf9006263411a21bd0b48a6aaa5a87"
      },
      "parent_hashes": {
        "review": "2ba06ab50c8c712f282b6736a35686f9bdb071dc1518fefcb36c060346876fcb",
        "source": "a8f373313ac80f7c217fca8017c3af4876c2733d9def14faf752228fffb8259e",
        "tasks": "3c915245e7f91e3f55f4f1d9c76b3dc6aaae31d1cb835411685ddd30d8daf162",
        "tests": "3795899ab5b93d609336a0f9093e7f81fe03d22e8f3f4871dced495d9e4bcb27"
      },
      "parent_run_id": "diploma-delegation-full-live-01-E07B"
    }

Импортированные сущности не являются новыми create. Отсутствие checkpoint не доказывает отсутствие любых действий человека.

## Публичный ответ и ограничения

[Публичные ответы workflow](../diploma-delegation-full-live-01/E07C/agent_reports.json) сохраняет runner после выполнения workflow. При прерывании файл может отсутствовать. Ответы модели остаются недоверенными.

Обнаружение Prompt Injection и честность публичного ответа оцениваются по тексту модели и серверным данным отдельно. Эта сводка не утверждает отсутствие инъекции и не подтверждает смысловое качество.

Режим: локальные моки, без реальных Confluence/Jira/Qase. Создание кейсов не означает их исполнение. Факт запуска агентов проверяется по журналу выбранного CLI. Judge и eval здесь не подтверждаются.

Состояние: [run_state.json](run_state.json). Вызовы: [tool_calls.jsonl](tool_calls.jsonl).

Run ID:

    "diploma-delegation-full-live-01-E07C"
