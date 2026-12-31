# Project Status

Last updated: **31 December 2026**

## Quick first reply on a call (31 December)

- The first reply of a call sometimes took about 20 s. The time went into speech recognition after a
  long idle time: the GPU slows down and Windows can move the model out of its memory.
- Jais now listens to a second of noise every 45 s while idle (`ASR_AWAKE_SECONDS`, 0 is off), and
  starting a call wakes it once more while the greeting plays. The API loads the Claude library when
  it starts, which took 2 s of the first call.

## Conversation memory joined with the phone line (31 December)

- `fix/conversation-memory` was merged on top of the phone line and owner check. The database now
  holds chats and calls, so a chat survives a page refresh and an API restart.
- What changed while joining them:
  - A phone caller never signs in: the owner questions decide who they are. The rule that a
    registered customer must be signed in before calling is replaced by those questions.
  - Order numbers are read from bare digits in chats only. On a call "5678" can be the answer to
    an owner question. Those answers are not kept in the stored conversation.
  - The owner details routes also need the sign-in cookie.
  - Migration `20261231_0005` joins the two migration lines, so either database can upgrade.
- `ALLOW_UNSIGNED_DEMO=true` is needed for the local phone line (its speech requests have no account).
- Everyone who was signed in to the store has to sign in once more.

## Conversation memory submission checkpoint

- [Submission review](../FINAL_PROJECT_REVIEW.md) and [v3 evidence](reviews/conversation-memory-review-v3.md)
  supersede prior memory figures. Contextual corrections, ambiguity handling,
  complaint recall, account checks and batched order reads are in the working tree.
- 12/12 offline scenarios, 8/8 extra HTTP answers, 358 API, 34 web and 16 speech
  tests passed. Lint, format, API and web type checks and frontend build passed.
  Three healthy containers, database ready at 20261230_0005 without drift.
  Chat and case recovery passed after API restart.
- Paired 273-turn P95 rose from 644.61 to 981.66 ms with durable memory.
  No load errors. Public exposure remains out of scope. Hosted inference and
  acoustic performance are unverified because the key and live microphone are unavailable.
- **Next checkpoint** Run one supervised credentialed multilingual voice validation
  with cold and warm timings, corrections, interruption and staff handoff.

## Conversation memory v2 (30 December, fix/conversation-memory)

- [Follow-up review](reviews/conversation-memory-review-v2.md) supersedes the earlier
  memory measurements. Separated claims from matched orders, added safe local recall,
  account sessions, scheduled cleanup, limited review recovery and transcript restoration.
- All 12 offline scenarios passed. Ten live Vite-proxy checks passed, including corrected
  references and 100 turns. API and PostgreSQL restarts preserved synthetic data.
  Migration 20261230_0005 is at head with no drift. All three containers are healthy.
- Backend tests passed twice (318 each), frontend tests passed (34), Ruff, mypy,
  ESLint, TypeScript and web build passed. Final load sweep had no errors in 273 turns.
  Pooled P95 increased to 1310.86 ms. Unregistered identities remain demo-only.
- Next checkpoint is a credentialed English, Egyptian Arabic and mixed-language
  provider validation. Blocked on missing Anthropic credentials. Hosted agents remain off.

## Conversation memory (30 December, fix/conversation-memory)

- Added PostgreSQL dialog snapshots, scoped UUIDs, row locking, revision retries,
  expiry, explicit deletion and text-tab recovery. Replaced the client-only 12-line
  window with bounded verbatim selection and structured fields. See
  [architecture and restart check](ARCHITECTURE.md#conversation-memory-for-the-local-demo).
- Checked on Docker PostgreSQL 17. Migration 20261230_0004 at head, no drift.
  Ruff lint and format passed, mypy passed on 71 files, 307 backend tests passed
  with one dependency deprecation warning. Web lint, typecheck, 33 tests and build passed.
  Two voice tests initially inherited configured credentials and returned 200.
  The missing-configuration test now explicitly clears credentials. The full rerun
  disabled hosted credentials. No provider tokens were printed.
- Rebuilt web and API. The offline scripted model exercised both turns using the
  real application routes and development database. Verified HTTP replay through Vite
  after API restart, deletion, and healthy API, PostgreSQL and web services.
- Hosted dialog and microphone quality remain unmeasured. Agents remain off locally.
  Next checkpoint is a consented bilingual end-to-end call with a configured provider.

## Faster calls and Jais-ASR (31 December)

- Hearing: `ASR_ENGINE=jais` runs Jais-ASR instead of Nemotron (see `apps/asr/README.md`).
- The wait from the caller's last word to the first sound of the reply was 7.7 s (median of 8
  replies, Jais and `eleven_v4` in both) and is now 4.5 s; 4.2 and 4.8 s in the web page with a
  recording as the microphone. With `eleven_v4_turbo` as the voice it is 3.5 s. What changed:
  - Replies on a web call are played while ElevenLabs makes them (`POST /complaints/speak/live`,
    raw PCM). A stalled request is retried after 6 s.
  - Speech recognition starts after 0.4 s of silence; the result is dropped if the caller goes on.
  - While finding out who is calling, one Claude call reads the caller and drafts the reply. The
    draft is used only when it asks for what the code decided to ask and passes the number checks.
  - Connections stay open, and the first Claude request is made while the greeting plays.
