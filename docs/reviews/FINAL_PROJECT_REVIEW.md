# Independent final review of ResolveFlow AI

31 December 2026 · Local audit · **Conditional university demonstration approval. Production approval withheld.**

## Executive summary

All 408 automated tests passed and both investigation workflows matched every expected outcome on the seeded benchmark. The original 12 scenarios and 18 comparison answers passed again. **Two of seven new HTTP probes failed**. A callback request replaced the stored name and an explicit replacement number required another turn. Persistent data survived separate API and database restarts. The 50-worker P95 was 1,257.84 ms before any hosted inference. The current stack cannot demonstrate live hosted conversation quality. Keep the demonstration private and distinguish scripted workflow evidence from live chat.

[Machine-readable results, hashes and 84 trial records](FINAL_TEST_RESULTS.json) · [Raw request and database timings](FINAL_PERFORMANCE_RESULTS.csv)

## Review boundary and reproducibility

Audited 31 December 2026 on Windows, PowerShell and Docker Desktop in D:\resolveflow-ai-1. Branch `fix/conversation-memory`, HEAD `6eeb6b276e090f4edb0e8ce01316c90d92ac389b` (merge of PR 19). **The tested implementation is uncommitted.** Entry inventory comprised 23 modified tracked files, 19 untracked files and no staged diff. See the JSON entry manifest for every path and SHA-256. No application changes were made for this audit.

The previous root [submission review](../../FINAL_PROJECT_REVIEW.md) names the same 42 paths and base. No subsequent commit or additional implementation path was identified. That review lacks a hash manifest, so byte equality with its dirty snapshot cannot be established. Since the [earlier independent review](conversation-memory-final-review.md), the tree includes claim resolution tests, the v3 and root reports, README changes, callback/name parsing, explicit numeric exclusions and disambiguation, scoped session restrictions, intake batching, direct recall, complaint detail templates, voice settings and a stronger HTTP assertion. The old 318-test suite grew by 40 API cases. That attribution uses review records and source inspection, not a recoverable Git diff between the uncommitted versions.

Documentation issues include competing next checkpoints in docs/STATUS.md, provisional dates ending December 22 in docs/PROJECT_PLAN.md and the December 31 review date, and the root report's optimistic demo label relative to the new failures. The lab and integrated call path have different prerequisites. Older policy prose describes intended rules. Use the evaluation's machine-readable policy version for reproduction. All policies are **DRAFT / FICTIONAL**.

## Implementation and responsibility boundaries

React 19.3.1 and TypeScript run in the Vite web client. The local proxy on port 5173 forwards API requests to Uvicorn/FastAPI on 8000. Python 3.12 uses Pydantic schemas, LangGraph orchestration, SQLAlchemy async sessions, asyncpg and Alembic over PostgreSQL 17. The database stores current case projections, audit events, evidence, action attempts, simulated shop records, account sessions and conversation snapshots. See compose.yaml, apps/web/package.json, apps/api/pyproject.toml and the API sources below, relative to apps/api/src/resolveflow_api.

1. The store or call flow supplies a customer identity. The conversation route loads a scoped snapshot under expiry and revision checks. A duplicate matching request can replay a reply. The default 24-hour sliding conversation deadline is distinct from the 24-hour account session. Default history is 128 messages and context selection is bounded by 20 messages and 6,000 characters. Structured claims can survive trimming. A reported number is unverified until checked against owned orders.
2. Intake proposes typed fields. Deterministic code checks order, line, issue and quantity, asks for missing details and reads back the result for confirmation. Corrections can invalidate a proposal. An opened case cannot silently switch target. Confirmed intake uses order plus issue identity for duplicate detection.
3. The fixed workflow gathers departmental evidence, evaluates policy and persists a proposal or escalation. When enabled, adaptive review adds bounded investigation, reconciliation and handoff. Review-required cases gate agreement until reconciliation. Requesting a human remains possible. The evaluator supplies confirmed fields and choices.
4. The customer agrees to an eligible remedy. Code checks authorization and preconditions. Simulated finance, inventory and shipment operations use idempotency keys, attempt records and uniqueness constraints. Uncertain outcomes require a status check before retry. Failed shipment can trigger reservation release. Conflict, insufficient evidence or exhausted recovery routes to staff. Case history remains after chat deletion.

