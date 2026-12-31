# ResolveFlow AI conversation memory review v2

30 December 2026 · Local branch `fix/conversation-memory` · Base `6eeb6b2`

**Verdict — Ready for controlled local demonstration of the tested text memory flows. Production and real-model acceptance remain blocked.** All twelve offline scenarios passed. The live frontend proxy returned the requested reported name and number in ten out of ten synthetic conversations. No paid model or microphone was exercised.

## 1. Previous review findings

The [first audit](conversation-memory-review.md) passed 6/12 scenarios. PostgreSQL persisted the turns, yet none of nine scripted unmatched-order questions produced the requested ID. Bare-digit corrections could retain a stale order. Password-backed conversation access relied on a demo header. Other findings concerned session rotation, deletion, inference under lock, review dispatch, prompt size and misleading transcript gaps.

## 2. Root causes

- The numeric guard only admitted numbers grounded in checked facts or the required reply. The earlier design had no distinct safe way to repeat a customer's unverified statement.
- The single-order fallback detected prefixed references but missed bare numeric corrections. Replaying a null or stale model choice could restore the wrong order.
- A handful of reference patterns selected prior lines. A customer name outside the selected window could disappear.
- The same projection was used for prompts and chat restoration. A UI reset discarded the pointer even on HTTP failure. Login did not establish a revocable server session.

## 3. Implemented fixes

Reported claims have their own typed state. Name, latest numeric reference, up to eight superseded references, clarification status, basic issue, product and requested remedy can survive transcript trimming. The order parser normalizes Arabic, Persian and Western digits. Explicit references take precedence over stale model suggestions. A conflict or invalid correction prevents implicit single-order selection. Owned matches populate verified_order. The case-opening confirmation sets confirmed_order. A correction cannot retarget an opened case.

A narrow deterministic read operation acknowledges what the customer said. It does not ask a writer to invent verification. Unmatched references receive a disclaimer. Regular generated replies still undergo numeric filtering. With hosted agents disabled the text endpoint can save claims and answer recall questions. It cannot investigate or execute an action in this mode.

Status and prior findings remain linked through case ID, complaint views and durable event history. Resume checks for a newer case version. A specialist sees the allowed brief and previous-round flags. It receives no extra tools.

## 4. Modified files

Paths below describe this follow-up on top of the uncommitted v1 implementation. The earlier audit, probe and v1 tests remain available.

| Area | Paths |
| --- | --- |
| New backend files | `apps/api/src/resolveflow_api/agents/claims.py`, `apps/api/alembic/versions/20261230_0005_sessions.py`, `apps/api/tests/test_memory_v2.py` |
| Changed under `apps/api/src/resolveflow_api/` | `agents/caller.py`, `agents/dialog.py`, `agents/intake.py`, `agents/llm/__init__.py`, `conversation_memory.py`, `main.py`, `models.py`, `routes/accounts.py`, `routes/complaints.py` |
| Changed under `apps/web/src/` | `App.test.tsx`, `console/Conversation.tsx`, `console/Store.tsx`, `console/api.ts` |
| Operations and documentation | `compose.yaml`, `docs/ARCHITECTURE.md`, `docs/STATUS.md`, this document, [live check](live-memory-v2.mjs), [database restart check](database-restart-v2.ps1) |

## 5. Before and after architecture

| Boundary | v1 | v2 |
| --- | --- | --- |
| Customer claim | Selected text or a model proposal | Typed reported state independent of verified and confirmed references |
| Recall response | Writer plus business-number filter | Deterministic attribution, explicit uncertainty, no mutation |
| Account ownership | Customer reference | Matching authenticated session for password-backed customers |
| Model wait | Transaction held throughout | Subsequent text intake prepares outside the transaction and checks the revision again under lock |
| Restoration | Prompt excerpt | UI requests retained transcript, marks omissions and retains pointer on failed deletion |
| Cleanup and review | Traffic only, in-process dispatch | Minute maintenance loop plus call-start sweeps, pending marker and bounded recovery |
| Budget | Bounded history only | Same history plus a 64,000-byte local input ceiling including instructions and schema |

The defaults remain 128 retained messages, 20 selected messages, 6,000 history characters and a 24-hour sliding lifetime. There is no dedicated conversation cache. A miss after expiration does not recreate the expired chat. Business records follow a separate lifecycle.

## 6. Before-and-after functional results

