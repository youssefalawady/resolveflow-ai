import asyncio
import json
from uuid import uuid4

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from resolveflow_api.agents.contracts import AgentRole, Finding, FindingDraft
from resolveflow_api.agents.llm import (
    InvalidModelOutput,
    ModelError,
    ModelRefusal,
    ModelRequest,
    ModelUnavailable,
    StructuredLLM,
    TransientModelError,
)
from resolveflow_api.agents.llm.fake import FakeModel
from resolveflow_api.agents.llm.openai import OpenAIModel
from resolveflow_api.agents.tools import ReadTool, RoleTools, ToolDeniedError, allowed_tools
from resolveflow_api.policies.evaluator import Remedy

FINDING = json.dumps(
    {
        "summary": "السماعة وصلت مكسورة",
        "missing_evidence": ["delivery record"],
        "conflicts": [],
        "recommended_remedy": "replacement",
    }
)


async def test_fake_validates_bilingual_output_and_keeps_provenance_in_app() -> None:
    fake = FakeModel([FINDING])
    draft = await StructuredLLM(fake).generate(
        FindingDraft, instructions="Summarize", input_text="السماعة وصلت broken"
    )
    assert draft.recommended_remedy == Remedy.REPLACEMENT
    assert fake.requests[0].input_text == "السماعة وصلت broken"
    evidence_id = uuid4()
    finding = Finding(
        finding_id=uuid4(),
        case_id=uuid4(),
        role=AgentRole.WAREHOUSE,
        evidence_ids=(evidence_id,),
        draft=draft,
    )
    assert Finding.model_validate_json(finding.model_dump_json()) == finding
    with pytest.raises(ValidationError):
        Finding.model_validate({**finding.model_dump(), "schema_version": 2})


@pytest.mark.parametrize(
    "overrides",
    [{"approved": True}, {"evidence_ids": []}, {"missing_evidence": [5]}, {"summary": " "}],
)
async def test_bad_model_output_fails_without_retry(overrides: dict[str, object]) -> None:
    fake = FakeModel([json.dumps({**json.loads(FINDING), **overrides}), FINDING])
    with pytest.raises(InvalidModelOutput):
        await StructuredLLM(fake).generate(FindingDraft, instructions="", input_text="")
    assert len(fake.requests) == 1


async def test_transient_errors_retry_and_stop_at_budget() -> None:
    fake = FakeModel([TransientModelError(), FINDING])
    llm = StructuredLLM(fake, max_attempts=2, retry_delay_seconds=0)
    await llm.generate(FindingDraft, instructions="", input_text="")
    assert len(fake.requests) == 2
    exhausted = FakeModel([TransientModelError(), TransientModelError(), FINDING])
    llm = StructuredLLM(exhausted, max_attempts=2, retry_delay_seconds=0)
    with pytest.raises(ModelUnavailable):
        await llm.generate(FindingDraft, instructions="", input_text="")
    assert len(exhausted.requests) == 2


async def test_timeout_cancels_each_attempt() -> None:
    class HangingModel:
        cancelled = 0

        async def complete(self, request: ModelRequest) -> str:
            try:
                await asyncio.Event().wait()
            finally:
                self.cancelled += 1
            return FINDING

    provider = HangingModel()
    llm = StructuredLLM(provider, timeout_seconds=0.01, max_attempts=2, retry_delay_seconds=0)
    with pytest.raises(ModelUnavailable):
        await llm.generate(FindingDraft, instructions="", input_text="")
    assert provider.cancelled == 2


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (AgentRole.INTAKE, set()),
        (AgentRole.COORDINATOR, {ReadTool.CASE_READ, ReadTool.EVIDENCE_READ}),
        (AgentRole.ORDER_INVESTIGATOR, {ReadTool.ORDER_READ, ReadTool.DELIVERY_READ}),
        (AgentRole.WAREHOUSE, {ReadTool.INVENTORY_READ}),
        (AgentRole.FINANCE, {ReadTool.PAYMENT_READ}),
        (AgentRole.POLICY_CHECKER, {ReadTool.POLICY_DECISION_READ}),
        (AgentRole.ESCALATION, {ReadTool.CASE_READ, ReadTool.EVIDENCE_READ}),
    ],
)
async def test_role_tools_enforce_scope(role: AgentRole, expected: set[ReadTool]) -> None:
    calls = 0

    async def read() -> str:
        nonlocal calls
        calls += 1
        return "scoped result"

    assert allowed_tools(role) == expected
    tools = RoleTools(role, {tool: read for tool in ReadTool})
    assert set(tools.available) == expected
    for tool in ReadTool:
        if tool in expected:
            assert await tools.call(tool) == "scoped result"
        else:
            with pytest.raises(ToolDeniedError):
                await tools.call(tool)
    for mutation in ("finance.refund.create", "warehouse.stock.reserve", "case.advance"):
        with pytest.raises(ToolDeniedError):
            await tools.call(mutation)
    assert calls == len(expected)


async def test_unbound_read_is_unavailable() -> None:
    tools = RoleTools(AgentRole.FINANCE, {})
    assert tools.available == ()
    with pytest.raises(ToolDeniedError):
        await tools.call(ReadTool.PAYMENT_READ)


async def test_openai_transport_passes_schema_and_retries_rate_limit() -> None:
    calls = 0

    def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert body["store"] is False
        assert body["response_format"]["json_schema"] == {
            "name": "FindingDraft",
            "strict": True,
            "schema": FindingDraft.model_json_schema(),
        }
        assert "tools" not in body
        if calls == 1:
            return httpx2.Response(429)
        return httpx2.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": FINDING}}]}
        )

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
        provider = OpenAIModel(client, api_key=SecretStr("test-key"), model="test-model")
        result = await StructuredLLM(provider, retry_delay_seconds=0).generate(
            FindingDraft, instructions="Summarize", input_text="Damaged item"
        )
    assert result.recommended_remedy == Remedy.REPLACEMENT
    assert calls == 2


@pytest.mark.parametrize(
    ("status", "finish", "message", "error"),
    [
        (401, "stop", {}, ModelError),
        (200, "stop", {"refusal": "declined"}, ModelRefusal),
        (200, "length", {"content": FINDING}, InvalidModelOutput),
    ],
)
async def test_openai_transport_classifies_permanent_failures(
    status: int, finish: str, message: dict[str, str], error: type[ModelError]
) -> None:
    calls = 0

    def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(
            status, json={"choices": [{"finish_reason": finish, "message": message}]}
        )

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
        provider = OpenAIModel(client, api_key=SecretStr("test-key"), model="test-model")
        with pytest.raises(error):
            await StructuredLLM(provider).generate(FindingDraft, instructions="", input_text="")
    assert calls == 1
