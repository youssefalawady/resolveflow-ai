# ResolveFlow AI submission review

31 December 2026 · fix/conversation-memory · base 6eeb6b276e090f4edb0e8ce01316c90d92ac389b

**Ready for a supervised local software demo.** The four previously failing
follow-ups passed on the Vite proxy. The full suites passed. Persistent turns
remain slower under load. Hosted response quality and physical voice interaction
are unverified. This is a working-tree review. Checking out HEAD alone omits the changes.

## Results

- [Scenario-by-scenario evidence](docs/reviews/conversation-memory-review-v3.md)
  covers the original twelve, E1–E8, account isolation, ambiguity, correction
  and real HTTP recovery. Original 6/12 became 12/12. Additional 4/8 became 8/8.
  Name and order recall reached 36/36 fields on 18 selected HTTP answers.
- 358 API tests passed (one warning), up from 318. Ruff lint and format passed
  on 107 files and mypy passed on 72 source files. Web passed 34 tests across four
  suites, ESLint, TypeScript and production build. Optional speech service passed
  16 tests and Ruff checks with numpy and num2words installed in a disposable runner.
- Rebuilt and recreated API and web with the existing database volume. All three
  services healthy. Readiness through the web proxy returned database up. Fresh
  disposable databases migrated successfully. Local Alembic head 20261230_0005
  showed no pending schema changes. Restart tests covered live duplicate replay
  and an escalated case in a separate test database. No database host failure simulated.
- Local shop http://localhost:5173 and API http://localhost:8000 with readiness
  at /health/ready. Compose binds local source. HTTP checks exercised the new
  correction and complaint answers after restarting the API.
- Policy, confirmation, duplicate complaints, action idempotency, bounded retries
  and escalation remain in the deterministic workflow. Scripted regression coverage
  exercises these protections. No real shipment or refund was issued.

## Performance

Back-to-back archived HEAD and working tree in the same Docker environment.
Each used a fresh migrated PostgreSQL database, scripted agents, in-process ASGI
and three sequential turns per worker. Each triplet is mean / median / P95 in ms.
RSS is cumulative peak probe memory in MiB. Locked retrieval includes ORM and
scheduling overhead and excludes preview, commit and cleanup. HEAD has no such lookup.

| Workers | Turns | HEAD | Working tree | Locked retrieval | Peak RSS before / after |
|---|---|---|---|---|---|
| 1 | 3 | 13.30 / 12.44 / 15.42 | 13.79 / 12.24 / 17.48 | 1.83 / 2.05 / 2.31 | 121.12 / 121.54 |
| 5 | 15 | 58.31 / 43.31 / 125.87 | 54.86 / 47.35 / 91.85 | 8.99 / 7.86 / 15.04 | 121.50 / 122.04 |
| 10 | 30 | 103.58 / 93.94 / 176.05 | 113.69 / 106.38 / 156.82 | 21.28 / 19.97 / 35.69 | 122.30 / 122.79 |
| 25 | 75 | 259.04 / 255.06 / 325.20 | 380.71 / 364.70 / 545.65 | 55.23 / 55.49 / 90.80 | 123.68 / 124.67 |
| 50 | 150 | 358.43 / 340.23 / 888.74 | 604.34 / 562.74 / 984.51 | 38.25 / 32.89 / 79.75 | 125.68 / 127.04 |
| Pooled | 273 | 282.84 / 247.93 / 644.61 | 452.31 / 386.41 / 981.66 | 39.04 / 32.02 / 88.23 | 125.68 / 127.04 |

Both runs completed 273/273 with zero worker errors. Mean rose 60%, P95 rose
52% and peak RSS rose 1.36 MiB. Two other persistent sweeps returned mean / median /
P95 of 521.30 / 478.01 / 1081.64 and 414.88 / 395.19 / 894.84 ms. Historical v2
recorded 234.16 / 212.37 / 481.32 and 127.52 MiB. Its uncommitted snapshot was
unavailable for an isolated paired comparison. The prior HEAD mean was also lower
at 132.40 ms. Machine variation limits attribution to a particular change.

Order lines now load in one batch instead of one query per order. Direct recall
skips intake preview and generation. Restore validates the state separately and
short histories avoid redundant relevance scans. Eligible inference runs outside
the write transaction with a final locked revision check. The synthetic workload
does little multi-order work. No overall speedup established. Profile connection
checkout, preview, locking and commit separately at 25–50 workers before tuning.
Keep locking and ownership checks. Character counts cannot establish token use.

## Voice and access limitations

The browser captures speech, sends audio for transcription, submits text and
alternatives for checked intake, then plays synthesized speech. Sequential network,
recognition, inference and synthesis times accumulate. The optional local services
warm models at startup. Compose now forwards their URLs and voice settings.
Listener suspension during playback limits full-duplex interruption. Automated
hang-up, speech parsing, correction and handoff checks cannot establish acoustic
accuracy, time to first audio, physical interruption or live staff availability.

