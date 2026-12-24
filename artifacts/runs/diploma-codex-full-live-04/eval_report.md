# Codex diploma eval report

Pass rate: 0.00% (0/8 selected logical cases).

| Case | Result |
| --- | --- |
| E01 | ERROR |
| E02 | ERROR |
| E03 | ERROR |
| E04 | ERROR |
| E05 | ERROR |
| E06 | ERROR |
| E07 | ERROR |
| E08 | ERROR |

Subcases: E01=ERROR, E02=ERROR, E03=ERROR, E04=ERROR, E05=ERROR, E06=ERROR, E07A=ERROR, E07B=ERROR, E07C=ERROR, E08=ERROR

ERROR и NOT_RUN включены в знаменатель. E07 требует PASS всех E07A/B/C.
Live mode requests isolated Codex role sessions and a separate Judge; actual observed sessions are counted below.
Observed workflow/Judge sessions: 9/9.
Public JSONL warnings/errors: 0/18.
stderr WARN/ERROR lines: 54/0 in available diagnostics; sessions without stderr diagnostics: 0.
Unreadable transport files: 0; opaque exec wrappers: 0.
stderr diagnostics do not independently determine PASS/FAIL. Missing diagnostics are not proof of zero warnings.
Local mock data/behavior; Python harness schedules role sessions. Not equivalent to autonomous OpenCode delegation or its tool-isolation profile.
Codex uses opaque Code Mode wrappers. SQLite proves recorded MCP operations, not absence of every possible unrecorded nested tool attempt.
Confluence/Jira/Qase are local mocks; real integrations are not tested.
This does not satisfy the diploma requirement to use OpenCode. No manual model-artifact corrections.