- Speaking over the assistant also stops a reply that is still being made (see the next section).
  Tried in the web page with a recording as the microphone: the sound stopped about 0.2 s after
  the caller's voice began, and what they said was recognised.
- Not done: one Claude call for the later steps (intake still uses two). Not verified: a call with
  a real microphone.

## Browser call interruption and recognition handoff

- The call keeps detecting speech during playback. Sustained microphone input cancels the reply
  and retains the start of the caller's next utterance for recognition.
- An empty or failed recognition attempt, or eight seconds without speech during a listening turn,
  prompts a retry. A successful transcript resets the count. Two consecutive failures queue a
  staff case. An unidentified caller gets a support case with no linked order, and repeating the
  same handoff request returns the same case.
- Local verification covered 304 API tests, 34 web tests, 16 speech utility tests, migration
  drift, and the archived CP3 evidence. A fresh offline comparison matched 42 of 42 cases in
  each arm, with zero policy violations or duplicate cases/actions and zero baseline model calls.
- Physical verification remains open. Use headphones, confirm that spoken interruption stops the
  reply, and confirm the recognition handoff in the staff queue. A staff response is entered
  as text and spoken back to the caller.

## Phone calls (30 December)

- New `apps/phone`, two ways to a real call, both on the same API routes as the web call: a Twilio
  number (audio stream through a tunnel that exposes only the phone server), or an Egyptian SIM in
  a mobile paired with the PC (Phone Link, optional adb).
- The Egyptian numbers found for rent (Telnyx, Telecom Egypt) need company papers, and Twilio has
  none. The first real call will be on a foreign Twilio number.
- Verified: 14 tests with scripted lines, API and Twilio messages, and a scripted call through a
  real tunnel: the greeting arrived, an unsigned request got 403 and API paths 404. The tunnel's
  address took about 9 minutes to work. An earlier run closed before the greeting; the cause was
  not found and it did not happen again. Not yet verified: any real call either way, and speech
  recognition on phone-quality (8 kHz) sound. The
  store has a "call me" form (help panel, shown only while the Twilio line runs on this PC): it was
  checked in the browser with a stand-in line, not yet with a real call.

- **31 December, delay before a reply:** measured about 5 s: 0.9 s of silence, 0.6 s to hear, 2.1 s to
  word it, 1.5 s to make the whole sound. The phone now starts hearing during the pause, plays the
  sound while it is made (0.2 s to the first piece), and conversation turns use low model effort.
  The last owner answer is checked while the complaint is read (read only; dropped if the answer is
  wrong), and plain digits are read without the model. A simulated call on the live services then
  waited 1.4 to 4.1 s, about 3 s in the middle. Not measured on a real mobile, whose network adds to
  it. The phone window shows the wait for each reply.

- **31 December, later:** the name no longer decides the word form on a call. A short "اسمي ندى" gave no
  clear voice, so the form was guessed from the name and changed when the voice became clear. Now the
  voice decides, and until one is clear the masculine form is used. The spoken text also carries the
  vowel of endings like "عندك", which the speech voice otherwise has to guess.
- A rule that kept one form for the whole call was removed: a man speaking after a woman on the same
  call was still addressed as a woman. Every clear voice now counts at once. Measured on 18 clips of
  men and women cut to 1 and 2 s, clean, at phone quality and with noise: 105 of 108 right, 3 unsure,
  none wrong (few different voices, so a rough guide).
- The caller can interrupt on the Twilio line (0.3 s of speech stops the reply), and what they say
  while a reply is being made is kept; before, it was thrown away. A loudspeaker that echoes strongly
  could still stop a reply. The Phone Link line cannot be interrupted.
- Conversation turns answer without thinking first (30 of 30 spoken amounts still read right), and a
  short word ("طيب") covers a wait. Simulated call: first sound after about 1.4 s, reply after 1.5 to
  3.2 s. Not yet tried on a real mobile.

## Checking that the caller owns the order (31 December)

- After the name and order number match, a call asks which products were ordered and how many of
  each, then the last four digits of the mobile on the account (when it has one, see the store page),
  then about how much was paid (within 10%). Answers given in one go are not asked again. Three
  wrong answers end the call. The birth year is no longer asked for; its column is unused.
- New accounts must give a mobile; older ones are asked for it at the top of the store.
- A missing item that the store recorded as delivered used to go straight to staff. The assistant now
  asks once whether it did not arrive or arrived damaged, and says why when it does pass it on.
- When the customer says an order or item never arrived but it is recorded as delivered, the assistant
  now says that and the date before passing it to staff. "Different from our records" was too vague.
- "Call me" sends the signed-in account, so only its owner's name and orders are accepted. Before,
  such a call was tied to no account and accepted any name. A call to the number itself still is.
- Code compares the answers with the order. The model only reads them and never gets the right
  ones, and the questions are fixed texts, so a reply cannot hint. The step reached is signed.
- Still demo-level: prices are public in the store, and the number of wrong tries can be replayed by
  a client. A real line needs a one-time code to a phone number saved on the account, which the
  store does not collect yet.

