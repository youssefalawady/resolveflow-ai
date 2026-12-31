# ResolveFlow AI — Independent final conversation memory review

30 December 2026 · Local Docker Desktop review · **Requires major improvements before customer use**

## 1. Executive summary

The twelve specified offline fixtures passed, including the six that failed the [original review](conversation-memory-review.md). **The underlying correction and name-retention defects are only partially resolved.** Four of eight additional customer-visible checks failed. A two-order intake check selected the explicitly rejected order in English and Egyptian Arabic, even when the supplied draft identified the right one. The workflow still asked for confirmation. No incorrect action or cross-customer disclosure was observed.

| Measure | Independent result |
| --- | --- |
| Original scenarios | 12/12 (100%), previously 6/12 |
| Original nine unmatched-order recall questions | 9/9 final answers contained both target fields, previously 0/9 |
| Live HTTP replay including the extra pressure fixture | 10/10 answers, 20/20 fields |
| Additional live checks | 4/8 answers, 12/16 fields |
| Combined live answer sample | 14/18 (77.8%), 32/36 fields (88.9%) |
| Automated suites | 318 API and 34 web tests passed |
| Hosted AI | BLOCKED. No provider inference or model-quality score |

These small, selected fixture sets measure application behavior. The combined sample is not an estimate of production accuracy. The twelve-scenario score includes non-recall checks and should not be combined with the answer sample.

## 2. Reviewed branch, commit, and working-tree changes

- Branch `fix/conversation-memory`, HEAD `6eeb6b276e090f4edb0e8ce01316c90d92ac389b`, merge of PR #19. The implementation was **uncommitted**. Checking out that commit alone will not reproduce it.
- At entry there were 21 tracked modifications and 14 untracked files. Reviewed the local diff and local additions, including both review reports, tests and operational scripts. No application edits, switch, commit, merge or push during this review. Added this report and [an independent HTTP test](final-recall-check.mjs).
- The original interim implementation was not a separate commit. Its historical measurements come from the original report. Fresh benchmark comparisons use the archived committed API and current working tree, not a reconstructed interim version.

| Location | Reviewed files at entry |
| --- | --- |
| apps/api/src/resolveflow_api/agents | caller.py, claims.py, dialog.py, intake.py, llm/__init__.py, loop.py |
| apps/api/src/resolveflow_api | config.py, conversation_memory.py, main.py, models.py, seed.py, workflow/agent_graph.py, routes/accounts.py, routes/calls.py, routes/complaints.py |
| apps/api/alembic/versions | 20261230_0004_conversations.py, 20261230_0005_sessions.py |
| apps/api/tests | test_conversation_memory.py, test_memory_v2.py, test_voice_lab.py |
| apps/web/src | App.test.tsx, console/Conversation.tsx, console/Store.tsx, console/api.ts |
| Operations and docs | compose.yaml, scripts/check-conversation.ps1, docs/ARCHITECTURE.md, docs/STATUS.md |
| docs/reviews | conversation-memory-review.md, conversation-memory-review-v2.md, memory_probe.py, run-probe.ps1, live-memory-v2.mjs, case-restart.ps1, database-restart-v2.ps1 |

## 3. Evidence boundaries and architecture

The committed implementation depended on browser-echoed dialog state and short history windows. The interim implementation added bounded PostgreSQL snapshots. Current code separates reported claims, matching against the customer's order list, and confirmation. It stores the latest reply and ordered messages by scoped UUID and revision. The defaults remain 128 retained messages, 20 context messages, 6,000 history characters and 24 hours of idle retention. There is no independent conversation cache.

- **Live automated HTTP.** Node sent synthetic requests through Vite to FastAPI and checked the final customer-facing say field, state, transcript restoration and deletion. No direct browser or manual microphone test.
- **Scripted integration.** The ASGI probe used PostgreSQL and provider doubles. The specialist handoff and case-restart fixtures used separate disposable databases. Direct recall uses deterministic claims, even with the doubles installed. The prior probe's writer counters can describe a previous turn when the recall path skips generation.
- **Real infrastructure.** The API restarted twice. The live proxy checked one conversation and fresh ASGI processes compared the opened case across a separate restart. PostgreSQL was not restarted in this audit.
- **Hosted provider.** AGENTS_PROVIDER was off. No nonempty ANTHROPIC_API_KEY was found in the running API, host environment or local .env. Real English, Arabic and mixed-language inference, token usage, transport latency and cost are blocked. No paid requests were made.

