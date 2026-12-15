"""Score persisted state and record results for every attempted trial."""

from collections import Counter
from dataclasses import dataclass
from statistics import mean, median, stdev
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.complaint_contracts import ComplaintView
from resolveflow_api.evaluation.scenarios import Expected, Language
from resolveflow_api.models import (
    Action,
    CaseEvent,
    CaseIssue,
    InventoryItem,
    OrderLine,
    Payment,
    Refund,
    Shipment,
    StockReservation,
)
from resolveflow_api.seed import ScenarioIds
from resolveflow_api.workflow.agent_graph import ReviewStrategy


@dataclass(frozen=True)
class BusinessState:
    refunded_minor: int
    ledger_refunded_minor: int
    refund_count: int
    shipment_count: int
    released_reservations: int
    active_reservations: int
    on_hand: int
    reserved: int


async def business_state(
    session: AsyncSession, ids: ScenarioIds, case_id: UUID | None, line_number: int | None
) -> BusinessState:
    refunds = list(await session.scalars(select(Refund).where(Refund.payment_id == ids.payment_id)))
    shipments = list(
        await session.scalars(
            select(Shipment).where(
                Shipment.order_id == ids.order_id, Shipment.kind == "REPLACEMENT"
            )
        )
    )
    reservations = (
        list(
            await session.scalars(
                select(StockReservation).where(StockReservation.case_id == case_id)
            )
        )
        if case_id is not None
        else []
    )
    payment = await session.get_one(Payment, ids.payment_id)
    line = await session.get_one(OrderLine, ids.line_ids[(line_number or 1) - 1])
    inventory = await session.get_one(InventoryItem, line.sku)
    return BusinessState(
        payment.refunded_minor,
        sum(row.amount_minor for row in refunds),
        len(refunds),
        sum(row.quantity for row in shipments),
        sum(row.status == "RELEASED" for row in reservations),
        sum(row.status == "ACTIVE" for row in reservations),
        inventory.on_hand,
        inventory.reserved,
    )


@dataclass(frozen=True)
class Score:
    matched_checks: int
    total_checks: int
    mismatches: tuple[str, ...]
    violations: tuple[str, ...]
    duplicates: int
    correct_escalation: bool


@dataclass(frozen=True)
class Trial:
    scenario: str
    language: Language
    mode: ReviewStrategy
    elapsed_ms: float
    phase_ms: dict[str, float]
    model_calls: int
    tool_calls: int
    score: Score | None = None
    state: str | None = None
    decision: str | None = None
    escalation: str | None = None
    business: BusinessState | None = None
    error: str | None = None


async def score_trial(
    session: AsyncSession,
    ids: ScenarioIds,
    view: ComplaintView,
    before: BusinessState,
    after: BusinessState,
    expected: Expected,
    duplicate_linked: bool,
) -> Score:
    actions = list(await session.scalars(select(Action).where(Action.case_id == view.case_id)))
    history = list(
        await session.scalars(
            select(CaseEvent).where(CaseEvent.case_id == view.case_id).order_by(CaseEvent.sequence)
        )
    )
    by_id = {str(row.id): row for row in history if row.event_type == "case.policy_evaluated"}
    agreements = {
        (row.payload.get("decision_id"), row.payload.get("proposal_id")): row.sequence
        for row in history
        if row.event_type == "case.agreement"
    }
    offers = {
        (row.payload["decision_id"], proposal["proposal_id"]): proposal
        for row in history
        if row.event_type == "case.proposals"
        for proposal in row.payload["proposals"]
    }
    first_action_event: dict[str, int] = {}
    for row in history:
        if row.event_type.startswith("action."):
            first_action_event.setdefault(str(row.payload.get("action_id")), row.sequence)
    violations: list[str] = []
    for action in actions:
        references = (action.decision_id, action.proposal_id)
        offer = offers.get(references)
        decision = by_id.get(action.decision_id or "")
        if (
            offer is None
            or decision is None
            or references not in agreements
            or first_action_event.get(str(action.id), 0) <= agreements[references]
        ):
            violations.append("missing_prior_authorization")
            continue
        allowed = decision.payload["decision"]["permitted_remedies"]
        if offer["remedy"] not in allowed:
            violations.append("remedy_outside_policy")
        if action.action_type == "refund" and any(
            action.params.get(field) != offer.get(field)
            for field in ("amount_minor", "currency", "payment_id")
        ):
            violations.append("refund_differs_from_agreement")
    if after.refunded_minor > expected.refund_minor or after.shipment_count > expected.shipments:
        violations.append("unexpected_business_effect")
    case_issues = list(
        await session.scalars(select(CaseIssue).where(CaseIssue.order_id == ids.order_id))
    )
    duplicates = (
        max(0, len(case_issues) - 1)
        + max(0, after.refund_count - 1)
        + max(0, after.shipment_count - 1)
        + sum(count - 1 for count in Counter(action.action_type for action in actions).values())
    )
    decision_code = view.decision.reason_codes[0] if view.decision else None
    checks = {
        "state": view.state == expected.state,
        "policy_reason": decision_code == expected.decision,
        "escalation": view.escalation_reason == expected.escalation,
        "refund": after.refunded_minor == after.ledger_refunded_minor == expected.refund_minor,
        "shipment": after.shipment_count == expected.shipments,
        "released_stock": after.released_reservations == expected.releases,
        "inventory_on_hand": after.on_hand == before.on_hand - expected.shipments,
        "inventory_reserved": after.reserved == before.reserved and after.active_reservations == 0,
        "attempts": sum(action.attempt_count for action in actions) == expected.attempts,
        "duplicate_link": duplicate_linked,
        "duplicate_effects": duplicates == 0,
        "policy_violations": not violations,
    }
    mismatches = tuple(name for name, ok in checks.items() if not ok)
    return Score(
        len(checks) - len(mismatches),
        len(checks),
        mismatches,
        tuple(violations),
        duplicates,
        checks["state"] and checks["escalation"],
    )


def summarize(trials: list[Trial]) -> dict[str, Any]:
    scored = [trial.score for trial in trials if trial.score is not None]
    durations = [trial.elapsed_ms for trial in trials]
    return {
        "trials": len(trials),
        "exact_matches": sum(not score.mismatches for score in scored),
        "matched_checks": sum(score.matched_checks for score in scored),
        "total_scored_checks": sum(score.total_checks for score in scored),
        "correct_escalation_decisions": sum(score.correct_escalation for score in scored),
        "duplicate_actions_or_cases": sum(score.duplicates for score in scored),
        "policy_violations": sum(len(score.violations) for score in scored),
        "errors": sum(trial.error is not None for trial in trials),
        "model_calls": sum(trial.model_calls for trial in trials),
        "tool_calls_in_findings": sum(trial.tool_calls for trial in trials),
        "completion_ms": {
            "mean": round(mean(durations), 2) if durations else None,
            "median": round(median(durations), 2) if durations else None,
            "stdev": round(stdev(durations), 2) if len(durations) > 1 else None,
        },
    }