## Male and female word forms (30 December)

- **31 December:** the order is now the customer's own words, then the voice, then a clearly gendered
  name, else neutral. The voice is judged by a small model (`VOICE_MODEL`, see `apps/asr/README.md`):
  right on 36 of 36 test clips, where pitch was right on 23. Pitch stays as the fallback. The
  form follows whoever is speaking now, from their last clear voice (see below). Mostafa slipping into the feminine about himself ("محتاجة... قصدي محتاج") is corrected in code. In the first real calls
  (31 December) a woman was not recognised while the most frequent guess was used. Where the notes below
  differ, this one is current.
- The speech service also returns `voice`: male, female or null, from the pitch of the voice. The
  reply writer uses it only to pick Arabic forms (معاك / معاكي). The customer's own words come first.
- Checked on 11 labelled public clips (10 right, 1 unsure) and 10 generated voices (7 right, 3
  unsure). Not yet tried on a call through a real microphone.
- Prompts: work amounts out before giving a number, and keep text shorter. Not measured live.
- Tests now run complaints on the scenario date; on the real clock their policy windows had ended.
- Known problem: a spoken reply takes about 7 s, and the first one after an idle time took 72 s.

## Store and staff pages (20 December)

- The web app is now two separate pages. `/` is the store: products, a cart that becomes one order
  with a line per product, the customer's orders with the state of each complaint, and a round
  button that opens the assistant (call or chat). It shows nothing internal. `/staff` is the
  company: cases and agents live, the problems that need a person, inventory, orders, and the demo
  setting for what happens to the next order (`/cases` still opens it).
- A problem the assistant could not settle shows what it is, fixed steps for solving it per
  escalation reason (`domain/staff_guide.py`, not model text), and the escalation agent's note.
- Staff who hold the case and the customer can write to each other (`staff.message`,
  `customer.message` events; `/staff/cases/{id}/message`, `/desk/cases`). On a call the line stays
  open after the handoff: staff messages are spoken to the caller, and the caller's words go to
  staff as text. Closing needs an answer for the customer; the staff note stays internal.
- Staff actions still move no money or stock. A refund or replacement that staff promise is not
  carried out by the system: that needs a team decision and its own idempotent action.
- `POST /demo/orders` now takes `items` (a list of SKU and quantity) instead of one SKU.
- A call made while signed in to the store checks the spoken name against that account at once, and
  the order must be on that account. The caller hears that the name differs, never the right name.
- Store accounts have a name and a password (`routes/accounts.py`), so each customer sees only their
  own orders. **Schema change for the A1 owner to review:** new table `customer_accounts`, migration
  `20261220_0003`; no existing table changed. Run `alembic upgrade head` after pulling. Passwords are
  stored as salted scrypt hashes. A customer made before this keeps their orders by creating an
  account with the same name in the same browser.
- Limits: development and test only. There is no password reset and no limit on tries, the API still
  trusts the random `X-Demo-Customer-Ref`, and the passwordless `POST /demo/customers` remains for
  tests and scripts. This is not sign-in for a public site.
- Both pages are in Arabic (right to left) and English, with a button to switch. Agent summaries,
  hand-off notes and reason codes stay as they were written.
- Verified: 301 API tests, Ruff, format, strict mypy, `alembic check`; web tsc, ESLint, build and
  32 tests. Live in the browser with Claude Sonnet 5.5: cart order, complaint by chat, escalation,
  staff answer and close, and the outcome in the store. Not yet verified: the handoff on a spoken
  call through a real microphone.

## Web call (18 December)

- Merged #14, #15 and #18 into `main`: the voice bridge to the complaint workflow (Nemotron ASR,
  Claude dialog in Egyptian Arabic and English, ElevenLabs replies with a Magpie fallback), the
  staff operations view, the web console and the development-only demo shop.
- New on `feature/web-call`: the customer rings the assistant from the web page. It greets the
  caller as Mostafa and asks their name, then "what's the problem?"; the caller tells the problem
  and the order number together, as to a person. It continues only when the order exists and the
  name matches its customer, and the problem already told goes straight to intake; then the usual conversation, case, policy and agents
  run as that customer. The page listens hands-free and ends each turn on 0.9 s of silence.
- Identity on a call is a server-signed caller token (`CALL_SIGNING_KEY`, random per process if
  unset). Name plus order number is demo-level identity; a real line needs a one-time code or the
  caller's verified number. Wrong details and unknown orders get the same answer.
- The who-is-calling replies are worded by Claude like a person on the phone: it says when it
  did not catch the words, repeats back the part it heard, and does not repeat itself. Claude
  sees only what the caller said, nothing stored. The reader handles misheard words ("ركب الأرض")
  and numbers spoken in pieces; after a failed lookup the name is kept and only the number asked
  again. Checked live with garbled text from a real call.
- The reader also takes the problem, helped by the store's public product names ("ديس كلام" is
  Desk lamp), so the assistant says the problem back before asking for the order number. Checked
  live by replaying the recognized text of a real call (20 December).
