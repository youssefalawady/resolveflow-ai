# Checkpoint 8 · Bilingual call integration

Team 22 · 16 December 2026 · development and test only

Base integration/full-project at 9da6788 (PR #16, still under review). The [CP3 recordings report](CHECKPOINT_3_VALIDATION_REPORT.md) remains a separate experiment. Do not score CP3 replay timings as conversation latency.

## Run a synthetic call

Use a fresh checkout and a new Compose project with unused local ports. Do not point DATABASE_URL or TEST_DATABASE_URL at team data. The seed command clears all business records in its target. Use it only once on the new disposable volume.

```powershell
git switch feature/checkpoint-8-voice-integration
docker compose -p resolveflow-cp8 up --build --wait
docker compose -p resolveflow-cp8 exec api alembic current
docker compose -p resolveflow-cp8 exec api python -m resolveflow_api.seed load
```

Open <http://localhost:5173/call> and <http://localhost:8000/docs>. Keep AGENTS_PROVIDER=off for offline tests. Select a demo customer, language and consent. The default typed interface drives the real complaint API without any speech service. Do not enable hosted intake unless the API has Anthropic configured and the team has authorized its use. Enabling the API agent provider can also start background review on submissions independently of the intake checkbox.

For live testing, rotate any previously exposed credentials and configure AZURE_SPEECH_KEY, AZURE_SPEECH_REGION and ELEVENLABS_API_KEY locally in the ignored root .env. Recreate the API container after configuration changes. Use HTTPS or localhost, headphones, and a quiet room. Enable live microphone, consent, start and allow access. Use synthetic words only. End the call and export metrics before starting another. Hosted services can charge for requests.

| Customer selection | Real seed | Scope |
|---|---|---|
| 4217 | ORD-LATE-DELIVERY | Whole-order delay |
| 4219 | ORD-DAMAGED-ITEM | Damaged item |
| 0012 | ORD-MISSING-ITEM | Missing item |
| 5678 | ORD-OUT-OF-WINDOW-REFUND | Refund policy |
| 5821 | ORD-LOW-STOCK-REPLACEMENT | Stock restrictions |

The aliases are demo labels. The selector fixes the demo customer and the spoken number must match. This does not establish identity. The limited line-item demo asks for confirmation of a specific line and quantity. Other quantities, arbitrary order lookup and customer authentication need an expanded intake interface.

1. Select 4217. Say “My order four two one nine is late.” Interrupt the reply with “No, four two one seven.” Check every digit and issue. Say “yes” only when correct.
2. Inspect the offer. A second “yes” accepts the named proposal. Rejecting it requests staff. Check case state and persisted business records. Repeating a resolved issue may return the existing outcome.
3. On separate fresh fixtures, test “الأوردر بتاعي رقم ٤٢١٧ اتأخر”, “تأخر الطلب رقم ٤٢١٧” and “الأوردر ٤٢١٧ اتأخر و I need a refund”. Confirm with “أيوه” or “نعم”. The original complaint goes to the engine. Refund intent cannot authorize a payment.
4. Try “عايز أكلم موظف” and “Connect me to an employee”. For recognition retries submit two empty typed turns or stay silent for two listening periods. The first asks for repetition. The second freezes automation. Say a usable turn between failures to test reset.
5. With a synthetic staff ID, use GET /staff/voice. For an escalated case use POST /staff/cases/{case_id}/claim with an empty JSON object. For a ticket without a case use POST /staff/voice/{session_id}/claim. Check the browser changes to HUMAN_CONTROLLED. Verify another staff ID gets 409. Do not claim a person joined the audio channel.
6. Simulate a provider drop with browser offline mode. Expect a bounded reconnect or a safe error. Inspect the original case before any retry. Disconnecting never reverses a committed command.

## Transport and responsibilities

Browser microphone → 16 kHz mono PCM AudioWorklet → local activity detector → Scribe WebSocket → final transcript → Call controller → existing FastAPI complaint workflow → deterministic policy and department operations → PostgreSQL → localized response → Azure PCM playback.

The project plan requires browser speech, interruption and safe escalation. It leaves room transport open. Direct streaming uses the CP3 token endpoints without operating a [LiveKit room](https://docs.livekit.io/reference/client-sdk-js/). A room transport would be useful for staffed media transfer. Current takeover transfers ownership only.

- [ElevenLabs streaming protocol](https://elevenlabs.io/docs/api-reference/speech-to-text/v-1-speech-to-text-realtime) uses scribe_v3_live, pcm_16000, manual commits and [multilingual mode](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/language-options). Each connection uses a fresh [single-use token](https://elevenlabs.io/docs/api-reference/tokens/create). CP3 limits the session to 120 seconds. No silent Azure STT fallback.
- [Azure REST synthesis](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech) uses the CP3 short-lived Azure bearer token, escaped SSML and raw 24 kHz mono PCM. The [voice table](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support) lists ar-EG-SalmaNeural and en-US-JennyNeural. Explicit Egyptian voice selection and existing token support motivated this choice over [ElevenLabs Flash](https://elevenlabs.io/docs/overview/models). No comparative listening study was done. Check [Azure quotas](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-services-quotas-and-limits) and account credits before use. Subscription entitlements are unknown. CP8 uses native browser WebSocket, fetch and Web Audio. The CP3 Azure JS SDK pin stays at 1.53.0.
- The energy detector uses adaptive noise floor, about 64 ms sustained onset, 300 ms pre-roll and 640 ms trailing quiet. It avoids downloading a Silero model. Echo cancellation, automatic gain and noise suppression are requested. Persistent noise or speaker echo can still trigger it. Audio during a pending final or engine action is not a second command.
- Consent precedes CONNECTING. LISTENING and AWAITING_CONFIRMATION accept turns. TRANSCRIBING and PROCESSING guard the active request. SPEAKING can yield to INTERRUPTED. RETRYING preserves the recognition count. ESCALATING stops automated intake. HUMAN_CONTROLLED, ERROR and COMPLETED release media. A provider failure gets one reconnect per call. A missing final times out after seven seconds. The API deadline is fifteen seconds and speech playback has a twenty-second deadline. Ambiguous answers, empty finals and listening timeouts count toward recognition failure. Provider faults are separate.
- Cancellation stops local capture, network requests and scheduled audio. The engine remains authoritative after a network failure or interruption. No automatic mutation retries. The prototype keeps transcript context in browser memory. Raw audio is not recorded. Audio goes to ElevenLabs and reply text to Azure when enabled. The business complaint text may persist in PostgreSQL. Keep this development stack off public networks.

## Team contracts

**A** — The browser uses X-Demo-Customer-Ref and the existing POST /complaints and POST /complaints/{case_id}/continue contracts. Confirmed Intake precedes agree, which carries proposal_id and expected_version. Advance uses the returned version. Request_human uses the existing escalation transition. No voice-specific mutation authority or schema migration.

**B** — Optional POST /complaints/intake proposes fields. The controller confirms the demo ID independently. The normal complaint API can start LangGraph review after submission. The fixed/adaptive harness still consumes confirmed fixtures. Import Call.export(references) separately into the voice_metrics and speech_accuracy slots. Correlate by case and turn, never by array position. Hosted model evaluation remains separate.

**D** — Reuse useVoiceCall, Call, Engine, Input and Output from apps/web/src/call. The minimal /call view can be replaced without changing the adapters. Poll GET /voice/handoffs/{session_id} using the same demo customer. Staff requests use X-Staff-Id and the configured staff bearer token if present. Ticket states distinguish requested, waiting, human, closed, unknown and failed. A claim stops the local controller. Case leases remain in the existing staff event log. The pre-case registry is limited to 200 tickets, one API process and 30 minutes. Restart loses the registry. Durable pre-case routing, authenticated staff accounts and two-way human media remain outside this demo.

## Measurement contract

CP8 JSON schema cp8.v1 groups session, language, provider labels, performance.timeOrigin and turns. Monotonic times are milliseconds relative to the origin. Each turn has a unique id, optional caseId, failures, confirmation and correction outcomes, handoff reason/status, error and playback outcome when applicable.

| Fields | Boundaries |
|---|---|
| speechStart, speechEnd | Estimated acoustic edges from detector windows |
| partialMs, finalMs | Estimated onset to first partial or committed transcript |
| endpointMs | Estimated end to final, including endpointing |
| engineMs | Sum of awaited adapter intervals, including HTTP and local adapter overhead |
| firstAudioMs, playbackMs | TTS start to first decoded PCM buffer and first scheduled sample |
| responseMs | Estimated end to first scheduled sample |
| detectionMs, cancelMs | Estimated onset to detection and synchronous abort dispatch time |
| wer, semantic | CP3 normalized word error rate and field match fraction for supplied references |

These are controller timestamps, not physical speaker measurements. Use a reference object keyed by turn id, for example `{[id]: {text: 'late 4217', fields: ['4217']}}`. Missing references omit scores. No transcripts, order numbers, tokens or audio in the default export. Case IDs remain linkable. Treat exports as test data.

### Attach measurements to an offline evaluation

Use an unused output path outside the repository. Provide individual export filenames as additional arguments. The verifier rejects duplicate session IDs, unknown turn fields and negative durations. It preserves the text benchmark results and leaves speech accuracy null without references.

```powershell
node docs/evidence/verify-cp8.mjs evaluation.json "$env:TEMP/combined.json" "$HOME/Downloads/cp8-SESSION.json"
```

## Validation log

Local run on Windows, Python 3.12, PostgreSQL 17.12 and Node 24. No shared database was used. Both Alembic revisions applied and alembic check found no drift. Native API docs, liveness, readiness, the call page and proxied readiness returned HTTP 200. Standalone Docker Compose 5.8.1 passed config --quiet with both .env.example and local settings. Docker container startup remains unverified.

The optional hosted intake endpoint returned HTTP 503 when agents were switched off. The controller now continues with local intake in this specific case. Edge confirmed that the Arabic typed turn reached order confirmation for 4217. Complaint submission errors still stop the flow without retrying the mutation.

| Check | Result |
|---|---|
| Ruff lint, formatting, mypy | Pass, 81 files formatted and 57 typed |
| Pytest | 208 passed, 0 failed, 0 skipped, one OpenTelemetry deprecation warning |
| ESLint, TypeScript, production build | Pass |
| Vitest | 67 passed, 0 failed, 0 skipped, including the existing 22 tests |
| CP3 verifier | Reproduced 10/11 Azure and 11/11 ElevenLabs semantic fields |
| Fixed and adaptive evaluation | Each matched 42/42 offline trials covering 21 Arabic and 21 English cases. Zero policy violations, duplicates or execution errors |
| CP8 export verifier | Attached an unreferenced live session to the separate 84-trial report without inventing scores |

### Scenario evidence

| Scenario | Test boundary and result |
|---|---|
| 1–4 English, Egyptian, MSA and mixed | Controller tests passed with supplied transcripts. Mixed intent was retained in the original complaint. This does not score acoustic recognition. |
| 5–6 Confirmation and corrections | Tests passed for digit read-back, leading zeros, ambiguous replies, incorrect identity and repeated corrections. |
| 7 Interruption | Headless Edge with oscillator input, a fake Scribe socket and synthetic Azure PCM exercised the actual worklet and playback cancellation. A second run cancelled in 1.9 ms of synchronous dispatch time. No physical stop latency inferred. |
| 8 Two failures | Controller and API tests passed. Live waiting ticket observed. |
| 9 Explicit staff request | Arabic and English phrase tests passed. Browser button exercised a real escalation. |
| 10 Multiple turns | Four-turn Edge scenario with simulated providers reached RESOLVED. |
| 11 Disconnection | Deterministic reconnect, timeout and cancellation tests passed. |
| 12 Human ownership | Edge typed mode escalated the corrected 4219 complaint. An automated staff client acquired a real PostgreSQL claim, HTTP 200. The controller reached HUMAN_CONTROLLED and disabled further input. No live staff audio transfer. |
| 13 Real engine | A separate fresh browser database received mixed Arabic/English input from the simulated STT adapter, a correction to 4217, an order confirmation and an agreement. API responses were 201 AWAITING_AGREEMENT, 200 EXECUTE and 200 RESOLVED. One simulated business refund persisted. The engine and database were real. |

### Physical microphone evidence

The tester reported hearing a reply and interrupting it. The English live export had no detected speech start, partial or final transcript. It recorded an STT fault between two recognition failures. The first playback was cancelled, with no evidence attributing it to speech. The second failure produced a waiting handoff. The handoff request took 14.7 ms. Azure delivered the first PCM buffer in 484.6 ms and playback was scheduled at 487.9 ms. No order confirmation, end-to-end speech latency, speech-triggered cancellation latency, WER or semantic accuracy can be inferred from this export.

Follow-up changes enabled automatic gain, lowered the activity threshold, added a level meter and quiet keepalive frames, and included a quiet-input regression test. No provider credentials, raw audio or individual session exports are included in this repository.
