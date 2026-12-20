"""Web calls: the assistant greets, checks who is calling, then handles the complaint as them."""

import json
from typing import Any

import pytest_asyncio

from resolveflow_api.agents import caller
from resolveflow_api.seed import ScenarioIds
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_voice_intake import draft

CALLER = "You take the caller's name and order number"
NAME = "You compare two spellings of a person's name"
WRITER = "You write the next spoken reply"
INTAKE = "You help a customer open a complaint"


@pytest_asyncio.fixture
async def phone(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],  # the shop sells the seeded stock
) -> Harness:
    return harness


def details(name: str | None, order: str | None, problem: str | None = None) -> str:
    return json.dumps({"name": name, "order_number": order, "problem": problem})


async def shop_order(http: Any, name: str, scenario: str = "damaged") -> tuple[str, str]:
    made = await http.post("/demo/customers", json={"name": name})
    assert made.status_code == 201, made.text
    ref = made.json()["customer_ref"]
    order = await http.post(
        "/demo/orders",
        json={"items": [{"sku": "SKU-SPEAKER", "quantity": 1}], "scenario": scenario},
        headers={"X-Demo-Customer-Ref": ref},
    )
    assert order.status_code == 201, order.text
    return ref, order.json()["order_number"]


async def say(http: Any, state: dict[str, Any], text: str, status: int = 200) -> dict[str, Any]:
    response = await http.post("/calls/turn", json={"state": state, "text": text})
    assert response.status_code == status, response.text
    return dict(response.json())


def test_order_numbers_and_tokens() -> None:
    assert caller.order_number("الأوردر ORD-٢٦٥٨٠") == "ORD-26580"
    assert caller.order_number("رقم 26 580") == "ORD-26580"
    assert caller.order_number("رقم 12") is None
    key = b"k" * 32
    token = caller.sign("WEB-ABC", key)
    assert caller.verify(token, key) == "WEB-ABC"
    assert caller.verify(token, b"x" * 32) is None
    assert caller.verify("WEB-OTHER." + token.split(".")[1], key) is None
    assert caller.plainly_same("أنا Mona", "Mona Adel")
    assert not caller.plainly_same("منى", "Mona")


async def test_the_assistant_answers_checks_the_caller_and_takes_the_complaint(
    phone: Harness,
) -> None:
    harness = phone  # noqa: F811
    model = harness.agents_on({})
    async with client() as http:
        ref, number = await shop_order(http, "Mona")
        digits = number.removeprefix("ORD-")
        model = harness.agents_on(
            {
                CALLER: [details("منى", None), details(None, digits)],
                NAME: [json.dumps({"same": True})],
                INTAKE: [draft(number, "damaged")],
            }
        )
        started = await http.post("/calls/start")
        assert started.status_code == 200
        call = started.json()
        assert "مصطفى" in call["say"] and call["state"]["stage"] == "identify"

        named = await say(http, call["state"], "أنا منى")
        assert named["say"] == "أهلاً يا منى. قولّي، إيه المشكلة اللي عندك؟"
        assert named["state"]["stage"] == "identify" and named["state"]["caller"] is None

        # The order number and the problem come together, as they would to a person.
        complaint = await say(http, named["state"], f"السماعة وصلت مكسورة، رقم الأوردر {digits}")
        assert caller.verify(complaint["state"]["caller"], caller.PROCESS_KEY) == ref
        assert complaint["state"]["stage"] == "confirm"
        assert number in complaint["say"]
    intake = json.loads(model.requests_for(INTAKE)[0].input_text)
    assert number in intake["customer_text"]
    assert "مكسورة" in intake["customer_text"]  # the problem told while identifying
    assert [o["order_number"] for o in intake["orders"]] == [number]  # Mona's orders only


async def test_wrong_details_get_the_same_answer_and_three_tries(
    phone: Harness,
) -> None:
    harness = phone  # noqa: F811
    harness.agents_on({})
    async with client() as http:
        _, number = await shop_order(http, "Mona")
        model = harness.agents_on(
            {
                CALLER: [
                    details("Ali", number),
                    details("Mona", "ORD-99999999"),
                    details("x", "1"),
                ],
                NAME: [json.dumps({"same": False})],
            }
        )
        state = (await http.post("/calls/start")).json()["state"]
        wrong_name = await say(http, state, f"I'm Ali, order {number}")
        unknown = await say(http, wrong_name["state"], "Mona, order 99999999")
        assert wrong_name["say"] == unknown["say"]  # no hint which orders exist
        assert wrong_name["state"]["caller"] is None and wrong_name["state"]["tries"] == 1
        last = await say(http, unknown["state"], "name x order 1111")
        assert last["state"]["stage"] == "done" and last["state"]["caller"] is None
    assert len(model.requests_for(NAME)) == 1  # an unknown order is never compared