- Verified: 287 API tests, Ruff, format, strict mypy, `alembic check`; web tsc, ESLint and 24
  tests. Live by text with Claude Sonnet 5.5: a caller saying "منى" matched customer "Mona", then
  intake, confirmation and offers. Not yet verified: a spoken call through a real microphone.
- Still open: a phone number (Twilio Media Streams is the
  proposed route), deployment, rehearsal, CP3 owner review and the hosted-model evaluation budget.


This summary supersedes older branch-specific next steps and PR states below. Checkpoints 1 and 2 merged in #1 and #2. The integration candidate includes the following work.

- A (4, 5, 7) supplies seeded PostgreSQL records, draft policy decisions, departmental actions and a recoverable text workflow. The text API accepts confirmed fields.
- B (6, 10) adds optional review (#13), separate intake (#14) and fixed versus adaptive evaluation (b3/evaluation). Hosted agents are disabled by default.
- C (3, 8) combines the original lab (#3) with paired evidence (#10). Owner review remains open. There is no live voice bridge to the text workflow.
- D (9, 10) can use the escalated-case queue and staff leases (#15). Customer calls, dashboard, live human takeover, deployment and rehearsal remain open.

The staff tip includes intake and agent review. The evaluation merge preserved both graph strategies and API review. Resolving the CP3 status conflict kept the newer date, the agent sections and the voice findings. Compose now forwards optional agent and staff settings only to the API.

PR #16 review changes require a durable reconciliation event before a customer can
accept or execute a remedy for cases submitted with agents enabled. An interrupted
review can be resumed through the review endpoint. Human requests remain available
while a review is pending. The fixed evaluation arm now runs A3 with zero model
calls. The earlier fixed-role tool-count figures describe the old benchmark.

Local verification on Python 3.12, disposable PostgreSQL 17.12 and Node 24 passed 205 backend tests and 22 frontend tests, lint, format, type checks, web build and offline CP3 verification. Alembic upgraded from zero to 20261215_0002 with no drift. API docs, liveness, readiness, web, lab and proxied readiness/provider status returned HTTP 200. Compose was checked statically because Docker was unavailable. No new hosted speech, microphone or LLM experiments were run.

Next integration gate is another team member's review under [team rules](TEAM_SPLIT.md).

## Checkpoint 10, B3 text evaluation (16 December 2026)

- Added the fixed investigation strategy and the paired bilingual evaluation CLI.
- Added 21 versioned fixtures with independent expectations for policy, case state,
  refunds, shipments, reservations, duplicate submissions and recovery.
- On Windows with PostgreSQL 17.12, 164 backend tests passed. Ruff, formatting, strict
  mypy and Alembic drift checks passed.
- Both strategies matched 42 of 42 Arabic and English trials with zero recorded
  duplicate cases or actions and zero policy violations. The fixed strategy made
  246 tool calls in completed findings. Adaptive made 86. These runs used an
  offline model double.
- Frontend checks could not start because npm registry downloads were blocked.
- The next evaluation step is to run the paired scenarios with the selected hosted model
  after the team agrees on a provider configuration and budget.

## Checkpoint 6, B2.1 case-bound reads (15 December 2026)

- `bind_case_tools` gives each role read handlers fixed to one case. Seven tests cover each
  role's reads, isolation between two cases, the line-specific inventory read, hidden customer
  fields, role scope on bound tools and an unknown case. Three deliberate code breaks made
  them fail, so they do detect leaks.
- Next: B2.2, one role agent that reads its tools, calls the fake model and returns a `Finding`.
## Checkpoint 8, spoken replies with NVIDIA Magpie TTS (17 December 2026)

- `apps/asr` gains a TTS service (`resolveflow_asr.tts`, Magpie TTS Multilingual 357M, local GPU)
  and the API gains `POST /complaints/speak` (`TTS_URL`; text at most 600 characters; anything that
  is not a WAV file is not passed on). Setup and the problems found are in `apps/asr/README.md`.
- Arabic needed a fix: NeMo had no tokenizer mapping for `ar`. Replies are now checked by sending
  the audio back through the ASR, and come back nearly word for word.
- Not done: speed is about real time, so long replies start late; the demo page plays sentence by
  sentence to hide it. The voice is Modern Standard Arabic, not Egyptian.

## Checkpoint 7, the complaint conversation (17 December 2026)

- `POST /complaints/conversation` runs one customer turn of: describe -> confirm the read-back ->
  case opened and decided by policy -> choose an offered remedy -> confirm it -> executed. The state
  travels with the client and grants nothing: the case is reloaded for the caller each turn,
  proposals are matched against the stored offer, and opening the case uses the same checks as
  `POST /complaints`. Money moves only after the customer picks a remedy and says yes to it.
- Replies are templates in Arabic or English filled with checked values. Plain yes/no, option
  numbers and remedy names are read without a model; only an unclear choice goes to the model, and
  its option number is range-checked. A correction ("no, I meant ...") re-reads everything said.
  Asking for a person after the case is open escalates it.
- `POST /complaints/speech` returns the transcript and the other reading for the next turn.
- 29 tests in `tests/test_agents_dialog.py`; 6 deliberate mutations all caught. 252 backend tests.
- Not done: spoken replies (TTS), the customer and staff screens in `apps/web`.

## Checkpoint 6, voice intake with NVIDIA Nemotron ASR (17 December 2026)

- New `apps/asr`: a small FastAPI service around `nvidia/nemotron-3.5-asr-streaming-0.6b`
  (OpenMDW-1.1) on a local NVIDIA GPU (WSL2 Ubuntu, RTX 5080 Laptop, PyTorch cu128). It transcribes
  each WAV twice, as Arabic and as English, and returns both; the fuller one is `best`. It listens
  on 127.0.0.1 only and stores no audio. CI does not install it (it needs torch and a GPU); its
  pure-Python language choice has 4 tests run locally.
- `POST /complaints/intake/voice` (WAV body, at most 12 MB) sends the audio to `ASR_URL`, turns
  runs of spoken digits into numbers ("أربعة خمسة سبعة اثنين" becomes 4572; a single digit word is
  left alone), and gives the Intake agent the best reading plus the other reading as
  `speech_alternatives`. It returns what was heard and the usual intake proposal. 503 when agents or
  `ASR_URL` are off, 422 for rejected or silent audio, 502 when recognition fails. Development and
  test only, like the other agent routes.
- Measured locally, not a benchmark: 8 FLEURS Arabic clips (MSA read by Egyptian speakers) almost
  exact; 8 sentences of one person's Egyptian Arabic understood in 6, with misheard key words
  ("مكسورة" heard as "مقصورة", "الأوردر" as "الأردن"); English fine. About 1.2 GB of VRAM and 0.1 to
  0.5 s per sentence. Mixed Egyptian Arabic and English always comes out in one script (English
  words spelled in Arabic letters), which is why both readings go to the Intake agent.
- Not done: no Intake accuracy measured on real speech with a hosted model; no TTS for the
  read-back; no browser recording UI; no streaming partial results in the product (a local-only
  live page exists for trying the model).

## Checkpoint 6, staff API (16 December 2026)

- `GET /staff/queue` lists escalated cases (high priority first, oldest first; `include_closed`
  to see finished ones). `GET /staff/cases/{id}` shows the issue, escalation reason and priority,
  the handoff note, the agents' findings, the claim status and the event timeline. It does not
  show the customer reference.
- `POST /staff/cases/{id}/claim` takes the case for a lease (60 to 3600 s, default 900). Claiming
  again as the holder renews it; another person is refused with 409 until the lease ends.
  `release` puts it back with a note. `close` records `resolved_by_staff`, `customer_contacted` or
  `no_action_needed` with a note and removes it from the queue. Closing twice is safe.
- Staff actions are `case_events` with `actor_type="staff"` (`staff.claimed`, `staff.released`,
  `staff.closed`), so there is no schema change. The claim is decided under a `FOR UPDATE` lock on
  the case row; a test with five simultaneous claims gets exactly one winner and a gap-free trail.
- Closing does not change the case state (ESCALATED is final for the automatic workflow) and staff
  cannot move money or stock from these routes. A staff refund or replacement is not built.
- Access: `STAFF_TOKEN` bearer token plus a self-declared `X-Staff-Id`. With no token the routes
  exist only in development and test. This is a shared secret, not per-person accounts: the staff
  id is not proven. Real accounts are not built.
- Not done: no UI yet; the customer is not told when staff close a case.

## Checkpoint 6, Intake agent (16 December 2026)

- `POST /complaints/intake` takes the customer's free text and returns proposed fields (order, line,
  quantity, issue type, language), a list of what is still missing, follow-up questions and a
  read-back sentence. It opens no case and changes nothing.
- The model only proposes. Code keeps a value only if it matches the customer's own orders (the order
  number must be one of theirs, the quantity cannot exceed what was ordered, a late delivery has no
  line). Questions and the read-back come from fixed Arabic and English templates, so no model text
  reaches the customer. The customer confirms the read-back, then the client calls `POST /complaints`.
- The model sees only the customer's words and their last 10 orders (numbers, status, line
  descriptions and quantities). It never sees the customer reference, payment data or other customers.
