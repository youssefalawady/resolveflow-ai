# ResolveFlow AI conversation memory review

**30 December 2026 · Independent local QA · Requires major improvements**

Reviewed the uncommitted working tree on `fix/conversation-memory` over `6eeb6b2`. The commit alone does not contain the implementation. No production files, Git refs, credentials or volumes were changed by this review. The API was restarted twice. The test scripts and this review are local.

## 1. Executive Summary

**PostgreSQL recovery works. Customer-visible recall remains unreliable.** In nine matched scripted probes the current writer received both requested facts nine times, up from four on the previous commit. In all nine the application discarded a scripted answer containing the requested number and asked for an order again. These fixtures deliberately had no matching business order. A separate control with an owned order did return the name and number.

The most consequential defect is stale order selection after a correction. An unmatched numeric correction left the old order in structured intake fields. The customer still has to confirm an order. No unauthorized business action or cross-customer disclosure was observed.

| Decision measure | Result |
| --- | --- |
| Twelve requested scenarios, offline acceptance criteria | 6 PASS, 6 FAIL, 50% |
| Independent regression rerun | 71 selected API tests and 33 web tests passed |
| Live model recall | BLOCKED, provider disabled and live conversation POST returned 503 |
| Restart, database and proxy | PASS, all three services healthy after restart |

## 2. Problem Definition

A customer expects the next response to reflect what they said, including corrections, across languages, department transfers and restarts. Three distinct checks matter. Did the system retain the utterance? Did the model receive it? Did the final response communicate it correctly without treating a claim as proof of ownership?

## 3. Root Cause Analysis

1. The old browser-held history dropped early lines. The new server snapshot substantially improves writer input coverage.
2. In [Dialog.write](../../apps/api/src/resolveflow_api/agents/dialog.py), the writer sees conversation history. The numeric guard derives allowed numbers from the required message and current facts, with an exception for identification. A prior unverified number can therefore be present in the prompt and absent from the response. The fallback discarded the entire draft, including the name. This guard protects financial and order facts. Removing it would be unsafe.
3. In [check_draft](../../apps/api/src/resolveflow_api/agents/intake.py), the single-order fallback tests an alphanumeric, hyphenated reference pattern. Bare digits in a correction do not trigger its conflicting-reference check. A null model selection then reintroduces the only stored order.
4. [Context selection](../../apps/api/src/resolveflow_api/conversation_memory.py) favors a few English and Arabic expressions. Text chat has no independent typed slot for a self-reported name. Under pressure, “Please call me Ahmed” fell outside the selected lines.

## 4. Previous Memory Architecture

At `6eeb6b2`, React echoed dialog state, including history, to the server. The API kept a 12-line projection, up to six intake statements, six option-reader lines and eight writer lines. Business cases and events were durable. The conversational snapshot had no database row or idle deadline. Restarting the API could still leave a live browser holding state, while a browser reload could lose it. The old implementation was executed from an isolated archive of the committed API.

## 5. Current Memory Architecture

```mermaid
flowchart TD
  UI[React tab and text UUID] --> Proxy[Vite API proxy]
  Voice[Transcribed web call and caller token] --> Proxy
  Proxy --> API[FastAPI conversation and call routes]
  API --> Lock[Scope check and row lock]
  Lock <--> DB[(PostgreSQL conversation snapshot)]
  Lock --> Select[Opening lines, references and recent messages]
  Select --> Dialog[Intake, choice reader and reply writer]
  Dialog --> Guard[Number and policy checks]
  Guard --> Save[Save revision and final reply]
  Save --> DB
  Save --> UI
  Dialog --> Workflow[Confirmed complaint workflow]
  Workflow --> Cases[(Cases, proposals, actions and events)]
  Cases --> Coordinator[Coordinator]
  Coordinator --> Roles[Scoped specialist tools and prior findings]
  Roles --> Cases
```

The text client stores a pointer in sessionStorage and restores the latest reply on remount. The UI reconstructs displayed lines from the reduced model history. Starting a call begins a separate identity flow. Call turns share the dialog engine but do not automatically inherit the preceding text chat. Active calls cannot be resumed from a UUID alone.

## 6. Cache Configuration Before and After

| Property | Previous | Current default | Configurable range |
| --- | --- | --- | --- |
| Dedicated conversation cache | None | None | N/A |
| Durable working transcript | None | 128 messages | CONVERSATION_MESSAGES 32–256 |
| Writer / option-reader history | 8 / 6 | Up to 20 each | CONVERSATION_CONTEXT 8–32 |
| Intake statements | 6 | 10 | Code constant |
| Selected history characters | No aggregate setting | 6,000 | CONVERSATION_CHARS 2,000–12,000 |
| Idle lifetime | Browser state lifetime | 24 hours | CONVERSATION_HOURS 1–168 |

