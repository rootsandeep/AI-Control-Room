# Blueprint

## The problem
A company may run many AI agents. It needs to know what they are doing, stop
dangerous actions, and fix the cause when one makes a mistake.

## The main loop
1. An agent asks to do something, such as "refund 50,000 rupees".
2. The **gateway** receives the request before anything happens.
3. The **guard** answers: allow, block, or ask a human.
4. The **recorder** saves what was asked, what was decided, and why.
5. The **dashboard** shows it live.

## Stages
Each stage ends with something that works.

| Stage | We build | Done when |
|---|---|---|
| 0. Foundations | Python, Git and a rule-based guard | You can explain and change the guard yourself |
| 1. Watch and block | Support agent, gateway, recorder, simple web page | A visitor can try to trick the agent online |
| 2. Control | Human approvals, budgets, undo | A risky refund waits for a person |
| 3. Time machine | Replay a mistake with one decision changed | We can show how often a fix works over many runs |
| 4. Fire drill | Fake company and attack tests | We publish a score, including failures |
| 5. Earned trust | Agent scorecards and our own risk model | Our model is compared fairly with a large one |

## Planned tools
We install each one only when we need it.

| Tool | Job | Stage |
|---|---|---|
| Python | Main programming language | 0 |
| Git and GitHub | Save history, pull requests | 0 |
| FastAPI | Lets programs talk to our gateway | 1 |
| SQLite, later PostgreSQL | Stores the records; we move when it goes online | 1 |
| An AI model API | The agent's brain | 1 |
| React | The dashboard | 1-2 |
| Docker and a cloud host | Put it online | 1 |

## Rules we keep
- Fake money and fake data only.
- The public site has a spending limit from its first day online.
- Actions that cannot be undone need approval first.
- We publish honest results, including what fails.
