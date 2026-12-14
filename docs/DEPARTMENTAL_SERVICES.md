# Departmental Services (A2)

## Scope

This checkpoint part implements simulated order, finance, warehouse, and delivery
boundaries on top of the A1 PostgreSQL data layer. It does not evaluate policy or
move case state; A3 owns those decisions. Every mutation requires references to a
deterministic decision and agreed proposal, but A3 will supply and validate those
records when its policy/domain tables are added.

The implementation lives in:

```text
apps/api/src/resolveflow_api/
  actions.py
  failures.py
  departments/
    capabilities.py
    common.py
    orders.py
    finance.py
    warehouse.py
    delivery.py
```

## Least-privilege capabilities

| Role | Capabilities |
|---|---|
| `order` | read orders and order lines |
| `finance` | read payments; create refunds |
| `warehouse` | read inventory; reserve and release stock |
| `delivery` | read delivery state; create replacement shipments |

Every public operation checks the caller's `DepartmentRole`. A role cannot call a
tool owned by another department. The future agent tool registry should expose only
the methods listed for that role rather than one shared unrestricted toolbox.

## Transaction and authorization contract

The caller owns the `AsyncSession` transaction. A service never commits by itself.
The action, its attempt, and the business mutation therefore commit or roll back
together.

Mutations require:

- a real `case_id`;
- a non-empty, maximum 200-character `idempotency_key`;
- `MutationAuthorization(decision_id, proposal_id)` with both references present;
- parameters that match the case/order/payment/reservation being changed.

The authorization references are not an LLM assertion. A3/application code must
create and validate the policy decision and proposal before calling these methods.

## Idempotent action ledger

`actions.py` binds one idempotency key to the exact case, action type, canonical
parameter hash, authorization, and optional compensation target. Reusing the same
key for a different intent raises `IdempotencyConflictError`. Concurrent inserts use
PostgreSQL `ON CONFLICT DO NOTHING`, then lock the winning row.

The implemented action path is:

```text
PLANNED -> IN_PROGRESS -> SUCCEEDED
                       -> FAILED_KNOWN
                       -> OUTCOME_UNKNOWN
                       -> PLANNED (transient retry)

OUTCOME_UNKNOWN -> SUCCEEDED / FAILED_KNOWN / PLANNED after reconciliation
```

Terminal actions cannot move back to `IN_PROGRESS`. Each real attempt has a unique
per-action number and a durable result/error classification.

## Business mutations

### Refund

The finance service locks the payment, verifies its case/order and currency, and
refuses to exceed the captured unrefunded amount. It creates one `refunds` row and
updates `payments.refunded_minor` plus the payment status.

### Reserve and release stock

The warehouse service locks the inventory row and calculates available stock as
`on_hand - reserved`. Reserve creates one active reservation and increments
`reserved`. Release locks both records, decrements `reserved`, and marks the
reservation `RELEASED`. A consumed shipment reservation cannot be released.

### Create replacement shipment

The delivery service requires an active reservation owned by the same case. It
creates one replacement shipment, marks the reservation `CONSUMED`, and decrements
both `on_hand` and `reserved` for the shipped quantity.

## Failure injection and recovery

Failure plans are accepted only in `development` or `test`:

- `timeout`: fails before the business effect, records a transient attempt, and
  returns the action to `PLANNED` for a bounded retry;
- `known_failure`: fails before the effect and leaves the action `FAILED_KNOWN`;
- `uncertain_outcome`: applies the effect but simulates a lost response, leaving the
  action `OUTCOME_UNKNOWN`.

An uncertain action is never blindly retried. The next call queries the refund,
reservation/release state, or shipment by its durable identity. If the effect is
found, the existing action becomes `SUCCEEDED` without a second mutation.

## Verification

`tests/test_departmental_services.py` covers capability denial, durable reads,
refund limits, duplicate and conflicting keys, reserve/release, low stock,
replacement shipment consumption, invalid transitions, every injected failure,
restart reconciliation, and two concurrent duplicate refund requests producing one
business effect.

## Case history, status and concurrency

- Every state change made by an attempt appends a `case_events` row (`action.<state>`) in the same
  transaction. The executor locks the case row (`FOR NO KEY UPDATE`) first, so sequences stay
  consecutive. A reused result adds no event.
- `actions.get_action_status(session, idempotency_key)` reads an action before a retry.
- Locking reads use `populate_existing=True`; without it a row already loaded in the session keeps
  its old values after `FOR UPDATE`.
- A replacement shipment is rejected when the order does not contain that SKU in that quantity.
- Still open: the department roles do not match the roles in `docs/ARCHITECTURE.md`.

## Refund scope

`FinanceDepartment.refund` requires `scope`: `RefundScope.ITEM` (with `order_line_id`, capped at the
line value) or `RefundScope.ORDER` (without a line, capped at the captured payment). The workflow
must ask the customer which one they mean; it must not guess. Whether the delivery fee is owed is a
policy decision (A3), not a finance one.

