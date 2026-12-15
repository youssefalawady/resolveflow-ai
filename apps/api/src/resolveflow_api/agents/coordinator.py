"""The coordinator: the model picks who to consult, deterministic code sets the guardrails.

The model may only name roles. The code keeps the ones that are real candidates, drops
repeats and enforces the round limit. When the findings are in, ``reconcile`` applies fixed
rules. Agents can only make a case more cautious (hand it to a person); nothing here can
approve, refund, reserve stock or ship.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.case_reads import bind_case_tools
from resolveflow_api.agents.contracts import AgentRole, Finding
from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.agents.roles import COMMON_RULES, RoleSpec
from resolveflow_api.agents.tools import ReadTool

MAX_ROUNDS = 3
AGENT_CONFLICT = "AGENT_CONFLICT"
AGENT_FAILURE = "AGENT_FAILURE"

COORDINATOR = RoleSpec(
    AgentRole.COORDINATOR,
    COMMON_RULES
    + """\
Your role is COORDINATOR. You lead the investigation of one complaint. Each turn you see the
case, the findings so far and candidate_roles, the roles not consulted yet. Answer with
next_roles: the candidate roles to consult now, which run in parallel. Answer with an empty
list when the findings are enough. Consult a role when the findings show a gap or a conflict
that its records could settle. The reason is one short sentence.
""",
)

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CoordinatorStep(BaseModel):
    """The model's choice for one round. Untrusted until filtered."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    next_roles: Annotated[tuple[AgentRole, ...], Field(max_length=7)]
    reason: Reason


def filter_roles(step: CoordinatorStep, candidates: Sequence[AgentRole]) -> tuple[AgentRole, ...]:
    """Keep real candidates, without repeats, in the order the model gave them."""
    chosen: list[AgentRole] = []
    for role in step.next_roles:
        if role in candidates and role not in chosen:
            chosen.append(role)
    return tuple(chosen)


def summarise(finding: Finding) -> dict[str, object]:
    draft = finding.draft
    return {
        "role": finding.role.value,
        "summary": draft.summary,
        "missing_evidence": list(draft.missing_evidence),
        "conflicts": list(draft.conflicts),
        "recommended_remedy": draft.recommended_remedy.value if draft.recommended_remedy else None,
    }


async def choose_roles(
    session: AsyncSession,
    case_id: UUID,
    llm: StructuredLLM,
    findings: Sequence[Finding],
    candidates: Sequence[AgentRole],
) -> CoordinatorStep:
    tools = await bind_case_tools(session, case_id, AgentRole.COORDINATOR)
    case = await tools.call(ReadTool.CASE_READ.value)
    return await llm.generate(
        CoordinatorStep,
        instructions=COORDINATOR.instructions,
        input_text=json.dumps(
            {
                "case": case,
                "candidate_roles": [role.value for role in candidates],
                "findings": [summarise(finding) for finding in findings],
            },
            ensure_ascii=False,
        ),
    )


@dataclass(frozen=True)
class Reconciliation:
    escalate: bool
    reason: str | None
    notes: tuple[str, ...]


def reconcile(findings: Sequence[Finding], failures: Mapping[AgentRole, str]) -> Reconciliation:
    """Fixed rules. A failed role or a reported conflict sends the case to a person."""
    notes: list[str] = []
    for finding in findings:
        if finding.draft.missing_evidence:
            notes.append(f"missing_evidence:{finding.role.value}")
    if failures:
        notes.extend(f"role_failed:{role.value}" for role in failures)
        return Reconciliation(True, AGENT_FAILURE, tuple(notes))
    conflicting = [finding.role.value for finding in findings if finding.draft.conflicts]
    if conflicting:
        notes.extend(f"conflict:{role}" for role in conflicting)
        return Reconciliation(True, AGENT_CONFLICT, tuple(notes))
    return Reconciliation(False, None, tuple(notes))
