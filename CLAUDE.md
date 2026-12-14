# ResolveFlow AI: instructions for Claude Code

@AGENTS.md

## Where things stand (15 Dec 2026)

- Deadline: **22 December 2026**. Core feature freeze: **19 December**.
- Checkpoints 1-3 are on the `setup/*` branches. The data layer (Checkpoint 4, part A1) is done: `docs/DATA_LAYER.md`.
- Team split and schedule: `docs/TEAM_SPLIT.md`. Stay inside the stream you are asked to work on and do not edit files owned by another stream (list below).
- Answer the user in Franco-Arabic (Arabizi) for explanations, English for code, comments, commits, and docs. Keep replies short and direct.

## File ownership (Part A of the backend)

| Owner | Files |
|---|---|
| A1 data layer | `models.py`, `alembic/versions/*`, `seed.py`, `tests/conftest.py`, `tests/test_data_layer.py` |
| A2 services | `departments/`, `actions.py`, `failures.py`, `tests/test_departments_*.py` |
| A3 policy and case | `policies/`, `domain/`, `routes/complaints.py`, `tests/test_policy_*.py`, `tests/test_case_*.py` |

If you need a schema change, stop and say so. Do not edit `models.py` from the A2 or A3 stream.

## Commands

```bash
docker compose up --build
docker compose exec api ruff check . && docker compose exec api ruff format --check .
docker compose exec api mypy src
docker compose exec api pytest
```

Run all of them before you say a task is done, and report what you actually ran.