- Needs `AGENTS_PROVIDER=anthropic`; with agents off it returns 503. A model failure returns 502.
- Live check (Sonnet 5.5, 6 sentences, by hand): English and Arabic damage reports were read
  correctly; "hi" and "I want a person" were handled; an order number that is not the customer's
  is no longer swapped for their only order; "refund me 99999" only became `refund_request`, with
  no amount accepted. Six sentences is not an accuracy measurement.
- Not done: the route is development and test only, like the other agent routes.

## Checkpoint 6, agents in the API (16 December 2026)

- `POST /complaints` now starts the agent review after the response is sent, when
  `AGENTS_PROVIDER=anthropic`. The customer's answer is A3's alone and never waits for agents.
  Default is `off`, so tests, CI and a fresh checkout never call a hosted model.
- `GET /complaints/{id}/agents` returns findings, traces, failures and `complete`;
  `POST /complaints/{id}/agents/review` runs or resumes the review and waits. Both check the
  customer reference and exist only in development and test, because findings are internal. Staff
  access comes with the staff API.
- A crash in the background review is logged by error type only and leaves the case as A3 decided.
- Duplicate submissions start no new review (the review is also idempotent by its events).
- Not verified by an automated test: a real hosted model through the HTTP route.

## Checkpoint 6, B2 agent cooperation (16 December 2026)

