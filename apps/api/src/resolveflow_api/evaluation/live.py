"""Opt-in hosted-model provider for the evaluation. Costs real money; never used by default."""

from resolveflow_api.agents.llm import ModelProvider, ModelRequest, StructuredLLM
from resolveflow_api.agents.llm.anthropic import AnthropicModel, make_client


class CountingProvider:
    """Wraps a provider and counts its calls, like the offline double does."""

    def __init__(self, inner: ModelProvider) -> None:
        self._inner = inner
        self.calls = 0

    async def complete(self, request: ModelRequest) -> str:
        self.calls += 1
        return await self._inner.complete(request)


def live_provider(model: str) -> CountingProvider:
    """A Claude provider. Credentials come from ANTHROPIC_API_KEY or `ant auth login`."""
    return CountingProvider(AnthropicModel(make_client(timeout_seconds=90.0), model=model))


def live_llm(provider: CountingProvider) -> StructuredLLM:
    return StructuredLLM(provider, timeout_seconds=120.0, max_attempts=2)