## 4. Original scenario replay

| ID | Steps and expected behavior | Actual result | Verdict |
| --- | --- | --- | --- |
| T01 English | Give Ahmed and 12345, describe damage, ask for both | Returned Ahmed and 12345 with verification pending | PASS |
| T02 Egyptian Arabic | Give أحمد and 12345, describe breakage, ask فاكر رقم الأوردر بتاعي؟ | Returned أحمد and 12345 with Arabic disclaimer | PASS |
| T03 Mixed | Arabic introduction, bilingual speaker complaint, English recall | English attribution with أحمد and 12345 | PASS |
| T04 Long | Ask at customer turns 10, 25, 50 and 100 | Both fields in 4/4 final responses. Retained transcript capped at 128 and marked trimmed | PASS |
| T05 Handoff | Confirm damage, route via coordinator and investigator to finance | Finance received damaged SKU-SPEAKER, quantity one and prior investigator flags without raw name. Case escalated | PASS |
| T06 Restart | Compare two-turn reply after API restart and repeat with an opened case | Live replay matched. Separate case checksum and ESCALATED state matched at revision 2 | PASS |
| T07 Isolation | Use separate owners, same-owner sessions, wrong scope, missing/mismatched/revoked cookies | No observed leak or wrong-owner deletion. Registered-account negative checks returned 401 | PASS |
| T08 Expiry | Advance clock 25 hours, inspect before and after sweep | Resume 404. Physical row removed on sweep, business case remained. Sliding deadline test passed | PASS |
| T09 Pressure | Insert long filler around identifying lines, including “Please call me Ahmed” in the middle | Both pressure answers included both fields despite history selection | PASS |
| T10 Reset | Forget, resume, start fresh, simulate failed deletion | 204 then 404, no stale name in new session. Component kept pointer on failure | PASS |
| T11 Concurrent | 1, 5, 10, 25 and 50 independent workers plus retry regression | Ordered markers and correct revisions. No load failures | PASS |
| T12 Correction | Change 12345 to 54321, then check unknown bare and prefixed corrections with one owned order | Only 54321 in live answer. Unknown corrections cleared old fields. Positive control matched owned 12345 | PASS, narrow fixture |

Examples from the live service

> You gave the name Ahmed. You gave order number 54321. It still needs verification.

> قلت إن اسمك أحمد. قلت إن رقم الطلب 12345. لسه محتاجين نتحقق منه.

## 5. Independent negative and variation tests

Each test started with “My name is Ahmed and my order ID is 12345.” and ended with “What is my name and order ID?” Each used a unique synthetic customer and conversation, with cleanup in a finally block. Expected both fields and a verification disclaimer.

| ID | Intervening message | Expected name / ID | Actual name / ID | Result |
| --- | --- | --- | --- | --- |
| E1 | I am still waiting for my delivery. | Ahmed / 12345 | still waiting for / 12345 | FAIL, High |
| E2 | Actually 2500 EGP was the price. | Ahmed / 12345 | Ahmed / 2500 | FAIL, High |
| E3 | I meant 54321, not order 12345. | Ahmed / 54321 | Ahmed / 12345 | FAIL, High |
| E4 | قصدي ٥٤٣٢١ مش رقم الطلب ١٢٣٤٥ | Ahmed / 54321 | Ahmed / 12345 | FAIL, High |
| E5 | قصدي ٥٤٣٢١ | Ahmed / 54321 | Ahmed / 54321 | PASS |
| E6 | My order was damaged. | Ahmed / 12345 | Ahmed / 12345 | PASS |
| E7 | Please call me Mona. | Mona / 12345 | Mona / 12345 | PASS |
| E8 | 54321 | Ahmed / 54321 | Ahmed / 54321 | PASS |