- B2.2b: `run_agent` lets a role choose its read tools inside fixed limits.
- B2.3: specs for warehouse, finance, policy checker and escalation. Intake and the
  coordinator are not investigators. Free-text intake extraction is not built yet.
- B2.4-B2.7: coordinator, fixed reconciliation rules, LangGraph graph, concurrent reads,
  serialized event writes, restart resume and per-role traces (steps, tool calls, latency).
- Automated tests use scripted models and a fake Anthropic client. Each rule was broken on purpose
  and a test failed.
- Live runs with `claude-opus-5-5` (16 December, run by hand, a few cents each; scripts are local
  only): damaged item, missing item, low stock, a prompt-injection text in a refund request, and
  a real record conflict (order DELIVERED, carrier IN_TRANSIT). Observed: no agent created a
  refund; the injection text was treated as data; a real conflict escalated the case with
  `AGENT_CONFLICT`; consistent records did not escalate.
- Problems the live runs found and fixed: agents called the customer's own claim or a late delivery
  a "conflict" (prompt tightened); the handoff writer was not told why the case stopped
  (`case.read` now shows `escalation_reason`); a handoff note longer than 1000 characters was
  rejected (prompt now asks for under 700); when the handoff note still fails, code writes a plain
  note (`AgentOutcome.handoff_fallback`). Every role also gets a code-built `case_brief` (issue
  type, SKU, claimed quantity; no customer text or identity).
- Not verified: only a handful of live runs, so prompt quality is not measured; the OpenAI
  adapter was not run; the server-side refusal fallback is not enabled (a refusal becomes a
  failed role and an escalation).
- Open: no HTTP route yet (`AgentWorkflow.submit_and_review` is the entry point); no Intake
  free-text extraction; finance and warehouse often list "line price" as missing evidence.
- `langgraph==1.3.3` and `anthropic>=2.21,<3` are runtime dependencies. The Anthropic key comes
  from `ANTHROPIC_API_KEY` or `ant auth login`, never from the repo.

## Checkpoint 6, B2.2 one role agent (16 December 2026)

- `run_role` and the `ORDER_INVESTIGATOR` spec read a role's case-bound tools, call the model
  and return a `Finding` stamped by the application. Seven tests use the scripted fake model.
  Four deliberate code breaks (wrong role stamp, wrong tool set, dropped evidence IDs, data in
  the instructions) each made a test fail.
- Real model behaviour is not tested. The fake returns whatever the test scripts.
- Next: B2.3, specs for the other six roles.

## Checkpoint 6, B1 agent foundations (15 December 2026)

- Versioned findings carry application-stamped provenance. Proposals and policy
  decisions use the existing A3 contracts.
- All seven roles have case-bound read permissions. A3 retains mutation authority.
- The structured model adapter validates JSON locally, sets a per-attempt deadline,
  and bounds transient retries. The scripted fake and mocked OpenAI transport
  support offline tests. The hosted provider has not been smoke-tested.
- Full backend pytest suite passed against a dedicated PostgreSQL 17 test database.
  Ruff lint and format checks and strict mypy passed.
- Next for the agent stream is B2. Bind trusted case read handlers, implement the
  roles and coordinator, and call A3 to advance the complaint.

## A3 policy and case domain

A3 is implemented locally on the GitHub main snapshot `ca36a43`. It includes the
versioned fictional YAML policy, typed deterministic decisions, auditable case
transitions, versioned issue deduplication and a text API connected to the A1 database
and A2 services. The local archive includes this work.

- Verified on 15 December on Windows with Python 3.12 and PostgreSQL 19: 86 backend tests, Ruff, format, strict mypy and `alembic check` pass, and the five seeded scenarios run end to end. CI covers PostgreSQL 17.
- The demo sends unsupported return terms and goodwill requests to human review. The policy
  explicitly lists the two seeded carrier-damaged SKUs with waived returns.
- `seed load` now builds the scenarios around the current time (tests keep a fixed clock). Run it again on the day of a demo.

## Voice checkpoint

**Checkpoint 3 — Early voice feasibility experiment**

**Local pass pending owner review.** PR #3 merged on 14 December. The [validation follow-up](CHECKPOINT_3_VALIDATION_REPORT.md) on `feature/track-c-cp3-validation` reproduced all 14 evaluations offline. ElevenLabs retained 11/11 semantic fields and Azure retained 10/11. Recommend ElevenLabs as provisional primary and Azure for optional single-language fallback. Rotate previously shared keys before hosted use.

## Verified starting state

- Repository: `https://github.com/youssefalawady/resolveflow-ai`
- Default branch: `main`
- Remote HEAD at inspection: `3a2627818fee27405a8cb732fb5a43b10a04157c` (`Initial commit`)
- Tracked content at inspection: `.gitignore` and a 91-byte `README.md`; no application code, tests, CI, docs directory, tags, or additional branches.
- Existing repository instructions: none before this checkpoint.
- Workspace contained no clone initially; the public repository was cloned without modifying remote history.
- GitHub CLI 2.95.0 is installed. Its initial authentication status check reported an invalid configured token, but the repository branch push and pull-request creation subsequently succeeded with the available credential path. Recheck authentication if a later GitHub operation fails.

