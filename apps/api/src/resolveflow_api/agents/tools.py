"""Authorize read tools and bind their inputs to trusted case context."""

from collections.abc import Awaitable, Callable, Mapping
from enum import StrEnum
from types import MappingProxyType

from pydantic import JsonValue

from resolveflow_api.agents.contracts import AgentRole


class ReadTool(StrEnum):
    CASE_READ = "case.read"
    EVIDENCE_READ = "evidence.read"
    ORDER_READ = "orders.read"
    DELIVERY_READ = "delivery.read"
    INVENTORY_READ = "warehouse.inventory.read"
    PAYMENT_READ = "finance.payment.read"
    POLICY_DECISION_READ = "policy.decision.read"


_ROLE_TOOLS: Mapping[AgentRole, frozenset[ReadTool]] = MappingProxyType(
    {
        AgentRole.INTAKE: frozenset(),
        AgentRole.COORDINATOR: frozenset({ReadTool.CASE_READ, ReadTool.EVIDENCE_READ}),
        AgentRole.ORDER_INVESTIGATOR: frozenset({ReadTool.ORDER_READ, ReadTool.DELIVERY_READ}),
        AgentRole.WAREHOUSE: frozenset({ReadTool.INVENTORY_READ}),
        AgentRole.FINANCE: frozenset({ReadTool.PAYMENT_READ}),
        AgentRole.POLICY_CHECKER: frozenset({ReadTool.POLICY_DECISION_READ}),
        AgentRole.ESCALATION: frozenset({ReadTool.CASE_READ, ReadTool.EVIDENCE_READ}),
    }
)
ReadHandler = Callable[[], Awaitable[JsonValue]]


class ToolDeniedError(PermissionError):
    """The tool is outside this role's scope."""


def allowed_tools(role: AgentRole) -> frozenset[ReadTool]:
    return _ROLE_TOOLS[role]


class RoleTools:
    """A coordinator creates one instance per role and case with scoped read handlers."""

    def __init__(self, role: AgentRole, handlers: Mapping[ReadTool, ReadHandler]) -> None:
        permitted = allowed_tools(role)
        self._handlers = {tool: handler for tool, handler in handlers.items() if tool in permitted}

    @property
    def available(self) -> tuple[ReadTool, ...]:
        return tuple(sorted(self._handlers))

    async def call(self, name: str) -> JsonValue:
        try:
            tool = ReadTool(name)
        except ValueError:
            raise ToolDeniedError("Tool is outside the agent's scope.") from None
        if tool not in self._handlers:
            raise ToolDeniedError("Tool is outside the agent's scope.")
        return await self._handlers[tool]()