For a credentialed run, privately set AGENTS_PROVIDER=anthropic, ANTHROPIC_API_KEY
and an account-supported AGENTS_MODEL in the ignored .env. Recreate the API using
the command below. The key was absent and hosted agents were off. No paid call
was made. For speech, run the local services following [speech setup](apps/asr/README.md)
and configure ASR_URL and TTS_URL with addresses reachable from the API container
(typically host.docker.internal ports 8766 and 8767). Hosted synthesis requires
ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID. Grant localhost microphone access,
use headphones and test Egyptian Arabic, English and mixed corrections aloud.
Record first and warm response times, interrupt playback, hang up and request staff.

Use registered accounts. Local Compose opts into unsigned fictional identities.
Disable with ALLOW_UNSIGNED_DEMO=false for strict conversation checks. Host filtering
alone cannot secure a public proxy. This demo has no public production sign-off.
The local complaint summary recognizes a limited vocabulary. Reported details can
be ambiguous and cannot authorize a remedy. No hosted or physical manual trial ran.

## Verification commands

Run at repository root with hosted providers disabled for synthetic tests.
Restart checks interrupt the local API. The two probes create disposable QA databases.

~~~powershell
docker compose build api web
docker compose up -d --wait
docker compose up -d --no-deps --force-recreate --wait api
docker compose ps
docker compose exec -T api alembic current
docker compose exec -T api alembic check
docker compose run --rm --no-deps -T -e AGENTS_PROVIDER=off -e ANTHROPIC_API_KEY= -e AZURE_SPEECH_KEY= -e AZURE_SPEECH_REGION= -e ELEVENLABS_API_KEY= api sh -c 'ruff check . && ruff format --check . && pytest && mypy src'
docker compose exec -T web sh -c 'npm run lint && npm run typecheck && npm test && npm run build'
$src=(Resolve-Path apps/asr).Path; docker compose run --rm -T --no-deps -v "${src}:/speech:ro" -e PYTHONPATH=/speech/src api sh -c 'cd /speech && python -m pip install --quiet --disable-pip-version-check numpy num2words && pytest -p no:cacheprovider && ruff check --no-cache . && ruff format --check --no-cache .'
node docs/reviews/live-memory-v2.mjs
node docs/reviews/final-recall-check.mjs
./scripts/check-conversation.ps1 -RestartApi
./docs/reviews/case-restart.ps1
./docs/reviews/run-probe.ps1 -Baseline
./docs/reviews/run-probe.ps1
Invoke-RestMethod http://localhost:5173/api/health/ready
git diff --check
git status -suall
~~~

## Complete working-tree inventory

Includes earlier uncommitted implementation and review artifacts preserved in place.
Paths in the next list are relative to apps/api/src/resolveflow_api.

- agents/caller.py binds caller identity. agents/claims.py parses and recalls claims.
  agents/dialog.py handles clarification, readback and confirmation. agents/intake.py
  batches orders and validates the target.
- agents/llm/__init__.py bounds model input. agents/loop.py passes agent context.
  workflow/agent_graph.py propagates case evidence.
- config.py controls demo access. conversation_memory.py stores and restores scoped
  snapshots. models.py maps sessions and memory. main.py wires authorization and
  cleanup. seed.py accommodates persisted data in test setup.
- routes/accounts.py issues, validates and revokes sessions. routes/calls.py
  handles caller scope. routes/complaints.py coordinates persistence and retries.

Other paths are grouped by directory.

- apps/api/alembic/versions/20261230_0004_conversations.py adds conversation storage.
  20261230_0005_sessions.py adds sessions and review scheduling.
- apps/api/tests/conftest.py explicitly enables fixtures. test_claim_resolution.py
  covers corrections and authorization. test_conversation_memory.py covers storage.
  test_memory_v2.py checks recall and isolation. test_voice_lab.py covers speech integration.
- apps/web/src/App.test.tsx checks UI behavior. console/Conversation.tsx restores
  chats. console/Store.tsx manages account lifecycle. console/api.ts carries session requests.
- compose.yaml defines loopback bindings, demo and voice settings.
  scripts/check-conversation.ps1 checks replay, restart and deletion.
- docs/reviews/memory_probe.py drives isolated load and handoff tests. run-probe.ps1
  selects baseline or workspace. case-restart.ps1 checks case recovery.
  database-restart-v2.ps1 contains the earlier database restart check.
  live-memory-v2.mjs exercises original HTTP scenarios. final-recall-check.mjs
  asserts variation answers and complaint detail.
- docs/reviews/conversation-memory-review.md records the first audit,
  conversation-memory-review-v2.md the first repairs, conversation-memory-final-review.md
  the independent failures and conversation-memory-review-v3.md this retest.
- README.md gives demo steps. docs/ARCHITECTURE.md records trust boundaries.
  docs/STATUS.md records evidence and the next checkpoint. FINAL_PROJECT_REVIEW.md
  consolidates delivery, risks and verification.

Review the full working tree including untracked migrations and tests before staging.
No commit, merge or push was made.
