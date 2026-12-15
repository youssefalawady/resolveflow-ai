# Checkpoint 3 validation — 13 December 2026

**Local feasibility pass pending owner review.** Recommend ElevenLabs Scribe v3 Live as provisional primary and Azure Speech as an optional fallback for single-language turns.

## Follow-up audit on 15 December 2026

The original lab merged in [PR #3](https://github.com/youssefalawady/resolveflow-ai/pull/3). This follow-up builds on `0be1848` and leaves the team's complaint API and departmental services unchanged. No new hosted calls or physical microphone trials were made.

From the repository root, run `node docs/evidence/verify-cp3.mjs` with Node 24. The script checks the export hash, prompt definitions, pairing, unique attempts, first update times, WER and pooled semantic matches. It prints per-provider means. All checks reproduced the table below. The original field scores come directly from the export.

On Python 3.12.16, all six voice API cases passed. The full suite passed 41 tests and skipped 48 PostgreSQL-dependent tests. Ruff lint and formatting and mypy passed. Alembic listed head `20261215_0002`. Docker was unavailable, so Compose and applied migrations remain unverified. FastAPI TestClient returned 200 for liveness and provider status and 503 for readiness. The local web server returned 200 for `/voice-lab`. Node 24.24.0 passed all 22 frontend tests, ESLint, type checking and production build. New tests cover worklet failure and late microphone permission after disposal.

For a physical smoke test, open [the local lab](http://localhost:5173/voice-lab), consent, select a synthetic Arabic prompt, record, stop and listen through the audio controls. Repeat with English. Play the browser reply and simulate interruption, then mark two failures and inspect the handoff JSON. Export before refreshing. Keep provider buttons unused until previously shared keys are revoked and replaced locally. No new paid run is required to review this evidence.

## Evidence and decision

The user exported [14 provider attempts](evidence/checkpoint-3/measurements.json) from seven synthetic recordings. Each prompt has one Azure and one ElevenLabs result with matching clip ID and duration. All attempt IDs are distinct. This supports paired replay. The export contains no audio for independent acoustic verification.

Source file `voice-lab-1797185928072.json` exported at 2026-12-13T18:18:48.071Z. Source and evidence SHA-256 both equal `B29293300E57A020A49C5548C3320C45B8C240D022DB5E3F0D3548296628F9FE`. All original transcripts, interim updates, timings, scores and attempt records are preserved. No failure flag or empty final occurred. Attempts outside the export cannot be assessed.

[Provider comparison CSV](evidence/checkpoint-3/provider-comparison.csv) · [Execution summary](evidence/checkpoint-3/test-execution-summary.md)

| Across seven clips per provider | Azure | ElevenLabs |
|---|---:|---:|
| Mean normalized WER | 27.38% | 40.65% |
| Original mean field score | 85.71% | 92.86% |
| Recalculated semantic score, mean per case | 92.86% | 100% |
| Semantic fields matched, pooled | 10/11 (90.91%) | 11/11 (100%) |
| Correct final replacement | 1/1 | 1/1 |
| Median first partial / final (ms) | 2,897 / 6,513 | 2,217 / 6,832 |
| Mean first partial / final (ms) | 2,711 / 6,583 | 2,284 / 7,012 |
| Failed calls or empty transcripts | 0/7 | 0/7 |

ElevenLabs retained the refund intent that Azure omitted and reproduced the Egyptian prompt exactly. Azure rendered the Egyptian order word as “الأردن” while retaining 5821 and the charger. ElevenLabs returned the first partial earlier on all seven clips. Azure finished earlier on all seven and had lower mean WER. Prioritize preservation of customer intent and identifiers for this bilingual use case. Use Azure selectively if the primary is unavailable and the language is known. Confirm order numbers and ambiguous intent with the customer. Offer text or human help after repeated failure. Automatic failover is outside this experiment.

## All paired results

Each latency pair is first partial / final in milliseconds from provider replay start, including transmission. WER is the exported normalized word edit distance divided by reference word count. Original and semantic columns show field accuracy. All 14 rows completed.

| Case | Provider | WER | Original | Semantic | Latency (ms) |
|---|---|---:|---:|---:|---:|
| Modern Standard Arabic, damage | Azure | 0% | 100% | 100% | 2477 / 7697 |
| | ElevenLabs | 50% | 50% | 100% | 2091 / 8615 |
| Egyptian Arabic, missing item | Azure | 62.50% | 100% | 100% | 2486 / 6232 |
| | ElevenLabs | 0% | 100% | 100% | 2217 / 6807 |
| English, late order | Azure | 16.67% | 50% | 100% | 2973 / 6394 |
| | ElevenLabs | 66.67% | 100% | 100% | 2544 / 6429 |
| Mixed Arabic/English refund | Azure | 62.50% | 50% | 50% | 2998 / 6680 |
| | ElevenLabs | 25% | 100% | 100% | 2088 / 6832 |
| English order digits | Azure | 50% | 100% | 100% | 1898 / 6513 |
| | ElevenLabs | 0% | 100% | 100% | 1810 / 6931 |
| Correction | Azure | 0% | 100% | 100% | 3249 / 8418 |
| | ElevenLabs | 142.86% | 100% | 100% | 2393 / 8657 |
| Interruption phrase | Azure | 0% | 100% | 100% | 2897 / 4150 |
| | ElevenLabs | 0% | 100% | 100% | 2843 / 4816 |

## Scoring fixes and interpretation

- Recomputed WER from every prompt and final transcript and matched all exported values. The mean weights each case equally. WER can exceed 100% when insertions push edit distance above reference length. ElevenLabs spelled both numbers out in the correction, increasing WER despite the correct replacement.
- The digit matcher missed the Egyptian cardinal “أربعتلاف متين وسبعتاشر”. The bounded semantic parser recognizes this form and formal Arabic variants as 4217. It also treats “3 days” and “three days” as equivalent. These two changes recover one field each. Missing “refund” still scores zero for that field.
- Semantic scoring checks the expected fields, with the final interpreted number for correction. Both providers resolved 1234 to 1235. Ambiguous and reversed replacements have separate regression tests. No score was written back to the raw JSON.
- Future runs display original and semantic fields separately. The lab retains failed calls and empty results, uses unique attempt IDs and exports cumulative tab history. Authentication and error messages are checked separately from speech quality.

## Acceptance review

| Original requirement from [project plan](PROJECT_PLAN.md#3-early-voice-feasibility-experiment) | Result |
|---|---|
| Disposable microphone and short two-way session | Met in the lab. User recordings plus browser reply controls. Speech synthesis and cancellation exercised with test doubles. |
| Official documentation and pricing/limit review | Met. [Prior review](VOICE_FEASIBILITY.md) recorded 25 November. Public terms rechecked below. |
| Seven consent-gated prompt categories | Met. Seven distinct recording IDs with the full prompt set. Consent is enforced in the UI. No independent consent log is exported. |
| Same-clip comparison with fields and partial/final latency | Met. Seven matched pairs, all timings present. |
| Structured handoff after two marked failures | Met in simulation. Component test verifies human_handoff_requested, recognition_failed_twice and count 2. |
| Findings, raw data, limitations, decision and privacy | Met. Original JSON preserved, derived CSV separate, Git checks in execution summary. |

## Limits and cost review

One speaker and one clip per prompt. The suggested three repetitions were conditional on credits. This sample cannot establish population-level error rates, statistical superiority or reliability under load. Semantic rules were refined after observing these clips and need fresh recordings for independent validation. Number coverage is bounded. Azure used fixed ar-EG on mixed speech. Replay order was sequential and provider endpointing differs. Latencies include clip duration and do not measure conversational response time after silence.

Both providers transcribed the request for a person. The export has no interruption-button or simulated failure events. Tests verify manual browser cancellation and simulated handoff. Automatic barge-in, a staffed takeover and real browser playback timing remain unmeasured.

Public pages checked on 13 December 2026 include [Azure Speech F0](https://azure.microsoft.com/en-us/pricing/details/speech/) with five standard real-time hours monthly, [ElevenLabs API pricing](https://elevenlabs.io/pricing/api) listing Scribe v3 Live at USD 0.22/hour, and [LiveKit Build limits](https://docs.livekit.io/deploy/admin/quotas-and-limits/) with capped included usage. Actual plans, credits and historical charges are unknown. No new hosted transcriptions were requested during final analysis.

Docker and PostgreSQL readiness remain separate environment issues. They do not invalidate the independent voice comparison. See the execution summary before starting database work.
