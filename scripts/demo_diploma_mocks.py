#!/usr/bin/env python3
"""Deterministic mock smoke demo using manually prepared synthetic fixtures.

This does not run OpenCode agents or Judge and is not an autonomous eval result.
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from diploma.contracts import digest, load_json
from diploma.mocks import MockServices


def save(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    fixture = ROOT / "tests/fixtures/diploma/valid"
    page = load_json(fixture / "source.json")
    service = MockServices.create(ROOT / "artifacts/runs", args.run_id, [page],
                                  faults={"jira.create_issue": ["TIMEOUT_AFTER_COMMIT"]})
    run = service.run_dir
    save(run / "manifest.json", {
        "schema_version": "1.0", "run_id": args.run_id, "mode": "mock",
        "execution": "deterministic_offline_smoke", "artifact_author": "Codex synthetic fixtures",
        "agent_execution": False, "judge_execution": False, "real_integrations": False,
        "fixture": "tests/fixtures/diploma/valid", "purpose": "mock and Gate integration, not semantic eval",
    })
    response = service.call("confluence.get_page", {"page_id": page["source_id"], "version": page["source_version"]})
    if not response["ok"]:
        raise RuntimeError(response)
    review = load_json(fixture / "review.json")
    review["run_id"] = args.run_id
    save(run / "review.json", review)
    for name in ("tasks", "tests"):
        artifact = load_json(fixture / f"{name}.json")
        artifact.update(run_id=args.run_id, review_sha256=digest(review))
        save(run / f"{name}.json", artifact)
    arguments = {"local_id": "TASK-save", "idempotency_key": "demo-save"}
    denied = service.call("jira.create_issue", arguments)
    if denied.get("error", {}).get("code") != "GATE_DENIED":
        raise RuntimeError("write without approval was not denied")
    gate = service.call("quality_gate.check", {})
    if not gate["ok"]:
        raise RuntimeError(gate)
    save(run / "gates.json", gate["result"])
    timeout = service.call("jira.create_issue", arguments)
    if timeout.get("error", {}).get("code") != "TIMEOUT":
        raise RuntimeError("lost-response simulation did not occur")
    replay = service.call("jira.create_issue", arguments)
    if not replay["ok"] or not replay["result"]["replayed"]:
        raise RuntimeError("idempotent retry did not return the stored entity")
    for local_id in ("TC-empty", "TC-min"):
        response = service.call("qase.create_case", {"local_id": local_id, "idempotency_key": local_id})
        if not response["ok"]:
            raise RuntimeError(response)
    if len(service.state()) != 3:
        raise RuntimeError("unexpected entity count")
    with (run / "final_report.md").open("x", encoding="utf-8") as report:
        report.write("# Офлайн-проверка локальных моков\n\n"
                     "Результат: **OFFLINE_MOCK_SMOKE_PASS**.\n\n"
                     "Источник и проекты артефактов — вручную подготовленные Codex синтетические fixtures. "
                     "OpenCode-агенты, LLM-as-a-Judge и реальные сервисы не запускались. "
                     "Это не автономный eval и не оценка смысловой полноты модели.\n\n"
                     "Проверено фактическими вызовами Python-моков:\n\n"
                     "- Confluence mock вернул и сохранил источник.\n"
                     "- Запись до trusted Gate approval отклонена и попала в журнал.\n"
                     "- Оба общих Gate прошли; ответ сохранён в gates.json.\n"
                     "- Jira mock сохранил задачу, затем эмулировал потерю ответа.\n"
                     "- Повтор вернул тот же ID без дубля.\n"
                     "- Qase mock сохранил два тест-кейса после Jira.\n\n"
                     "Подтверждено чтением SQLite: 1 задача и 2 тест-кейса. "
                     "Журнал: tool_calls.jsonl; копия состояния: mock_state.json; "
                     "источник истины: mock_store.sqlite3. Старые запуски не изменялись.\n")
    print(json.dumps({"mock": True, "result": "OFFLINE_MOCK_SMOKE_PASS", "run_dir": str(run)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