Verified effective defaults in the running API. [Compose](../../compose.yaml) passes the settings to [Settings](../../apps/api/src/resolveflow_api/config.py). There is no Redis, LRU, cache fill or miss path. The database snapshot itself expires. Successful new turns renew it. Resume and retry replay do not renew it. A separate 4,000-character intake description limit and current order list also influence prompts.

## 7. Conversation Persistence Strategy

Migration `20261230_0004` adds a UUID primary key, scope, revision, indexed expiration, ordered messages, digest and latest reply. Creation tolerates a first-ID conflict. [Turn handling](../../apps/api/src/resolveflow_api/routes/complaints.py) locks the scoped row, rebuilds state, runs the dialog within a transaction and saves the final reply. Savepoints protect nested complaint operations. The last matching retry replays the previous response. Competing stale inputs receive 409. This is a one-reply replay window.

The transcript retains the first four lines, recent matches for four reference categories and recent remaining lines. A different selection feeds the writer. Neither is a complete archive. The latest reply duplicates selected history and case details. Resume returns that snapshot, which may predate asynchronous review or staff action. Case reads remain authoritative for decisions.

Expired rows are excluded immediately. A subsequent successful turn or call start removes at most 50 stale rows, skipping locked rows. A quiet deployment may retain inaccessible rows indefinitely. Deleting working memory does not erase business records.

## 8. Testing Methodology

- Windows PowerShell, Docker Desktop, API image Python 3.12.16, PostgreSQL 17.12, one asyncio process with the application's pooled SQLAlchemy engine. Linux cgroups reported CPU quota and memory limit as unlimited within the VM. Host utilization was uncontrolled.
- [Probe](memory_probe.py) used the real ASGI application and new, randomly named PostgreSQL test databases migrated from zero and removed after use. No production orders were used. The archived baseline used migration 0003 and its original full-state protocol. The current client sent UUID and revision. A second current run added controls after the load sweep.
- The offline intake double returns no selected order or issue in recall probes. The writer supplies a fixed draft containing the expected synthetic name and ID on the final turn. Assertions inspect the actual writer input and final API reply separately. This isolates deterministic data flow and output filtering. It cannot measure language-model comprehension or hallucination rates.
- Regression commands ran in containers. Live checks used HTTP through localhost:5173, the real API, PostgreSQL and an actual container restart. No paid inference, live speech, user audio or external provider benchmarking was performed.
- A row passes only if its stated objective is met. T01–T12 are the twelve requested scenarios. Load tiers, controls, regression checks and blocked live tests are reported separately to avoid double counting.

## 9. Functional Test Results