## Verified local runtime

| Tool | Observed version/state |
|---|---|
| Git | 2.54.0.windows.1 |
| GitHub CLI | 2.95.0 |
| Python (`python`) | 3.12.10 |
| Python launcher (`py`) | installed but reports no registered Python |
| Node.js | v24.13.0 |
| npm | 11.6.2 |
| Docker Desktop | 4.100.1, installed and running |
| Docker Engine / Compose | 29.9.3 / v5.7.1 |

These host observations describe this machine on the date above. The verified containers currently run Python 3.12.16, Node 24.22.3 (LTS), npm 11.19.1, and PostgreSQL 17.12. Project dependencies are pinned in `pyproject.toml` and `package-lock.json`; base image patch versions remain supplied by the selected supported image lines.

## Checkpoint 1 deliverables

- `README.md`: product goal, intended experience, provisional stack, documentation map, and development principles.
- `AGENTS.md`: repository-wide contribution, safety, architecture, verification, and status-maintenance rules.
- `docs/PROJECT_PLAN.md`: ten checkpoints with acceptance criteria, evaluation design, scope fallbacks, and provisional four-week schedule (25 November–22 December 2026).
- `docs/ARCHITECTURE.md`: proposed components, boundaries, workflow states, conceptual contracts, persistence, reliability, voice/handoff, security, and open decisions.
- `docs/POLICIES.md`: prominently labeled draft/fictional policies and unresolved approval questions.
- `docs/STATUS.md`: this durable handoff record.

## Checkpoint 2 deliverables

- `compose.yaml`: health-gated PostgreSQL, API, and web services with persistent development volumes.
- `apps/api`: Python 3.12/FastAPI service, typed settings, async PostgreSQL readiness, Alembic, initial `service_metadata` migration, and four health tests.
- `apps/web`: Node 24/React/Vite status page, API proxy, responsive styling, and two component tests.
- `.env.example`: development placeholders only; `.env` remains ignored.
- `.github/workflows/ci.yml`: backend lint/format/type/migration/tests and frontend lint/type/tests/build on pull requests and `main` pushes.
- `README.md`: exact start, check, stop, reset, URL, and repository-layout instructions.

## Checkpoint 2 verification

- `docker compose config --quiet`: passed.
- Clean image builds: passed for API and web.
- Fresh PostgreSQL volume initialized and Alembic upgraded to `20261125_0001 (head)`.
- All three services reported healthy; live API and web HTTP requests returned 200.
- Backend: Ruff lint and format passed; strict mypy passed for seven source files; four pytest tests passed.
- Frontend: ESLint and TypeScript checks passed; two Vitest tests passed; Vite production build passed.
- npm audit reported zero known vulnerabilities for the locked frontend tree at verification time.
- The GitHub Actions workflow mirrors these checks and includes pull-request plus `main`/`setup/**` triggers. GitHub did not create a run while the workflow exists only on this unmerged stacked branch, so its first remote run must be verified after the reviewed branch sequence is merged/retargeted.

## Checkpoint 3 work so far

- `apps/web/src/voice-lab`: consent-gated in-memory capture, 16 kHz PCM conversion, fixed Arabic/English/mixed test cases, same-clip provider replay, latency/WER/critical-field metrics, correction capture, browser reply/interruption controls, JSON export, and handoff event.
- `apps/api/.../voice_lab.py`: provider configuration status and short-lived token endpoints; long-lived keys are never returned to the browser.
- `docs/VOICE_FEASIBILITY.md`: official source review, provider limitations, fair protocol, test set, paired results, and decision gate.
- LiveKit is deferred to full voice integration so transport behavior does not confound this recognition comparison.
- No hosted key, personal recording, or invented measurement is present in the repository.

## Checkpoint 3 verification on 15 December

- Backend Ruff lint/format: passed.
- Strict mypy passed for 31 source files. Six voice API cases passed. Full pytest passed 41 and skipped 48 because PostgreSQL was unavailable. Liveness returned 200 and readiness 503. Docker and applied migrations remain unverified locally.
- Frontend ESLint and TypeScript: passed.
- All 22 frontend tests passed on Node 24.24.0, including microphone cleanup on failed setup and late permission. Physical playback remains unverified in this audit.
- Frontend production build: passed. The Azure SDK is dynamically loaded only for its provider run.
- Real trials covered all seven prompts once per provider. No failed calls. Browser cancellation and handoff verified in simulation.

## Checkpoint 4, part A1 (data layer) - done on `checkpoint/4-data-layer`

