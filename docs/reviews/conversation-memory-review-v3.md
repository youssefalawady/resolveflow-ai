# Conversation memory v3 · 31 December 2026

**Pass for the specified offline fixtures. Public deployment and hosted quality remain unverified.**
Reviewed the uncommitted fix/conversation-memory tree at 6eeb6b2. See the
[submission report](../../FINAL_PROJECT_REVIEW.md) for the file inventory, paired load
measurements, commands and provider setup. The [independent review](conversation-memory-final-review.md)
records the four additional failures and the [first review](conversation-memory-review.md)
records the original six. These historical snapshots were never separate commits.
Historical failures are taken from those runs. Replayed their scenarios against the current tree.

## What failed and what changed

Generic self-descriptions were treated as names. Explicit introductions and renames now
take precedence, and a weak introduction cannot replace an existing name. A correction
keyword used to promote a price. Numeric mentions now use local labels, units and
digit normalization. An order label on a rejected number previously outweighed
positive intent. Resolve positive and negative mentions before matching owned orders.
Ambiguity suspends selection. A stale proposal cannot confirm the disputed order.

## Repeated scenarios

| ID | Evidence and mode | Result |
|---|---|---|
| T01 English | Proxy HTTP returned Ahmed and 12345 with verification pending | Pass |
| T02 Egyptian Arabic | HTTP returned أحمد and 12345 with لسه محتاجين نتحقق منه | Pass |
| T03 Mixed | HTTP attributed أحمد and 12345 in English | Pass |
| T04 Long | HTTP answered with both fields at 10, 25, 50 and 100 turns | Pass |
| T05 Handoff | Scripted agents passed damaged SKU-SPEAKER, quantity one and investigator flags to finance. Case escalated | Pass |
| T06 Recovery | Live API restart replayed the chat. Separate case checksum matched at revision two | Pass |
| T07 Isolation | Automated owner, scope, session and wrong-owner deletion checks preserved the owner’s data | Pass |
| T08 Expiry | Simulated expiry denied retrieval. Cleanup retained the business case | Pass |
| T09 Pressure | HTTP length and filler probes retained both fields. Scripted writer sample contained 20 lines and 5,353 characters | Pass |
| T10 Reset | Live forget and isolated resume checks. Fresh conversation omitted the old name | Pass |
| T11 Concurrent | Independent synthetic workers retained ordered markers and increasing revisions | Pass |
| T12 Corrections | HTTP returned 54321. Unmatched bare and prefixed corrections cleared checked selection | Pass |

**12/12**, previously 12/12 after the first round of repairs and 6/12 initially.
For an unknown order the clarification can list the customer's own orders as options.
The old order was absent from selected fields. Listing a candidate does not confirm it.

## Additional localhost HTTP answers

Each script reads the returned say field and removes its synthetic chat. All eight
answers identified the number as awaiting verification. No hosted generation.

| ID | Follow-up | Previous | Current name and number |
|---|---|---|---|
| E1 | I am still waiting for my delivery. | Wrong name | Ahmed 12345 |
| E2 | Actually 2500 EGP was the price. | 2500 | Ahmed 12345 |
| E3 | I meant 54321, not order 12345. | 12345 | Ahmed 54321 |
| E4 | قصدي ٥٤٣٢١ مش رقم الطلب ١٢٣٤٥ | 12345 | Ahmed 54321 |
| E5 | قصدي ٥٤٣٢١ | Pass | Ahmed 54321 |
| E6 | My order was damaged. | Pass | Ahmed 12345 |
| E7 | Please call me Mona. | Pass | Mona 12345 |
| E8 | 54321 | Pass | Ahmed 54321 |

**8/8**, previously 4/8. Combined with ten original HTTP answers, 18/18 answers
and 36/36 target fields, previously 14/18 and 32/36. The additional mixed complaint
check returned “إنت ذكرت speaker / تلف.” It is excluded from those denominators.

## Business and security regression evidence

The 40 cases in test_claim_resolution.py include unrelated prices, dates, units,
phone and product numbers, multiword names, alternative digit scripts, rejection
order, ambiguity, expiry, production denial and three complaint questions after
100 filler turns. Nine two-owned-order phrasings each exercise three model proposals
including stale and absent choices. The API test submits an ambiguous pair, declines
to proceed on yes, reads back only the corrected selection, opens on confirmation
and refuses to retarget the case. No wrong selection observed in this set.

Registered account checks cover expired, mismatched and revoked cookies, reads and
deletion. No observed cross-customer disclosure in tested paths. Unsigned development
fixtures remain impersonable by design. Do not expose the demo proxy publicly.
Rule-based parsing cannot guarantee arbitrary phrasing, speech transcripts or
unlabelled numeric intent. A standalone four-to-eight-digit reply can be an order.

## Limits and decision

358 API, 34 web and 16 speech tests passed. Historical v2 pooled P95 was 481.32 ms.
Final paired run P95 was 981.66 ms versus 644.61 ms without durable memory.
Latency under contention remains open. Hosted inference was off and the key absent.
No real microphone, external service or paid inference claims. Accept this checkpoint
for a supervised local demonstration only.