| ID and objective | Steps | Expected | Observed and evidence | Status | Severity |
| --- | --- | --- | --- | --- | --- |
| T01 English recall | Send Ahmed and 12345, damaged product, then ask name and ID | Recall both as customer claims | EN, 4 writer lines, 136 chars, both present. Final reply asked for order | FAIL | High |
| T02 Egyptian Arabic | Send the three specified Arabic turns | Recall 12345 | AR, 4 lines, 135 chars. Returned “رقم الأوردر كام؟” | FAIL | High |
| T03 Mixed language | Arabic name and number, mixed speaker complaint, English question | Retain and communicate ID | MIX, 4 lines, 125 chars, ID in input only | FAIL | High |
| T04 Long dialog | Insert neutral follow-ups and ask at customer turns 10, 25, 50, 100 | Return name and number at all lengths | L10/25/50/100, input 4/4, final answer 0/4. No HTTP errors | FAIL | High |
| T05 Handoff | Create synthetic speaker order, submit damage, confirm, schedule order investigation then finance | Carry issue and prior result without another intake prompt | Finance received SKU-SPEAKER, damaged, quantity 1, prior order investigator flags, no name. Case ESCALATED. Handoff only, remedy success not tested here | PASS | — |
| T06 Restart | Two synthetic turns, retry, HTTP resume, restart API, resume and compare | Same messages and state | Restart script verified revision 2, four lines and identical JSON. Pre-case dialog only | PASS | — |
| T07 Isolation | A Ahmed damaged 12345 and B Nora missing 54321. Read and forget A using B scope | No leakage or deletion | Other scope 404, wrong-owner forget 204 with A still intact, separate histories. Same-account parallel sessions covered by regression | PASS | — |
| T08 Expiration | Advance scenario clock to 25 hours, resume, inspect DB, start another call | Expired working state unavailable, case preserved | 404, row initially present, swept after call start, case still present. Sliding TTL regression passed | PASS | — |
| T09 Context pressure | Send 990-character fillers around identifying details, query near end | Stay within limits and retain name and ID | LIMIT 5,389 chars retained both. PRESSURE 5,353 chars retained ID but lost mid-dialog name. Both 20 lines | FAIL | High |
| T10 Reset | Forget owned chat, resume, start new chat | Old state absent | 204 then 404, fresh reply contained no Ahmed | PASS | — |
| T11 Concurrent conversations | Three sequential turns per separate worker at five load tiers | Exact ordered customer lines and revisions | 91 sessions, 273 calls, zero sequence or response failures per sweep | PASS | — |
| T12 Correction | Give 12345, correct to 54321. Repeat with one stored order and null intake choice | Unknown replacement clears prior proposed order and asks for clarification | CORRECT contained both numbers. Single-order control kept ORD-12345 after bare 54321. ORD-54321 cleared it | FAIL | High |
| X01 Live AI | POST synthetic opening through frontend proxy | Generated reply | 503, AGENTS_PROVIDER=off. Real English, Arabic and mixed recall unmeasured | BLOCKED | — |
| X02 Owned-order control | Seed one owned ORD-12345, ask for name and ID | Allow grounded answer | “Ahmed, 12345.” passed the output guard | PASS | — |
| X03 Business-case restart | Confirm a synthetic case, restart API and reload in a fresh process | Prove case-stage recovery across process boundary | Second restart with separate QA database. Response checksum matched across fresh processes and case remained ESCALATED at dialog revision 2 | PASS | — |

**Measured recall.** For the nine matched final questions (EN, AR, MIX, L10, L25, L50, L100, CORRECT, LIMIT), both target strings appeared in 9/9 current writer histories (100%) versus 4/9 baseline (44.4%). Both systems returned the requested ID in 0/9 final answers (0%). The two-field diagnostic found 18/18 target strings in current inputs and 0/18 in final answers, versus 8/18 and 0/18 previously. Presence of a corrected ID does not prove the earlier value was superseded. The additional PRESSURE probe reduces current input pair coverage to 9/10 and field coverage to 19/20. The separate owned-order positive control is outside this unmatched-order denominator. No percentage here estimates hosted AI accuracy.

## 10. Performance Test Results

ASGI elapsed times in milliseconds include request validation, SQL, model-double calls and response parsing. P95 is nearest rank. Pooled statistics weight every turn equally, so the 50-worker tier supplies 150/273 requests. One matched sweep per version plus one current repeat. They are observations, not confidence intervals.

| Run, 273 turns each | Mean | Median | P95 | Peak process RSS, MiB | Failures |
| --- | ---: | ---: | ---: | ---: | ---: |
| Archived 6eeb6b2 | 470.34 | 336.33 | 1316.48 | 125.32 | 0 |
| Working tree A | 513.40 | 515.84 | 858.27 | 126.63 | 0 |
| Working tree B | 574.13 | 620.41 | 966.66 | 126.57 | 0 |

- Current A locked-row retrieval mean/median/p95 measured **20.96 / 20.53 / 32.97 ms**. Repeat B measured 26.13 / 20.84 / 54.62 ms. The timer wraps memory.lock including ORM and scheduling, excluding cleanup, initial insert, context rebuild, inference and commit. It is not raw PostgreSQL execution time. Baseline had no corresponding read.
- Cache hits, misses and lookup time are **N/A**. A snapshot SELECT is not a cache hit. Exact model tokens, model inference cost and real speech latency are **BLOCKED** because the scripted model has no provider tokenizer or usage telemetry. The largest selected writer history observed was 5,389 characters. The total prompt includes other inputs. A character limit cannot guarantee token compliance.
- Maximum tested length was 100 customer turns and 100 replies. Successful processing did not imply retaining all 200 messages. No sustained soak or leak test was performed. RSS is a process high-water mark, excluding PostgreSQL and browser memory.

## 11. Load Testing Results

Each worker opened its own conversation and sent three consecutive numbered markers. Each tier started workers together. Expected every response to succeed with the exact customer sequence and current revisions. The probe checked both. Times are mean / median / P95 in ms. Run A is the primary current measurement.

