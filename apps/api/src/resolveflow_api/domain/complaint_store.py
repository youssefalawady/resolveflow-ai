"""PostgreSQL persistence for the complaint projection and immutable history."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.domain.case_state import CaseState, next_version
from resolveflow_api.models import Case, CaseEvent, CaseIssue, Customer


class ComplaintNotFound(LookupError):
    """The caller cannot access the requested order or case."""


class ComplaintInputError(ValueError):
    """The intake fields do not describe a confirmed issue."""


class ComplaintStore:
    def __init__(self, session: AsyncSession, now: datetime, correlation_id: UUID) -> None:
        self.session = session
        self.now = now
        self.correlation_id = correlation_id

    async def get_case(self, case_id: UUID, customer_ref: str, *, lock: bool = False) -> Case:
        statement = (
            select(Case)
            .join(Customer, Case.customer_id == Customer.id)
            .where(Case.id == case_id, Customer.external_ref == customer_ref)
        )
        if lock:
            statement = statement.with_for_update(of=Case, key_share=True).execution_options(
                populate_existing=True
            )
        case = await self.session.scalar(statement)
        if case is None:
            raise ComplaintNotFound("Complaint not found.")
        return case

    async def get_issue(self, case_id: UUID) -> CaseIssue:
        result = await self.session.execute(select(CaseIssue).where(CaseIssue.case_id == case_id))
        issue = result.scalar_one_or_none()
        if issue is None:
            raise ComplaintNotFound("Complaint intake not found.")
        return issue

    async def latest(self, case: Case, event_type: str) -> CaseEvent | None:
        return await self.session.scalar(
            select(CaseEvent)
            .where(CaseEvent.case_id == case.id, CaseEvent.event_type == event_type)
            .order_by(CaseEvent.sequence.desc())
            .limit(1)
        )

    async def append(
        self, case: Case, event_type: str, payload: dict[str, Any], *, customer: bool = False
    ) -> CaseEvent:
        # The caller holds the case row lock, or created the case in this transaction.
        await self.session.flush()
        sequence = await self.session.scalar(
            select(func.max(CaseEvent.sequence)).where(CaseEvent.case_id == case.id)
        )
        event = CaseEvent(
            case_id=case.id,
            sequence=(sequence or 0) + 1,
            event_type=event_type,
            schema_version=1,
            actor_type="customer" if customer else "system",
            actor_id=str(case.customer_id) if customer else "complaint-workflow",
            correlation_id=str(self.correlation_id),
            payload=payload,
            occurred_at=self.now,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def transition(
        self,
        case: Case,
        target: CaseState,
        *,
        expected_version: int,
        payload: dict[str, Any] | None = None,
    ) -> None:
        previous = CaseState(case.state)
        case.state_version = next_version(
            previous, target, actual_version=case.state_version, expected_version=expected_version
        )
        case.state = target
        case.updated_at = self.now
        await self.append(
            case,
            "case.transitioned",
            {
                "from": previous,
                "to": target,
                "state_version": case.state_version,
                **(payload or {}),
            },
        )

    async def move(self, case: Case, target: CaseState) -> None:
        await self.transition(case, target, expected_version=case.state_version)

    async def escalate(self, case: Case, reason: str, *evidence_ids: str) -> None:
        priority = (
            "normal"
            if reason
            in {
                "INSUFFICIENT_EVIDENCE",
                "DELIVERY_EVIDENCE_REQUIRED",
                "UNSUPPORTED_ISSUE",
            }
            else "high"
        )
        await self.transition(
            case,
            CaseState.ESCALATED,
            expected_version=case.state_version,
            payload={
                "reason": reason,
                "priority": priority,
                "evidence_ids": list(evidence_ids),
            },
        )