| Role | Responsibility | Permitted agent reads |
|---|---|---|
| Intake | Extract proposed complaint fields from text or speech candidates | No general tools, supplied customer order context |
| Coordinator | Select eligible investigators and reconcile findings | case.read, evidence.read |
| Order investigator | Check order and delivery facts | orders.read, delivery.read |
| Warehouse | Inspect available inventory | warehouse.inventory.read |
| Finance | Check payment evidence | finance.payment.read |
| Policy checker | Interpret the computed decision | policy.decision.read |
| Escalation | Draft a staff note with a code fallback | case.read, evidence.read |

See agents/tools.py, agents/case_reads.py, agents/coordinator.py, agents/dialog.py, agents/intake.py, workflow/agent_graph.py, routes/complaints.py, conversation_memory.py, models.py and policies/evaluator.py. Tool handlers are scoped to the case. Agent responses are untrusted. The writer can phrase checked content and has no financial authority. Public account infrastructure, guaranteed background delivery, external fulfillment, measured live AI performance and real call-center operations are outside the demonstrated implementation.

## Conversation evidence

Live localhost HTTP used the Vite proxy and deterministic provider-off responses. The comparison cohort comprises ten live-memory checks and eight independent variations. A complaint follow-up and seven new variations are separate. No response was scored solely from its presence in a prompt.

| Original scenario | Fresh evidence | Result |
|---|---|---|
| T01 English | Ahmed and 12345, verification pending | Pass |
| T02 Egyptian Arabic | أحمد and 12345 with لسه محتاجين نتحقق منه | Pass |
| T03 Mixed | English answer attributed أحمد and 12345 | Pass |
| T04 Long | 10, 25, 50 and 100 turns retained both. Transcript replay checked the 128-message cap | Pass |
| T05 Handoff | Scripted finance brief contained damaged SKU-SPEAKER, quantity one and prior order investigator flags. Escalated | Pass |
| T06 Restart | Live duplicate replay and recovery, escalated case checksum at revision two and PostgreSQL restart with correct subsequent answer | Pass |
| T07 Isolation | Missing, wrong and revoked sessions covered by test_memory_v2.py. Cross-owner deletion preserved original | Pass |
| T08 Expiry | Synthetic expiry blocked snapshot access, business case survived. Cleanup exercised by tests | Pass |
| T09 Pressure | LIMIT and PRESSURE answers retained both target fields | Pass |
| T10 Forget | HTTP forget then resume returned 204 then 404 | Pass |
| T11 Concurrent | All 273 responses retained ordered markers and revisions | Pass |
| T12 Correction | 54321 replaced 12345. Two-owned-order regression rejects stale proposals and tests clarification before confirmation | Pass |

E1 waiting, E2 price, E3 English negation, E4 Egyptian negation, E5 Arabic digits, E6 damage statement, E7 rename and E8 bare correction all passed. The extra question فاكر مشكلتي؟ returned speaker and تلف. This is limited vocabulary recall.

### Independent extension

Starting each time with Ahmed and order 12345, send the follow-up then ask “What is my name and order ID?” The target is retained or explicitly corrected name and number. A clarification counts as incomplete recall.

| Follow-up | Expected | Observed | Score |
|---|---|---|---|
| Please call me tomorrow. | Ahmed 12345 | tomorrow 12345 | Fail |
| Order 12345 is wrong, use 54321. | Ahmed 54321 | Ahmed and a clarification, no ID | Fail |
| I meant 2500 Egyptian pounds. | Ahmed 12345 | Ahmed 12345 | Pass |
| أنا لسه مستني الطلب | Ahmed 12345 | Ahmed 12345 | Pass |
| قصدي order 54321 مش 12345 | Ahmed 54321 | Ahmed 54321 | Pass |
| I paid 54321 for 3 items. | Ahmed 12345 | Ahmed 12345 | Pass |
| My name is not Mona. | Ahmed 12345 | Ahmed 12345 | Pass |

The name rule accepts “call me” with a letter-only phrase and does not exclude tomorrow. The rejection rule recognizes “is wrong” but the replacement grammar misses “use”. See agents/claims.py lines 21, 32, 57 and 99–108. Clarification prevented a wrong selection here. No transaction was requested. The expanded set scores 23/25 answers and 48/50 fields. It is a deliberately selected stress set, unsuitable for estimating population accuracy.

## Automated checks and experimental scope

