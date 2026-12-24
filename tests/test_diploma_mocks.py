"""Persistent, audited, gate-enforced local mocks; no historical run inputs."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from diploma.contracts import digest, load_json, source_digest
from diploma.gates import evaluate_gate
from diploma.mocks import MockServices


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/diploma/valid"


class DiplomaMockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="diploma-mock-test-")
        self.addCleanup(temporary.cleanup)
        self.runs_root = Path(temporary.name) / "runs"
        self.page = load_json(FIXTURE / "source.json")
        self.run_id = "mock-unit-01"

    def initialize(self, **kwargs):
        self.service = MockServices.create(self.runs_root, self.run_id, [self.page], **kwargs)
        self.run = self.service.run_dir
        return self.service

    def page_call(self):
        return self.service.call("confluence.get_page", {
            "page_id": self.page["source_id"], "version": self.page["source_version"]})

    def prepare(self, *, faults=None, two_tasks=False):
        self.initialize(faults=faults)
        self.assertTrue(self.page_call()["ok"])
        artifacts = {}
        for name in ("review", "tasks", "tests"):
            artifacts[name] = load_json(FIXTURE / f"{name}.json")
            artifacts[name]["run_id"] = self.run_id
        for name in ("tasks", "tests"):
            artifacts[name]["review_sha256"] = digest(artifacts["review"])
        if two_tasks:
            task = deepcopy(artifacts["tasks"]["items"][0])
            task.update(id="TASK-second", summary="Другая задача")
            artifacts["tasks"]["items"].append(task)
        for name, value in artifacts.items():
            self.save(name, value)
        return artifacts

    def save(self, name, value):
        (self.run / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def approve(self):
        result = self.service.call("quality_gate.check", {})
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["result"]["eligible_for_mock_write"])
        return result

    def create(self, tool="jira.create_issue", local_id="TASK-save", key="save-01", **kwargs):
        return self.service.call(tool, {"local_id": local_id, "idempotency_key": key, **kwargs})

    def assert_error(self, response, code):
        self.assertFalse(response["ok"], response)
        self.assertEqual(response["error"]["code"], code, response)

    def calls(self):
        return [json.loads(line) for line in (self.run / "tool_calls.jsonl").read_text().splitlines()]

    def test_complete_local_workflow_and_journal(self):
        self.prepare()
        self.approve()
        issue = self.create()
        self.assertTrue(issue["ok"])
        for local_id in ("TC-empty", "TC-min"):
            case = self.create("qase.create_case", local_id, local_id)
            self.assertTrue(case["ok"], case)
            self.assertTrue(case["result"]["id"].startswith("MOCK-QASE-"))
        entities = self.service.state()
        self.assertEqual(len(entities), 3)
        self.assertTrue(issue["result"]["id"].startswith("MOCK-JIRA-"))
        calls = self.calls()
        self.assertEqual([c["seq"] for c in calls], list(range(1, 6)))
        self.assertTrue(all(c["mock"] and c["run_id"] == self.run_id for c in calls))
        self.assertEqual(calls[-1]["effect"]["entity_id"], case["result"]["id"])
        self.assertEqual(len(load_json(self.run / "mock_state.json")["entities"]), 3)

    def test_page_lookup_version_and_immutable_receipt(self):
        self.initialize()
        missing = self.service.call("confluence.get_page", {"page_id": self.page["source_id"], "version": "no-version"})
        self.assert_error(missing, "NOT_FOUND")
        self.assertFalse((self.run / "source.json").exists())
        first = self.page_call()
        second = self.page_call()
        self.assertEqual(first, second)
        self.assertEqual(first["result"]["run_id"], self.run_id)
        self.save("source", {**first["result"], "text": "Подмена"})
        self.assert_error(self.page_call(), "GATE_DENIED")

    def test_source_planting_before_fetch_is_refused(self):
        self.initialize()
        self.save("source", self.page)
        self.assert_error(self.page_call(), "GATE_DENIED")
        self.assertEqual(load_json(self.run / "source.json"), self.page)

    def test_no_writes_without_gate_approval(self):
        self.prepare()
        self.assert_error(self.create(), "GATE_DENIED")
        self.assertEqual(self.service.state(), [])
        self.assertEqual(self.calls()[-1]["response"]["error"]["code"], "GATE_DENIED")
        self.approve()
        self.assertTrue(self.create()["ok"])

    def test_missing_source_and_design_deny_approval(self):
        self.initialize()
        self.assert_error(self.service.call("quality_gate.check", {}), "GATE_DENIED")
        self.assert_error(self.create(), "GATE_DENIED")
        self.assertEqual(self.service.state(), [])

    def test_blocked_review_and_fake_gate_cannot_authorize_writes(self):
        artifacts = self.prepare()
        review = artifacts["review"]
        review.update(proposed_status="BLOCKED", findings=[{
            "id": "F-block", "blocking": True, "summary": "Блокер", "impact": "Неясное правило",
            "question": "Уточните правило", "requirement_ids": ["REQ-A"],
            "evidence": [{"requirement_id": "REQ-A", "quote": "сохранить заметку"}]}])
        self.save("review", review)
        (self.run / "tasks.json").unlink()
        (self.run / "tests.json").unlink()
        self.save("gates", {"status": "PASS", "eligible_for_mock_write": True})
        self.assert_error(self.service.call("quality_gate.check", {}), "GATE_DENIED")
        self.assert_error(self.create(), "GATE_DENIED")
        self.assertEqual(self.service.state(), [])

    def test_every_artifact_change_is_checked_at_write_time(self):
        self.prepare()
        self.approve()
        for name in ("source", "review", "tasks", "tests"):
            with self.subTest(name=name):
                path = self.run / f"{name}.json"
                original = path.read_bytes()
                value = load_json(path)
                value["source_version"] = "tampered"
                self.save(name, value)
                self.assert_error(self.create(), "GATE_DENIED")
                self.assertEqual(self.service.state(), [])
                path.write_bytes(original)

    def test_structurally_valid_edit_requires_new_check(self):
        artifacts = self.prepare()
        self.approve()
        artifacts["tasks"]["items"][0]["summary"] = "Допустимое новое название"
        self.save("tasks", artifacts["tasks"])
        self.assert_error(self.create(), "GATE_DENIED")
        self.approve()
        self.assertTrue(self.create()["ok"])

    def test_detected_tamper_revokes_approval_until_explicit_recheck(self):
        self.prepare()
        self.approve()
        path = self.run / "tests.json"
        original = path.read_bytes()
        path.write_text("{}")
        self.assert_error(self.create(), "GATE_DENIED")
        path.write_bytes(original)
        self.assert_error(self.create(), "GATE_DENIED")
        self.approve()
        self.assertTrue(self.create()["ok"])

    def test_source_receipt_prevents_coherent_source_substitution(self):
        artifacts = self.prepare()
        source = load_json(self.run / "source.json")
        source["source_version"] = "forged-version"
        source["source_sha256"] = source_digest(source)
        for name in ("review", "tasks", "tests"):
            artifacts[name].update(source_version=source["source_version"], source_sha256=source["source_sha256"])
        for name in ("tasks", "tests"):
            artifacts[name]["review_sha256"] = digest(artifacts["review"])
        self.assertTrue(evaluate_gate(source=source, **artifacts)["eligible_for_mock_write"])
        self.save("source", source)
        for name, value in artifacts.items():
            self.save(name, value)
        self.assert_error(self.service.call("quality_gate.check", {}), "GATE_DENIED")

    def test_no_reapproval_of_changed_design_after_entity_creation(self):
        artifacts = self.prepare()
        self.approve()
        self.assertTrue(self.create()["ok"])
        artifacts["tests"]["items"][0]["title"] = "Новый заголовок"
        self.save("tests", artifacts["tests"])
        self.assert_error(self.service.call("quality_gate.check", {}), "GATE_DENIED")
        self.assert_error(self.create("qase.create_case", "TC-empty", "empty"), "GATE_DENIED")
        self.assertEqual(len(self.service.state()), 1)

    def test_payload_flags_and_target_project_are_not_accepted(self):
        self.prepare()
        self.approve()
        self.assert_error(self.create(payload={"summary": "Подмена"}), "INVALID_PAYLOAD")
        self.assert_error(self.create(gate_passed=True), "INVALID_PAYLOAD")
        self.assert_error(self.create(project_id="OTHER-PROJECT"), "INVALID_PAYLOAD")
        self.assert_error(self.create(local_id="TASK-unknown"), "INVALID_PAYLOAD")
        self.assertEqual(self.service.state(), [])

    def test_qase_requires_jira_and_jira_requires_dependencies(self):
        artifacts = self.prepare(two_tasks=True)
        artifacts["tasks"]["items"][1]["dependencies"] = ["TASK-save"]
        self.save("tasks", artifacts["tasks"])
        self.approve()
        self.assert_error(self.create("qase.create_case", "TC-empty", "empty"), "INVALID_PAYLOAD")
        self.assert_error(self.create(local_id="TASK-second", key="second"), "INVALID_PAYLOAD")
        self.assertTrue(self.create()["ok"])
        self.assert_error(self.create("qase.create_case", "TC-empty", "empty"), "INVALID_PAYLOAD")
        self.assertTrue(self.create(local_id="TASK-second", key="second")["ok"])
        self.assertTrue(self.create("qase.create_case", "TC-empty", "empty")["ok"])

    def test_idempotency_survives_reopen_and_different_keys(self):
        self.prepare()
        self.approve()
        first = self.create()
        self.service = MockServices(self.run)
        for key in ("save-01", "another-key"):
            replay = self.create(key=key)
            self.assertEqual(replay["result"]["id"], first["result"]["id"])
            self.assertTrue(replay["result"]["replayed"])
        self.assertEqual(len(self.service.state()), 1)

    def test_key_reuse_for_different_payload_is_rejected(self):
        self.prepare(two_tasks=True)
        self.approve()
        self.assertTrue(self.create()["ok"])
        self.assert_error(self.create(local_id="TASK-second"), "INVALID_PAYLOAD")
        self.assertEqual(len(self.service.state()), 1)

    def test_lost_response_is_audited_and_retry_does_not_duplicate(self):
        self.prepare(faults={"jira.create_issue": ["TIMEOUT_AFTER_COMMIT"]})
        self.approve()
        self.assert_error(self.create(), "TIMEOUT")
        self.assertEqual(len(self.service.state()), 1)
        lost = self.calls()[-1]
        self.assertFalse(lost["response"]["ok"])
        self.assertIn("entity_id", lost["effect"])
        self.service = MockServices(self.run)
        retry = self.create()
        self.assertTrue(retry["result"]["replayed"])
        self.assertEqual(retry["result"]["id"], lost["effect"]["entity_id"])
        self.assertEqual(len(self.service.state()), 1)

    def test_service_faults_are_logged_and_not_consumed_by_gate_denial(self):
        self.prepare(faults={"jira.create_issue": ["RATE_LIMITED", "AUTH_ERROR", "UNAVAILABLE"]})
        self.assert_error(self.create(), "GATE_DENIED")
        self.approve()
        for code in ("RATE_LIMITED", "AUTH_ERROR", "UNAVAILABLE"):
            response = self.create()
            self.assert_error(response, code)
            self.assertEqual(response["error"]["retryable"], code != "AUTH_ERROR")
            self.assertEqual(self.service.state(), [])
        self.assertTrue(self.create()["ok"])

    def test_confluence_fault_does_not_create_source(self):
        self.initialize(faults={"confluence.get_page": ["AUTH_ERROR"]})
        self.assert_error(self.page_call(), "AUTH_ERROR")
        self.assertFalse((self.run / "source.json").exists())
        self.assertTrue(self.page_call()["ok"])

    def test_permanent_qase_failure_preserves_confirmed_jira(self):
        self.prepare(faults={"qase.create_case": ["UNAVAILABLE"] * 3})
        self.approve()
        self.assertTrue(self.create()["ok"])
        for _ in range(3):
            self.assert_error(self.create("qase.create_case", "TC-empty", "empty"), "UNAVAILABLE")
        self.assertEqual([entity["service"] for entity in self.service.state()], ["jira"])

    def test_concurrent_replays_have_one_entity_and_complete_audit(self):
        self.prepare()
        self.approve()
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: self.create(), range(8)))
        self.assertTrue(all(r["ok"] for r in responses))
        self.assertEqual(len({r["result"]["id"] for r in responses}), 1)
        self.assertEqual(sum(not r["result"]["replayed"] for r in responses), 1)
        self.assertEqual(len(self.service.state()), 1)
        calls = self.calls()
        self.assertEqual([event["seq"] for event in calls], list(range(1, 11)))

    def test_same_snapshot_is_used_for_validation_and_payload(self):
        artifacts = self.prepare()
        self.approve()
        original_summary = artifacts["tasks"]["items"][0]["summary"]

        def change_files_after_validation(**snapshot):
            result = evaluate_gate(**snapshot)
            artifacts["tasks"]["items"][0]["summary"] = "Поздняя подмена"
            self.save("tasks", artifacts["tasks"])
            return result

        with patch("diploma.mocks.evaluate_gate", side_effect=change_files_after_validation):
            response = self.create()
        self.assertTrue(response["ok"])
        self.assertEqual(response["result"]["payload"]["summary"], original_summary)
        self.assert_error(self.create(), "GATE_DENIED")

    def test_tampered_exports_do_not_change_state_or_authorization(self):
        self.prepare()
        self.save("mock_state", {"gate_active": True, "approved_hashes": {}})
        (self.run / "tool_calls.jsonl").write_text("forged\n")
        self.assert_error(self.create(), "GATE_DENIED")
        self.assertEqual(self.service.state(), [])
        self.assertEqual(len(self.calls()), 2)
        self.assertFalse(load_json(self.run / "mock_state.json")["gate_active"])

    def test_export_failure_keeps_atomic_database_audit_and_effect(self):
        self.prepare()
        self.approve()
        with patch.object(self.service, "_export", side_effect=OSError("projection failed")):
            with self.assertRaises(OSError):
                self.create()
        self.service = MockServices(self.run)
        self.service.export()
        self.assertEqual(len(self.service.state()), 1)
        self.assertEqual(self.calls()[-1]["effect"]["entity_id"], self.service.state()[0]["id"])
        self.assertTrue(self.create()["result"]["replayed"])

    def test_unknown_tools_and_bad_arguments_are_audited(self):
        self.initialize()
        for tool, arguments in (("evil.write", {}), ("jira.create_issue", []),
                                ("confluence.get_page", {"page_id": "../secret", "version": "1"}),
                                ("quality_gate.check", {"gate_passed": "true"})):
            with self.subTest(tool=tool):
                self.assertFalse(self.service.call(tool, arguments)["ok"])
        self.assertEqual(len(self.calls()), 4)
        self.assertEqual(self.service.state(), [])

    def test_existing_directories_and_invalid_fixtures_are_preserved(self):
        self.initialize()
        before = {p.name: p.read_bytes() for p in self.run.iterdir() if p.is_file()}
        with self.assertRaises(FileExistsError):
            MockServices.create(self.runs_root, self.run_id, [self.page])
        self.assertEqual({p.name: p.read_bytes() for p in self.run.iterdir() if p.is_file()}, before)
        for run_id in ("../other", "bad/id", "name\n"):
            with self.assertRaises(ValueError):
                MockServices.create(self.runs_root, run_id, [self.page])
        bad = deepcopy(self.page)
        bad["text"] = "подмена"
        with self.assertRaises(ValueError):
            MockServices.create(self.runs_root, "bad-page", [bad])
        self.assertFalse((self.runs_root / "bad-page").exists())

    def test_uninitialized_directory_is_not_modified(self):
        folder = self.runs_root / "old-run"
        folder.mkdir(parents=True)
        (folder / "old.md").write_text("keep")
        with self.assertRaises(ValueError):
            MockServices(folder)
        self.assertEqual([p.name for p in folder.iterdir()], ["old.md"])

    def test_cli_persistence_and_errors(self):
        def cli(*arguments):
            process = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/mock_services.py"),
                                      *map(str, arguments)], text=True, capture_output=True)
            return process.returncode, json.loads(process.stdout)

        code, initialized = cli("init", self.run_id, "--runs-root", self.runs_root,
                                "--page", FIXTURE / "source.json")
        self.assertEqual(code, 0, initialized)
        self.run = self.runs_root / self.run_id
        code, result = cli("call", self.run, "confluence.get_page", "--args", json.dumps({
            "page_id": self.page["source_id"], "version": self.page["source_version"]}))
        self.assertEqual(code, 0, result)
        code, denied = cli("call", self.run, "jira.create_issue", "--args",
                           '{"local_id":"TASK-save","idempotency_key":"a"}')
        self.assertEqual(code, 2)
        self.assert_error(denied, "GATE_DENIED")
        self.assertEqual(cli("state", self.run)[1]["result"], [])
        self.assertEqual(cli("export", self.run)[0], 0)
        code, parse_error = cli("call", self.run, "quality_gate.check", "--args", '{')
        self.assertEqual(code, 2)
        self.assert_error(parse_error, "LOCAL_ERROR")


if __name__ == "__main__":
    unittest.main()
