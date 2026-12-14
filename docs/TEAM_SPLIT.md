# Team Split (14-22 December 2026)

Deadline: **22 December 2026**. Core feature freeze: **19 December**.
Members are listed as A-D; replace the letters with real names.

## Rules for everyone

1. Merge the three setup PRs first, in order: documentation-checkpoint, development-foundation, voice-feasibility. After that, branch from `main`.
2. One branch per task, named `<member>/<short-task>`. Nobody commits directly to `main`.
3. Every PR needs a review from one other member. Keep PRs small.
4. Read `AGENTS.md` before coding. The key invariants: an LLM never authorizes a mutation, policy code is deterministic, every mutation has an idempotency key, and money is stored as integer minor units.
5. Never commit secrets or raw audio. Use `.env` for keys.

## Streams

### A: Backend and domain (Checkpoints 4, 5, 7)
- Versioned policy YAML plus a deterministic evaluator.
- DB schema and migrations: customers, orders, payments, inventory, shipments, cases, evidence, actions, events.
- Departmental services: order, warehouse, finance, delivery, policy. Each has least-privilege access, idempotency keys and failure injection.
- Seed and reset commands with named scenarios.
- Text-only API for the complaint flow, then the reliability scenarios: duplicates, concurrency, compensation.
- **Unblocks everyone else. Publish the interfaces first (by 16 Dec).**

### B: Agents, workflow and evaluation (Checkpoints 6, 10)
- Typed schemas for findings, proposals and decisions.
- LangGraph coordinator with the 7 roles and enforced tool boundaries.
- LLM adapter with structured output, timeout and retry, plus a deterministic test double.
- Fixed-workflow baseline.
- Evaluation harness: about 20 scenarios in Arabic and English (about 40 cases), comparing agentic against baseline.

### C: Voice (finish Checkpoint 3, then Checkpoint 8)
- Run the voice lab with the Azure and ElevenLabs keys, record the measurements, and decide on a provider. Do this first and quickly.
- Browser call: speech-to-text, then the engine, then text-to-speech.
- Read-back and confirmation of order numbers, interruption handling, and handoff after 2 failed recognitions.
- Latency and accuracy metrics for the evaluation.

### D: Frontend and operations (Checkpoint 9, docs, deployment)
- Customer call page: Arabic and English, RTL, consent and status display.
- Staff dashboard: queue, case details, evidence, actions, event history.
- Human takeover: atomic claim, with a clear display of whether a human or the automation is in control.
- Deployment, demo script, fallback recording, final documentation.
- Starts with mock data until A's API is ready.

## Contracts to freeze by 15 December (A and B together, D and C review)

- Case, evidence, finding, proposal, action and event schemas (see `docs/ARCHITECTURE.md`).
- API list: create or continue a complaint, get case state, list the staff queue, claim a handoff, voice-session events.
- Handoff event shape: reason, priority, evidence snapshot.

## Schedule

| Date | A | B | C | D |
|---|---|---|---|---|
| 15 Dec | Merge PRs, publish department interfaces | Schemas, test double | Run voice measurements | Mock-data pages |
| 16 Dec | Policy plus DB plus seeds | Role agents against stubs | Provider decision, browser call skeleton | Customer page |
| 17 Dec | First text flow (damaged order) | Coordinator wired to A's API | Voice into the engine | Staff dashboard |
| 18 Dec | Remaining scenarios, reliability | Agent scenarios | Interruption and handoff | Takeover |
| 19 Dec | Feature freeze | Baseline, harness | Metrics | Integration |
| 20-21 Dec | Fixes | Evaluation runs and results | Fixes | Docs, demo script, rehearsal |
| 22 Dec | Submit | | | |

## Cut list if time runs out (in this order)

1. Telephone calling (already out of scope), extra UI polish.
2. Evaluation shrinks from 40 cases to about 20.
3. Voice falls back to push-to-talk, disclosed in the demo.
4. Never cut: durable DB state, idempotency, structured agent cooperation, real human takeover.