| ID | Check and observed evidence | v1 | v2 |
| --- | --- | --- | --- |
| T01 | English Ahmed and 12345, damage, recall. Returned both as claims | FAIL | PASS |
| T02 | Egyptian Arabic three-turn example. Returned أحمد and 12345 with verification pending | FAIL | PASS |
| T03 | Arabic introduction, mixed speaker complaint, English question. Returned أحمد and 12345 | FAIL | PASS |
| T04 | Query on customer turns 10, 25, 50 and 100. All four returned both fields | FAIL | PASS |
| T05 | Scripted damage intake, confirmation, coordinator, order investigation then finance. Finance saw SKU-SPEAKER, quantity one and earlier role flags. Case escalated | PASS | PASS |
| T06 | API restarts preserved the pre-case snapshot and a separate escalated case at revision 2. PostgreSQL restart preserved a separate live claim | PASS | PASS |
| T07 | Wrong scope could neither read nor delete. Missing, mismatched and revoked account sessions failed with 401 | PASS | PASS |
| T08 | Sliding TTL regression passed. At simulated hour 25 resume returned 404. A sweep removed the row while preserving the case | PASS | PASS |
| T09 | Both high-pressure inputs recalled the name and ID, including a mid-dialog “Please call me Ahmed” outside the recent history | FAIL | PASS |
| T10 | Forget returned 204, resume returned 404, fresh chat omitted old details. Failed reset retained the pointer in a frontend test | PASS | PASS |
| T11 | Five concurrency levels, exact ordered customer sequences, matching revisions, no worker errors. Identical retry regression passed | PASS | PASS |
| T12 | Correction from 12345 to 54321 returned only the replacement. Both bare and prefixed unknown references cleared the old selection. Owned matches still required confirmation | FAIL | PASS |

Offline pass rate rose from 6/12 (50%) to 12/12 (100%). These tests do not certify provider reasoning, complete spoken calls or public identity assurance.

## 7. Recall measurements

The nine original matched questions had 0/9 final ID matches in v1 and 9/9 in v2. The extra pressure question passed too. The live test checked both name and reference, giving 20/20 expected field matches across ten final answers. It also checked the unverified disclaimer, null verified_order, absence of a case, stable revision, restored replies, bounded transcript and post-deletion 404.

Example live responses

> You gave the name Ahmed. You gave order number 54321. It still needs verification.

> قلت إن اسمك أحمد. قلت إن رقم الطلب 12345. لسه محتاجين نتحقق منه.

These are deterministic application outputs. The v1 harness's writer-input column refers to the last writer request, which can now be an earlier turn. It is not evidence of model recall on the deterministic path. Hosted recall accuracy is unmeasured.

## 8. Security improvements

- Password registration and login set a random HttpOnly, SameSite Strict cookie. The API stores its digest and expiry. Logout revokes the session. HTTPS requests enable the Secure flag. Existing users may need to sign in once after upgrading.
- Account-scoped access checks the session against the referenced owner. Duplicate customer headers are rejected. Registered callers must sign in. Invalidated caller signatures require identification again instead of issuing a new token from an unverifiable value.
- Compose publishes the three host ports on IPv4 loopback. Development and test guards keep the demo surface closed outside those environments. Unregistered fictional identities still use the development header. This is not a public authentication system.
- The guard against unsupported financial numbers remains active. The model cannot approve a refund, select a foreign order or bypass confirmation. No cross-customer disclosure was observed in the scoped tests.

## 9. Performance measurements

Windows Docker Desktop, Python 3.12.16, PostgreSQL 17.12, local ASGI HTTP client and scripted model. Each worker sent three sequential markers. The primary final sweep ran without a concurrent Docker build. Times in milliseconds. P95 uses nearest rank.

| Workers | Calls | v1 mean / median / P95 | v2 mean / median / P95 | v2 locked-read mean | v2 peak RSS MiB |
| ---: | ---: | --- | --- | ---: | ---: |
| 1 | 3 | 25.60 / 24.77 / 27.77 | 14.67 / 14.73 / 15.22 | 2.28 | 122.00 |
| 5 | 15 | 125.83 / 112.35 / 192.69 | 66.28 / 65.85 / 100.75 | 11.22 | 122.63 |
| 10 | 30 | 185.26 / 184.64 / 310.70 | 140.12 / 131.50 / 180.22 | 28.26 | 123.25 |
| 25 | 75 | 409.83 / 432.44 / 657.29 | 482.89 / 476.34 / 733.48 | 57.91 | 125.00 |
| 50 | 150 | 679.33 / 679.86 / 864.46 | 720.33 / 714.25 / 1536.58 | 59.27 | 127.63 |
| Pooled | 273 | 513.40 / 515.84 / 858.27 | 547.65 / 486.40 / 1310.86 | 52.22 | 127.63 |