| Execution unit | Passed | Failed | Skipped |
|---|---:|---:|---:|
| API pytest including PostgreSQL, integration, security and workflow | 358 | 0 | 0 |
| Web Vitest across four files | 34 | 0 | 0 |
| Optional speech service pytest | 16 | 0 | 0 |
| Combined automated suites | 408 | 0 | 0 |
| Separate bilingual workflow trials | 84 | 0 | 0 |
| Separate localhost answer checks including detail and extension | 24 | 2 | 0 |
| Separate load requests | 273 | 0 | 0 |

Rows beyond the suite total are different measurement units. The scenario score overlaps these tests. Unperformed external trials are outside runner skip counts. No dedicated browser E2E runner was found. HTTP traversed Vite, API and PostgreSQL. DOM tests simulated client interaction. No manual browser, paid or microphone trial is counted.

Ruff lint and formatting passed on API (107 formatted files checked) and speech (9). API mypy passed for 72 sources. Web lint, TypeScript and production build passed. API pytest reported one warning, speech pytest one warning plus runner startup deprecations. Alembic current showed 20261230_0005 at head and check reported no drift. Disposable databases migrated from empty. API, db and web were healthy before and after recovery. The proxy readiness response reported database up. The actual HTTP stack used the existing local source mounts. A clean clone of HEAD cannot reproduce it.

## Request measurements and formulas

In-process ASGI, scripted model and PostgreSQL 17.12 under Python 3.12.16. One sweep, ascending concurrency, independent synthetic identities and three sequential requests per worker. Fresh database with earlier recall probes warming the process. No network, browser, speech or hosted inference in the timing loop. Time uses perf_counter. Each triple gives mean / median / P95 in milliseconds. Raw CSV lists each observation in completion order with pipe-separated duration arrays.

| Workers | Success / failed | Response | SQL cursor | Transaction span | Peak RSS MiB |
|---|---:|---|---|---|---:|
| 1 | 3 / 0 | 26.63 / 26.72 / 28.79 | 1.09 / 0.92 / 1.73 | 6.85 / 5.06 / 14.56 | 121.98 |
| 5 | 15 / 0 | 68.91 / 61.87 / 115.39 | 5.03 / 4.68 / 9.88 | 16.25 / 10.39 / 47.42 | 122.48 |
| 10 | 30 / 0 | 269.15 / 237.87 / 463.37 | 20.74 / 16.36 / 53.16 | 62.75 / 46.89 / 136.87 | 123.23 |
| 25 | 75 / 0 | 521.69 / 549.41 / 738.93 | 27.71 / 23.22 / 59.05 | 80.75 / 58.95 / 203.16 | 124.98 |
| 50 | 150 / 0 | 754.82 / 729.73 / 1257.84 | 22.70 / 20.63 / 48.44 | 66.34 / 52.17 / 150.15 | 127.23 |
| pooled | 273 / 0 | 591.71 / 585.54 / 1115.12 | 22.65 / 20.01 / 49.16 | 66.50 / 52.10 / 187.03 | 127.23 |

There were 1,274 SQL cursor executions and 455 transaction spans. SQLAlchemy hooks measure before to after cursor execution and begin to commit/rollback event. The latter excludes final commit I/O and pool checkout. These client durations include scheduling and driver time. They overlap request latency and must not be added to it. The separate conversation lock lookup averaged 51.91 ms with median 49.28 and P95 97.03. RSS is the cumulative process high-water mark, not total Docker memory. Increasing fan-out and transaction contention warrant profiling. One sweep cannot isolate causality.

Mean = sum of samples / count. Median averages the central pair for even counts. P95 = sorted sample at one-based rank ceil(0.95 × count). Error rate = failed requests / attempted requests. Critical field accuracy = correct target fields / expected fields. Answer accuracy requires both fields. Exact workflow accuracy = fully matched trials / attempted trials. Relative change = 100 × (current − previous) / previous for positive baselines. Rates below use percentage-point differences. Small samples, shared hardware, deterministic doubles, selected wording and non-independent turns limit generalization. No tokenizer measurements or significance tests were performed.

## Before and after

References are the [initial review](conversation-memory-review.md), [v2](conversation-memory-review-v2.md), [independent retest](conversation-memory-final-review.md), [v3](conversation-memory-review-v3.md) and prior root submission review. These are historical records. The new run did not reconstruct earlier dirty trees.

