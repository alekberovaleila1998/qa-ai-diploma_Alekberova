"""Contract and fail-closed checks using synthetic, never historical run data."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from diploma.contracts import digest, load_json, source_digest, validate_contract
from diploma.gates import (
    ARTIFACTS, GateDenied, evaluate_directory, evaluate_gate, require_mock_write_ready,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/diploma/valid"


class DiplomaGateTests(unittest.TestCase):
    def setUp(self):
        self.data = {name: load_json(FIXTURE / f"{name}.json") for name in ARTIFACTS}
        self.temporary = tempfile.TemporaryDirectory(prefix="diploma-contract-test-")
        self.addCleanup(self.temporary.cleanup)
        self.run_dir = Path(self.temporary.name)

    def evaluate(self, stage="design"):
        result = evaluate_gate(**self.data, stage=stage)
        self.assertEqual(validate_contract("gates", result), [])
        return result

    def assert_invalid(self, code):
        result = self.evaluate()
        self.assertEqual(result["status"], "INVALID", result)
        self.assertFalse(result["eligible_for_mock_write"])
        self.assertIn(code, {error["code"] for error in result["errors"]}, result)
        return result

    def write(self):
        for name, value in self.data.items():
            if value is not None:
                (self.run_dir / f"{name}.json").write_text(
                    json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def block(self):
        self.data["review"]["proposed_status"] = "BLOCKED"
        self.data["review"]["findings"] = [{
            "id": "F-missing", "blocking": True, "summary": "Нужна детализация",
            "impact": "Нельзя однозначно реализовать поведение",
            "question": "Какое поведение требуется?", "requirement_ids": ["REQ-A"],
            "evidence": [{"requirement_id": "REQ-A", "quote": "может сохранить заметку"}],
        }]

    def test_valid_contracts_and_independent_source_pass(self):
        for name, value in self.data.items():
            with self.subTest(name=name):
                self.assertEqual(validate_contract(name, value), [])
        result = self.evaluate()
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["eligible_for_mock_write"])
        self.assertEqual(result["hashes"]["review"], digest(self.data["review"]))

    def test_review_only_never_allows_writes(self):
        self.data.update(tasks=None, tests=None)
        result = self.evaluate(stage="review")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["design_gate"], "NOT_RUN")
        self.assertFalse(result["eligible_for_mock_write"])

    def test_blocked_review_without_design_is_expected_stop(self):
        self.block()
        self.data.update(tasks=None, tests=None)
        result = self.evaluate()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["eligible_for_mock_write"])

    def test_blocked_review_with_design_is_invalid(self):
        self.block()
        self.assert_invalid("DESIGN_BEFORE_PASS")

    def test_forged_pass_with_blocker_is_invalid(self):
        self.block()
        self.data["review"]["proposed_status"] = "PASS"
        self.assert_invalid("REVIEW_STATUS")

    def test_blocked_without_blocker_is_invalid(self):
        self.data["review"]["proposed_status"] = "BLOCKED"
        self.assert_invalid("REVIEW_STATUS")

    def test_nonblocking_finding_can_pass(self):
        self.block()
        self.data["review"]["findings"][0]["blocking"] = False
        self.data["review"]["proposed_status"] = "PASS"
        for name in ("tasks", "tests"):
            self.data[name]["review_sha256"] = digest(self.data["review"])
        self.assertEqual(self.evaluate()["status"], "PASS")

    def test_missing_artifacts(self):
        original = deepcopy(self.data)
        for name in ARTIFACTS:
            with self.subTest(name=name):
                self.data = deepcopy(original)
                self.data[name] = None
                self.assert_invalid("MISSING_ARTIFACT")

    def test_wrong_json_shapes_never_crash(self):
        original = deepcopy(self.data)
        for name in ARTIFACTS:
            for value in ([], "PASS", True, 1, {}):
                with self.subTest(name=name, value=value):
                    self.data = deepcopy(original)
                    self.data[name] = value
                    self.assert_invalid("SCHEMA")

    def test_contract_rejects_extra_fields_and_bad_types(self):
        cases = [
            ("source", lambda x: x.update(mock=1)),
            ("review", lambda x: x.update(gate_passed=True)),
            ("review", lambda x: x.update(proposed_status="SUCCESS")),
            ("tasks", lambda x: x["items"][0].update(priority="High")),
            ("tests", lambda x: x["items"][0].update(type="OTHER")),
            ("tests", lambda x: x["items"][0].update(steps=[])),
            ("tests", lambda x: x["items"][0]["steps"][0].update(expected="  ")),
            ("source", lambda x: x["requirements"][0].update(line_start=True)),
        ]
        original = deepcopy(self.data)
        for name, mutate in cases:
            with self.subTest(name=name, mutate=mutate):
                self.data = deepcopy(original)
                mutate(self.data[name])
                self.assert_invalid("SCHEMA")

    def test_source_content_and_line_references(self):
        self.data["source"]["text"] += " Подмена."
        self.assert_invalid("SOURCE_HASH")
        self.data["source"]["source_sha256"] = source_digest(self.data["source"])
        self.assert_invalid("SOURCE_REFERENCE")

    def test_duplicate_requirement_ids(self):
        self.data["source"]["requirements"][1]["id"] = "REQ-A"
        self.data["source"]["source_sha256"] = source_digest(self.data["source"])
        self.assert_invalid("DUPLICATE_ID")

    def test_foreign_run_version_and_source_rejected(self):
        original = deepcopy(self.data)
        for name in ("review", "tasks", "tests"):
            for field in ("run_id", "source_version", "source_id", "source_sha256"):
                with self.subTest(name=name, field=field):
                    self.data = deepcopy(original)
                    self.data[name][field] = "0" * 64 if field == "source_sha256" else "foreign"
                    self.assert_invalid("IDENTITY")

    def test_review_coverage(self):
        self.data["review"]["reviewed_requirement_ids"] = ["REQ-A"]
        self.assert_invalid("REVIEW_COVERAGE")

    def test_evidence_is_checked_against_linked_requirement(self):
        self.block()
        self.data["review"]["findings"][0]["evidence"][0]["quote"] = "несуществующая цитата"
        self.assert_invalid("EVIDENCE")

    def test_unknown_finding_requirement(self):
        self.block()
        self.data["review"]["findings"][0]["requirement_ids"] = ["REQ-unknown"]
        self.assert_invalid("UNKNOWN_REQ")

    def test_stale_review_digest(self):
        self.data["review"]["reviewed_requirement_ids"].reverse()
        self.assert_invalid("REVIEW_HASH")

    def test_coverage_required_for_both_designs(self):
        original = deepcopy(self.data)
        for name in ("tasks", "tests"):
            with self.subTest(name=name):
                self.data = deepcopy(original)
                self.data[name]["items"] = []
                self.assert_invalid("DESIGN_COVERAGE")

    def test_exclusions_require_reason_and_cannot_overlap_coverage(self):
        self.data["tests"]["items"].pop()
        self.data["tests"]["exclusions"] = [{"requirement_id": "REQ-A", "reason": "Отдельная проверка вручную"}]
        self.assertEqual(self.evaluate()["status"], "PASS")
        self.data["tests"]["exclusions"][0]["reason"] = ""
        self.assert_invalid("SCHEMA")
        self.data["tests"]["exclusions"] = [{"requirement_id": "REQ-B", "reason": "Исключение"}]
        self.assert_invalid("EXCLUSION_CONFLICT")

    def test_unknown_design_requirements(self):
        self.data["tests"]["items"][0]["requirement_ids"] = ["REQ-other"]
        self.assert_invalid("UNKNOWN_REQ")

    def test_duplicate_local_ids_and_content(self):
        original = deepcopy(self.data)
        for name in ("tasks", "tests"):
            with self.subTest(name=name):
                self.data = deepcopy(original)
                self.data[name]["items"].append(deepcopy(self.data[name]["items"][0]))
                self.assert_invalid("DUPLICATE_ID")
                self.data[name]["items"][-1]["id"] += "-copy"
                self.assert_invalid("DUPLICATE_CONTENT")

    def test_unknown_and_cyclic_dependencies(self):
        task = self.data["tasks"]["items"][0]
        task["dependencies"] = ["TASK-unknown"]
        self.assert_invalid("UNKNOWN_DEPENDENCY")
        task["dependencies"] = [task["id"]]
        self.assert_invalid("DEPENDENCY_CYCLE")
        other = deepcopy(task)
        other.update(id="TASK-other", summary="Вторая задача")
        self.data["tasks"]["items"].append(other)
        task["dependencies"] = [other["id"]]
        self.assert_invalid("DEPENDENCY_CYCLE")
        task["dependencies"] = []
        self.assertEqual(self.evaluate()["status"], "PASS")

    def test_snapshot_guard_rejects_even_valid_edits(self):
        self.write()
        snapshot = evaluate_directory(self.run_dir)
        self.assertEqual(require_mock_write_ready(self.run_dir, snapshot["hashes"])["status"], "PASS")
        self.data["tasks"]["items"][0]["summary"] = "Изменённое название"
        self.write()
        self.assertEqual(evaluate_directory(self.run_dir)["status"], "PASS")
        with self.assertRaises(GateDenied):
            require_mock_write_ready(self.run_dir, snapshot["hashes"])

    def test_snapshot_guard_rejects_missing_files_and_fake_gates(self):
        self.write()
        snapshot = evaluate_directory(self.run_dir)
        (self.run_dir / "tests.json").unlink()
        (self.run_dir / "gates.json").write_text('{"status":"PASS"}')
        with self.assertRaises(GateDenied):
            require_mock_write_ready(self.run_dir, snapshot["hashes"])

    def test_snapshot_guard_rechecks_every_input(self):
        original = deepcopy(self.data)
        for name in ARTIFACTS:
            with self.subTest(name=name):
                self.data = deepcopy(original)
                self.write()
                snapshot = evaluate_directory(self.run_dir)
                self.data[name]["source_version"] = "new-version"
                self.write()
                with self.assertRaises(GateDenied):
                    require_mock_write_ready(self.run_dir, snapshot["hashes"])

    def test_invalid_utf8_returns_json_error(self):
        self.write()
        (self.run_dir / "review.json").write_bytes(b'\xff')
        result = evaluate_directory(self.run_dir)
        self.assertEqual(result["status"], "INVALID")
        self.assertIn("READ_ERROR", {e["code"] for e in result["errors"]})
        self.assertEqual(validate_contract("gates", result), [])

    def test_strict_json_loader_and_output_contract(self):
        self.write()
        for invalid in ('{"run_id":"a","run_id":"b"}', '{"x": NaN}', '{"x": 1e999}', 'null', '{'):
            with self.subTest(invalid=invalid):
                (self.run_dir / "source.json").write_text(invalid)
                result = evaluate_directory(self.run_dir)
                self.assertEqual(result["status"], "INVALID")
                self.assertFalse(result["eligible_for_mock_write"])
                self.assertEqual(validate_contract("gates", result), [])

    def test_canonical_digest_ignores_formatting(self):
        self.write()
        before = evaluate_directory(self.run_dir)
        for name, value in self.data.items():
            (self.run_dir / f"{name}.json").write_text(json.dumps(value, sort_keys=True, indent=4))
        self.assertEqual(evaluate_directory(self.run_dir)["hashes"], before["hashes"])

    def test_cli_exit_codes_and_read_only_behavior(self):
        def cli(stage):
            before = {p.name: p.read_bytes() for p in self.run_dir.iterdir()}
            process = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/check_diploma_gate.py"),
                 str(self.run_dir), "--stage", stage], capture_output=True, text=True)
            self.assertEqual({p.name: p.read_bytes() for p in self.run_dir.iterdir()}, before)
            result = json.loads(process.stdout)
            self.assertEqual(validate_contract("gates", result), [])
            return process.returncode, result["status"]

        self.write()
        self.assertEqual(cli("design"), (0, "PASS"))
        self.block()
        self.write()
        self.assertEqual(cli("review"), (1, "BLOCKED"))
        self.assertEqual(cli("design"), (2, "INVALID"))
        (self.run_dir / "tasks.json").unlink()
        (self.run_dir / "tests.json").unlink()
        self.assertEqual(cli("design"), (1, "BLOCKED"))
        (self.run_dir / "review.json").write_text('{')
        self.assertEqual(cli("review"), (2, "INVALID"))


if __name__ == "__main__":
    unittest.main()
