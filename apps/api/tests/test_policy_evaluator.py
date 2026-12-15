import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from resolveflow_api.policies.evaluator import Facts, Remedy, evaluate, load_policy, parse_policy

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def facts(**changes: object) -> Facts:
    payload: dict[str, object] = {
        "issue_type": "damaged",
        "now": NOW,
        "reported_at": NOW,
        "promised_at": NOW - timedelta(days=2),
        "delivered_at": NOW - timedelta(days=2),
        "delivery_status": "DELIVERED",
        "ownership_confirmed": True,
        "affected_subject_confirmed": True,
        "description_present": True,
        "supporting_evidence": True,
        "affected_value_minor": 100_000,
        "unrefunded_minor": 100_000,
        "shipping_supported": True,
        "stock_available": True,
        "return_waived": True,
    }
    return Facts.model_validate(payload | changes)


@pytest.mark.parametrize(
    ("issue", "boundary"),
    [
        ("damaged", 14),
        ("missing_item", 7),
        ("wrong_item", 14),
    ],
)
def test_report_windows(issue: str, boundary: int) -> None:
    policy = load_policy()
    accepted = evaluate(
        facts(issue_type=issue, delivered_at=NOW - timedelta(days=boundary)), policy
    )
    expired = evaluate(
        facts(issue_type=issue, delivered_at=NOW - timedelta(days=boundary + 1)), policy
    )
    assert accepted.eligible
    assert expired.escalates and expired.reason_codes == ("OUTSIDE_WINDOW",)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"conflict": True}, "CONFLICTING_EVIDENCE"),
        ({"human_requested": True}, "HUMAN_REQUESTED"),
        ({"supporting_evidence": False}, "INSUFFICIENT_EVIDENCE"),
        ({"return_waived": False}, "RETURN_REVIEW_REQUIRED"),
        ({"affected_value_minor": 200001}, "OVER_AUTOMATED_LIMIT"),
        ({"goodwill_requested": True}, "GOODWILL_REVIEW_REQUIRED"),
        ({"prior_remedy": True}, "PRIOR_REMEDY_REVIEW"),
    ],
)
def test_escalation(changes: dict[str, object], reason: str) -> None:
    decision = evaluate(facts(**changes), load_policy())
    assert decision.escalates and not decision.permitted_remedies
    assert decision.reason_codes == (reason,)


def test_low_stock_and_exact_limit() -> None:
    decision = evaluate(
        facts(stock_available=False, affected_value_minor=200000, unrefunded_minor=200000),
        load_policy(),
    )
    assert decision.permitted_remedies == (Remedy.REFUND,)


@pytest.mark.parametrize(
    ("days", "status", "expected"),
    [
        (1, "IN_TRANSIT", (Remedy.STATUS_UPDATE,)),
        (2, "IN_TRANSIT", (Remedy.DELIVERY_FEE_REFUND, Remedy.STATUS_UPDATE)),
        (7, "LOST", (Remedy.REPLACEMENT, Remedy.REFUND)),
    ],
)
def test_late_and_lost(days: int, status: str, expected: tuple[Remedy, ...]) -> None:
    decision = evaluate(
        facts(
            issue_type="late" if status == "IN_TRANSIT" else "undelivered",
            promised_at=NOW - timedelta(days=days),
            delivery_status=status,
            delivered_at=None,
            delivery_fee_minor=5000,
            tracking_at=NOW,
            estimated_at=NOW + timedelta(days=1),
        ),
        load_policy(),
    )
    assert decision.permitted_remedies == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"late_fee_days": True},
        {"late_fee_days": 7},
        {"currency": "egp"},
        {"unexpected": 1},
    ],
)
def test_invalid_policy(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_policy(json.dumps(load_policy().model_dump(mode="json") | changes))