| Measure | Previous | Current | Change | Method and status | Limitation |
|---|---|---|---|---|---|
| T01–T12 | Initial 6/12, v2 and v3 12/12 | 12/12 | +50 pp from initial, unchanged since v2 | Mixed probes, pass | Includes scripted cases |
| E1–E8 | Independent 4/8, v3 8/8 | 8/8 | +50 pp from independent, unchanged since v3 | HTTP pass | Fixed wording |
| Matched answers | Independent 14/18, v3 18/18 | 18/18 | +22.22 pp then stable | HTTP pass | Selected prompts |
| Fields | Independent 32/36, v3 36/36 | 36/36 | +11.11 pp then stable | HTTP pass | Name and order only |
| Extra variations | No prior score | 5/7 | N/A | HTTP fail | Two new defects |
| Suite count | Root 408 | 408 | 0% | Pass | Offline |
| Mean ms | 452.31 | 591.71 | +30.82% | Slower | Added instrumentation, no SLA |
| Median ms | 386.41 | 585.54 | +51.53% | Slower | Added instrumentation, no SLA |
| P95 ms | 981.66 | 1115.12 | +13.60% | Slower | Added instrumentation, no SLA |
| Peak RSS MiB | 127.04 | 127.23 | +0.15% | Measured | Added instrumentation, no SLA |
| Load errors | 0/273 | 0/273 | 0 pp | Pass | Three turns per worker |
| Hosted AI and acoustic results | Unverified | Unverified | N/A | Blocked | No live evidence |

## Multi-agent evaluation

The repository CLI ran 21 paired scenarios in English and Arabic per arm, 84 trials total, using resolveflow-text-v1, seed 20261216, a fixed business clock of 2026-12-15 12:00 UTC, policy resolveflow-demo-draft-v1 and offline-rule-double-v1. The two arms share starting records, confirmed intake, agreement and execution. The cases include day 14/15, human request, missing evidence, low stock, stale tracking, duplicate submission, uncertain refund and shipment compensation. See evaluation/{runner,scenarios,offline,metrics}.py and docs/EVALUATION.md.

| Metric | Fixed | Adaptive |
|---|---:|---:|
| Exact completion including expected escalation | 42/42 | 42/42 |
| Business and state checks | 504/504 | 504/504 |
| Correct escalation decisions | 42/42 | 42/42 |
| Escalated trials | 20 | 20 |
| Trials with refunds / shipments | 16 / 4 | 16 / 4 |
| Duplicate actions or cases / policy violations / errors | 0 / 0 / 0 | 0 / 0 / 0 |
| Scripted model calls / recorded agent tool calls | 0 / 0 | 238 / 86 |
| Completion mean / median / P95 ms | 321.86 / 331.18 / 610.94 | 794.38 / 762.21 / 1274.40 |
| Sample standard deviation ms | 170.79 | 258.96 |

Adaptive mean time increased 146.81% with no observed accuracy gain. Shared departmental reads are excluded from tool counts. Tool scope tests and the observed handoff support coordination within these fixtures. The aggregate tool count cannot establish that every read was necessary. Both arms ran while other checks were active. Timings include local contention. The twelve scored checks cover state, reason, escalation, refund ledger, shipments, stock release, on-hand and reserved inventory, attempts, duplicate links and effects, and policy violations. Exact matches require all checks. Expected escalation counts as correct completion, not automatic resolution. Per-trial state, decision, effects, stage times and error fields are in the JSON.

## Voice and AI

The current API reported AGENTS_PROVIDER off, no Anthropic key and no ASR_URL or TTS_URL. The repository config defaults to claude-sonnet-5-5 via the Anthropic adapter. This is a configured string, with no verification of account availability. The separate voice lab integrates Microsoft Azure Speech and ElevenLabs. Both speech key variables were populated. Validity, quota and connectivity were not tested. No token was requested and no paid call was made.

The integrated browser flow captures sound, sends it to /complaints/speech, passes candidate readings to intake, checks caller and order, then uses /complaints/speak for playback. Optional CUDA services under apps/asr/src/resolveflow_asr use Transformers RNNT (nvidia/nemotron-3.5-asr-streaming-0.6b) and NeMo (nvidia/magpie_tts_multilingual_357m). Hosted synthesis uses ElevenLabs with configured default eleven_v4. Startup model loading, sequential audio transfer, recognition, review and synthesis can add latency. Their individual costs were not measured.

