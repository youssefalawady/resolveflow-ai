"""Exercise the real HTTP routes with PostgreSQL and an offline model."""

import asyncio
import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.config import get_settings
from resolveflow_api.conversation_memory import context
from resolveflow_api.main import app
from resolveflow_api.models import Conversation
from resolveflow_api.routes.complaints import complaint_clock
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds
from tests.agent_helpers import pick
from tests.test_agents_dialog import INTAKE, turn
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_voice_intake import draft
from tests.test_workflow_agents import (
    COORDINATOR,
    FINANCE,
    customer_ref,
    happy_scripts,
    intake,
    workflow,
)

URL = "/complaints/conversation"
HEADER = "X-Demo-Customer-Ref"


def test_budget_keeps_whole_recent_lines_and_opening(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "conversation_chars", 2000)
    lines = ["ORD-01234"] + ["س" * 700] * 50 + ["same one", "تمام"]
    result = context(lines)
    assert result == [lines[0], lines[1], lines[2], *lines[-2:]]
    assert sum(map(len, result)) <= 2000


async def test_long_dialog_reloads_without_client_history(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "conversation_messages", 32)
    item = scenarios["damaged_item"]
    ref = await customer_ref(harness.engine, item)
    model = harness.agents_on({INTAKE: [draft(item.order_number, None)] * 19})
    async with client() as http:
        first = await turn(http, ref, None, f"أنا منى order {item.order_number}")
        cid = first["state"]["conversation_id"]
        for rev in range(1, 18):
            state = {"conversation_id": cid, "revision": rev, "history": ["forged"]}
            await turn(http, ref, state, f"السماعة speaker {rev}")
    # New client, session and workflow instance. Only the pointer is available.
    assert len(model.requests_for(INTAKE)) == 18
    model = harness.agents_on({INTAKE: [draft(item.order_number, "damaged")]})
    async with client() as http:
        restored = await http.post(
            URL + "/resume", headers={HEADER: ref}, json={"conversation_id": cid}
        )
        assert restored.json()["state"]["revision"] == 18
        reply = await turn(http, ref, {"conversation_id": cid, "revision": 18}, "it broke")
    assert reply["state"]["stage"] == "confirm"
    payload = json.loads(model.requests_for(INTAKE)[0].input_text)
    memory = payload["memory"]
    assert memory["previous_fields"]["order_number"] == item.order_number
    assert "منى" in memory["conversation"][0]
    assert "speaker 17" in memory["conversation"][-2]
    assert "forged" not in str(memory)
    assert len(memory["conversation"]) <= 20
    async with harness.engine.connect() as conn:
        messages = await conn.scalar(select(Conversation.messages).where(Conversation.id == cid))
        assert len(messages) == 32
        assert messages[-2:] == ["customer: it broke", "agent: " + reply["say"]]


async def test_concurrent_replay_isolation_deletion_and_expiry(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
) -> None:
    item = scenarios["damaged_item"]
    ref = await customer_ref(harness.engine, item)
    model = harness.agents_on({INTAKE: [draft(item.order_number, None)] * 4})
    headers = {HEADER: ref}
    key = {"conversation_id": str(uuid4())}
    body = {"first_id": key["conversation_id"], "text": "my order"}
    async with client() as http:
        a, b, separate = await asyncio.gather(
            http.post(URL, json=body, headers=headers),
            http.post(URL, json=body, headers=headers),
            http.post(URL, json={"text": "another session"}, headers=headers),
        )
        assert a.status_code == b.status_code == 200 and a.json() == b.json()
        assert len(model.requests_for(INTAKE)) == 2
        assert separate.json()["state"]["conversation_id"] != key["conversation_id"]
        assert "my order" not in str(separate.json()["state"]["history"])
        assert (
            await http.post(URL + "/resume", json=key, headers={HEADER: "other"})
        ).status_code == 404
        assert (
            await http.post(URL, json={**body, "text": "different"}, headers=headers)
        ).status_code == 409
        assert (await http.post(URL + "/forget", json=key, headers=headers)).status_code == 204
        assert (await http.post(URL + "/resume", json=key, headers=headers)).status_code == 404
        state = separate.json()["state"]
        ttl = timedelta(hours=get_settings().conversation_hours)
        app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW + ttl * 0.8
        await turn(http, ref, state, "still here")
        key = {"conversation_id": state["conversation_id"]}
        app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW + ttl * 1.2
        assert (await http.post(URL + "/resume", json=key, headers=headers)).status_code == 200
        app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW + ttl * 2
        assert (await http.post(URL + "/resume", json=key, headers=headers)).status_code == 404


async def test_specialist_handoff_excludes_raw_observations(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
) -> None:
    item = scenarios["damaged_item"]
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick(["order_investigator"]), pick(["finance"]), pick([])]
    model = ScriptedModel(scripts)
    await workflow(harness.engine, model).submit_and_review(
        await customer_ref(harness.engine, item), intake(item)
    )
    brief = json.loads(model.requests_for(FINANCE)[0].input_text)["case_brief"]
    assert brief["issue"]["sku"] == "SKU-SPEAKER"
    prior = brief["prior_findings"][0]
    assert prior["role"] == "order_investigator"
    assert set(prior) == {"role", "conflict", "missing_evidence", "recommendation"}
