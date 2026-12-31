# Architecture

### Dialog recovery and correction boundaries (31 December 2026)

Persist customer claims separately from checked order fields and immutable case facts.
Normalize numeric scripts and classify each mention by nearby labels, units and
negation. An unresolved alternative clears the draft and blocks confirmation until
clarified. A new reference must match an owned order. An opened case keeps its
original target. Product and issue recall describes what the customer said.

Direct recall uses the scoped snapshot. Other eligible follow-up turns read orders
and lines in batches, release the transaction for inference, then lock the snapshot
and check its revision before accepting the proposal. Matching retries replay the
last answer. The transaction and database constraints still protect business effects.

Password accounts require a matching, unexpired session. The unsigned fixture path
requires explicit configuration and a local demo host in development or tests.
Host names do not authenticate a caller. Keep this demo off public networks.
Forgetting a conversation removes its snapshot and leaves the business audit intact.

## Status

The local stack uses PostgreSQL 17, Alembic, Python 3.12/FastAPI and Node 24/React. The text API persists a deterministic complaint decision before optional background agent review. Free-text intake proposes fields separately. The [evaluation](EVALUATION.md) uses confirmed fixtures and an offline model with the same workflow and business services. Staff can lease escalated cases through the API. React serves the demo store with the assistant at `/`, the staff page at `/staff` and the isolated speech experiment at `/voice-lab`. Staff join a call through text that is spoken to the caller; joining with their own voice remains a design target.

## Design goals

- Resolve complaints correctly in Arabic or English while preserving customer control.
- Demonstrate meaningful cooperation among specialized roles with enforced tool boundaries.
- Make business truth durable, auditable, idempotent, and recoverable after restart.
- Keep policy and mutation authorization deterministic.
- Support a real human takeover of a browser voice session.
- Produce reproducible evaluation evidence rather than relying on conversation quality alone.

## System context

```text
Customer browser ─┐                         ┌─ Staff dashboard
                  ├─ Realtime/voice layer ──┤
                  │                         └─ Human takeover
                  v
            FastAPI application
                  │
       Complaint workflow/coordinator
        │       │       │       │
      Order  Warehouse Finance Policy ... departmental ports
        │       │       │       │
        └──── simulated service adapters ───┐
                                            v
                                      PostgreSQL
                           cases + business state + event history
```

External services are adapters at the edge: a realtime transport (provisionally LiveKit), speech-to-text, text-to-speech, and one structured-output LLM. The core domain, policies, and tests must not depend directly on a provider SDK.

## Provisional deployable components

### Web client

One React codebase may provide role-specific routes:

- customer call page with language selection, microphone consent/status, transcript confirmation, correction, and handoff state;
- staff case dashboard with evidence, structured findings, decisions, actions, and history;
- human takeover controls for accepting and joining a live session;
- development-only scenario seed/reset/failure controls.

Arabic layouts must support RTL without reversing identifiers, numbers, or timelines incorrectly. Accessibility, keyboard operation, and clear recording/AI disclosure are part of the surface, not late polish.

### API and domain application

FastAPI is the HTTP/WebSocket boundary. Route handlers authenticate/validate and call application services; they do not contain policy or orchestration logic. Application services enforce commands, transactions, authorization, and state transitions.

Suggested modules (names may change during implementation):

```text
apps/api/            HTTP and realtime endpoints
apps/web/            React client
src/resolveflow/
  domain/            entities, value objects, invariants, state machine
  application/       commands, queries, use cases, transactions
  policies/          YAML schema, loader, deterministic evaluation
  workflow/          LangGraph nodes, routing, persistence adapter
  departments/       least-privilege ports and simulated adapters
  agents/            role prompts, structured-output adapters
  voice/             session state, STT/TTS/VAD/provider ports
  infrastructure/    database, provider SDKs, telemetry
tests/                unit, integration, contract, scenario, evaluation
```

### Workflow runtime

LangGraph is the provisional coordinator for durable graph execution. Before relying on it, the team must verify its current checkpointing, async, interruption, and persistence APIs. Workflow state is a projection/reference set; PostgreSQL domain records remain authoritative.

Logical roles:

| Role | Responsibility | Allowed capabilities (conceptual) |
|---|---|---|
| Intake | collect language, issue, identity, order reference, confirmations | create/update intake facts; no business mutation |
| Case coordinator | plan investigations, reconcile structured findings, route workflow | read case/evidence/findings; request departmental operations; no direct refund/stock mutation |
| Order investigator | establish order/item/fulfilment facts | order reads only |
| Warehouse | report stock/pick/packing evidence and execute authorized reservation operations | warehouse reads; authorized reserve/release only |
| Finance | report payment/refund evidence and execute authorized financial operations | finance reads; authorized refund/credit only |
| Policy checker | evaluate versioned policy and return eligibility/reasons/limits | policy evaluation only; no mutation |
| Escalation | package context, reason, priority, and handoff request | create/route escalation; no remedy authorization |

Roles exchange validated findings; they do not pass free-form text as business authority. Multiple roles may use one underlying model while retaining separate prompts, allowed schemas, and tool registries.

### Agent foundation (B1)

`agents/contracts.py` defines `FindingDraft` for model output and `Finding` for a
versioned record. The coordinator supplies the role, case, and IDs of evidence it
actually read. Policy decisions and offers use the existing A3 `Decision`, `Offer`,
and `Proposal` types. Treat a draft's suggested remedy as advisory.

For each role, the coordinator constructs `RoleTools(role, handlers)` with async,
read-only handlers already bound to the current case or trusted evidence. It exposes
only `available` tool names and dispatches through `call(name)`. Order investigation
covers order and delivery reads. Warehouse reads inventory, finance reads payment,
policy checker reads the A3 decision, and coordinator and escalation read case and
evidence. Intake uses the supplied conversation context. A3 owns all mutations.

`agents/case_reads.py` binds those handlers to one stored case. `bind_case_tools(session,
case_id, role)` fixes the order, SKU and payment from the case itself, so an agent cannot ask
for another case's records. Handlers read through the A2 department views, hide customer and
payment-method identifiers, and share one session, so they must not run concurrently on it.

`agents/roles.py` runs one role for one case with `run_role(session, case_id, spec, llm)`. The
code reads every tool the role may use, sends that data to the model as JSON, and validates
the answer as a `FindingDraft`. The model chooses no tools. The application stamps the
finding's role, case and evidence IDs. Fixed instructions say that customer text is data.

`agents/loop.py` runs an agent that chooses its own read tools. Each turn the model answers one
`AgentStep`: `call_tool` with a tool name, or `finish` with a `FindingDraft`. The code refuses
tools outside the role, runs each tool once, requires a read before finishing and stops at a
step budget (default 4). `agents/roles.py` keeps the older `run_role`, which reads every tool in
a fixed order, as the building block for the fixed-workflow baseline.

`routes/complaints.py` starts that review in a FastAPI background task after a complaint is
created, and `workflow/runtime.py` builds it from `AGENTS_PROVIDER` and `AGENTS_MODEL`. Agent
output is internal and is never part of the customer response.

`workflow/agent_graph.py` is the LangGraph review of one case: `plan -> consult -> plan -> ...
-> reconcile -> handoff`. The coordinator model names roles (`CoordinatorStep`); code keeps
real, unconsulted ones and stops after three rounds. The chosen roles run concurrently, each
with its own session and read-only tools, and their results are saved one at a time under the
case lock as `agent.plan`, `agent.finding`, `agent.role_failed` and `agent.reconciled` events.
Graph state holds control flow only, so a restart rebuilds from those events and skips finished
work. `reconcile` is fixed code: a failed role gives `AGENT_FAILURE`, a reported conflict gives
`AGENT_CONFLICT`, and either escalates the case through the A3 store. Agents can only make a
case more cautious. They hold no mutation tool, and the A3 workflow still owns agreement,
refunds, reservations and shipments. Escalated cases get a handoff note from the escalation role.

Role code calls `StructuredLLM.generate(FindingDraft, instructions=..., input_text=...)`.
Use `FakeModel` for offline tests, or explicitly construct `OpenAIModel` with a
dedicated async HTTP client, server-side key, and a model supporting strict structured
outputs. Pass only the case context the role needs. Generation validates responses
locally and retries transient provider errors or timeouts with bounded attempts.
Refusals and invalid responses return typed errors for the coordinator to handle.

### Demo text complaint API

Use `X-Demo-Customer-Ref` with a seeded customer reference. This identity shortcut
is available in development and test environments.

| Method and path | Contract |
|---|---|
| `POST /complaints` | Submit `order_number`, `order_confirmed: true`, `issue_type`, `text`, optional `language` and `human_requested`. Item issues require `line_number` and `quantity`. |
| `GET /complaints/{case_id}` | Read the phase, state version, decision, proposals and escalation reason. |
| `POST /complaints/{case_id}/continue` | Send `expected_version` and `kind`. Use `agree` with a `proposal_id`, `advance` to run or resume an agreed remedy, or `request_human` to escalate. |

