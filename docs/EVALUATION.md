# B3 text workflow evaluation

The harness compares the deterministic A3 text workflow with and without B2 adaptive review.
The fixed baseline uses A3's ordered departmental investigation and has zero model calls.
Both arms use the same confirmed intake, policy, agreement rules, departmental mutations,
and fault injection. The adaptive arm waits for review before agreement, as the HTTP workflow
requires when agents are enabled.

From `apps/api`, install the API with its development dependencies, then run:

```sh
python -m resolveflow_api.evaluation --output evaluation.json
```

Use a development or test PostgreSQL server and a role with permission to create a
database. The command creates a uniquely named database, applies Alembic migrations,
and drops that database when the trials finish. It rebuilds the same seeded data
before each trial. Use `--scenario duplicate_complaint` for a shorter run or
`--random-seed 17` to reproduce a different trial order. The command returns a
nonzero exit status if any trial fails its expected checks.

The suite contains **21 scenarios**, each with Arabic and English text. It runs
42 bilingual scenario variants against both arms, for 84 trials. Fixtures provide
confirmed intake fields and a customer remedy choice, where applicable. They cover
refund and replacement, missing and late parcels, policy cutoffs, insufficient
evidence, a human request, overlapping duplicate submissions, shipment compensation,
and uncertain refund reconciliation after re-opening the workflow.

The JSON lists every trial, including mismatches and errors, with timings for intake,
review, agreement and execution. Summaries give denominators, exact and partial
matches, escalation correctness, duplicate case or action counts, policy findings,
tool calls logged in agent findings, model counts, and completion-time mean, median and
standard deviation. The agent tool metric excludes shared A3 reads in both arms.
Policy checks compare persisted actions and evidence against the agreed proposal and
the A3 decision. Business checks inspect payment, refund, shipment and stock records.

The adaptive arm uses a deterministic model double. The benchmark measures the wired
workflow and database effects. It does not measure hosted model accuracy, speech
recognition, voice latency, or free-text extraction. Those voice and speech fields
are null in the output.
