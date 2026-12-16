"""Build the agent workflow from settings. Returns nothing when agents are off."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.config import Settings
from resolveflow_api.workflow.agent_graph import AgentWorkflow


def build_agent_workflow(
    settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> AgentWorkflow | None:
    if settings.agents_provider == "off":
        return None
    # Imported here so the SDK is only touched when agents are switched on.
    from resolveflow_api.agents.llm.anthropic import AnthropicModel, make_client

    provider = AnthropicModel(make_client(timeout_seconds=90.0), model=settings.agents_model)
    llm = StructuredLLM(provider, timeout_seconds=120.0, max_attempts=2)
    return AgentWorkflow(sessions, llm)