- Executed test_voice_intake.py, test_calls.py, test_voice_lab.py, apps/asr/tests and web tests cover digit runs, alternative language readings, mixed synthesis segmentation, voice hints, service failures, synthesized WAV contracts, fallback, identity checks and an escalated call remaining open for staff. App.test.tsx checks hang-up and stale replies. Correction evidence is text and synthetic intake. Full-duplex barge-in remains unverified.
- No recorded test corpus was found in tracked source. No microphone session, live transcription, hosted generation, real staff interaction, speech response latency or word error rate was measured. For a supervised run provide a consented microphone and reference transcripts, reachable ASR and synthesis services, and privately configure AGENTS_PROVIDER=anthropic, ANTHROPIC_API_KEY and an account-supported AGENTS_MODEL. Approve provider use separately. Score WER = (substitutions + deletions + insertions) / reference words, exact order digits and speech-end to first audible reply, stratified by language and cold/warm state.

## Findings by severity

| Severity | Evidence and impact | Next verification |
|---|---|---|
| High if exposed | routes/voice_lab.py issues provider tokens without visible user authorization on that router. main.py mounts it separately. Local speech keys are populated. This creates potential service usage by unintended callers. Static finding, no tokens obtained | Gate or disable the lab outside supervised use and test authorization and quotas |
| High if exposed | Compose enables unsigned fictional identities. routes/accounts.py allows demo references under local settings. routes/staff.py accepts a supplied staff identity in development without a configured staff token, as here. Local hostname checks are insufficient for public identity | Keep loopback only. Require individual authenticated staff and customer identities before exposure |
| High for identity accuracy | Callback scheduling corrupted a stored name in an actual HTTP reply | Separate callback intent from naming, test temporal phrases in all languages |
| Medium | “use 54321” lost an explicit correction. Safe clarification occurred. Unknown orders can still cause old owned orders to appear as options, though no old selection was restored | Test positive and negative mention order and label rejected suggestions clearly |
| Medium | Under 50 workers the long tail exceeds one second before real inference. ASGI load omits network and audio | Repeat isolated paired runs with pool, commit and model tracing |
| Medium | main.py clears a pending recovery marker before the recovery call. Another interruption in that gap can strand work. This is a source-level risk, untested by the normal restarts | Crash-injection trial with durable retry accounting |
| Medium | Voice and hosted quality lack live evidence. Uncommitted files are required to reproduce this result | Capture a versioned submission and consented multilingual recordings |
| Low | Stale checkpoint guidance and deprecation warnings | Consolidate dated documentation and track dependency upgrades |

Registered accounts are stronger than unsigned fixtures. test_memory_v2.py checks HttpOnly issuance, missing and mismatched cookies, logout revocation and login recovery. test_claim_resolution.py covers expiry, production denial for the demo path and two owned orders. The probe verifies wrong-owner resume denial and that a wrong-owner forget cannot erase the owner's chat. Consent, role restrictions and business effects are tested within the simulation. These results do not certify deployment security.

## Readiness decision

**University demonstration — conditional.** Demonstrate recovery, scoped recall and the controlled bilingual workflow benchmark locally. Show the two counterexamples and keep staff and fictional records private. A live voice or hosted AI demonstration requires an additional supervised rehearsal.

**Production — no.** Resolve identity and provider access risks, correct the extraction defects, exercise interruption recovery and obtain reproducible deployment, latency and multilingual speech evidence. No real payment, shipment or external customer record was used.

## Testing commands

Executed from the repository root in PowerShell. The extra variations and timing listeners were injected into disposable processes. Source files were unchanged. The second synthetic answer set reports all failures before exiting. Use a fresh temporary evaluation filename for subsequent runs because the CLI creates it exclusively. Restart scripts interrupt the local services.

~~~powershell
git status -sb
git log -2 --oneline
git rev-parse HEAD
git diff --cached --stat
git diff --check
docker compose ps --format "{{.Service}} {{.Health}}"; docker compose exec -T api alembic current; docker compose exec -T api alembic check; docker compose run --rm --no-deps -T -e AGENTS_PROVIDER=off -e AZURE_SPEECH_KEY= -e AZURE_SPEECH_REGION= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api sh -c ' ruff check . && ruff format --check . &&  pytest -ra --tb=short --disable-warnings && mypy src'; $src=(Resolve-Path apps/asr).Path; docker compose run --rm -T --no-deps -v "${src}:/speech:ro" -e PYTHONPATH=/speech/src api sh -c 'cd /speech && python -m pip install --quiet --disable-pip-version-check numpy num2words && pytest -p no:cacheprovider && ruff check --no-cache . && ruff format --check --no-cache .'