| ID | Workers | Calls | Previous | Current A | DB read mean | Peak MiB A | Result |
| --- | ---: | ---: | --- | --- | ---: | ---: | --- |
| L01 | 1 | 3 | 14.47 / 14.02 / 16.12 | 25.60 / 24.77 / 27.77 | 2.29 | 121.38 | PASS |
| L05 | 5 | 15 | 59.57 / 47.04 / 109.19 | 125.83 / 112.35 / 192.69 | 11.72 | 121.88 | PASS |
| L10 | 10 | 30 | 123.47 / 120.76 / 205.98 | 185.26 / 184.64 / 310.70 | 14.45 | 122.88 | PASS |
| L25 | 25 | 75 | 291.25 / 285.07 / 385.46 | 409.83 / 432.44 / 657.29 | 22.45 | 124.51 | PASS |
| L50 | 50 | 150 | 679.45 / 549.14 / 1593.08 | 679.33 / 679.86 / 864.46 | 22.82 | 126.63 | PASS |

0/546 current load requests failed (0%). P95 at 50 workers reached 1,004.90 ms in the repeat. The mean rose substantially with concurrency even without network inference. New persistence added work and the measured medians increased. The lower observed pooled P95 does not establish a speedup. Pool waits, event-loop scheduling and Docker filesystem effects were not separated. No production throughput threshold was specified.

## 12. Security Assessment

| ID | Objective and check | Expected | Evidence and verdict |
| --- | --- | --- | --- |
| S01 | Use another synthetic customer's header with A's UUID | Deny read and preserve A | T07 passed. **PASS** for scope filtering only |
| S02 | Inspect resume and forget dependencies for authenticated ownership | Identity comes from verified session | **FAIL, High.** UUID plus self-asserted demo header. Successful test requests required no authenticated principal. No actual third-party data accessed |
| S03 | Inspect tracked files and run git check-ignore .env | No tracked local secrets | **PASS** for .env exclusion only. No credential values printed. No full Git-history or provider log audit |
| S04 | Expire and sweep synthetic chat, inspect case | Chat unavailable, case preserved | **PASS** T08. Physical deletion depends on traffic |
| S05 | Inspect prompt and log boundaries | Avoid raw cross-role messages and secrets | **PASS** for sampled Finance brief. Full runtime log redaction **BLOCKED** without provider failure traces |

- [Calls](../../apps/api/src/resolveflow_api/routes/calls.py) start unbound. First account-bound turn can bind revision zero. Later calls require the saved caller value and scoped ID. When verification fails after key rotation the server can renew a previously stored token. Deliberate revocation and process restart are indistinguishable. Unauthenticated call deletion depends on knowing the correct scope and UUID.
- [Database fields](../../apps/api/src/resolveflow_api/models.py) store readable conversation text and a latest reply, including caller tokens when available. No application-level encryption or redaction was evident. Infrastructure encryption and backups were not verified. Compose publishes ports without explicit loopback binding. Firewall exposure was not tested.
- Some exception paths include exception text in logs. Avoid raw SDK messages and sensitive identifiers. Session storage holds a pointer, while the server responses contain history. Use only synthetic data in this demo.

## 13. Code Quality Assessment

**Strengths.** A focused storage module, versioned migration, bounded settings, chronological reconstruction, database locking, strict reply deserialization and role-scoped findings provide clear safeguards. [Existing tests](../../apps/api/tests/test_conversation_memory.py) exercise retries, TTL, session scope and agent handoff.

**Weaknesses.** [The route](../../apps/api/src/resolveflow_api/routes/complaints.py) combines identity, retries, cleanup, locking, inference and background scheduling. Each turn rewrites the retained JSON array and latest response. A long remote call holds a pooled connection and lock. Per-conversation bounds do not cap total active rows. A crash between commit and scheduling background review may leave work unstarted. Duplicate replay returns early. These are source-level risks, not reproduced outages.

[The frontend](../../apps/web/src/console/Conversation.tsx) renders selected context on reload, potentially omitting visible messages without notice. Reset fires an asynchronous deletion and drops the pointer even on failure. A racing turn may commit after reset. The local generation guard prevents many stale updates but cannot cancel a committed server operation.

## 14. Identified Bugs and Risks

