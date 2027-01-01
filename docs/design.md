# Design

## One request
1. `app.py` finds the agent from its key. Only a hash of the key is stored.
2. `gateway.py` takes the platform lock, then checks the emergency stop, whether the
   agent is frozen, its permissions and the arguments.
3. The tool in `tools.py` gathers **facts**, such as the customer's refunds in 30 days.
4. `policy.py` compares the facts with the rules: allow, ask a person, or block.
5. If allowed, the gateway runs the tool. The agent never does.
6. `audit.py` records it in the same transaction, so there is never an action without a record.

## The support agent
`support.py` runs a loop: the model reads the conversation, asks for a tool, the
gateway decides, and the model is told what really happened. It is designed on the
assumption that **the model can be completely fooled**.

- The signed-in customer comes from the session, never from the chat. Another
  customer's order gives the same answer as one that does not exist.
- The model is told "not allowed", not the limit, so a limit cannot be talked out of it.
- There are caps on model calls per message, tools per call, messages per conversation,
  and model calls in 24 hours.
- No database lock is held while the model thinks.
- Each call includes the current state of earlier requests, read from the database. Without
  it, the live model told a customer that a refused refund was still waiting.
- When a person approves, rejects or undoes a request, the customer is told in the chat.
- The model's own words are not checked. It could still *say* a refund happened when it
  did not, although no money would move.

## Decisions and trade-offs
| Decision | Why | Cost |
|---|---|---|
| The gateway performs actions | A tricked agent or stolen key still faces every rule | Each tool must be written here |
| Rules use facts, never the customer's message | Persuasion cannot change an order total | Rules cannot judge tone or intent |
| Block when no rule matches | A forgotten case fails safely | New tools need a rule first |
| Approval checks the facts again | Things change while a request waits | A person cannot override a block |
| One platform-wide lock | Simple and correct: no raced totals, one audit chain | Requests are handled one at a time |
| Facts are saved with each action | Makes replay possible | More storage |
| `request_id` for retries | A network retry cannot pay twice | Agents must send one |

## Limits
- **Replay** reuses saved facts, so it does not model knock-on effects on later totals.
- **The audit chain** detects edits. It cannot stop someone with full database access from
  rebuilding the chain, and removing the newest entries is not detected.
- **Undo** covers refunds and addresses. Emails cannot be unsent, so they need approval first.
- **Login attempts** are counted in memory, so the limit resets on restart.
