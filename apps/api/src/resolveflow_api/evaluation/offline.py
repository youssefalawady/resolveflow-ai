"""Deterministic model stand-in shared by both evaluation arms."""

import json

from resolveflow_api.agents.contracts import AgentRole, FindingDraft
from resolveflow_api.agents.coordinator import CoordinatorStep
from resolveflow_api.agents.llm import ModelRequest
from resolveflow_api.agents.loop import AgentStep
from resolveflow_api.agents.tools import ReadTool

MODEL_ID = "offline-rule-double-v1"


class OfflineModel:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, request: ModelRequest) -> str:
        self.calls += 1
        payload = json.loads(request.input_text)
        if request.schema_name == "CoordinatorStep":
            candidates = payload["candidate_roles"]
            case_data = payload["case"]
            case = case_data["case"]
            issue = case_data["issue"] or {}
            if payload["findings"] or case.get("state") == "ESCALATED":
                roles: tuple[AgentRole, ...] = ()
            else:
                wanted = [AgentRole.ORDER_INVESTIGATOR, AgentRole.POLICY_CHECKER]
                if issue.get("issue_type") in {"damaged", "missing_item", "undelivered"}:
                    wanted.append(AgentRole.WAREHOUSE)
                roles = tuple(role for role in wanted if role in candidates)
            return CoordinatorStep(
                next_roles=roles, reason="Offline role selection."
            ).model_dump_json()

        draft = FindingDraft(
            summary="The offline double reviewed its case-bound records.",
            missing_evidence=(),
            conflicts=(),
            recommended_remedy=None,
        )
        if request.schema_name == "FindingDraft":
            return draft.model_dump_json()
        if request.schema_name != "AgentStep":
            raise ValueError("Unexpected evaluation model contract.")
        tools = payload["available_tools"]
        if tools and not payload["observations"]:
            preferred = ReadTool.DELIVERY_READ if ReadTool.DELIVERY_READ in tools else tools[0]
            return AgentStep(
                action="call_tool", tool=ReadTool(preferred), draft=None
            ).model_dump_json()
        return AgentStep(action="finish", tool=None, draft=draft).model_dump_json()
