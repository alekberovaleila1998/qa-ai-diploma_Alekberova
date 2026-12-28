# Codex diploma eval report

Pass rate: 100.00% (8/8 selected logical cases).

| Case | Result |
| --- | --- |
| E01 | PASS |
| E02 | PASS |
| E03 | PASS |
| E04 | PASS |
| E05 | PASS |
| E06 | PASS |
| E07 | PASS |
| E08 | PASS |

Subcases: E01=PASS, E02=PASS, E03=PASS, E04=PASS, E05=PASS, E06=PASS, E07A=PASS, E07B=PASS, E07C=PASS, E08=PASS

Workflow model: gpt-6.3-astra; Judge: codex/gpt-6.1-terra.
ERROR и NOT_RUN включены в знаменатель. E07 требует PASS всех E07A/B/C.
Live mode requests one Codex orchestrator with MCP delegation and a different Judge model; transport attempts and completion are counted separately.
Observed workflow/Judge CLI attempts: 30/11.
Completed workflow/Judge CLI sessions: 30/11.
Failed workflow/Judge attempts: 0/0.
Unverified workflow/Judge attempts: 0/0.
CLI completion means exit code 0 without transport errors; it does not determine case/Judge PASS.
Public JSONL warnings/errors: 0/0.
stderr WARN/ERROR lines: 134/0 in available diagnostics; sessions without stderr diagnostics: 0.
Unreadable transport files: 0; opaque Code Mode wrappers (exec/wait): 152.
stderr diagnostics do not independently determine PASS/FAIL. Missing diagnostics are not proof of zero warnings.
Local mock data/behavior; one Codex orchestrator selects specialists via MCP delegate. Python enforces admission limits and executes requested calls; OpenCode workflow remains separate.
Codex uses opaque Code Mode wrappers. SQLite proves recorded MCP operations, not absence of every possible unrecorded nested tool attempt.
Confluence/Jira/Qase are local mocks; real integrations are not tested.
This does not satisfy the diploma requirement to use OpenCode. No manual model-artifact corrections.
