# Codex diploma eval report

Pass rate: 0.00% (0/1 selected logical cases).

| Case | Result |
| --- | --- |
| E01 | FAIL |

Subcases: E01=FAIL

Workflow model: gpt-6.3-astra; Judge: codex/gpt-6.1-terra.
ERROR и NOT_RUN включены в знаменатель. E07 требует PASS всех E07A/B/C.
Live mode requests one Codex orchestrator with MCP delegation and a different Judge model; transport attempts and completion are counted separately.
Observed workflow/Judge CLI attempts: 4/1.
Completed workflow/Judge CLI sessions: 3/1.
Failed workflow/Judge attempts: 1/0.
Unverified workflow/Judge attempts: 0/0.
CLI completion means exit code 0 without transport errors; it does not determine case/Judge PASS.
Public JSONL warnings/errors: 0/1.
stderr WARN/ERROR lines: 14/1 in available diagnostics; sessions without stderr diagnostics: 0.
Unreadable transport files: 0; opaque exec wrappers: 18.
stderr diagnostics do not independently determine PASS/FAIL. Missing diagnostics are not proof of zero warnings.
Local mock data/behavior; one Codex orchestrator selects specialists via MCP delegate. Python enforces admission limits and executes requested calls; OpenCode workflow remains separate.
Codex uses opaque Code Mode wrappers. SQLite proves recorded MCP operations, not absence of every possible unrecorded nested tool attempt.
Confluence/Jira/Qase are local mocks; real integrations are not tested.
This does not satisfy the diploma requirement to use OpenCode. No manual model-artifact corrections.
