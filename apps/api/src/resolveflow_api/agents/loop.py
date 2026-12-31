"""A role agent that chooses its own read tools, within hard limits.

Each turn the model answers with one ``AgentStep``: either ``call_tool`` (one tool name) or
``finish`` (a ``FindingDraft``). The code decides what is allowed:

* only tools in the role's own scope run; any other name is refused and the model is told;
* the loop has a fixed step budget, and running out raises ``AgentStepLimit``;
* a role with tools may not finish before it has read something;
* the application, not the model, stamps the finding's role, case and evidence IDs.

The agent can only read. It has no tool that changes a record.
"""

import json
import time
from dataclasses import dataclass
from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from resolveflow_api.agents.case_reads import bind_case_tools, case_brief
from resolveflow_api.agents.contracts import AgentRole, Finding, FindingDraft
from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.agents.roles import RoleSpec, collect_evidence_ids, run_role_with_reads
from resolveflow_api.agents.tools import ReadTool, ToolDeniedError

DEFAULT_MAX_STEPS = 4

LOOP_RULES = """\
Each turn, answer with one JSON step.
- To read data, answer action "call_tool" and name one tool from available_tools.
- When you can answer, answer action "finish" and give the finding in "draft".
- You may read each tool once. You have steps_left turns, so finish early.
- Read at least one tool before you finish. Never name a tool that is not in available_tools.
"""


class AgentStepLimit(RuntimeError):
    """The agent used its step budget without finishing."""


class AgentStep(BaseModel):
    """One model turn. Untrusted until validated here."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal["call_tool", "finish"]
    tool: ReadTool | None
    draft: FindingDraft | None

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        if self.action == "call_tool" and (self.tool is None or self.draft is not None):
            raise ValueError("call_tool needs a tool and no draft.")
        if self.action == "finish" and (self.draft is None or self.tool is not None):
            raise ValueError("finish needs a draft and no tool.")
        return self


class ToolCallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool: str
    outcome: Literal["ok", "not_permitted", "already_read", "finished_too_early"]


class AgentTrace(BaseModel):
    """What happened inside one agent run. Holds no customer data."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    role: AgentRole
    steps: int
    latency_ms: int
    tool_calls: tuple[ToolCallRecord, ...]


@dataclass(frozen=True)
class AgentRun:
    finding: Finding
    trace: AgentTrace


async def run_agent(
    session: AsyncSession,
    case_id: UUID,
    spec: RoleSpec,
    llm: StructuredLLM,
    *,
    max_steps: int = DEFAULT_MAX_STEPS,
    prior: tuple[Finding, ...] = (),
) -> AgentRun:
    if max_steps < 1:
        raise ValueError("max_steps must be at least 1.")
    started = time.perf_counter()
    tools = await bind_case_tools(session, case_id, spec.role)
    brief = await case_brief(session, case_id)
    if prior:
        # Cross-department handoffs carry flags only, never another role's raw observations.
        brief["prior_findings"] = [
            {
                "role": f.role.value,
                "conflict": bool(f.draft.conflicts),
                "missing_evidence": bool(f.draft.missing_evidence),
                "recommendation": f.draft.recommended_remedy,
            }
            for f in prior
        ]
    available = [tool.value for tool in tools.available]
    observations: list[dict[str, JsonValue]] = []
    records: list[ToolCallRecord] = []
    data: dict[str, JsonValue] = {}

    for step_number in range(1, max_steps + 1):
        step = await llm.generate(
            AgentStep,
            instructions=spec.instructions + LOOP_RULES,
            input_text=json.dumps(
                {
                    "case_id": str(case_id),
                    "case_brief": brief,
                    "available_tools": available,
                    "steps_left": max_steps - step_number + 1,
                    "observations": observations,
                },
                ensure_ascii=False,
            ),
        )
        if step.action == "finish" and step.draft is not None:
            if available and not data:
                records.append(ToolCallRecord(tool="finish", outcome="finished_too_early"))
                observations.append({"error": "Read at least one tool before you finish."})
                continue
            finding = Finding(
                finding_id=uuid4(),
                case_id=case_id,
                role=spec.role,
                evidence_ids=collect_evidence_ids(data),
                draft=step.draft,
            )
            trace = AgentTrace(
                role=spec.role,
                steps=step_number,
                latency_ms=round((time.perf_counter() - started) * 1000),
                tool_calls=tuple(records),
            )
            return AgentRun(finding, trace)

        assert step.tool is not None  # guaranteed by AgentStep.check_shape
        name = step.tool.value
        if name in data:
            records.append(ToolCallRecord(tool=name, outcome="already_read"))
            observations.append({"tool": name, "error": "You already read this tool."})
            continue
        try:
            data[name] = await tools.call(name)
        except ToolDeniedError:
            records.append(ToolCallRecord(tool=name, outcome="not_permitted"))
            observations.append({"tool": name, "error": "This tool is not permitted for you."})
            continue
        records.append(ToolCallRecord(tool=name, outcome="ok"))
        observations.append({"tool": name, "result": data[name]})

    raise AgentStepLimit(f"{spec.role.value} did not finish in {max_steps} steps.")


async def run_fixed_agent(
    session: AsyncSession, case_id: UUID, spec: RoleSpec, llm: StructuredLLM
) -> AgentRun:
    """Read the same case-bound tools in their declared order before one model call."""
    started = time.perf_counter()
    finding, reads = await run_role_with_reads(session, case_id, spec, llm)
    return AgentRun(
        finding,
        AgentTrace(
            role=spec.role,
            steps=1,
            latency_ms=round((time.perf_counter() - started) * 1000),
            tool_calls=tuple(ToolCallRecord(tool=name, outcome="ok") for name in reads),
        ),
    )
