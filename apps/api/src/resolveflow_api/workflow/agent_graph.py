"""The agent review of a complaint case, as a LangGraph graph.

    plan -> consult -> plan -> ... -> reconcile -> handoff -> end

* ``plan``: the coordinator picks roles to consult (code filters the choice).
* ``consult``: the chosen roles run at the same time, each with its own database session and
  read-only tools. Their results are then saved one after another under the case lock.
* ``reconcile``: fixed rules decide whether a failure or conflict sends the case to a person.
* ``handoff``: if the case is escalated, the escalation role writes the note for the human.

The graph state holds only control flow. Everything else is read from, and written to, the
``case_events`` table, so a restart resumes where it stopped and finished steps do not repeat.
The graph never agrees to, executes, refunds, reserves or ships anything.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveflow_api.agents import events
from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.coordinator import (
    AGENT_FAILURE,
    MAX_ROUNDS,
    choose_roles,
    filter_roles,
    reconcile,
)
from resolveflow_api.agents.llm import ModelError, StructuredLLM
from resolveflow_api.agents.loop import (
    DEFAULT_MAX_STEPS,
    AgentRun,
    AgentStepLimit,
    AgentTrace,
    run_agent,
    run_fixed_agent,
)
from resolveflow_api.agents.roles import ESCALATION, INVESTIGATORS
from resolveflow_api.domain.case_state import TERMINAL_STATES, CaseState
from resolveflow_api.domain.complaint_contracts import ComplaintView, Intake
from resolveflow_api.domain.complaint_store import ComplaintStore
from resolveflow_api.domain.complaints import ComplaintWorkflow
from resolveflow_api.models import Case, CaseEvent

SessionFactory = async_sessionmaker[AsyncSession]
Clock = Callable[[], datetime]
ReviewStrategy = Literal["adaptive", "fixed"]


@dataclass(frozen=True)
class RoleResult:
    role: AgentRole
    run: AgentRun | None
    error: str | None = None


def _code(error: Exception) -> str:
    """A short error code that is safe to store. It never includes the message."""
    return type(error).__name__


class GraphState(TypedDict):
    case_id: str
    correlation_id: str
    plan: list[str]


@dataclass(frozen=True)
class AgentOutcome:
    case_id: UUID
    case_state: CaseState
    findings: tuple[Finding, ...]
    traces: tuple[AgentTrace, ...]
    failures: dict[AgentRole, str]
    rounds: tuple[tuple[AgentRole, ...], ...]
    escalation_reason: str | None
    # Written by code, not by a model, when the escalation role could not write one.
    handoff_fallback: str | None = None
    # True once the review has reconciled; false while it is still running or was interrupted.
    complete: bool = False


def handoff_fallback(
    case_number: str,
    reason: str | None,
    findings: tuple[Finding, ...],
    failures: dict[AgentRole, str],
) -> str:
    """A plain note for the human, built only from stored facts, never from model text."""
    lines = [
        f"Case {case_number} was escalated by the system. Reason: {reason or 'not recorded'}.",
        "No handoff note could be written automatically. Review the case records directly.",
    ]
    if failures:
        lines.append(
            "Agent roles that failed: " + ", ".join(f"{r.value} ({c})" for r, c in failures.items())
        )
    flagged = [f.role.value for f in findings if f.draft.conflicts]
    if flagged:
        lines.append("Roles that reported a conflict: " + ", ".join(flagged))
    return "\n".join(lines)


def _now() -> datetime:
    return datetime.now(UTC)


class AgentWorkflow:
    def __init__(
        self,
        sessions: SessionFactory,
        llm: StructuredLLM,
        *,
        talk: StructuredLLM | None = None,
        clock: Clock = _now,
        max_steps: int = DEFAULT_MAX_STEPS,
        strategy: ReviewStrategy = "adaptive",
    ) -> None:
        self.sessions = sessions
        self.llm = llm
        self.talk = talk or llm  # for conversations with a customer
        self.clock = clock
        self.max_steps = max_steps
        self.strategy = strategy
        self.graph = self._build()

    # --- public ---------------------------------------------------------------------------

    async def review(self, case_id: UUID) -> AgentOutcome:
        """Run, or resume, the agent review of a stored case."""
        await self.graph.ainvoke(
            {"case_id": str(case_id), "correlation_id": str(uuid4()), "plan": []}
        )
        return await self.outcome(case_id)

    async def submit_and_review(
        self, customer_ref: str, intake: Intake
    ) -> tuple[ComplaintView, AgentOutcome]:
        """Open the case through the A3 workflow, then let the agents review it."""
        async with self.sessions.begin() as session:
            view = await ComplaintWorkflow(session, self.clock()).submit(customer_ref, intake)
        return view, await self.review(view.case_id)

    async def outcome(self, case_id: UUID) -> AgentOutcome:
        async with self.sessions() as session:
            case = await session.get(Case, case_id, populate_existing=True)
            if case is None:
                raise LookupError("Case not found.")
            state = await events.load_agent_state(session, case_id)
        applied = state.reconciliation is not None and state.reconciliation.get("escalated_now")
        reason = state.reconciliation.get("reason") if applied and state.reconciliation else None
        findings = tuple(stored.finding for stored in state.findings.values())
        fallback = None
        if case.state == CaseState.ESCALATED and AgentRole.ESCALATION not in state.findings:
            async with self.sessions() as session:
                stopped = await session.scalar(
                    select(CaseEvent.payload)
                    .where(
                        CaseEvent.case_id == case_id, CaseEvent.event_type == "case.transitioned"
                    )
                    .order_by(CaseEvent.sequence.desc())
                    .limit(1)
                )
            fallback = handoff_fallback(
                case.case_number,
                stopped.get("reason") if stopped else None,
                findings,
                state.failures,
            )
        return AgentOutcome(
            case_id=case_id,
            case_state=CaseState(case.state),
            findings=findings,
            traces=tuple(stored.trace for stored in state.findings.values()),
            failures=dict(state.failures),
            rounds=tuple(state.plans[number] for number in sorted(state.plans)),
            escalation_reason=reason,
            handoff_fallback=fallback,
            complete=state.reconciliation is not None,
        )

    # --- graph ----------------------------------------------------------------------------

    def _build(self) -> Any:
        graph = StateGraph(GraphState)
        graph.add_node("plan", self._plan)
        graph.add_node("consult", self._consult)
        graph.add_node("reconcile", self._reconcile)
        graph.add_node("handoff", self._handoff)
        graph.add_edge(START, "plan")
        graph.add_conditional_edges(
            "plan",
            lambda state: "consult" if state["plan"] else "reconcile",
            {"consult": "consult", "reconcile": "reconcile"},
        )
        graph.add_edge("consult", "plan")
        graph.add_edge("reconcile", "handoff")
        graph.add_edge("handoff", END)
        return graph.compile()

    async def _plan(self, state: GraphState) -> dict[str, Any]:
        case_id = UUID(state["case_id"])
        async with self.sessions() as session:
            saved = await events.load_agent_state(session, case_id)
            done = set(saved.findings) | set(saved.failures)
            rounds = sorted(saved.plans)
            if rounds:  # resume: finish the last round before planning another
                last = saved.plans[rounds[-1]]
                pending = [role for role in last if role not in done]
                if pending or not last:
                    return {"plan": [role.value for role in pending]}
            candidates = [role for role in INVESTIGATORS if role not in done]
            if (
                len(rounds) >= MAX_ROUNDS
                or not candidates
                or AgentRole.COORDINATOR in saved.failures
            ):
                return {"plan": []}
            if self.strategy == "fixed":
                roles = tuple(candidates)
                await self._save(case_id, state, plan=(len(rounds), roles, "Fixed role sequence."))
                return {"plan": [role.value for role in roles]}
            findings = [stored.finding for stored in saved.findings.values()]
            try:
                step = await choose_roles(session, case_id, self.llm, findings, candidates)
            except ModelError as error:
                await self._save(case_id, state, failures={AgentRole.COORDINATOR: _code(error)})
                return {"plan": []}
        roles = filter_roles(step, candidates)
        await self._save(case_id, state, plan=(len(rounds), roles, step.reason))
        return {"plan": [role.value for role in roles]}

    async def _consult(self, state: GraphState) -> dict[str, Any]:
        case_id = UUID(state["case_id"])
        roles = [AgentRole(value) for value in state["plan"]]
        if self.strategy == "fixed":
            results = [await self._run_role(case_id, role) for role in roles]
        else:
            results = await asyncio.gather(*(self._run_role(case_id, role) for role in roles))
        await self._save(case_id, state, results=results)
        return {"plan": []}

    async def _run_role(self, case_id: UUID, role: AgentRole) -> RoleResult:
        async with self.sessions() as session:  # one session per concurrent role
            try:
                spec = ESCALATION if role == AgentRole.ESCALATION else INVESTIGATORS[role]
                if self.strategy == "fixed":
                    return RoleResult(role, await run_fixed_agent(session, case_id, spec, self.llm))
                saved = await events.load_agent_state(session, case_id)
                prior = tuple(item.finding for item in saved.findings.values())
                return RoleResult(
                    role,
                    await run_agent(
                        session, case_id, spec, self.llm, max_steps=self.max_steps, prior=prior
                    ),
                )
            except (ModelError, AgentStepLimit) as error:
                return RoleResult(role, None, _code(error))

    async def _reconcile(self, state: GraphState) -> dict[str, Any]:
        case_id = UUID(state["case_id"])
        correlation = UUID(state["correlation_id"])
        async with self.sessions.begin() as session:
            case = await events.lock_case(session, case_id)
            saved = await events.load_agent_state(session, case_id)
            if saved.reconciliation is not None:
                return {}
            findings = [stored.finding for stored in saved.findings.values()]
            result = reconcile(findings, saved.failures)
            escalated = False
            if result.escalate and result.reason and CaseState(case.state) not in TERMINAL_STATES:
                evidence = [str(i) for finding in findings for i in finding.evidence_ids]
                await ComplaintStore(session, self.clock(), correlation).escalate(
                    case, result.reason, *dict.fromkeys(evidence)
                )
                escalated = True
            await events.append_once(
                session, case, events.RECONCILED, "reconciled",
                {
                    "escalate": result.escalate,
                    "reason": result.reason,
                    "escalated_now": escalated,
                    "notes": list(result.notes),
                },
                actor_id="reconciler", correlation_id=correlation, now=self.clock(),
            )  # fmt: skip
        return {}

    async def _handoff(self, state: GraphState) -> dict[str, Any]:
        case_id = UUID(state["case_id"])
        async with self.sessions() as session:
            case = await session.get(Case, case_id, populate_existing=True)
            saved = await events.load_agent_state(session, case_id)
        escalated = case is not None and case.state == CaseState.ESCALATED
        already = AgentRole.ESCALATION in saved.findings or AgentRole.ESCALATION in saved.failures
        if not escalated or already:
            return {}
        result = await self._run_role(case_id, AgentRole.ESCALATION)
        await self._save(case_id, state, results=[result])
        return {}

    # --- saving ---------------------------------------------------------------------------

    async def _save(
        self,
        case_id: UUID,
        state: GraphState,
        *,
        plan: tuple[int, tuple[AgentRole, ...], str] | None = None,
        results: list[RoleResult] | None = None,
        failures: dict[AgentRole, str] | None = None,
    ) -> None:
        """Save agent events one after another under the case lock."""
        correlation = UUID(state["correlation_id"])
        now = self.clock()
        async with self.sessions.begin() as session:
            case = await events.lock_case(session, case_id)
            if plan is not None:
                number, roles, reason = plan
                await events.append_once(
                    session, case, events.PLAN, f"plan:{number}",
                    {"round": number, "roles": [role.value for role in roles], "reason": reason},
                    actor_id="coordinator", correlation_id=correlation, now=now,
                )  # fmt: skip
            for role, code in (failures or {}).items():
                await self._append_failure(session, case, role, code, correlation, now)
            for result in results or []:
                if result.run is not None:
                    await events.append_once(
                        session, case, events.FINDING, f"finding:{result.role.value}",
                        {
                            "finding": result.run.finding.model_dump(mode="json"),
                            "trace": result.run.trace.model_dump(mode="json"),
                        },
                        actor_id=result.role.value, correlation_id=correlation, now=now,
                    )  # fmt: skip
                else:
                    await self._append_failure(
                        session, case, result.role, result.error or AGENT_FAILURE, correlation, now
                    )

    @staticmethod
    async def _append_failure(
        session: AsyncSession,
        case: Case,
        role: AgentRole,
        code: str,
        correlation: UUID,
        now: datetime,
    ) -> None:
        await events.append_once(
            session, case, events.ROLE_FAILED, f"failed:{role.value}",
            {"role": role.value, "error": code},
            actor_id=role.value, correlation_id=correlation, now=now,
        )  # fmt: skip