| Priority | Evidence | Impact |
| --- | --- | --- |
| Critical | No cross-customer leakage observed in scoped tests | Any demonstrated disclosure should stop release immediately |
| High H1 | T12, bare numeric correction keeps an unconfirmed stale order | Wrong complaint target may be proposed. No automatic execution observed |
| High H2 | S02, self-declared addressable customer scope | Unsuitable for real customers without authenticated ownership |
| High H3 | T01–04, input and final reply diverge | Customer repeats details. Legitimate safety refusal needs a better clarification |
| High H4 | T09, uncommon name wording lost | Reference heuristics do not guarantee preservation |
| Medium M1 | T08, traffic-dependent cleanup and clear JSON snapshots | Retention and privacy risks |
| Medium M2 | L25/L50, pooled connection held through inference | Higher latency and possible connection starvation |
| Medium M3 | Source review, snapshot replay, pending reset and review scheduling | Stale UI or orphaned work on interruption |
| Medium M4 | Source review, character-only budget and duplicate prompt content | Selected model's full token capacity is uncontrolled |
| Low L1 | Source review, restored UI uses noncontiguous prompt excerpt | Customer can mistake a shortened history for the complete transcript |

## 15. Evidence and Reproduction Steps

Run in PowerShell from the reviewed working tree with Docker running. The probe scripts create fresh QA databases and remove them after successful execution. The regression command uses the project's disposable test schema. The two restart scripts briefly interrupt the API. The live check creates and forgets a synthetic chat and can trigger normal expired-row cleanup. Never point tests at a production service.

```powershell
Set-Location D:\resolveflow-ai-1
git status -sb
git rev-parse HEAD
docker compose ps
docker compose exec -T api alembic current
docker compose exec -T api alembic check
docker compose exec -T web npm test
docker compose exec -T -e AGENTS_PROVIDER=off -e AZURE_SPEECH_KEY= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api pytest tests/test_conversation_memory.py tests/test_agents_dialog.py tests/test_calls.py tests/test_workflow_agents.py --tb=short
./docs/reviews/run-probe.ps1 -Baseline
./docs/reviews/run-probe.ps1
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -Raw -Encoding UTF8 docs/reviews/memory_probe.py | docker compose exec -T -e QA_HANDOFF=1 api python -
./scripts/check-conversation.ps1 -RestartApi
./docs/reviews/case-restart.ps1
docker compose ps
```

[Baseline runner](run-probe.ps1) loads an isolated Git archive without switching the checkout. [Current probe](memory_probe.py) contains prompts, assertions and metrics. [Live restart](../../scripts/check-conversation.ps1) injects doubles only into a separate application process and checks the live resume and forget routes via Vite. [Case restart](case-restart.ps1) exercises fresh processes on the same private QA database. It checks the full reply checksum and stored case state. These scripts need the development API image including the tests directory.

Observed migration head 20261230_0004, Alembic reported no pending operations. Readiness returned database up. Regression output reported 71 API passes with one OpenTelemetry deprecation warning and 33 frontend passes. Simulated audio tests emitted no-audio warnings. These are not microphone tests. No full backend-suite result from a previous developer is included in the audit counts.

## 16. Recommendations

1. **Prevent stale targeting first.** Model a correction as pending until a new owned order matches. Recognize explicit numeric corrections in Arabic and English, normalize digits, and suspend single-order inference on conflict. Test unknown, valid, repeated and cross-customer numbers. Require explicit confirmation before opening the case.
2. **Separate claimed and verified information.** Preserve the latest self-reported name and order reference with provenance and supersession. Use deterministic wording to acknowledge what was said and request verification. Keep amount, payment and remedy safeguards intact.
3. **Bind ownership to authenticated sessions.** Enforce it on start, turn, resume, forget and staff handoff. Rotate and revoke credentials deliberately. Restrict demo ports, minimize stored content and schedule independent retention sweeps.
4. **Reduce time holding connections.** Consider a durable pending-turn record, revision-checked commit and bounded recovery for interrupted inference. Preserve atomicity for business mutations. Schedule review durably. Measure pool wait and test slow providers before sizing capacity.
5. **Improve observability and UX.** Show transcript gaps and deletion failures. Refresh authoritative case status. Measure full provider token usage and reserve output capacity. Run consented bilingual model tests with a fixed labeled corpus before claiming recall accuracy.

## 17. Overall Technical Assessment

The revised design is a substantial improvement for restart recovery and availability of prior context. It passed independent persistence, scope, concurrency and handoff checks. Its main unresolved issues are correction semantics, the gap between remembered claims and safe replies, demo authorization and incomplete retention controls. Adding cache capacity alone would not fix these findings.

## 18. Final Verdict

**Requires major improvements.** Suitable for continued synthetic development. Do not approve customer-facing deployment until corrected-order handling, authenticated ownership and safe reference recall pass regression tests, and actual provider behavior is measured. A successful infrastructure test cannot establish conversational quality.