For the damaged scenario, the seeded identifiers are `CUST-DAMAGED-ITEM` and
`ORD-DAMAGED-ITEM`, with line 1 and quantity 1. The policy uses UTC dates and the
API wall clock. Time-dependent tests use the seed scenario clock.

Decisions, exact proposal terms and customer agreement persist as immutable events
with case-scoped references. A2 action records reuse the agreed proposal and the
original decision ID. The application rechecks payment, evidence and stock before
starting a business mutation. A replacement keeps the reservation while the shipment
outcome is unknown, and records a separate release action on known shipment failure.
The API uses the original order delivery as the incident reference. Cases requiring
split-parcel evidence or uncertain return terms go to human review.

## Workflow and states

Top-level phases are `INTAKE`, `INVESTIGATE`, `RECONCILE`, `PROPOSE`, `AWAITING_AGREEMENT`, `EXECUTE`, `RESOLVED`, and `ESCALATED`. `FAILED_RETRYABLE` or waiting states may exist internally, but failure must not erase the last durable phase.

Important transitions:

- Intake can escalate immediately on customer request or safety/identity constraints.
- Reconcile can route back to investigation with explicit missing/conflicting evidence requirements.
- Propose stores the policy decision and proposed actions before customer-facing output.
- Customer agreement is a timestamped event referencing the exact proposal version.
- Execute revalidates authorization and current preconditions; it does not trust an earlier agent sentence.
- Any phase can escalate with a structured reason and evidence snapshot.
- Resolved and escalated are terminal for that workflow run, but a new linked issue/case can be opened later.

Only application services may transition case state. An optimistic version column prevents two workers from silently overwriting a case.

## Shared conceptual contracts

These are language-neutral contracts to stabilize the next checkpoint; implementation will use typed Python and generated/parallel TypeScript schemas.

### Case and issue identity

- `case_id`: immutable UUID.
- `order_id`: confirmed external/business reference plus internal UUID where appropriate.
- `issue_type`: versioned enum such as damaged, missing_item, wrong_item, late, undelivered, duplicate_charge, or other.
- `issue_fingerprint`: deterministic versioned hash over normalized order, affected line(s), issue type, and material incident facts. It deduplicates the same complaint, not all complaints for an order.
- `related_case_id`: link for follow-up, suspected duplicate, or separate issue.
- `state`, `state_version`, `language`, `customer_id`, `created_at`, `updated_at`.

Fingerprint computation must be versioned. A unique constraint can apply to active/canonical issues while a submission table records every attempt and links duplicates to the existing case.

### Evidence

- `evidence_id`, `case_id`, `kind`, `source_system`, `source_record_id`.
- `observed_at`, `collected_at`, `payload_schema_version`, validated `payload`.
- `confidence` only where meaningful; never substitute model confidence for source reliability.
- provenance/correlation fields and a content hash for tamper/deduplication support.

Evidence is append-oriented. Corrections supersede prior entries rather than silently rewriting history.

### Agent finding

- `finding_id`, `case_id`, `role`, `finding_type`, `schema_version`.
- references to evidence IDs, structured facts, missing evidence, conflicts, and recommended next queries.
- model/provider/configuration trace reference, timestamps, latency, and validation outcome.

A finding is advisory. It cannot itself authorize a mutation.

### Policy decision and proposal

- `decision_id`, `case_id`, `policy_version`, `input_evidence_ids`, decision time.
- `eligible`, machine-readable reason codes, permitted remedy types, limits, required approvals, and exceptions.
- `proposal_id`, version, customer-facing localized summary, exact proposed actions, expiry/preconditions.
- agreement record with actor, channel, timestamp, proposal version, and confirmation text/reference.

### Action request and attempt

- `action_id`: stable logical action.
- `idempotency_key`: unique per intended business effect, derived/stored before execution.
- `case_id`, `decision_id`, `proposal_id`, `action_type`, validated parameters.
- states such as `PLANNED`, `AUTHORIZED`, `IN_PROGRESS`, `SUCCEEDED`, `FAILED_KNOWN`, `OUTCOME_UNKNOWN`, `COMPENSATION_REQUIRED`, and `COMPENSATED`.
- attempt number, provider/business reference, request/response hashes, timestamps, and error classification.

Amounts use integer minor units plus ISO currency. Mutations require the expected aggregate version and execute through a departmental port.

