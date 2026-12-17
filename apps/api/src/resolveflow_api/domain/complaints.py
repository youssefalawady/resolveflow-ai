"""Transactional complaint intake and continuation."""

import json
from datetime import datetime
from typing import Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.departments.capabilities import DepartmentRole
from resolveflow_api.departments.orders import OrderDepartment
from resolveflow_api.domain.case_state import TERMINAL_STATES, CaseConflict, CaseState
from resolveflow_api.domain.complaint_contracts import (
    Agree,
    Agreement,
    ComplaintView,
    ContinueComplaint,
    Intake,
    Offer,
    Proposal,
    RequestHuman,
)
from resolveflow_api.domain.complaint_execution import execute_remedy, make_proposal
from resolveflow_api.domain.complaint_investigation import investigate
from resolveflow_api.domain.complaint_store import (
    ComplaintInputError,
    ComplaintNotFound,
    ComplaintStore,
)
from resolveflow_api.domain.fingerprint import (
    FINGERPRINT_VERSION,
    issue_fingerprint,
    normalize_reference,
)
from resolveflow_api.failures import NO_FAILURES, FailureInjector
from resolveflow_api.models import Case, CaseIssue
from resolveflow_api.policies.evaluator import Decision, Remedy, evaluate, load_policy

MESSAGES = {
    CaseState.AWAITING_AGREEMENT: (
        "Choose a proposal to continue.",
        "اختار الحل المناسب عشان نكمل.",
    ),
    CaseState.EXECUTE: ("Your agreement was recorded.", "سجلنا موافقتك."),
    CaseState.RESOLVED: ("Your complaint is complete.", "الشكوى اتقفلت."),
    CaseState.ESCALATED: ("Your complaint was sent for human review.", "حوّلنا الشكوى للمراجعة."),
}