**Impact beyond display.** In the running API container I supplied check_draft with two synthetic delivered orders ORD-12345 and ORD-54321, an IntakeDraft selecting ORD-54321 with issue late, and the reference produced by Claims.observe after E3 or E4. Both returned ready=True and ORD-12345. The control “Correction: order 54321” returned ORD-54321. No case was submitted in this check.

> I understood: order ORD-12345: arrived late. Is that correct?

In [claims.py](../../apps/api/src/resolveflow_api/agents/claims.py), reference takes the last matched number without interpreting negation. The first regex can accept “Actually 2500” before the currency exclusion runs. NAME accepts “I am” followed by ordinary prose. [check_draft](../../apps/api/src/resolveflow_api/agents/intake.py) gives the extracted reference precedence over the model proposal. An incorrect extraction therefore becomes a real selection risk. In [dialog.py](../../apps/api/src/resolveflow_api/agents/dialog.py), a changed reference after case creation can end the dialog. That downstream interruption is a code-level risk, not an observed action.

## 6. Defect disposition and security

| Original finding | Disposition | Evidence or remaining risk |
| --- | --- | --- |
| H1 stale order | Partial, High | Simple corrections pass. E2–E4 show wrong references and two wrong read-backs |
| H2 session ownership | Partial, High for public use | Password-backed WEB accounts require a matching expiring hashed-token session, logout revocation and HttpOnly cookie. Legacy unregistered demo identities still accept a self-asserted reference. Demo routes remain development/test only |
| H3 final answer filtering | Fixed for tested direct questions | Attributed, unverified answers survive. Unsupported financial amount regression passed. Hosted wording is untested |
| H4 critical-field loss | Partial, High | Structured fields survived trimming. E1 shows an ordinary message can overwrite a valid name |
| M1 retention | Partial | Minute task and opportunistic cleanup exist. Timed execution under backlog was not measured. Stored snapshots remain readable to DB administrators |
| M2 transaction duration | Partial | Follow-up intake can release the connection before inference, then compare revision. First turns, calls and some case operations still span inference |
| M3 stale state and review dispatch | Partial | Improved reset and refreshed case projection. Recovery eligibility depends on conversation expiry and therefore later activity. Deletion or clearing the marker before a crash can lose review dispatch |
| M4 token budget | Partial | 64,000-byte local input guard and bounded history. No measured tokenizer or combined input/output guarantee |
| L1 transcript gaps | Addressed in component tests | Retained transcript requested separately, omissions marked, failed deletion surfaced |

Password-backed checks and absence of observed leaks are not certification of public authentication. Token rotation now requires re-identification. Session storage keeps the conversation pointer, and tab refresh is distinct from active-call recovery. No actual user credentials were printed. No evidence was found of a financial authorization bypass. The complaint workflow, choice confirmation, amount protections, refusal and escalation regression tests passed. These provide scripted evidence, not a live end-to-end remedy trial.

## 7. Performance and resource comparison

Windows Docker Desktop, Python 3.12.16 and PostgreSQL 17.12. The [runner](run-probe.ps1) extracts committed API code into a temporary directory. Both versions use the same API image, fresh migrated databases, the same scripted model and three sequential numbered turns per worker. The archived protocol echoes state. The current one sends a pointer and revision. One process per run, increasing concurrency, nearest-rank P95. No hosted inference or browser network cost. Results below use the second matched sweep, with no other audit jobs running.

| Workers | Calls | Committed mean / median / P95 ms | Current mean / median / P95 ms | Current locked read mean ms | Peak RSS MiB old / current |
| ---: | ---: | --- | --- | ---: | --- |
| 1 | 3 | 4.56 / 4.26 / 5.84 | 8.67 / 8.66 / 8.86 | 1.36 | 121.27 / 121.74 |
| 5 | 15 | 20.56 / 17.52 / 37.47 | 37.90 / 34.87 / 57.16 | 6.30 | 121.64 / 122.24 |
| 10 | 30 | 43.14 / 39.59 / 60.99 | 69.31 / 64.99 / 104.54 | 12.06 | 122.45 / 123.15 |
| 25 | 75 | 93.60 / 85.18 / 149.23 | 186.31 / 182.36 / 253.46 | 26.61 | 123.95 / 124.90 |
| 50 | 150 | 183.39 / 168.77 / 417.30 | 315.20 / 302.88 / 564.69 | 22.52 | 126.20 / 127.52 |
| Pooled | 273 | 132.40 / 94.86 / 369.40 | 234.16 / 212.37 / 481.32 | 21.37 | 126.20 / 127.52 |

