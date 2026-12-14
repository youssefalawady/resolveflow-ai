# Prompts for Claude Code

Open Claude Code in the repo root (`claude`), then paste the prompt for your stream. It will read `CLAUDE.md`, `AGENTS.md`, and the docs by itself.

## A2: departmental services

```
Work on stream A2 (departmental services) from docs/TEAM_SPLIT.md. First read CLAUDE.md, AGENTS.md,
docs/ARCHITECTURE.md, docs/POLICIES.md and docs/DATA_LAYER.md. Create a branch checkpoint/4-departments
from the data-layer branch.

Build, in apps/api/src/resolveflow_api/departments/ plus actions.py and failures.py:
1. Roles and capabilities: ORDER_INVESTIGATOR, WAREHOUSE, FINANCE, POLICY_CHECKER, COORDINATOR, INTAKE,
   ESCALATION. Each role may call only its own tools; an unauthorized call raises a typed error.
2. Order and delivery read interfaces (read-only).
3. Warehouse: stock read, reserve, release. Finance: payment read, refund. Delivery: create replacement shipment.
   Every mutation takes an idempotency key, writes an `actions` row and an `action_attempts` row, appends a
   `case_events` row in the same transaction, and returns the stored result when called again with the same key.
   Reusing a key with different parameters is rejected.
4. State transition checks (for example reservation ACTIVE -> RELEASED or CONSUMED only, never back).
5. Failure injection (timeout before the effect, known final failure, uncertain outcome after commit). It must be
   impossible to construct outside APP_ENV development or test.
6. A status-by-idempotency-key query so a caller can check before retrying.
Use SELECT ... FOR UPDATE on payments and inventory rows before checking balances. Do not edit models.py or
migrations; if the schema is missing something, stop and tell me.

Write tests against the real PostgreSQL test database: unauthorized cross-department calls, duplicate key, concurrent
duplicate refunds, over-refund, over-reserve, invalid transition, timeout then retry, uncertain outcome then status
check, and the replacement compensation scenario (reserve, shipment fails, release as a separate action).
Run ruff, mypy and pytest, then update docs/STATUS.md. Do not merge or push to main.
```

## A3: policy evaluator and case domain

```
Work on stream A3 (policy and case domain) from docs/TEAM_SPLIT.md. First read CLAUDE.md, AGENTS.md,
docs/ARCHITECTURE.md, docs/POLICIES.md and docs/DATA_LAYER.md. Create a branch checkpoint/4-policy from the
data-layer branch.

Part 1 (no database needed): a versioned YAML policy file `resolveflow-demo-draft-v1` that follows docs/POLICIES.md
(windows, EGP limits, escalation rules), a Pydantic schema and loader that rejects invalid files, and a pure Python
evaluator that takes typed facts (issue type, delivery state and times, amounts, evidence flags, conflict flag,
human requested) and returns a decision: eligible or not, machine-readable reason codes, permitted remedies,
automated limit, and whether it escalates. Cover damaged, missing item, wrong item, late, undelivered, outside
window (OUTSIDE_WINDOW escalates, never auto-denies), conflicting evidence, and over-limit values. Use integer
minor units only.

Part 2: the case state machine (INTAKE, INVESTIGATE, RECONCILE, PROPOSE, AWAITING_AGREEMENT, EXECUTE, RESOLVED,
ESCALATED) with validated transitions and optimistic state_version, and the versioned issue fingerprint over
normalized order, line, issue type and incident facts, so duplicates link to the existing case while a different
issue on the same order does not.

Do not edit models.py or migrations. Test every rule and boundary day (day 14 vs day 15, and so on) with parametrized
tests. Run ruff, mypy and pytest, then update docs/STATUS.md. Do not merge or push to main.
```

## Any stream: starting a session

```
Read CLAUDE.md and docs/STATUS.md, run git status and the test suite, and tell me in 5 lines what is done and what
is next for my stream. Do not change anything yet.
```
