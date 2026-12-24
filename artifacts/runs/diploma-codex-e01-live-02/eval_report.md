# Experimental Codex E01

Result: PASS. Pass rate: 100% (one selected case).

Separate real Codex sessions for roles and Judge. Python harness schedules phases; autonomous orchestrator delegation is not tested. This does not satisfy the diploma requirement to use OpenCode.

Confluence/Jira/Qase are local mocks; real integrations are not tested. No manual changes to model artifacts. Raw JSONL and transport evidence are saved per session.

Codex uses Code Mode transport wrappers; JSONL may omit nested tool details. SQLite proves recorded MCP operations, not absence of every possible unrecorded nested tool attempt.