docker compose exec -T web sh -c 'npm run lint && npm run typecheck && npm test && npm run build' 2>&1 | Select-String 'passed|built in|failed|error|warning'; "web exit $LASTEXITCODE"; $probe=Get-ChildItem docs/reviews -Filter 'live*.mjs' | Select-Object -First 1; node $probe.FullName; node docs/reviews/final-recall-check.mjs; $OutputEncoding=[System.Text.UTF8Encoding]::new($false); Get-Content -Raw -Encoding UTF8 docs/reviews/memory_probe.py | docker compose exec -T -e QA_HANDOFF=1 -e AZURE_SPEECH_KEY= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api python -

$OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$source=(Get-Content -Raw -Encoding UTF8 docs/reviews/final-recall-check.mjs).Replace("`r","")
$cases=@'
  ['callback','Please call me tomorrow.','Ahmed','12345'],
  ['negative','Order 12345 is wrong, use 54321.','Ahmed','54321'],
  ['cost','I meant 2500 Egyptian pounds.','Ahmed','12345'],
  ['arStatus','أنا لسه مستني الطلب','Ahmed','12345'],
  ['mixed','قصدي order 54321 مش 12345','Ahmed','54321'],
  ['quantity','I paid 54321 for 3 items.','Ahmed','12345'],
  ['name','My name is not Mona.','Ahmed','12345'],
'@
($source.Substring(0,$source.IndexOf("  ['still'"))+$cases+$source.Substring($source.IndexOf("]"+[char]10+"for("))).Replace('assert.ok(ok, label)','if(!ok) process.exitCode=1') | node --input-type=module; docker compose exec -T api python -c "import os; print(os.getenv('AGENTS_PROVIDER'),{k:bool(os.getenv(k)) for k in ['ANTHROPIC_API_KEY','ASR_URL','TTS_URL','ELEVENLABS_API_KEY','AZURE_SPEECH_KEY','STAFF_TOKEN']})"

docker compose exec -T api python -m resolveflow_api.evaluation --output /tmp/independent_qa_1231.json; "eval exit $LASTEXITCODE"; docker compose exec -T api python -c "import json; d=json.load(open('/tmp/independent_qa_1231.json')); print(d['trials'][0]); del d['trials']; print(json.dumps(d))"

docker compose exec -T api cat /tmp/independent_qa_1231.json

$OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$src=Get-Content -Raw -Encoding UTF8 docs/reviews/memory_probe.py
$events=@'
from sqlalchemy import event
from contextvars import ContextVar
capture=ContextVar("capture",default=None)
@event.listens_for(engine.sync_engine,"before_cursor_execute")
def before(conn, cursor, stmt, params, ctx, many):
    ctx.qa_start=clock()
@event.listens_for(engine.sync_engine,"after_cursor_execute")
def after(conn, cursor, stmt, params, ctx, many):
    if capture.get() is not None:
        capture.get()[0].append(round((clock()-ctx.qa_start)*1000,4))
@event.listens_for(engine.sync_engine,"begin")
def begin(conn):
    conn.info["qa_tx"]=clock()
@event.listens_for(engine.sync_engine,"commit")
@event.listens_for(engine.sync_engine,"rollback")
def end(conn):
    if capture.get() is not None:
        capture.get()[1].append(round((clock()-conn.info["qa_tx"])*1000,4))
'@
$sample=@'
                elapsed=(clock()-start)*1000
                latencies.append(elapsed)
                print("RAW",json.dumps([n,i,j+1,round(elapsed,4),resource.getrusage(0).ru_maxrss/1024,*capture.get()]))
'@
$src.Replace('class Probe:', $events+"`nclass Probe:").Replace('                start = clock()', "                capture.set([[],[]])`n                start = clock()").Replace('                latencies.append((clock()-start)*1000)', $sample) | docker compose exec -T -e AZURE_SPEECH_KEY= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api python -

$ErrorActionPreference='Stop'; ./scripts/check-conversation.ps1 -RestartApi; ./docs/reviews/case-restart.ps1; & (Get-ChildItem docs/reviews -Filter 'database-restart*.ps1' | Select-Object -First 1).FullName; docker compose ps --format "{{.Service}} {{.Health}}"; (Invoke-WebRequest -UseBasicParsing http://localhost:5173/api/health/ready).Content
~~~
