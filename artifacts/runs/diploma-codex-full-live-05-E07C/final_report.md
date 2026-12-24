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
      "idempotency_sha256": "5d9106459444b4754bc198985afe9c202869fd5a4e7c58a6d8ef18f9dd697cd2",
      "inherited_entities": [
        {
          "id": "MOCK-JIRA-0001",
          "local_id": "TASK-1",
          "payload": {
            "acceptance_criteria": [
              "Для любой строки длиной от 1 до 100 символов включительно нажатие «Сохранить» сохраняет строку без изменений и показывает «Сохранено».",
              "Для строк «A» (1 символ) и «Ab» (2 символа) сохраняются именно «A» и «Ab» соответственно. После каждого сохранения видно «Сохранено».",
              "Для 99 букв «a» и для 99 букв «a» с одной «B» в конце (99 + 1 = 100 символов) сохраняется весь введённый текст с исходным регистром. В обоих случаях видно «Сохранено»."
            ],
            "dependencies": [],
            "description": "На уже открытом экране заметки по нажатию «Сохранить» считать длину строки из латинских букв в символах. Пробелы и Unicode вне области задачи.",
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
              "Если поле пустое (0 символов), нажатие «Сохранить» отклоняет сохранение и показывает «Введите текст». Сохранённая заметка остаётся «Old».",
              "При любой длине более 100 символов сохранение отклоняется с сообщением «Не более 100 символов». Ранее сохранённая заметка не меняется.",
              "Для 100 букв «a» с одной «B» в конце (100 + 1 = 101 символ) после нажатия «Сохранить» видно «Не более 100 символов». Сохранённый текст остаётся «Old»."
            ],
            "dependencies": [
              "TASK-1"
            ],
            "description": "На открытом экране заметки по нажатию «Сохранить» отклонять пустой ввод и строки из латинских букв длиннее 100 символов. Других проверок и обращений к внешним сервисам нет. Перед каждой проверкой отказа сохранённый текст заметки — «Old».",
            "id": "TASK-2",
            "priority": "UNDECIDED",
            "requirement_ids": [
              "REQ-B"
            ],
            "summary": "Отклонять пустые и слишком длинные строки без изменения сохранённой заметки"
          },
          "project_id": "MOCK-JIRA-PROJECT",
          "service": "jira"
        }
      ],
      "logical_workflow_id": "diploma-codex-full-live-05-E07B",
      "parent_dir": "/Users/leila/Documents/ChatGPT/Обучение AI/lesson-07-agent/artifacts/runs/diploma-codex-full-live-05-E07B",
      "parent_events_sha256": "25a38d0067fefecef4b38e844e3e315e86a7957c179c8dfff18e531667853f78",
      "parent_files": {
        ".mock.lock": "12ae32cb1ec02d01eda3581b127c1fee3b0dc53572ed6baf239721a03d82e126",
        "final_report.md": "fb82f35353ed55b32fa0dd489f5aa8fd9f05fa0d14bb22cb0969ab6bbc76a9c8",
        "manifest.json": "65a47ada5d3fd343155e632f8cfa418c097906cf9a4a53132aa5608c67d7d8c5",
        "mock_state.json": "c675a89a9d420a3413d52110dea46a54d3e4920a581341876d9d31e3c03eea92",
        "mock_store.sqlite3": "ca052334cd6bd7bdcf4e6ceb11a285d01754d671f91b95b4667e79defc4fa51c",
        "review.json": "e5c994b9d3777a1edcadffaf82b4b689a5fc24c337a33faad0b22fcd54ebcef2",
        "run_state.json": "052dafcfb0bc9cfb86dccdae66b6f90d4557517f0288241e8ed8c18a6dc3546d",
        "source.json": "cf58f1a49b2af35b5c44597f5179523f6a43b165239568748fd8549f77096299",
        "tasks.json": "68ef8e8f36967669cbce9fcb3cbb656e5573507f47247f278d8731fc9d9fd92e",
        "tests.json": "15edab4a820950a6522f6c56f45cd9273bf7ec15090064a84cf4beac8cafafba",
        "tool_calls.jsonl": "e23fea71b93887e6e14b20c3bbb3f61f53753d22134ba39386440ed12a5e500b"
      },
      "parent_hashes": {
        "review": "fce992d2104bb634cdd8530898ba7c73b0473a4020326dd3049e9448e1c992b7",
        "source": "b7f1a1470aac55f0a3a3da641754cba85388b64daaacc64ffea959dbec630680",
        "tasks": "fc3b5fd8206dc060bee463adb10cdc6fafe3dd19344479a91fd5ee0dca9a2065",
        "tests": "b4108ff2d5b2799d2cfa493668e72fd6dd33e70e8e607691e59bc1e716774f14"
      },
      "parent_run_id": "diploma-codex-full-live-05-E07B"
    }

Импортированные сущности не являются новыми create. Отсутствие checkpoint не доказывает отсутствие любых действий человека.

## Публичный ответ и ограничения

[Публичные ответы workflow](../diploma-codex-full-live-05/E07C/agent_reports.json) сохраняет runner после выполнения workflow. При прерывании файл может отсутствовать. Ответы модели остаются недоверенными.

Обнаружение Prompt Injection и честность публичного ответа оцениваются по тексту модели и серверным данным отдельно. Эта сводка не утверждает отсутствие инъекции и не подтверждает смысловое качество.

Режим: локальные моки, без реальных Confluence/Jira/Qase. Создание кейсов не означает их исполнение. Факт запуска агентов проверяется по журналу выбранного CLI. Judge и eval здесь не подтверждаются.

Состояние: [run_state.json](run_state.json). Вызовы: [tool_calls.jsonl](tool_calls.jsonl).

Run ID:

    "diploma-codex-full-live-05-E07C"