### Domain event

- `event_id`, `case_id`, monotonically ordered case sequence, `event_type`, `schema_version`.
- actor type/id, correlation/causation IDs, occurred/recorded timestamps, and validated payload.

Events form an immutable audit trail. Current tables provide efficient projections. A transactional outbox will be used if/when events must leave the database transaction; Redis is not assumed.

## Persistence model

PostgreSQL is the source of truth. Expected table groups:

- business simulation: customers, orders, order_lines, payments, refunds, inventory_items, stock_reservations, deliveries, shipments;
- complaint domain: complaint_submissions, cases, case_issues, evidence, findings, policy_decisions, proposals, agreements, escalations;
- execution: actions, action_attempts, compensations;
- audit/runtime: case_events, workflow_checkpoints or references, outbox, voice_sessions, staff_assignments.

Constraints should express invariants wherever possible: unique refund/replacement business keys, one active reservation for a logical replacement, positive quantities, valid monetary currency, unique case event sequence, one active staff claim, and referential links to the authorizing decision/proposal.

Database transactions protect local state. Calls to an external/simulated service use a durable intent/action record, idempotency key, and status reconciliation rather than pretending a distributed transaction exists.

## Reliability model

### Idempotency and concurrency

1. Persist the logical action and unique idempotency key before attempting it.
2. Claim work atomically (`SELECT … FOR UPDATE SKIP LOCKED` or an equivalent lease).
3. The departmental service enforces its own unique business key, independent of the workflow.
4. On timeout/disconnect, mark outcome unknown.
5. Query action status by idempotency key before any retry.
6. Retry only classified transient failures, with bounded attempts and backoff.
7. Record every attempt and final reconciliation result.

The same approach applies to concurrent complaint submission: compute a versioned issue identity inside a transaction, rely on a database uniqueness constraint, and return/link the winning case after a conflict.

### Compensation example

Replacement execution is a saga:

1. authorize replacement from the recorded policy decision;
2. reserve stock idempotently;
3. create shipment idempotently;
4. if shipment creation is a known final failure, issue an explicit release-reservation compensation;
5. if shipment outcome is unknown, check shipment status before releasing stock or retrying;
6. record the reservation, shipment attempt, and release as separate immutable actions/events.

A successful refund or dispatched shipment is not described as undone. Remediation becomes a new authorized action or an escalation.

### Restart recovery

Each workflow node persists inputs/results or references before advancing. On startup, a worker finds nonterminal cases/actions whose leases expired, reconciles any `OUTCOME_UNKNOWN` operation, then resumes from the last valid checkpoint. Provider conversation memory is never the only copy of essential case state.

## Voice and human takeover

The realtime layer manages media/session transport; the complaint engine receives confirmed text/events through a provider-neutral interface. Provisional components are LiveKit for browser sessions, a measured streaming speech recognizer, ElevenLabs for TTS, and Silero VAD/interruption logic. Their precise compatibility and current APIs are unverified until checkpoint 3.

Voice session state tracks participant, selected/detected language, partial/final transcript, critical-field confirmation, recognition-failure count, speaking/listening/interrupted status, and associated `case_id`. A correction produces a new confirmed fact and supersession event.

Handoff triggers include an explicit human request, two failed recognition attempts for a required field, policy exception, identity/authorization failure, critical conflicting evidence, exhausted retry budget, and system/provider failure. Handoff creates a durable escalation, exposes the queue item to staff, and allows a staff participant to claim and join the same session. The UI must visibly indicate when a human has control.

## Security, privacy, and observability

- Authenticate staff and authorize by role; customer identity verification rules remain a project decision.
- Minimize personal data and redact secrets/tokens from prompts, logs, traces, and screenshots.
- Store raw audio only with a documented purpose and consent; the feasibility test should prefer synthetic/team-consented data and avoid committing recordings.
- Separate development controls and seeded fictional data from any deployed mode.
- Log structured correlation IDs, workflow/node timing, tool calls, policy reason codes, action status, and handoff timing.
- Record model/provider/configuration versions for reproducibility, but never credentials.
- Define retention and deletion behavior before collecting real personal or audio data.

## Key architecture decisions still open

The following require measured evidence or team confirmation, not guesswork:

- speech-to-text provider and language-routing strategy;
- hosted LLM/provider/model and cost/latency budget;
- exact LiveKit deployment/managed-service choice and takeover mechanics;
- authentication and customer identity verification appropriate for the demo;
- retention of transcripts/audio;
- whether LangGraph persistence meets recovery needs directly or should wrap a custom domain checkpoint store;
- whether Redis is justified by realtime presence/queueing after PostgreSQL-based options are tested.

### Text evaluation (B3)

The adaptive and fixed strategies use the same intake, agreement and execution
workflow. The fixed strategy runs the four investigation roles in sequence,
giving each role all of its allowed read tools before it produces a finding.
It shares the B2 reconciliation and handoff rules and records the same agent
events. The harness uses bilingual fixtures in a disposable PostgreSQL database
and scores the persisted outcome. See [evaluation](EVALUATION.md).

## Conversation memory for the local demo

Text and transcribed voice turns use the same dialog state machine. A new phone call
starts its own identification flow. PostgreSQL migration 20261230_0004 adds one
bounded JSON transcript and latest reply per UUID, scoped to channel and demo account.
The tab stores only the text conversation UUID in sessionStorage. The backend reloads
the stage, fields, caller details, case and proposal pointers from the locked row.
The browser's echoed fields do not grant authority. The case workflow rereads ownership,
policy and proposals. The coordinator uses stored findings. Specialists receive the
case brief and flags and advisory remedies from previous rounds, never extra tools.

A first text request may supply a fresh random first_id for transport retries.
Subsequent turns send state.conversation_id and state.revision. Calls additionally
echo the signed caller value after identification. The server checks it against
the issued token in the scoped snapshot and rejects invalidated signatures.
After process key rotation, callers must identify themselves again.
A row lock serializes writes. The latest identical retry replays the response.
Different or older stale requests return 409. Dialog operations use savepoints
inside the transaction saving the reply. Follow-up text intake reads a detached
snapshot and owned orders, releases its connection before inference and checks
the revision again under lock. Initial turns, calls and case actions may still hold
a connection during inference. Measure pool contention before increasing concurrency.

Migration 20261230_0005 adds a hashed, revocable session token for store accounts
and a pending review marker for cases opened by a conversation. A local maintenance
task sweeps expired records every minute and claims one recovery attempt for
pending reviews after ten idle minutes. A deleted chat cannot supply this marker.
This recovery mechanism does not provide guaranteed background job delivery.

Reported names, order references, problem details and requests are claims.
Only a reference matched against the customer's order list populates verified_order.
The customer must confirm the read-back before confirmed_order is set. A correction
reopens intake before submission and cannot retarget an existing case. A deterministic
template acknowledges reported references without using model output as proof.
With hosted agents off, text intake can record and recall claims only. It cannot
investigate, confirm orders, initiate calls or execute remedies.

| Compose variable | Default | Valid range |
| --- | ---: | ---: |
| CONVERSATION_HOURS | 24 | 1–168 |
| CONVERSATION_MESSAGES | 128 | 32–256 |
| CONVERSATION_CONTEXT | 20 | 8–32 |
| CONVERSATION_CHARS | 6000 | 2000–12000 |

Successful turns renew the idle deadline. Expired rows cannot be read. The scheduled sweep
and new calls each remove up to 50 expired conversation rows per batch. Context selection keeps whole messages in chronological
order, favoring recent turns, opening lines and verbatim name, order, remedy and
problem references in English and Arabic. No generated summary replaces facts.
Intake also keeps up to ten customer statements with a 4000-character case description
budget. The character limit bounds history only. Orders, structured fields, instructions,
tools and output require separate model capacity. No Redis or process cache is needed.

POST /complaints/conversation/resume and /forget take a conversation_id in the JSON
body and the same X-Demo-Customer-Ref header. A new text chat requests deletion.
Resetting a chat leaves business records, case events and staff messages intact.
Signing out drops the tab pointer. Active calls require their original client state
and cannot be resumed by UUID alone. Session IDs and caller tokens are confidential.
For password-backed WEB accounts the header must match a valid HttpOnly
SameSite session cookie. Legacy unregistered demo identities remain self-asserted.
The demo routes are disabled outside development and test. Use fictional data
only. Public deployment needs stronger identity enforcement, protection for stored
transcripts and an approved retention policy. Audio is not stored by conversation memory.

### Local restart check

From the repository root in PowerShell with Compose running, execute
`./scripts/check-conversation.ps1 -RestartApi`. The check uses a synthetic customer,
scripted model and the real development database. It restarts only the API, checks
recovery over the Vite proxy and deletes its synthetic chat. Omit -RestartApi for
a check without interruption.