Two v2 sweeps had 0/546 worker-request failures. The earlier sweep overlapped building and testing and preceded the removal of per-turn cleanup. Its pooled mean was 814.43 ms and P95 was 1934.19 ms. The final pooled P95 still exceeded v1. The additional read and revision check trade short synthetic throughput for releasing the connection during follow-up model latency. The timer wraps the locked ORM lookup, including possible pool wait, and excludes the preview query. No provider latency was simulated. Cache hit and miss rates are inapplicable.

## 10. Automated regression results

- Full API suite passed twice, 318 tests on each run, one dependency warning. The final run took 141.80 seconds. New backend tests cover multiple digit systems, stale and cross-customer selections, malformed references, repeated corrections, confirmation, real credential-cookie checks, bilingual recall and the input ceiling.
- Web suite passed 34 tests, including failed reset and restored transcript behavior. ESLint, TypeScript and the Vite production build passed. Web tests used simulated audio.
- Ruff lint and formatting passed, 106 Python files checked for formatting. Strict mypy passed for 72 source files. No API keys were used for automated tests.

## 11. Real AI provider results

**BLOCKED.** The repository defaults AGENTS_PROVIDER to off for local development. Its supported hosted adapter is Anthropic. Checks found no nonempty ANTHROPIC_API_KEY in the local .env, host environment or running API, and no configured CLI directory in that container. No hosted request was sent. No key or model access was invented.

To enable a future test, edit the existing ignored project .env locally. Set AGENTS_PROVIDER to anthropic, ANTHROPIC_API_KEY to a valid private credential and AGENTS_MODEL to a model ID enabled for that account and compatible with the adapter. Keep the credential out of chat and source control. Recreate the API with `docker compose up -d --no-deps --force-recreate --wait api`. Run a small, approved set of synthetic bilingual calls and verify real model requests separately from deterministic recall. Do not run the load probe against a paid model.

## 12. Docker and reproduction

API and web images rebuilt. PostgreSQL was recreated with its existing volume and explicitly restarted. The API was restarted for the two recovery checks. Migration 20261230_0005 was at head, and Alembic detected no drift. All three services reported healthy. The storefront returned 200 and the frontend readiness proxy reported database up.

Run from the repository root with agents off. Restart checks interrupt local services. Run them sequentially and outside database test runs.

```powershell
docker compose ps
docker compose exec -T api alembic current
docker compose exec -T api alembic check
node docs/reviews/live-memory-v2.mjs
./docs/reviews/run-probe.ps1
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content -Raw -Encoding UTF8 docs/reviews/memory_probe.py | docker compose exec -T -e QA_HANDOFF=1 api python -
./scripts/check-conversation.ps1 -RestartApi
./docs/reviews/case-restart.ps1
./docs/reviews/database-restart-v2.ps1
```

The live Node check reads actual HTTP responses through Vite. Component rendering uses the returned say field. No automated real-browser microphone interaction was performed. The load, handoff and opened-case fixtures use disposable databases. The live checks remove their synthetic chats.

## 13. Remaining limitations

- Reported fields use bounded language patterns, not comprehensive entity understanding. Free-form names, unrelated numbers, negations and ambiguous corrections need a wider evaluation corpus. The current order lookup is limited to the customer's recent orders. Older matches may require staff.
- Initial turns, voice and case-changing steps can still hold a database connection during inference. Investigate pool waits at 25–50 workers before scaling. The 64,000-byte ceiling is a conservative local limit, not exact token accounting or a provider guarantee.
- Cleanup runs while the API is running. The timed scheduler and crash windows were not fault-injected. A review marker can be lost if the chat is deleted before recovery or the process fails during its single recovery attempt. Use a separate durable dispatch queue if guaranteed review is required.
- Conversation text remains readable to database administrators. Approve retention, encryption, identity and redaction controls before processing real customer data. Existing development accounts and shared synthetic customers are not a production identity solution.
- Caller key rotation invalidates the old call token. Live audio and provider behavior remain unverified.

## 14. Final evidence-based verdict

**Pass for the twelve scoped local scenarios. Not fully ready for customer deployment.** The specific customer-visible recall and stale-selection defects were reproduced and resolved for the measured inputs. Real provider validation, production identity and data protection, plus high-concurrency performance work, remain open. No changes were committed, merged or pushed.

