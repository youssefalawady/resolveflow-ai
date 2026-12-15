"""Durable record of what the agents did, kept in ``case_events``.

The database is the source of truth. The workflow rebuilds its state from these events, so
after a restart it skips every step that already finished. Each event carries a ``key`` and
``append_once`` refuses a second event with the same key, so a repeated step cannot double up.
Every append happens under the same case lock the departmental services use.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.loop import AgentTrace
from resolveflow_api.models import Case, CaseEvent

PLAN = "agent.plan"
FINDING = "agent.finding"
ROLE_FAILED = "agent.role_failed"
RECONCILED = "agent.reconciled"
EVENT_TYPES = (PLAN, FINDING, ROLE_FAILED, RECONCILED)


async def lock_case(session: AsyncSession, case_id: UUID) -> Case:
    """Lock the case row so event numbers stay gap-free, and return a fresh copy."""
    case = await session.scalar(
        select(Case)
        .where(Case.id == case_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if case is None:
        raise LookupError("Case not found.")
    return case


async def append_once(
    session: AsyncSession,
    case: Case,
    event_type: str,
    key: str,
    payload: dict[str, Any],
    *,
    actor_id: str,
    correlation_id: UUID,
    now: datetime,
) -> bool:
    """Append the event unless one with the same key exists. Returns whether it was added."""
    existing = await session.scalars(
        select(CaseEvent.payload).where(
            CaseEvent.case_id == case.id, CaseEvent.event_type == event_type
        )
    )
    if any(item.get("key") == key for item in existing):
        return False
    last = await session.scalar(
        select(func.coalesce(func.max(CaseEvent.sequence), 0)).where(CaseEvent.case_id == case.id)
    )
    session.add(
        CaseEvent(
            case_id=case.id,
            sequence=(last or 0) + 1,
            event_type=event_type,
            schema_version=1,
            actor_type="agent",
            actor_id=actor_id,
            correlation_id=str(correlation_id),
            payload={"key": key, **payload},
            occurred_at=now,
        )
    )
    await session.flush()
    return True


@dataclass(frozen=True)
class StoredFinding:
    finding: Finding
    trace: AgentTrace


@dataclass
class AgentState:
    """Everything the agents have already done for one case."""

    plans: dict[int, tuple[AgentRole, ...]] = field(default_factory=dict)
    findings: dict[AgentRole, StoredFinding] = field(default_factory=dict)
    failures: dict[AgentRole, str] = field(default_factory=dict)
    reconciliation: dict[str, Any] | None = None


async def load_agent_state(session: AsyncSession, case_id: UUID) -> AgentState:
    rows = await session.execute(
        select(CaseEvent.event_type, CaseEvent.payload)
        .where(CaseEvent.case_id == case_id, CaseEvent.event_type.in_(EVENT_TYPES))
        .order_by(CaseEvent.sequence)
    )
    state = AgentState()
    for event_type, payload in rows:
        if event_type == PLAN:
            state.plans[int(payload["round"])] = tuple(AgentRole(r) for r in payload["roles"])
        elif event_type == FINDING:
            finding = Finding.model_validate(payload["finding"])
            state.findings[finding.role] = StoredFinding(
                finding, AgentTrace.model_validate(payload["trace"])
            )
        elif event_type == ROLE_FAILED:
            state.failures[AgentRole(payload["role"])] = str(payload["error"])
        elif event_type == RECONCILED:
            state.reconciliation = payload
    return state
