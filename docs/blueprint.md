# Blueprint

Each stage ends with something that works and can be shown.

| Stage | What it adds | Status |
|---|---|---|
| 1. Core | Gateway, rules, approvals, undo, replay, audit, dashboard | Done |
| 2. AI workforce | A support agent, conversation traces, company rule search | Agent and traces work with a live model; search next |
| 3. Online | PostgreSQL, Docker, user accounts, rate and spending limits, public demo | Planned |
| 4. Live fire drill | An attacker AI that adapts, with published scores and false alarms | Planned |
| 5. Repair | Find the step that caused a failure, suggest a fix, test it over many runs | Planned |
| 6. Earned trust | Agent scorecards, and our own risk model compared with a large one | Planned |
| 7. Open platform | Python SDK and MCP support, so other developers can connect agents | Planned |

## Rules we keep
- Fake money and fake data only.
- The public demo has a spending limit from its first day.
- Actions that cannot be undone need approval first.
- We publish honest results, including what fails.