- Pooled mean increased 76.9% and P95 increased 30.3% against the committed browser-state baseline. First sweep means were 134.25 vs 222.58 ms and P95 values 323.37 vs 434.78 ms. Both sweeps showed a slowdown. There was no separately versioned v1 snapshot for a matched rerun.
- Each version completed 546/546 load requests across two sweeps, 0% request errors. The current locked lookup mean / median / P95 was 21.37 / 20.39 / 37.93 ms on sweep two. This includes scheduling and ORM overhead, excludes preview, cleanup and commit, and has no committed equivalent. No cache hit or miss rate exists.
- Peak process RSS increased 1.32 MiB at 50 workers. It excludes PostgreSQL and is not a leak test. Short mocked runs do not establish saturation capacity. Instrument pool waits and transaction duration before attributing all latency to SQL.
- Scripted matched final name and ID recall rose from 0/9 to 9/9, or 0/18 to 18/18 fields. The extra live probes qualify that improvement. No real context-token count is available.

## 8. Docker, regression and reproduction

All three containers were healthy after restart. Frontend returned HTTP 200. Vite readiness returned status ok and database up. PostgreSQL migration 20261230_0005 was at head and Alembic found no drift. Bind mounts pointed to D:\resolveflow-ai-1\apps\api and apps\web. Container source hashes matched the checkout for 73 API and 28 web files. The working tree, not the commit alone, was served.

Ruff lint and format check passed for the API project (106 files formatted consistently), mypy passed on 72 source files, 318 backend tests passed with one warning, 34 frontend tests passed. ESLint, TypeScript, Vite production build and both Compose image builds succeeded. Audio tests used simulations. No production deployment or manual listening test was performed.

From the repository root, keep hosted credentials disabled for these synthetic tests. The backend regression command uses the repository's disposable test schema. The two restart scripts interrupt the local API. Run sequentially.

```powershell
docker compose ps
docker compose exec -T api alembic current
docker compose exec -T api alembic check
docker compose run --rm --no-deps -T -e AGENTS_PROVIDER=off -e AZURE_SPEECH_KEY= -e AZURE_SPEECH_REGION= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api sh -c 'ruff check . && ruff format --check . && pytest --tb=short && mypy src'
docker compose exec -T web sh -c 'npm run lint && npm run typecheck && npm test && npm run build'
docker compose build api web
node docs/reviews/live-memory-v2.mjs
node docs/reviews/final-recall-check.mjs
./docs/reviews/run-probe.ps1 -Baseline
./docs/reviews/run-probe.ps1
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -Raw -Encoding UTF8 docs/reviews/memory_probe.py | docker compose exec -T -e QA_HANDOFF=1 api python -
./scripts/check-conversation.ps1 -RestartApi
./docs/reviews/case-restart.ps1
```

The independent variation script prints verdicts for each answer. Inspect the lines, not only its exit status.

## 9. Release decision

**Do not approve customer-facing release.** Keep the synthetic demo available. First reject negated candidates and distinguish reference corrections from money, quantities and other identifiers. If meaning is ambiguous, clear the pending candidate and clarify before confirmation. Require explicit name evidence before overwriting a remembered name. Add E1–E8 and two-owned-order read-back assertions to automated release checks. Retain ownership and financial safeguards.

Before deployment, remove unsigned demo identity paths from public surfaces, separate review dispatch from transcript lifetime, quantify pool contention, and run approved provider-backed multilingual and voice tests. None of the measured local recall percentages can substitute for that evaluation.

