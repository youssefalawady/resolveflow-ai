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

    client = make_client(timeout_seconds=90.0)
    provider = AnthropicModel(client, model=settings.agents_model)
    llm = StructuredLLM(provider, timeout_seconds=120.0, max_attempts=2)
    # Somebody is waiting on the line: no thinking first, unlike the review of a case.
    quick = AnthropicModel(client, model=settings.agents_model, effort="low", think_first=False)
    talk = StructuredLLM(quick, timeout_seconds=30.0, max_attempts=2)
    return AgentWorkflow(sessions, llm, talk=talk)
