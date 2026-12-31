# ResolveFlow AI

### Local submission demo

Run `docker compose up -d --build --wait` from the repository root. Check
`docker compose exec api alembic current` for head 20261230_0005 and open
[the shop](http://localhost:5173) or [API readiness](http://localhost:8000/health/ready).
Use a registered account and the same browser for session recovery. Ask for your
name and order number, correct the number, then ask again. A reported number
still requires an ownership check and explicit confirmation before case creation.

Keep this Compose stack on loopback. It enables unsigned fictional identities for
demo fixtures. Set `ALLOW_UNSIGNED_DEMO=false` and recreate the API for account-only
conversation tests. Hosted agents are off by default. See the
[submission review](FINAL_PROJECT_REVIEW.md) for test commands and voice prerequisites.

ResolveFlow AI is a university project for a bilingual (Arabic/English) voice customer-service system. Departmental agents cooperate to investigate an order complaint, reconcile evidence, propose an eligible remedy, execute authorized actions against simulated business systems, and escalate when automation is unsafe or insufficient.

> **Integration snapshot** — The text engine, agent review, staff API and offline evaluation share one backend. The [voice lab](docs/CHECKPOINT_3_VALIDATION_REPORT.md) remains separate. See [project status](docs/STATUS.md).

## Intended experience

- Customers call from a browser and speak English, Arabic, or Egyptian Arabic, including mixed-language turns.
- The system confirms critical fields such as order numbers, gathers evidence, and explains a proposed remedy.
- Deterministic policy code—not an LLM assertion—authorizes refunds, replacements, credits, and inventory changes.
- Staff can inspect the complete case history and take over a live interaction.
- Simulated order, payment, inventory, and delivery services make durable changes in a test database.

The complaint workflow is:

`Intake → Investigate → Reconcile → Propose → Execute → Resolved / Escalated`

The workflow is adaptive rather than strictly linear: missing evidence can trigger more investigation, and escalation can occur at any stage.

## Current architecture

FastAPI handles confirmed submissions at `POST /complaints`, lookup at `GET /complaints/{case_id}` and agreement at `POST /complaints/{case_id}/continue`. Python policy and departmental services control PostgreSQL mutations. Optional LangGraph review runs after submission. Free-text intake at `POST /complaints/intake` proposes fields for confirmation separately. Staff can inspect `GET /staff/queue` and `GET /staff/cases/{case_id}` and post claim, release or close under the case URL. Use a synthetic X-Staff-Id and, when configured, bearer authentication.

React serves status and the lab. There is no customer call or staff dashboard URL yet. Live voice sessions, automatic interruption and voice-to-staff takeover are pending. Staff leases cover escalated cases only. This is a local demo with shared staff credentials.

The seven logical roles are Intake, Case Coordinator, Order Investigator, Warehouse, Finance, Policy Checker, and Escalation. Roles may share an underlying language model, but each receives only its own tools and data access.

## Documentation

- [Project plan](docs/PROJECT_PLAN.md) — checkpoints, acceptance criteria, four-week target, and evaluation plan.
- [Architecture](docs/ARCHITECTURE.md) — boundaries, shared contracts, workflow, persistence, reliability, and voice design.
- [Draft policies](docs/POLICIES.md) — explicitly fictional rules for the demonstration store.
- [Project status](docs/STATUS.md) — completed work, verified environment, decisions, risks, and the exact next action.
- [Voice feasibility](docs/VOICE_FEASIBILITY.md) — provider research, fair-test protocol, limitations, and measured results.
- [Data layer](docs/DATA_LAYER.md) — PostgreSQL tables, constraints, and deterministic scenarios.
- [Departmental services](docs/DEPARTMENTAL_SERVICES.md) — least-privilege tools, idempotent actions, failures, and recovery.
- [Contributor/agent guidance](AGENTS.md) — repository-wide working rules and verification expectations.

## Development principles

1. Build the durable complaint engine through text before full voice integration.
2. Run a small voice feasibility experiment early, especially for Egyptian Arabic and mixed-language speech.
3. Keep authorization and invariants in deterministic application code and database constraints.
4. Use structured, versioned contracts between roles and services.
5. Make every externally visible action auditable, idempotent, and recoverable after restart.
6. Measure outcomes honestly against a fixed-workflow baseline using the same policies and seeded data.

## Local setup

### Prerequisites

- Git.
- Docker Desktop with Compose. The verified development environment uses Docker Desktop 4.100.1 and Compose v5.7.1.
- A code editor. Host Python and Node are optional because checks run inside containers.

### Start the application

From the repository root:

```powershell
docker compose up --build --wait
```

The command starts PostgreSQL, applies Alembic migrations, starts FastAPI, and starts the React development server. Open:

- Web status page: <http://localhost:5173>
- Checkpoint 3 voice lab: <http://localhost:5173/voice-lab>
- API documentation: <http://localhost:8000/docs>
- API base: <http://localhost:8000> (Vite forwards /api to this service)
- Liveness: <http://localhost:8000/health/live>
- Readiness (includes database): <http://localhost:8000/health/ready>

The checked-in local defaults work without a `.env` file. For optional credentials create a local ignored `.env` with only the settings you need. If using an existing database volume, keep its original connection settings. The sample database password in `.env.example` differs from the Compose default. Never commit real credentials.

The API container applies migrations on startup. To apply them manually run `docker compose exec api alembic upgrade head`. Keep AGENTS_PROVIDER=off for offline use. Optional hosted intake and review require AGENTS_PROVIDER=anthropic and ANTHROPIC_API_KEY, with AGENTS_MODEL selecting the model. STAFF_TOKEN gates staff access and is required outside development/test. Recreate the API with `docker compose up -d --force-recreate api` after configuration changes.

### Run the Checkpoint 3 voice lab

The lab works without provider credentials for recording, playback, browser speech, correction, and the two-failure handoff event. To run hosted recognition, create your own free/test resources, then put these values in the ignored local `.env` file—never in chat or a commit:

```dotenv
AZURE_SPEECH_KEY=your-local-value
AZURE_SPEECH_REGION=your-resource-region
ELEVENLABS_API_KEY=your-local-value
```

Restart the API after changing `.env`, open <http://localhost:5173/voice-lab>, tick the consent box, and allow microphone access only when the browser asks. The API exchanges the long-lived values for short-lived browser tokens. Record only the provided synthetic sentences; exported JSON contains measurements and no raw audio.

### Seed data (development and test only)

Use a fresh disposable database. Both load and reset erase business data. Choose load for demo scenarios or reset for empty tables.

```powershell
docker compose exec api python -m resolveflow_api.seed list
docker compose exec api python -m resolveflow_api.seed load
docker compose exec api python -m resolveflow_api.seed reset
```

See [docs/DATA_LAYER.md](docs/DATA_LAYER.md) for the tables, invariants, and scenarios.

### Run checks

```powershell
docker compose exec api ruff check .
docker compose exec api ruff format --check .
docker compose exec api mypy src
docker compose exec api pytest
docker compose exec api alembic current

docker compose exec web npm run lint
docker compose exec web npm run typecheck
docker compose exec web npm test
docker compose exec web npm run build
```

### Offline evaluation

Run `docker compose exec api python -m resolveflow_api.evaluation --output /tmp/evaluation.json` then `docker compose cp api:/tmp/evaluation.json ./evaluation.json`. The [evaluation](docs/EVALUATION.md) requires database creation privileges and compares 21 scenarios in both languages with a deterministic double. Keep generated results local. Run `docker compose exec api alembic check` for migration drift.

### Stop or reset

Stop the services while preserving local database data:

```powershell
docker compose down
```

Development-only reset (permanently removes the local PostgreSQL and dependency volumes):

```powershell
docker compose down --volumes
```

Run the reset command only when you intentionally want a clean local database.

## Repository layout

```text
apps/api/                 FastAPI application, Alembic migrations, backend tests
apps/web/                 React/Vite application and frontend tests
.github/workflows/ci.yml  Pull-request quality checks
compose.yaml              Local PostgreSQL, API, and web services
docs/                     Plan, architecture, draft policies, and durable status
```

## Project status

The working target is four weeks from 25 November to 22 December 2026, pending confirmation of the university deadline. The original voice lab merged in PR #3. Run `node docs/evidence/verify-cp3.mjs` with Node 24 to review the paired results offline. See [project status](docs/STATUS.md) for the parallel workstreams.