class ComplaintWorkflow:
    def __init__(
        self, session: AsyncSession, now: datetime, *, failures: FailureInjector = NO_FAILURES
    ) -> None:
        self.session = session
        self.now = now
        self.store = ComplaintStore(session, now, uuid4())
        self.policy = load_policy()
        self.orders = OrderDepartment(session)
        self.failures = failures

    async def submit(self, customer_ref: str, intake: Intake) -> ComplaintView:
        order = await self.orders.get_order(DepartmentRole.ORDER, order_number=intake.order_number)
        if order is None:
            order = await self.orders.get_order(
                DepartmentRole.ORDER, order_number=normalize_reference(intake.order_number).upper()
            )
        if order is None or order.customer_external_ref != customer_ref:
            raise ComplaintNotFound("Order not found.")
        line = next((line for line in order.lines if line.line_no == intake.line_number), None)
        if (
            (intake.line_number is None) != (intake.quantity is None)
            or (intake.line_number is not None and line is None)
            or (line is not None and (intake.quantity or 0) > line.quantity)
        ):
            raise ComplaintInputError("Supply a valid order line and affected quantity together.")
        line_issues = {"damaged", "missing_item", "wrong_item", "refund_request", "undelivered"}
        if intake.issue_type in line_issues and line is None and not intake.human_requested:
            raise ComplaintInputError("Confirm the affected order line and quantity.")
        if intake.issue_type == "late" and line is not None:
            raise ComplaintInputError("Report late delivery against the whole order.")
        fingerprint = issue_fingerprint(
            order_id=order.id,
            order_line_id=line.id if line else None,
            quantity=intake.quantity,
            issue_type=intake.issue_type,
            incident_reference="original-order-delivery",
        )
        case_id = uuid4()
        case = Case(
            id=case_id,
            case_number=f"CASE-{case_id.hex}",
            customer_id=order.customer_id,
            order_id=order.id,
            state=CaseState.INTAKE,
            state_version=1,
            language=intake.language,
            policy_version=self.policy.version,
            created_at=self.now,
            updated_at=self.now,
        )
        self.session.add(case)
        await self.session.flush()
        statement = (
            insert(CaseIssue)
            .values(
                case_id=case.id,
                order_id=order.id,
                order_line_id=line.id if line else None,
                issue_type=intake.issue_type,
                quantity=intake.quantity,
                issue_fingerprint=fingerprint,
                fingerprint_version=FINGERPRINT_VERSION,
                description=intake.text,
                created_at=self.now,
            )
            .on_conflict_do_nothing(index_elements=[CaseIssue.issue_fingerprint])
            .returning(CaseIssue.id)
        )
        if await self.session.scalar(statement) is None:
            await self.session.delete(case)
            winner = (
                await self.session.execute(
                    select(CaseIssue).where(CaseIssue.issue_fingerprint == fingerprint)
                )
            ).scalar_one()
            case = await self.store.get_case(winner.case_id, customer_ref, lock=True)
            await self.store.append(
                case,
                "complaint.duplicate_submitted",
                {
                    "issue_fingerprint": fingerprint,
                },
                customer=True,
            )
            if intake.human_requested and case.state not in TERMINAL_STATES:
                await self.request_human(case)
            return await self.view(case, winner, duplicate=True)

        issue = await self.store.get_issue(case.id)
        await self.store.append(
            case,
            "complaint.submitted",
            {
                "issue_id": str(issue.id),
                "issue_fingerprint": fingerprint,
                "order_confirmed": True,
            },
            customer=True,
        )
        if intake.human_requested:
            await self.request_human(case)
            return await self.view(case, issue)

        await self.store.move(case, CaseState.INVESTIGATE)
        snapshot = await investigate(
            self.session,
            case,
            issue,
            order,
            line,
            now=self.now,
            waiver_skus=self.policy.demo_damage_waiver_skus,
        )
        await self.store.move(case, CaseState.RECONCILE)
        decision = evaluate(snapshot.facts, self.policy)
        event = await self.store.append(
            case,
            "case.policy_evaluated",
            {
                "decision": decision.model_dump(mode="json"),
                "evidence_id": str(snapshot.evidence_id),
            },
        )
        if decision.escalates:
            await self.store.escalate(case, decision.reason_codes[0], str(snapshot.evidence_id))
        else:
            await self.store.move(case, CaseState.PROPOSE)
            offer = Offer(
                decision_id=event.id,
                proposals=tuple(
                    make_proposal(issue, snapshot, remedy) for remedy in decision.permitted_remedies
                ),
            )
            await self.store.append(case, "case.proposals", offer.model_dump(mode="json"))
            await self.store.move(
                case, CaseState.AWAITING_AGREEMENT if decision.eligible else CaseState.RESOLVED
            )
        return await self.view(case, issue)

    async def request_human(self, case: Case) -> None:
        event = await self.store.latest(case, "case.policy_rechecked")
        if event is None:
            event = await self.store.latest(case, "case.policy_evaluated")
        references = (str(event.payload["evidence_id"]),) if event else ()
        await self.store.escalate(case, "HUMAN_REQUESTED", *references)

    async def get(self, case_id: UUID, customer_ref: str) -> ComplaintView:
        case = await self.store.get_case(case_id, customer_ref, lock=True)
        return await self.view(case, await self.store.get_issue(case.id))

    async def continue_case(
        self, case_id: UUID, customer_ref: str, command: ContinueComplaint
    ) -> ComplaintView:
        case = await self.store.get_case(case_id, customer_ref, lock=True)
        issue = await self.store.get_issue(case.id)
        if case.state_version != command.expected_version:
            raise CaseConflict("The case version changed.")
        if case.state in TERMINAL_STATES:
            raise CaseConflict("The case is already closed.")
        if isinstance(command, RequestHuman):
            await self.request_human(case)
            return await self.view(case, issue)

        event = await self.store.latest(case, "case.proposals")
        if event is None:
            raise CaseConflict("No proposal exists for this case.")
        offer = Offer.model_validate(event.payload)
        if isinstance(command, Agree):
            if case.state != CaseState.AWAITING_AGREEMENT:
                raise CaseConflict("This case is not awaiting agreement.")
            proposal = self.find_proposal(offer, command.proposal_id)
            agreement = Agreement(decision_id=offer.decision_id, proposal_id=proposal.proposal_id)
            await self.store.append(
                case, "case.agreement", agreement.model_dump(mode="json"), customer=True
            )
            await self.store.move(case, CaseState.EXECUTE)
            if proposal.remedy == Remedy.STATUS_UPDATE:
                # Nothing to carry out: the customer keeps tracking the parcel. Every state
                # change goes through EXECUTE, so the history stays a valid path.
                await self.store.move(case, CaseState.RESOLVED)
        else:
            agreement_event = await self.store.latest(case, "case.agreement")
            if case.state != CaseState.EXECUTE or agreement_event is None:
                raise CaseConflict("There is no agreed remedy to execute.")
            agreement = Agreement.model_validate(agreement_event.payload)
            proposal = self.find_proposal(offer, agreement.proposal_id)
            if (
                agreement.decision_id != offer.decision_id
                or case.policy_version != self.policy.version
            ):
                await self.store.escalate(case, "AUTHORIZATION_CHANGED")
            else:
                await execute_remedy(
                    self.store, case, issue, proposal, agreement, self.policy, self.failures
                )
        return await self.view(case, issue)

    @staticmethod
    def find_proposal(offer: Offer, proposal_id: UUID) -> Proposal:
        proposal = next((item for item in offer.proposals if item.proposal_id == proposal_id), None)
        if proposal is None:
            raise CaseConflict("The proposal is not available for this case.")
        return proposal

    async def view(self, case: Case, issue: CaseIssue, *, duplicate: bool = False) -> ComplaintView:
        policy = await self.store.latest(case, "case.policy_evaluated")
        offer = await self.store.latest(case, "case.proposals")
        state = CaseState(case.state)
        escalation = (
            await self.store.latest(case, "case.transitioned")
            if state == CaseState.ESCALATED
            else None
        )
        message = MESSAGES.get(state, ("Complaint received.", "استلمنا شكوتك."))
        return ComplaintView(
            case_id=case.id,
            state=state,
            state_version=case.state_version,
            issue_fingerprint=issue.issue_fingerprint,
            duplicate=duplicate,
            decision=Decision.model_validate_json(json.dumps(policy.payload["decision"]))
            if policy is not None
            else None,
            proposals=Offer.model_validate(offer.payload).proposals if offer is not None else (),
            escalation_reason=str(escalation.payload["reason"]) if escalation else None,
            language=cast(Literal["ar", "en"], case.language),
            message=message[case.language == "ar"],
        )
