"""Synthetic customer-visible regressions, including cookie ownership."""

import pytest
from sqlalchemy import update

from resolveflow_api.agents.claims import Claims
from resolveflow_api.agents.intake import IntakeDraft, OrderContext, check_draft
from resolveflow_api.agents.llm import ModelError, StructuredLLM
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.models import Order
from resolveflow_api.seed import ScenarioIds
from tests.test_agents_dialog import INTAKE, turn
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_voice_intake import draft
from tests.test_workflow_agents import customer_ref, sessions

URL = "/complaints/conversation"
HEADER = "X-Demo-Customer-Ref"


@pytest.mark.parametrize(
    "correction",
    [
        "Correction: my order ID is 54321.",
        "قصدي ٥٤٣٢١",
        "54321",
        "تصحيح رقم الطلب ٥٤٣٢١",
        "قصدي order ID ۵۴۳۲۱",
    ],
)
def test_order_supersession(correction: str) -> None:
    claims = Claims()
    claims.observe("My name is Ahmed and my order ID is 12345.")
    assert claims.observe(correction)
    assert not claims.observe(correction)
    assert claims.order == "54321" and claims.superseded == ["12345"]
    old = OrderContext(order_number="ORD-12345", status="DELIVERED", lines=[])
    new = old.model_copy(update={"order_number": "ORD-54321"})
    stale = IntakeDraft.model_validate_json(draft(old.order_number, "damaged"))
    assert not check_draft(stale, [old], correction).fields.order_number
    assert check_draft(stale, [old, new], correction).fields.order_number == new.order_number
    empty = IntakeDraft.model_validate_json(draft(None, None))
    assert check_draft(empty, [old], correction).fields.order_number is None


@pytest.mark.parametrize(
    ("opening", "question", "name"),
    [
        ("My name is Ahmed and my order ID is 12345.", "What is my name and order ID?", "Ahmed"),
        ("أنا اسمي أحمد ورقم الأوردر بتاعي 12345.", "فاكر رقم الأوردر بتاعي؟", "أحمد"),
        ("أنا اسمي أحمد order ID ١٢٣٤٥", "What was my order ID?", "أحمد"),
    ],
)
async def test_recall(harness: Harness, opening: str, question: str, name: str) -> None:  # noqa: F811
    model = harness.agents_on({INTAKE: [draft(None, None)] * 2})
    async with client() as http:
        first = await turn(http, "QA", None, opening)
        second = await turn(http, "QA", first["state"], "المنتج اللي استلمته كان مكسور.")
        final = await turn(http, "QA", second["state"], question)
        assert name in final["say"] and "12345" in final["say"]
        assert "verification" in final["say"] or "نتحقق" in final["say"]
        assert final["state"]["verified_order"] is None
        assert len(model.requests_for(INTAKE)) == 2


async def test_correction_before_confirmation(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
) -> None:
    mine = scenarios["damaged_item"]
    ref = await customer_ref(harness.engine, mine)
    async with sessions(harness.engine).begin() as session:
        for item, number in [(mine, "12345"), (scenarios["missing_item"], "54321")]:
            await session.execute(
                update(Order)
                .where(Order.order_number == item.order_number)
                .values(order_number="ORD-" + number)
            )
    harness.agents_on({INTAKE: [draft("ORD-12345", "damaged")] * 6})
    async with client() as http:
        current = await turn(http, ref, None, "Order 12345 is damaged")
        assert current["state"]["stage"] == "confirm"
        for msg in ["قصدي ٥٤٣٢١", "yes", "Correction: order ID unknown", "yes"]:
            current = await turn(http, ref, current["state"], msg)
            assert current["case"] is None
            assert current["state"]["stage"] == "intake"
            assert current["state"]["verified_order"] is None
        valid = await turn(http, ref, current["state"], "order 12345")
        assert valid["case"] is None and valid["state"]["stage"] == "confirm"
        opened = await turn(http, ref, valid["state"], "yes")
        assert opened["state"]["confirmed_order"] == "ORD-12345" and opened["case"]


async def test_session_auth(harness: Harness) -> None:  # noqa: F811
    from uuid import uuid4

    async with client() as owner, client() as other:
        account = {"name": str(uuid4()), "password": "only-for-fixtures", "mobile": "01012345678"}
        signup = await owner.post("/demo/accounts", json=account)
        assert signup.status_code == 201 and "httponly" in signup.headers["set-cookie"].lower()
        ref = signup.json()["customer_ref"]
        headers = {HEADER: ref}
        start = await turn(owner, ref, None, "Please call me Ahmed. Order ID 12345")
        key = {"conversation_id": start["state"]["conversation_id"]}
        for route, body in [
            ("", {"text": "hi"}),
            ("", {"text": "yes", "state": start["state"]}),
            ("/resume", key),
            ("/forget", key),
        ]:
            result = await other.post(URL + route, json=body, headers=headers)
            assert result.status_code == 401
        other_account = {**account, "name": str(uuid4())}
        assert (await other.post("/demo/accounts", json=other_account)).status_code == 201
        assert (await other.post(URL + "/resume", json=key, headers=headers)).status_code == 401
        token = owner.cookies["resolveflow_session"]
        assert (await owner.post("/demo/logout")).status_code == 204
        owner.cookies.set("resolveflow_session", token)
        assert (await owner.post(URL + "/resume", json=key, headers=headers)).status_code == 401
        owner.cookies.clear()
        login = {"name": account["name"], "password": account["password"]}
        assert (await owner.post("/demo/login", json=login)).status_code == 200
        resumed = await owner.post(
            URL + "/resume", json={**key, "transcript": True}, headers=headers
        )
        assert resumed.json()["transcript"] == start["state"]["history"]


async def test_model_input_ceiling() -> None:
    model = ScriptedModel({})
    with pytest.raises(ModelError, match="budget"):
        await StructuredLLM(model).generate(Claims, instructions="test", input_text="س" * 35000)
    assert not model.requests
