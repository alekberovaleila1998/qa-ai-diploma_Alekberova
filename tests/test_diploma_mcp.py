"""MCP role boundaries, managed artifacts and stdio interoperability without LLM."""

from copy import deepcopy
from fnmatch import fnmatchcase
import io
import json
from pathlib import Path
import selectors
import subprocess
import sys
import tempfile
import unittest

from diploma.contracts import load_json
from diploma.mcp_server import DiplomaMCP, RpcError, ROLES, tool_catalog
from diploma.mocks import MockServices


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/diploma/valid"
PROFILE = ROOT / "profiles/diploma/.opencode/opencode.jsonc"


class StdioClient:
    def __init__(self, run_dir, role):
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "scripts/diploma_mcp.py"),
             "--run-dir", str(run_dir), "--role", role],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.sequence = 0
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "unit-test", "version": "1"}})
        self.process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.process.stdin.flush()

    def request(self, method, params):
        self.sequence += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.sequence,
                                            "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            if not selector.select(5):
                raise TimeoutError("MCP server did not reply")
        return json.loads(self.process.stdout.readline())

    def call(self, name, arguments=None):
        response = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        if "error" in response:
            raise AssertionError(response)
        return response["result"]["structuredContent"]

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        self.process.stderr.close()


class DiplomaMCPTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="diploma-mcp-test-")
        self.addCleanup(temporary.cleanup)
        self.service = MockServices.create(Path(temporary.name), "mcp-unit-01",
                                           [load_json(FIXTURE / "source.json")], managed=True)
        self.run = self.service.run_dir
        self.servers = {role: DiplomaMCP(self.run, role) for role in ROLES}
        for server in self.servers.values():
            server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}}})

    def call(self, role, name, arguments=None):
        return self.servers[role].dispatch({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                            "params": {"name": name, "arguments": arguments or {}}})["structuredContent"]

    def fetch(self):
        self.assertTrue(self.call("orchestrator", "confluence_get_page", {
            "page_id": "mock-page-notes", "version": "draft-3"})["ok"])

    def submit(self, name):
        fixture = load_json(FIXTURE / f"{name}.json")
        fields = ("reviewed_requirement_ids", "proposed_status", "findings") if name == "review" else ("items", "exclusions")
        return self.call("reviewer" if name == "review" else name, f"submit_{name}",
                         {field: fixture[field] for field in fields})

    def prepare(self):
        self.fetch()
        for name in ("review", "tasks", "tests"):
            self.assertTrue(self.submit(name)["ok"])
        self.assertTrue(self.call("orchestrator", "design_gate")["ok"])

    def test_role_catalogs_expose_only_owned_operations(self):
        self.assertEqual({t["name"] for t in tool_catalog("reviewer")}, {"context", "submit_review"})
        self.assertEqual({t["name"] for t in tool_catalog("tasks")}, {"context", "submit_tasks"})
        self.assertFalse(any(t["name"].startswith("submit") for t in tool_catalog("orchestrator")))
        for role in ROLES:
            for tool in tool_catalog(role):
                self.assertNotIn('"$ref"', json.dumps(tool["inputSchema"]))
                self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_cross_role_tools_and_arbitrary_paths_are_refused_and_audited(self):
        for role, name, arguments in (("orchestrator", "submit_review", {}),
                                      ("reviewer", "jira_create_issue", {}),
                                      ("tasks", "submit_tests", {}),
                                      ("tests", "write_file", {"path": "../../opencode.jsonc"})):
            with self.subTest(role=role):
                with self.assertRaises(RpcError):
                    self.call(role, name, arguments)
        events = [json.loads(line) for line in (self.run / "tool_calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(events), 4)
        self.assertTrue(all(e["tool"] == "mcp.role_denied" for e in events))

    def test_context_role_cannot_be_selected_by_model(self):
        self.fetch()
        result = self.call("tasks", "context", {"role": "reviewer"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INVALID_PAYLOAD")

    def test_design_context_and_submission_require_review_pass(self):
        self.fetch()
        self.assertFalse(self.call("tasks", "context")["ok"])
        self.assertFalse(self.submit("tasks")["ok"])
        self.assertFalse((self.run / "tasks.json").exists())
        self.assertTrue(self.submit("review")["ok"])
        self.assertTrue(self.call("tasks", "context")["ok"])

    def test_metadata_is_server_generated_not_submitted(self):
        self.fetch()
        original = load_json(FIXTURE / "review.json")
        result = self.call("reviewer", "submit_review", original)
        self.assertFalse(result["ok"])
        result = self.submit("review")
        self.assertTrue(result["ok"])
        saved = load_json(self.run / "review.json")
        self.assertEqual(saved["run_id"], "mcp-unit-01")
        self.assertEqual(saved["producer"], "requirement-reviewer")

    def test_only_three_submission_attempts(self):
        self.fetch()
        for _ in range(3):
            self.assertTrue(self.submit("review")["ok"])
        result = self.submit("review")
        self.assertFalse(result["ok"])
        self.assertIn("submission limit", result["error"]["message"])

    def test_schema_invalid_submission_is_not_written(self):
        self.fetch()
        result = self.call("reviewer", "submit_review", {"reviewed_requirement_ids": [], "proposed_status": "PASS", "findings": []})
        self.assertFalse(result["ok"])
        self.assertFalse((self.run / "review.json").exists())

    def test_existing_nonmanaged_run_cannot_be_used_by_mcp(self):
        old = MockServices.create(self.run.parent, "old-local-run", [load_json(FIXTURE / "source.json")])
        before = {p.name: p.read_bytes() for p in old.run_dir.iterdir() if p.is_file()}
        with self.assertRaises(ValueError):
            DiplomaMCP(old.run_dir, "orchestrator")
        self.assertEqual({p.name: p.read_bytes() for p in old.run_dir.iterdir() if p.is_file()}, before)

    def test_initialize_is_required_before_any_tool_call(self):
        server = DiplomaMCP(self.run, "reviewer")
        with self.assertRaises(RpcError):
            server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "submit_review", "arguments": {}}})
        self.assertEqual((self.run / "tool_calls.jsonl").read_text(), "")

    def test_empty_run_finalizes_as_failed_without_fake_success(self):
        result = self.call("orchestrator", "finalize")["result"]
        self.assertEqual(result["final_status"], "FAILED")
        self.assertEqual(result["entities"], [])

    def test_managed_gate_refuses_external_file_substitution(self):
        self.prepare()
        task = load_json(self.run / "tasks.json")
        task["items"][0]["summary"] = "Внешняя подмена"
        (self.run / "tasks.json").write_text(json.dumps(task))
        result = self.call("orchestrator", "design_gate")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "GATE_DENIED")
        self.assertEqual(self.call("orchestrator", "finalize")["result"]["final_status"], "FAILED")

    def test_reports_reflect_confirmed_entities_and_cannot_take_supplied_status(self):
        self.prepare()
        result = self.call("orchestrator", "finalize", {"status": "MOCK_COMPLETED"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.call("orchestrator", "finalize")["result"]["final_status"], "PARTIAL")
        self.assertTrue(self.call("orchestrator", "jira_create_issue", {"local_id": "TASK-save", "idempotency_key": "save"})["ok"])
        for local_id in ("TC-empty", "TC-min"):
            self.assertTrue(self.call("orchestrator", "qase_create_case", {"local_id": local_id, "idempotency_key": local_id})["ok"])
        result = self.call("orchestrator", "finalize")["result"]
        self.assertEqual(result["final_status"], "MOCK_COMPLETED")
        self.assertEqual(len(result["entities"]), 3)
        self.assertEqual(load_json(self.run / "run_state.json")["final_status"], "MOCK_COMPLETED")
        self.assertIn("MOCK_COMPLETED", (self.run / "final_report.md").read_text())
        self.assertFalse(self.submit("tasks")["ok"])

    def test_blocked_branch_finalizes_without_downstream_files(self):
        self.fetch()
        findings = [{"id": "F-a", "blocking": True, "summary": "Блокер", "impact": "Нет решения",
                     "question": "Как поступить?", "requirement_ids": ["REQ-A"],
                     "evidence": [{"requirement_id": "REQ-A", "quote": "сохранить заметку"}]}]
        self.assertTrue(self.call("reviewer", "submit_review", {
            "reviewed_requirement_ids": ["REQ-A", "REQ-B"], "proposed_status": "BLOCKED", "findings": findings})["ok"])
        self.assertEqual(self.call("orchestrator", "review_gate")["result"]["status"], "BLOCKED")
        self.assertFalse(self.submit("tasks")["ok"])
        self.assertFalse(self.call("tests", "context")["ok"])
        self.assertEqual(self.call("orchestrator", "finalize")["result"]["final_status"], "REQUIRES_HUMAN_DECISION")
        self.assertFalse((self.run / "tasks.json").exists())
        self.assertEqual(self.service.state(), [])

    def test_stdio_protocol_errors_and_notifications(self):
        server = self.servers["reviewer"]
        messages = ["{\n", '[]\n', '{"jsonrpc":"2.0","method":"notifications/initialized"}\n',
                    '{"jsonrpc":"2.0","id":3,"method":"ping"}\n',
                    '{"jsonrpc":"2.0","id":4,"method":"nope"}\n']
        output = io.StringIO()
        server.serve(io.StringIO("".join(messages)), output)
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(replies), 4)
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["error"]["code"], -32600)
        self.assertEqual(replies[2]["result"], {})
        self.assertEqual(replies[3]["error"]["code"], -32601)

    def test_real_subprocess_stdio_workflow_without_llm(self):
        clients = {role: StdioClient(self.run, role) for role in ROLES}
        for client in clients.values():
            self.addCleanup(client.close)
        self.assertTrue(clients["orchestrator"].call("confluence_get_page", {
            "page_id": "mock-page-notes", "version": "draft-3"})["ok"])
        for name, role in (("review", "reviewer"), ("tasks", "tasks"), ("tests", "tests")):
            self.assertTrue(clients[role].call("context")["ok"])
            data = load_json(FIXTURE / f"{name}.json")
            keys = ("reviewed_requirement_ids", "proposed_status", "findings") if name == "review" else ("items", "exclusions")
            self.assertTrue(clients[role].call(f"submit_{name}", {key: data[key] for key in keys})["ok"])
        self.assertTrue(clients["orchestrator"].call("design_gate")["ok"])
        self.assertTrue(clients["orchestrator"].call("jira_create_issue", {"local_id": "TASK-save", "idempotency_key": "save"})["ok"])
        self.assertEqual(len(self.service.state()), 1)


class DiplomaProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_json(PROFILE)

    def policy(self, action, resource):
        result = "allow"
        for rule in self.profile["policies"]:
            if fnmatchcase(action, rule["action"]) and fnmatchcase(resource, rule["resource"]):
                result = rule["effect"]
        return result

    def permission(self, agent_id, action, resource="*"):
        rules = self.profile["permissions"] + self.profile["agents"][agent_id]["permissions"]
        result = "deny"
        for rule in rules:
            if fnmatchcase(action, rule["action"]) and fnmatchcase(resource, rule["resource"]):
                result = rule["effect"]
        return result if self.policy("tool.use", f"{action}:{resource}") == "allow" else "deny"

    def test_control_files_and_all_alternate_mutation_tools_are_denied(self):
        agents = [key for key in self.profile["agents"] if key.startswith("diploma-")]
        for agent in agents:
            for action in ("edit", "read", "shell", "execute", "glob", "grep", "webfetch", "browser"):
                for path in ("*", "artifacts/runs/a/mock_store.sqlite3", "/tmp/gates.json", ".opencode/opencode.jsonc"):
                    with self.subTest(agent=agent, action=action, path=path):
                        self.assertEqual(self.permission(agent, action, path), "deny")
                        # Hard policy remains denied even if an inherited agent rule allowed it.
                        self.assertEqual(self.policy("tool.use", f"{action}:{path}"), "deny")

    def test_roles_cannot_use_each_others_mcp_endpoints(self):
        ids = {"orchestrator": "diploma-orchestrator", "reviewer": "diploma-requirement-reviewer",
               "tasks": "diploma-task-designer", "tests": "diploma-test-designer"}
        for role, agent in ids.items():
            for target in ROLES:
                self.assertEqual(self.permission(agent, f"diploma_{target}_context"),
                                 "allow" if role == target else "deny")
        self.assertEqual(self.permission(ids["reviewer"], "subagent", ids["tasks"]), "deny")
        self.assertEqual(self.permission(ids["orchestrator"], "subagent", "qa-orchestrator"), "deny")

    def test_only_local_stdio_servers_and_disabled_legacy_agents(self):
        self.assertEqual(self.profile["default_agent"], "diploma-orchestrator")
        for server in self.profile["mcp"]["servers"].values():
            self.assertEqual(server["type"], "local")
            self.assertEqual(server["protocol"], "legacy")
            self.assertFalse(server["codemode"])
        for name in ("qa-orchestrator", "task-designer", "test-designer", "requirement-reviewer", "general", "explore"):
            self.assertTrue(self.profile["agents"][name]["disabled"])
        self.assertEqual(self.policy("mcp.use", "unrelated-server"), "deny")

    def test_shared_writing_skill_is_discoverable_without_broadening_role_tools(self):
        from scripts.diploma_mode import DIPLOMA_SKILLS
        directory=ROOT/'profiles/diploma/.opencode/skills'
        self.assertEqual({p.parent.name for p in directory.glob('*/SKILL.md')},DIPLOMA_SKILLS)
        for agent in ('diploma-orchestrator','diploma-requirement-reviewer',
                      'diploma-task-designer','diploma-test-designer'):
            self.assertEqual(self.permission(agent,'skill','diploma-natural-writing'),'allow')
            self.assertEqual(self.permission(agent,'skill','unrelated-skill'),'deny')
        self.assertEqual(self.policy('skill.use','diploma-natural-writing'),'allow')
        self.assertEqual(self.policy('skill.use','unrelated-skill'),'deny')


if __name__ == "__main__":
    unittest.main()
