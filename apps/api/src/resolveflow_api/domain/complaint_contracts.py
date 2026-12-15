"""Typed inputs and persisted records for the text complaint workflow."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from resolveflow_api.domain.case_state import CaseState
from resolveflow_api.policies.evaluator import Decision, IssueType, Remedy

ShortReference = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
PositiveInt = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Intake(Contract):
    order_number: ShortReference
    order_confirmed: Literal[True]
    issue_type: IssueType
    line_number: PositiveInt | None = None
    quantity: PositiveInt | None = None
    text: Message
    language: Literal["ar", "en"] = "en"
    human_requested: bool = False


class Command(Contract):
    expected_version: PositiveInt


class Agree(Command):
    kind: Literal["agree"]
    proposal_id: UUID


class Advance(Command):
    kind: Literal["advance"]


class RequestHuman(Command):
    kind: Literal["request_human"]


ContinueComplaint = Agree | Advance | RequestHuman


class Proposal(Contract):
    proposal_id: UUID
    remedy: Remedy
    amount_minor: int
    currency: str
    order_line_id: UUID | None
    quantity: int | None
    payment_id: UUID | None
    destination_masked: str
    return_required: bool = False
    estimated_delivery_at: str | None = None


class Offer(Contract):
    decision_id: UUID
    proposals: tuple[Proposal, ...]


class Agreement(Contract):
    decision_id: UUID
    proposal_id: UUID


class ComplaintView(Contract):
    case_id: UUID
    state: CaseState
    state_version: int
    issue_fingerprint: str
    duplicate: bool = False
    decision: Decision | None = None
    proposals: tuple[Proposal, ...] = ()
    escalation_reason: str | None = None
    language: Literal["ar", "en"]
    message: str
