"""Deterministic decisions based on verified facts and a versioned policy."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from importlib.resources import files
from typing import Annotated, Literal, Self

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, model_validator

NonNegative = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(gt=0)]


class PolicyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Windows(PolicyModel):
    damaged: Positive
    missing_item: Positive
    wrong_item: Positive


class Policy(PolicyModel):
    version: Annotated[str, Field(pattern=r"^resolveflow-demo-draft-v[1-9][0-9]*$", max_length=80)]
    status: Literal["draft"]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    windows: Windows
    late_fee_days: Positive
    undelivered_days: Positive
    tracking_fresh_hours: Positive
    near_term_days: Positive
    refund_limit_minor: Positive
    replacement_limit_minor: Positive
    combined_limit_minor: Positive
    goodwill_limit_minor: Positive
    demo_damage_waiver_skus: Annotated[tuple[str, ...], Field(strict=False)]

    @model_validator(mode="after")
    def validate_thresholds(self) -> Self:
        if self.late_fee_days >= self.undelivered_days:
            raise ValueError("late_fee_days must precede undelivered_days")
        if self.goodwill_limit_minor > self.combined_limit_minor:
            raise ValueError("goodwill cannot exceed the combined limit")
        return self


def parse_policy(source: str) -> Policy:
    return Policy.model_validate(yaml.safe_load(source))


@lru_cache(maxsize=1)
def load_policy() -> Policy:
    return parse_policy(
        files(__package__ or "resolveflow_api.policies")
        .joinpath("draft-v1.yaml")
        .read_text(encoding="utf-8")
    )


IssueType = Literal[
    "damaged",
    "missing_item",
    "wrong_item",
    "late",
    "undelivered",
    "refund_request",
    "duplicate_charge",
    "other",
]


class Remedy(StrEnum):
    REFUND = "refund"
    REPLACEMENT = "replacement"
    DELIVERY_FEE_REFUND = "delivery_fee_refund"
    STATUS_UPDATE = "status_update"


class Facts(PolicyModel):
    issue_type: IssueType
    now: datetime
    reported_at: datetime
    promised_at: datetime
    delivered_at: datetime | None = None
    tracking_at: datetime | None = None
    estimated_at: datetime | None = None
    delivery_status: Literal["PENDING", "IN_TRANSIT", "DELIVERED", "LOST"] = "PENDING"
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "EGP"
    affected_value_minor: NonNegative = 0
    unrefunded_minor: NonNegative = 0
    delivery_fee_minor: NonNegative = 0
    ownership_confirmed: bool = False
    affected_subject_confirmed: bool = False
    description_present: bool = False
    supporting_evidence: bool = False
    conflict: bool = False
    human_requested: bool = False
    prior_remedy: bool = False
    stock_available: bool = False
    shipping_supported: bool = False
    return_waived: bool = False
    parcel_in_transit: bool = False
    time_critical: bool = False
    goodwill_requested: bool = False

    @model_validator(mode="after")
    def validate_times(self) -> Self:
        times = (
            self.now,
            self.reported_at,
            self.promised_at,
            self.delivered_at,
            self.tracking_at,
            self.estimated_at,
        )
        if any(value is not None and value.utcoffset() is None for value in times):
            raise ValueError("policy timestamps must include a time zone")
        if self.reported_at > self.now:
            raise ValueError("reported_at cannot be in the future")
        return self


class Decision(PolicyModel):
    policy_version: str
    eligible: bool
    reason_codes: tuple[str, ...]
    permitted_remedies: tuple[Remedy, ...]
    automated_limit_minor: int
    escalates: bool


def _calendar_days(later: datetime, earlier: datetime) -> int:
    return (later.astimezone(UTC).date() - earlier.astimezone(UTC).date()).days


def evaluate(facts: Facts, policy: Policy) -> Decision:
    def result(reason: str, *remedies: Remedy, escalate: bool = False) -> Decision:
        return Decision(
            policy_version=policy.version,
            eligible=any(remedy != Remedy.STATUS_UPDATE for remedy in remedies),
            reason_codes=(reason,),
            permitted_remedies=remedies,
            automated_limit_minor=policy.combined_limit_minor,
            escalates=escalate,
        )

    if facts.human_requested:
        return result("HUMAN_REQUESTED", escalate=True)
    if not facts.ownership_confirmed:
        return result("OWNERSHIP_UNVERIFIED", escalate=True)
    if facts.conflict:
        return result("CONFLICTING_EVIDENCE", escalate=True)
    if facts.prior_remedy:
        return result("PRIOR_REMEDY_REVIEW", escalate=True)
    if facts.currency != policy.currency:
        return result("UNSUPPORTED_CURRENCY", escalate=True)
    if facts.goodwill_requested:
        return result("GOODWILL_REVIEW_REQUIRED", escalate=True)
    if not facts.affected_subject_confirmed:
        return result("AFFECTED_SUBJECT_UNVERIFIED", escalate=True)

    issue = facts.issue_type
    remedy_value = facts.affected_value_minor
    if issue in {"damaged", "missing_item", "wrong_item", "refund_request"}:
        if issue == "missing_item" and facts.parcel_in_transit and facts.now <= facts.promised_at:
            return result("PARCEL_IN_TRANSIT", Remedy.STATUS_UPDATE)
        if facts.delivery_status != "DELIVERED" or facts.delivered_at is None:
            return result("DELIVERY_NOT_CONFIRMED", escalate=True)
        days = _calendar_days(facts.reported_at, facts.delivered_at)
        if facts.reported_at < facts.delivered_at:
            return result("CONFLICTING_EVIDENCE", escalate=True)
        window = {
            "damaged": policy.windows.damaged,
            "missing_item": policy.windows.missing_item,
            "wrong_item": policy.windows.wrong_item,
            "refund_request": policy.windows.damaged,
        }[issue]
        if days > window:
            return result("OUTSIDE_WINDOW", escalate=True)
        if issue == "refund_request":
            return result("REFUND_BASIS_REQUIRES_REVIEW", escalate=True)
        if not (facts.description_present and facts.supporting_evidence):
            return result("INSUFFICIENT_EVIDENCE", escalate=True)
        if issue != "missing_item" and not facts.return_waived:
            return result("RETURN_REVIEW_REQUIRED", escalate=True)
    elif issue in {"late", "undelivered"}:
        if facts.delivery_status == "DELIVERED":
            if issue == "undelivered":
                return result("CONFLICTING_EVIDENCE", escalate=True)
            return result("DELIVERY_COMPLETE", Remedy.STATUS_UPDATE)
        days_late = _calendar_days(facts.now, facts.promised_at)
        if facts.time_critical and facts.now > facts.promised_at:
            return result("TIME_CRITICAL_DELIVERY", escalate=True)
        tracking_is_credible = (
            facts.tracking_at is not None
            and facts.now - timedelta(hours=policy.tracking_fresh_hours)
            <= facts.tracking_at
            <= facts.now
            and facts.estimated_at is not None
            and facts.now <= facts.estimated_at <= facts.now + timedelta(days=policy.near_term_days)
        )
        undelivered = facts.delivery_status == "LOST" or (
            days_late >= policy.undelivered_days and not tracking_is_credible
        )
        if undelivered and not facts.shipping_supported:
            return result("ADDRESS_UNVERIFIED", escalate=True)
        if not undelivered:
            if facts.now <= facts.promised_at:
                return result("WITHIN_DELIVERY_PROMISE", Remedy.STATUS_UPDATE)
            if not tracking_is_credible:
                return result("DELIVERY_EVIDENCE_REQUIRED", escalate=True)
            fee = facts.delivery_fee_minor
            if days_late < policy.late_fee_days or fee == 0:
                return result("DELIVERY_UPDATE_AVAILABLE", Remedy.STATUS_UPDATE)
            if fee > policy.combined_limit_minor:
                return result("OVER_AUTOMATED_LIMIT", escalate=True)
            if fee > facts.unrefunded_minor:
                return result("INSUFFICIENT_UNREFUNDED_AMOUNT", escalate=True)
            return result("LATE_FEE_ELIGIBLE", Remedy.DELIVERY_FEE_REFUND, Remedy.STATUS_UPDATE)
    else:
        return result("UNSUPPORTED_ISSUE", escalate=True)

    if remedy_value > policy.combined_limit_minor:
        return result("OVER_AUTOMATED_LIMIT", escalate=True)
    remedies = []
    if (
        facts.stock_available
        and facts.shipping_supported
        and remedy_value <= policy.replacement_limit_minor
    ):
        remedies.append(Remedy.REPLACEMENT)
    if 0 < remedy_value <= min(policy.refund_limit_minor, facts.unrefunded_minor):
        remedies.append(Remedy.REFUND)
    if remedies:
        return result("REMEDY_ELIGIBLE", *remedies)
    reason = (
        "OVER_AUTOMATED_LIMIT"
        if remedy_value > policy.refund_limit_minor
        else "NO_AUTOMATED_REMEDY"
    )
    return result(reason, escalate=True)