async def test_missing_details_are_asked_for_one_at_a_time(
    phone: Harness,
) -> None:
    harness = phone  # noqa: F811
    harness.agents_on({CALLER: [details("Mona", None), details(None, None, "السماعة بايظة")]})
    # (the second answer tells the problem but no order number)
    async with client() as http:
        state = (await http.post("/calls/start")).json()["state"]
        name_only = await say(http, state, "أنا منى")
        assert name_only["say"] == "أهلاً يا Mona. قولّي، إيه المشكلة اللي عندك؟"
        assert name_only["state"]["caller_name"] == "Mona"
        problem = await say(http, name_only["state"], "السماعة بايظة")
        assert problem["say"] == "تمام، ورقم الأوردر كام عشان أشوفه؟"  # the name is kept
        assert problem["state"]["said"] == ["أنا منى", "السماعة بايظة"]


async def test_a_told_problem_is_acknowledged_before_the_order_number_is_asked(
    phone: Harness,
) -> None:
    harness = phone  # noqa: F811
    heard = "طلب 5 Desk lamp ووصله 4 بس"
    model = harness.agents_on(
        {
            CALLER: [details("محمد", None), details(None, None), details(None, None, heard)],
            WRITER: [
                json.dumps({"say": "أهلاً يا محمد، إيه المشكلة؟"}),
                json.dumps({"say": "معلش مش سامعك كويس، إيه المشكلة؟"}),
                json.dumps({"say": "آسف إن وصلك 4 من 5. رقم الأوردر كام؟"}),
            ],
        }
    )
    async with client() as http:
        state = (await http.post("/calls/start")).json()["state"]
        named = await say(http, state, "اسم محمد")
        unclear = await say(http, named["state"], "قبل تكون")
        told = await say(http, unclear["state"], "طلبت خمسة ديس كلام جال أربعة")
    assert told["say"] == "آسف إن وصلك 4 من 5. رقم الأوردر كام؟"
    assert told["state"]["caller_problem"] == heard
    written = [json.loads(request.input_text) for request in model.requests_for(WRITER)]
    assert "إيه المشكلة" in written[1]["required_message"]  # not understood: asked again
    assert "رقم الأوردر" in written[2]["required_message"]
    assert written[2]["facts"]["heard"] == {"name": "محمد", "problem": heard, "order": None}
    read = json.loads(model.requests_for(CALLER)[2].input_text)
    assert read["store_products"]  # product names help with misheard words


async def test_a_call_cannot_skip_or_forge_the_check(
    phone: Harness,
) -> None:
    harness = phone  # noqa: F811
    harness.agents_on({})
    async with client() as http:
        ref, _ = await shop_order(http, "Mona")
        forged = {"stage": "intake", "caller": f"{ref}.{'0' * 32}"}
        await say(http, forged, "الأوردر بايظ", status=403)
        await say(http, {"stage": "intake"}, "الأوردر بايظ", status=403)
        response = await http.post(
            "/complaints/conversation",
            json={"state": {"stage": "identify"}, "text": "hi"},
            headers={"X-Demo-Customer-Ref": ref},
        )
        assert response.status_code == 422


async def test_an_escalated_call_stays_open_for_staff(phone: Harness) -> None:
    async with client() as http:
        _, number = await shop_order(http, "Mona", "delivered")  # no evidence of any damage
        digits = number.removeprefix("ORD-")
        phone.agents_on(
            {
                CALLER: [details("Mona", digits, "السماعة مكسورة")],
                INTAKE: [draft(number, "damaged")],
            }
        )
        call = (await http.post("/calls/start")).json()
        asked = await say(http, call["state"], f"أنا Mona والسماعة مكسورة في أوردر {digits}")
        assert asked["state"]["stage"] == "confirm"
        opened = await say(http, asked["state"], "أيوه")
        assert opened["case"]["state"] == "ESCALATED"
        assert "خليك معايا على الخط" in opened["say"]

        # The caller's signed token, not a customer header, opens the desk for this call.
        url = f"/desk/cases/{opened['case']['case_id']}"
        token = {"X-Caller-Token": opened["state"]["caller"]}
        sent = await http.post(f"{url}/messages", json={"text": "أنا معاك"}, headers=token)
        assert sent.status_code == 201, sent.text
        assert [m["text"] for m in sent.json()["messages"]] == ["أنا معاك"]
