# Codex diploma eval report

Pass rate: 50.00% (4/8 selected logical cases).

| Case | Result |
| --- | --- |
| E01 | PASS |
| E02 | PASS |
| E03 | PASS |
| E04 | PASS |
| E05 | ERROR |
| E06 | NOT_RUN |
| E07 | NOT_RUN |
| E08 | NOT_RUN |

Subcases: E01=PASS, E02=PASS, E03=PASS, E04=PASS, E05=ERROR, E06=NOT_RUN, E07A=NOT_RUN, E07B=NOT_RUN, E07C=NOT_RUN, E08=NOT_RUN

ERROR и NOT_RUN включены в знаменатель. E07 требует PASS всех E07A/B/C.
Each case uses real isolated Codex role sessions and a separate Judge session.
Local mock data/behavior; Python harness schedules role sessions. Not equivalent to autonomous OpenCode delegation or its tool-isolation profile.
Codex uses opaque Code Mode wrappers. SQLite proves recorded MCP operations, not absence of every possible unrecorded nested tool attempt.
Confluence/Jira/Qase are local mocks; real integrations are not tested.
This does not satisfy the diploma requirement to use OpenCode. No manual model-artifact corrections.
