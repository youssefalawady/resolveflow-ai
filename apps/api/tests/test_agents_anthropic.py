"""The Anthropic adapter, driven by a fake client (no network, no key)."""

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2 as httpx
import pytest

from resolveflow_api.agents.contracts import FindingDraft
from resolveflow_api.agents.llm import (
    InvalidModelOutput,
    ModelError,
    ModelRefusal,
    StructuredLLM,
    TransientModelError,
)
from resolveflow_api.agents.llm.anthropic import AnthropicModel

REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def text(value: str) -> Any:
    return SimpleNamespace(type="text", text=value)


def reply(*blocks: Any, stop: str = "end_turn") -> Any:
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


class FakeClient:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def status_error(code: int) -> anthropic.APIStatusError:
    return anthropic.APIStatusError(
        "secret detail", response=httpx.Response(code, request=REQ), body=None
    )


GOOD = '{"summary": "ok", "missing_evidence": [], "conflicts": [], "recommended_remedy": null}'


async def test_a_valid_answer_is_returned_and_the_request_is_constrained() -> None:
    client = FakeClient(reply(text(GOOD)))
    llm = StructuredLLM(AnthropicModel(client), retry_delay_seconds=0)
    draft = await llm.generate(FindingDraft, instructions="role", input_text="case")
    assert draft.summary == "ok"
    call = client.calls[0]
    assert call["system"][0]["text"] == "role" and call["messages"] == [
        {"role": "user", "content": "case"}
    ]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in call and "thinking" not in call


@pytest.mark.parametrize("code", [408, 429, 500, 529])
async def test_busy_or_broken_provider_is_retryable(code: int) -> None:
    with pytest.raises(TransientModelError) as caught:
        await AnthropicModel(FakeClient(status_error(code))).complete(_request())
    assert "secret detail" not in str(caught.value)


@pytest.mark.parametrize("code", [400, 401, 403, 404])
async def test_a_rejected_request_is_not_retried(code: int) -> None:
    with pytest.raises(ModelError) as caught:
        await AnthropicModel(FakeClient(status_error(code))).complete(_request())
    assert not isinstance(caught.value, TransientModelError)


async def test_a_conversation_answers_without_thinking_first() -> None:
    client = FakeClient(reply(text(GOOD)))
    await AnthropicModel(client, think_first=False).complete(_request())
    assert client.calls[0]["thinking"] == {"type": "between_tools"}


async def test_network_failures_are_retryable() -> None:
    for error in (
        anthropic.APITimeoutError(request=REQ),
        anthropic.APIConnectionError(request=REQ),
    ):
        with pytest.raises(TransientModelError):
            await AnthropicModel(FakeClient(error)).complete(_request())


async def test_refusal_and_incomplete_answers_are_classified() -> None:
    with pytest.raises(ModelRefusal):
        await AnthropicModel(FakeClient(reply(stop="refusal"))).complete(_request())
    with pytest.raises(InvalidModelOutput):
        await AnthropicModel(FakeClient(reply(text("{"), stop="max_tokens"))).complete(_request())
    with pytest.raises(InvalidModelOutput):
        await AnthropicModel(FakeClient(reply())).complete(_request())


async def test_invalid_json_still_fails_our_own_validation() -> None:
    llm = StructuredLLM(AnthropicModel(FakeClient(reply(text('{"summary": 5}')))))
    with pytest.raises(InvalidModelOutput):
        await llm.generate(FindingDraft, instructions="r", input_text="c")


def test_bad_settings_are_rejected() -> None:
    with pytest.raises(ValueError):
        AnthropicModel(FakeClient(None), model=" ")
    with pytest.raises(ValueError):
        AnthropicModel(FakeClient(None), effort="turbo")
    with pytest.raises(ValueError):
        AnthropicModel(FakeClient(None), max_tokens=10)


def _request() -> Any:
    from resolveflow_api.agents.llm import ModelRequest

    return ModelRequest("i", "t", "FindingDraft", FindingDraft.model_json_schema())