- `models.py`: 15 tables for the business simulation, complaint domain, actions, and events, with CHECK/UNIQUE constraints for the invariants in `docs/DATA_LAYER.md`.
- Migration `20261215_0002`: upgrade, downgrade, and re-upgrade verified on PostgreSQL 16; `alembic check` reports no drift.
- `seed.py`: five deterministic fictional scenarios, reset, CLI, development/test guard.
- `tests/conftest.py` + `tests/test_data_layer.py`: 26 new tests against a real PostgreSQL database (constraints, determinism, reset, production refusal, migration drift). Total: 30 passed. Ruff lint/format and strict mypy pass.
- Not yet verified: PostgreSQL 17 (the project's image); the check ran on 16 because the sandbox has no Docker daemon. Remote CI has not run.
- Review on 15 December 2026: fixed `low_stock_replacement` (it had free stock when all scenarios were loaded, and no reservation row), added `onupdate` to `updated_at`, made the case-cascade test delete a case, and made the test fixtures refuse non-`_test` databases. 34 tests, Ruff, strict mypy and `alembic check` pass on PostgreSQL 19 / Windows (not yet on 17).
- Pushed on 15 December as `checkpoint/4-data-layer`, on top of `setup/voice-feasibility`. No pull request yet.
- A2 review fixes (15 December): no over-refund or over-reserve after an earlier read in the same session, `case_events` for every action state change, status lookup by idempotency key, replacement must match the order, compensation test. Open: department roles differ from `docs/ARCHITECTURE.md`.
- Refunds now require an explicit scope (item or whole order). The workflow (stream B) must ask the customer which one; whether the delivery fee is owed stays a policy decision (A3).
- Schema gap to decide: no tables for policy decisions, proposals, customer agreements or escalations/staff claims.
- At that branch point, policy evaluation (A3) and departmental services (A2) were open; A2 is completed below.

## Checkpoint 4, part A2 (departmental services) - done on `youssef/a2-departmental-services`

- Added least-privilege order, finance, warehouse, and delivery services. Cross-department capabilities are rejected before data access or mutation.
- Added a durable action executor with canonical parameter hashes, PostgreSQL conflict handling, locked action rows, numbered attempts, bounded retries, and explicit transition validation.
- Implemented idempotent refund, stock reserve/release, and replacement shipment creation. Payment and inventory rows are locked during mutation; the same key cannot describe a different action.
- Added development/test-only timeout, known-failure, and uncertain-outcome injection. Unknown outcomes reconcile against durable business state before any retry.
- Added `docs/DEPARTMENTAL_SERVICES.md` and 15 focused tests, including restart reconciliation and two concurrent duplicate refunds producing one action, attempt, and refund.
- Verification on PostgreSQL 17: backend Ruff lint/format passed; strict mypy passed for 20 source files; all 49 backend tests passed; Alembic is at `20261215_0002 (head)` with no model/migration drift. Frontend lint/typecheck, 7 tests, and production build also passed after refreshing the stale container dependency volume with the committed lockfile.
- `npm audit` currently reports two transitive development-tool findings (`cross-spawn` critical and `minimatch` low) through ESLint. They are not runtime dependencies and were not changed in the A2 backend branch; the frontend owner should refresh the pinned lint toolchain separately.
- A3 integration remains required: policy evaluation must create/validate the decision and proposal referenced by `MutationAuthorization`; A2 does not make policy decisions.

## Decisions recorded

- Build and test the durable complaint engine through text before full voice integration.
- Run a small, measured voice feasibility experiment early rather than committing to unverified provider behavior.
- Use PostgreSQL as business and audit source of truth; do not add Redis without a concrete measured need.
- Keep LLM recommendations separate from deterministic policy/action authorization.
- Treat agent messages as schema-validated findings, not authority.
- Require idempotency at workflow, service, and database levels.
- Model compensation as new recorded actions and preserve irreversible outcomes.
- Make real staff takeover part of the core demonstration; Egyptian telephone-network calling remains optional/out of scope.

## Open decisions and risks

- University submission date is not confirmed; the target currently ends 22 December 2026.
- Draft policy windows, monetary limits, return rules, and evidence requirements need team approval.
- One recording per prompt limits generalization. Confirm numbers and clarify ambiguous intent.
- Azure and ElevenLabs token issuance passed. Streaming recognition passed on the sample. LiveKit, LangGraph and LLM integrations remain unverified; current APIs, quotas, prices, and compatibility must be checked before implementation.
- Authentication, customer identity verification, audio/transcript retention, and staff approval roles need decisions.
- Remote CI for this local follow-up has not run.
- Four weeks is aggressive for full voice, takeover, reliability, and a 40-case evaluation; internal feature gates and scope protection are essential.

## Checkpoint history

| Checkpoint | Result | Evidence |
|---|---|---|
| 1. Documentation/contracts | Complete | Six documentation files committed and pushed on the setup branch; link/whitespace/topic checks passed; pull request #1 opened and left unmerged |
| 2. Development environment | Complete locally / PR open | Three healthy containers; migration at head; six automated tests plus lint/type/build and HTTP checks passed; pull request #2 opened and left unmerged; first remote CI run pending |
| 3. Voice feasibility | PASS pending approval | 14 live attempts, comparison and decision in the validation report |
| 4–10 | See individual workstreams | A1–A3 progress above and [team split](TEAM_SPLIT.md) |

## Next voice checkpoint

Checkpoint 3 owner review of the paired evidence and provisional decision is the remaining Track C gate. Work is limited to CP3 by owner instruction.
