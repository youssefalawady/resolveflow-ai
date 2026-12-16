# Checkpoint 3 execution summary

13 December 2026 · setup/voice-feasibility · base 17bd7ef

| Verification | Observed result |
|---|---|
| Provider access | Earlier real API token checks succeeded for both. Final analysis used only the exported measurements. |
| Paired clips | Seven case IDs, seven matching clip IDs and durations across providers, 14 distinct attempts. Zero failed or empty results. |
| Recalculation | Node 24 imported the TypeScript metrics module. All 14 WER values matched. Semantic scoring recovered two fields. Both final corrections resolved to 1235. |
| Backend | Python 3.12.16 temporary environment. 10 pytest tests passed. FastAPI raised one OpenTelemetry deprecation warning. Ruff lint and formatting passed on 14 files. Strict mypy passed on 10 source files. |
| Web | System Node 22.23.1 ran the original lab. Final checks used cached Node 24.24.0 per .nvmrc. 20 tests passed across 3 files, ESLint and tsc -b passed, Vite production build succeeded. |
| Regression coverage | Formal Arabic attached conjunction initially failed. Fixed and reran. Covered Egyptian cardinal and digit forms, English digit sequences, day units, near misses, correction reversal, failure retention, safe export, simulated interruption and two-failure handoff. |
| Privacy | Root .env ignored and untracked. Checked tracked and proposed files against local speech key values, credential and token patterns, common audio extensions and embedded audio indicators. No matches. Export hash matches source. Scanning cannot rule out every arbitrary encoding. |
| Infrastructure | Docker CLI and Desktop unavailable in normal installation paths, no Docker service. Compose startup and Alembic migration could not be verified. Native /health/ready returned HTTP 503. Database configuration points to the Compose hostname db and local port 5432 had no listener. No changes to database settings. |
| Scope | Local results only. No remote CI claim, new paid trials, commit, push, merge or Checkpoint 4 work. |

Restore Docker Desktop and its engine, release any ports held by the native lab, then run `docker compose up --build --wait`. Verify migration head and HTTP 200 from readiness before relying on database-backed APIs. These steps remain pending.
