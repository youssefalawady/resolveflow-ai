"""Web calls: the assistant greets, checks who is calling, then handles the complaint as them."""

import json
import re
from typing import Any

import pytest_asyncio

from resolveflow_api.agents import caller
from resolveflow_api.main import app
from resolveflow_api.routes.complaints import complaint_session
from resolveflow_api.routes.staff import staff_session
from resolveflow_api.seed import ScenarioIds
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_voice_intake import draft

CALLER = "You take the caller's name and order number"
NAME = "You compare two spellings of a person's name"
WRITER = "You write the next spoken reply"
INTAKE = "You help a customer open a complaint"
OWNER = "A store checks that a caller owns an order"


@pytest_asyncio.fixture
async def phone(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],  # the shop sells the seeded stock
) -> Harness:
    # The staff queue has its own session; it must read the test database too.
    app.dependency_overrides[staff_session] = app.dependency_overrides[complaint_session]
    return harness


def details(name: str | None, order: str | None, problem: str | None = None) -> str:
    return json.dumps({"name": name, "order_number": order, "problem": problem})


def bought(*items: tuple[str, int | None]) -> str:
    listed = [{"product": product, "quantity": quantity} for product, quantity in items]
    return answered(items=listed)


def paid(pounds: float | None) -> str:
    return answered(paid=pounds)


def answered(**said: Any) -> str:
    nothing = {"items": [], "paid": None, "mobile_digits": None}
    return json.dumps({**nothing, **said})


SPEAKER = "Bluetooth speaker"
OWNS = [bought((SPEAKER, None)), paid(1500)]  # right for every order shop_order makes


async def prove(http: Any, state: dict[str, Any], account: str | None = None) -> dict[str, Any]:
    """Answer both ownership questions."""
    items = await say(http, state, "سماعة بلوتوث واحدة", account=account)
    assert items["state"]["stage"] == "verify" and items["state"]["caller"] is None
    assert "دفعت" in items["say"] or "paid" in items["say"]
    return await say(http, items["state"], "ألف وخمسمية", account=account)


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


def test_the_fixed_sentences_speak_to_a_woman_when_her_voice_is_heard() -> None:
    text = "قولّي، ممكن تقولّي الرقم؟ قول «أيوه». راجعنا الأوردر، خليك معايا."
    assert caller.addressed(text, "female") == (
        "قوليلي، ممكن تقوليلي الرقم؟ قولي «أيوه». راجعنا الأوردر، خليكي معايا."
    )
    assert caller.addressed(text, "male") == caller.addressed(text, None) == text
    for_her = "قوليلي، دفعتي كام في اللي طلبتيها؟"
    assert caller.addressed(for_her, "male") == "قولّي، دفعت كام في اللي طلبتها؟"


def test_plain_digits_are_read_without_the_model() -> None:
    assert caller.digits_said("خمسة، ستة، سبعة، ثمانية.") == "5678"
    assert caller.digits_said("٥٦ واتنين وصفر") == "5620"
    assert caller.digits_said("واحد وعشرين واحد وثلاثين") is None  # 21 31: for the model
    assert caller.digits_said("مش فاكر") is None


def test_a_name_nobody_said_is_not_a_name() -> None:
    assert caller.was_said("محمد", ["أنا إسمي محمد"]) and caller.was_said("إسلام", ["انا اسلام"])
    assert not caller.was_said("ياسر", ["أنا اسمي محمد", "ana esmy mohamed"])
    assert caller.was_said("Mona", ["أنا منى"])  # another script: nothing to compare


async def test_without_a_clear_voice_an_earlier_one_is_kept(
    phone: Harness,
) -> None:
    async with client() as http:
        _, number = await shop_order(http, "منى")
        digits = number.removeprefix("ORD-")
        found = details("منى", digits, "السماعة مكسورة")
        phone.agents_on({CALLER: [details("منى", None, None), found]})
        state = (await http.post("/calls/start")).json()["state"]
        body = {"state": state, "text": "أنا منى", "voice": "female"}
        state = (await http.post("/calls/turn", json=body)).json()["state"]
        turn = await say(http, state, f"السماعة مكسورة، {number}")
    assert "صاحبة الأوردر" in turn["say"] and "طلبتيها" in turn["say"]


async def test_a_name_never_decides_the_form_only_the_voice(phone: Harness) -> None:
    lines = {"asks": "ask_problem", "say": "أهلاً يا ندى. قوليلي، إيه المشكلة؟"}
    named = json.dumps({**json.loads(details("ندى", None)), **lines})
    phone.agents_on({CALLER: [named] + [details(None, None)] * 2})
    async with client() as http:
        state = (await http.post("/calls/start")).json()["state"]
        first = await http.post("/calls/turn", json={"state": state, "text": "اسمي ندى"})
        assert "قولّي" in first.json()["say"]  # too short to tell: not a guess from the name
        for text in ("السماعة وصلت مكسورة", "آه"):
            body = {"state": first.json()["state"], "text": text, "voice": "female"}
            first = await http.post("/calls/turn", json=body)
            assert first.json()["state"]["voice"] == "female"


async def test_the_form_follows_who_is_speaking_now(phone: Harness) -> None:
    lines = {"asks": "ask_problem", "say": "أهلاً يا محمد. قوليلي، إيه المشكلة؟"}
    named = json.dumps({**json.loads(details("محمد", None)), **lines})
    phone.agents_on({CALLER: [details(None, None), named] + [details(None, None)] * 3})
    heard = [("أهلاً", "female"), ("اسمي محمد", "male"), ("آه", None), ("أنا هنا", "female")]
    async with client() as http:
        state = (await http.post("/calls/start")).json()["state"]
        voices = []
        for text, voice in [*heard, ("أنا راجل على فكرة", "female")]:
            body = {"state": state, "text": text, "voice": voice}
            turn = (await http.post("/calls/turn", json=body)).json()
            state = turn["state"]
            voices.append(state["voice"])
            if text == "اسمي محمد":
                assert "قولّي" in turn["say"]
    # A man after a woman is heard at once; too little to tell changes nothing.
    assert voices == ["female", "male", "male", "female", "male"]  # their own word is stronger


async def test_an_account_is_asked_about_its_owner(phone: Harness) -> None:
    async with client() as http:
        new = {"name": "Mona", "password": "demo-password-1"}
        assert (await http.post("/demo/accounts", json=new)).status_code == 422  # it is needed
        account = await http.post("/demo/accounts", json={**new, "mobile": "01099999999"})
        mine = {"X-Demo-Customer-Ref": account.json()["customer_ref"]}
        assert (await http.get("/demo/owner-details", headers=mine)).json() == {"saved": True}
        bad = await http.put("/demo/owner-details", json={"mobile": "123"}, headers=mine)
        assert bad.status_code == 422
        saved = await http.put(
            "/demo/owner-details",
            json={"mobile": "+20 101 234 5678"},
            headers=mine,
        )
        assert saved.json() == {"saved": True}  # and nothing more
        order = await http.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-SPEAKER", "quantity": 1}], "scenario": "damaged"},
            headers=mine,
        )
        number = order.json()["order_number"]
        digits = number.removeprefix("ORD-")
        phone.agents_on(
            {
                CALLER: [details("Mona", digits, "السماعة مكسورة")],
                OWNER: [
                    bought((SPEAKER, 1)),
                    paid(1500),
                ],
                INTAKE: [draft(number, "damaged")],
            }
        )
        turn = (await http.post("/calls/start")).json()
        said = []
        for text in (f"أنا Mona، مكسورة، {digits}", "سماعة", "5679", "5678", "ألف وخمسمية"):
            assert turn["state"]["caller"] is None
            turn = await say(http, turn["state"], text)
            said.append(turn["say"])
    assert "أربع أرقام" in said[1] and "مش قادر أأكد" in said[2] and "دفعت كام" in said[3]
    assert turn["state"]["caller"] and turn["state"]["stage"] == "confirm"
    assert "5678" not in " ".join(said)


async def test_recognition_handoff_is_queued_before_identification_and_replay_is_safe(
    phone: Harness,
) -> None:
    async with client() as http:
        greeting = await http.post("/calls/start?language=en")
        body = {"ticket": greeting.json()["handoff_ticket"], "language": "en"}
        path = "/calls/recognition-handoff"
        first = await http.post(path, json=body)
        assert first.status_code == 200, first.text
        receipt = first.json()
        assert (await http.post(path, json=body)).json() == receipt
        case_id = receipt["case_id"]
        queue = await http.get("/staff/queue", headers={"X-Staff-Id": "tester"})
        matching = [item for item in queue.json()["items"] if item["case_id"] == case_id]
        assert len(matching) == 1
        assert matching[0]["reason"] == "RECOGNITION_FAILED_TWICE"
        desk = await http.get(
            f"/desk/cases/{case_id}", headers={"X-Caller-Token": receipt["caller"]}
        )
        assert desk.json()["state"] == "ESCALATED"
        assert (
            await http.post(path, json={**body, "ticket": receipt["caller"]})
        ).status_code == 403


async def say(
    http: Any, state: dict[str, Any], text: str, status: int = 200, account: str | None = None
) -> dict[str, Any]:
    headers = {"X-Demo-Customer-Ref": account} if account else {}
    response = await http.post("/calls/turn", json={"state": state, "text": text}, headers=headers)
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
                OWNER: OWNS,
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
        found = await say(http, named["state"], f"السماعة وصلت مكسورة، رقم الأوردر {digits}")
        assert found["state"]["stage"] == "verify" and found["state"]["caller"] is None
        assert "صاحب الأوردر" in found["say"] and "Bluetooth" not in found["say"]
        assert not model.requests_for(INTAKE)  # nothing about the order is opened yet
        complaint = await prove(http, found["state"])
        assert caller.verify(complaint["state"]["caller"], caller.PROCESS_KEY) == ref
        assert complaint["state"]["stage"] == "confirm"
        assert number in complaint["say"]
    intake = json.loads(model.requests_for(INTAKE)[0].input_text)
    assert number in intake["customer_text"]
    assert "مكسورة" in intake["customer_text"]  # the problem told while identifying
    assert "ألف" not in intake["customer_text"]  # the answers are not part of the complaint
    asked = [json.loads(request.input_text) for request in model.requests_for(OWNER)]
    assert all("1500" not in json.dumps(body) and number not in json.dumps(body) for body in asked)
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
    sent = [json.loads(request.input_text) for request in model.requests_for(WRITER)]
    written = [body for body in sent if "required_message" in body]  # not the combined call
    assert "إيه المشكلة" in written[1]["required_message"]  # not understood: asked again
    assert "رقم الأوردر" in written[2]["required_message"]
    assert written[2]["facts"]["heard"] == {"name": "محمد", "problem": heard, "order": None}
    read = json.loads(model.requests_for(CALLER)[2].input_text)
    assert read["store_products"]  # product names help with misheard words


async def test_one_model_call_reads_the_caller_and_words_the_reply(phone: Harness) -> None:
    harness = phone  # noqa: F811

    def drafted(name: str | None, problem: str | None, asks: str, words: str) -> str:
        return json.dumps(
            {"name": name, "order_number": None, "problem": problem, "asks": asks, "say": words}
        )

    model = harness.agents_on(
        {
            CALLER: [
                drafted("منى", None, "ask_problem", "أهلاً يا منى، خير إيه اللي حصل؟</br>}"),
                drafted(None, "السماعة مكسورة", "ask_name", "ممكن اسمك؟"),  # asks the wrong thing
                drafted(None, None, "ask_order", "الأوردر 99999 صح؟"),  # a number nobody said
                drafted(None, None, "ask_order", "ألف سلامة على السماعة. رقم الأوردر كام؟"),
            ],
        }
    )
    async with client() as http:
        turn = (await http.post("/calls/start")).json()
        heard = []
        for text in ("أنا منى", "السماعة مكسورة", "مش عارفة", "ثانية"):
            turn = await say(http, turn["state"], text)
            heard.append(turn["say"])
    fixed = "تمام، ورقم الأوردر كام عشان أشوفه؟"
    assert heard == ["أهلاً يا منى، خير إيه اللي حصل؟", fixed, fixed, fixed]
    # Only the draft that asked for the wrong thing needed the separate writer.
    combined = model.requests_for(CALLER)
    writer_only = [r for r in model.requests_for(WRITER) if r not in combined]
    assert len(combined) == 4 and len(writer_only) == 1


async def reach_questions(http: Any, phone: Harness, answers: list[str]) -> tuple[Any, Any]:
    _, number = await shop_order(http, "Mona")
    digits = number.removeprefix("ORD-")
    model = phone.agents_on(
        {
            CALLER: [details("Mona", digits, "السماعة مكسورة")],
            OWNER: answers,
            INTAKE: [draft(number, "damaged")],
        }
    )
    call = (await http.post("/calls/start")).json()
    return model, await say(http, call["state"], f"أنا Mona، السماعة مكسورة، أوردر {digits}")


async def test_a_caller_who_does_not_know_the_order_never_gets_in(phone: Harness) -> None:
    wrong = [bought(("Desk lamp", 1)), bought((SPEAKER, 1)), paid(300), paid(None)]
    async with client() as http:
        model, turn = await reach_questions(http, phone, wrong)
        said = []
        for text in ("لمبة", "لأ قصدي سماعة", "تلتمية جنيه", "مش فاكر"):
            turn = await say(http, turn["state"], text)
            said.append(turn["say"])
            # The complaint may be read while the last answer is checked: none of it comes out.
            assert turn["intake"] is None and turn["case"] is None
            assert turn["state"]["fields"] is None and turn["state"]["caller"] is None
        assert turn["state"]["stage"] == "done"
        assert "مش قادر أتأكد إن حضرتك صاحب الأوردر" in said[-1]
        # Nothing gives away the product, the price, or how far off an answer was.
        assert not any(hint in " ".join(said) for hint in ("Bluetooth", "سماعة", "1500", "1,500"))
    assert not model.requests_for(WRITER)[1:]


async def test_quantities_count_and_a_rounded_amount_is_enough(phone: Harness) -> None:
    async with client() as http:
        answers = [bought((SPEAKER, 2)), bought((SPEAKER, 1)), paid(1450)]
        _, turn = await reach_questions(http, phone, answers)
        two = await say(http, turn["state"], "سماعتين")
        assert "مش قادر أأكد" in two["say"]
        one = await say(http, two["state"], "سماعة واحدة")
        assert "دفعت كام" in one["say"]
        right = await say(http, one["state"], "حوالي ألف وربعمية وخمسين")
        assert right["state"]["caller"] and right["state"]["stage"] in ("intake", "confirm")


async def test_both_answers_at_once_are_not_asked_for_again(phone: Harness) -> None:
    both = {**json.loads(bought((SPEAKER, 1))), "paid": 1550}
    async with client() as http:
        _, turn = await reach_questions(http, phone, [json.dumps(both)])
        done = await say(http, turn["state"], "سماعة واحدة ودفعت 1550")
        assert done["state"]["caller"] and done["state"]["stage"] == "confirm"


async def test_a_question_cannot_be_skipped_and_a_model_failure_costs_no_try(
    phone: Harness,
) -> None:
    async with client() as http:
        _, turn = await reach_questions(http, phone, [])  # the model cannot answer
        again = await say(http, turn["state"], "سماعة")
        assert again["say"] == turn["say"] and again["state"]["check"] == turn["state"]["check"]
        skipped = turn["state"]["check"].replace("/items/", "/paid/")
        # The server keeps the question it reached: what the client sends in its place is ignored.
        for forged in (skipped, None, "x"):
            again = await say(http, {**again["state"], "check": forged}, "ألف وخمسمية")
            assert again["say"] == turn["say"] and again["state"]["caller"] is None
            assert again["state"]["check"] == turn["state"]["check"]


async def test_a_registered_customer_can_phone_in_and_their_answers_are_not_stored(
    phone: Harness,
) -> None:
    async with client() as shop, client() as line:  # the phone line has no sign-in cookie
        me = {"name": "منى", "password": "only-for-tests", "mobile": "01012345678"}
        ref = (await shop.post("/demo/accounts", json=me)).json()["customer_ref"]
        made = await shop.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-SPEAKER", "quantity": 1}], "scenario": "damaged"},
            headers={"X-Demo-Customer-Ref": ref},
        )
        number = made.json()["order_number"]
        phone.agents_on(
            {
                CALLER: [details("منى", number.removeprefix("ORD-"), "السماعة مكسورة")],
                OWNER: [bought((SPEAKER, 1)), paid(1550)],
                INTAKE: [draft(number, "damaged")],
            }
        )
        turn = (await line.post("/calls/start")).json()
        for text in (f"أنا منى، السماعة مكسورة، {number}", "سماعة واحدة", "5678", "1550"):
            turn = await say(line, turn["state"], text)
        # Bare numbers here are answers, never a new order number.
        assert turn["state"]["stage"] == "confirm" and turn["state"]["caller"]
        assert "5678" not in json.dumps(turn["state"]) and "1550" not in json.dumps(turn["state"])
        denied = await line.get("/demo/owner-details", headers={"X-Demo-Customer-Ref": ref})
        assert denied.status_code == 401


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
                OWNER: OWNS,
                INTAKE: [draft(number, "damaged")],
            }
        )
        call = (await http.post("/calls/start")).json()
        found = await say(http, call["state"], f"أنا Mona والسماعة مكسورة في أوردر {digits}")
        asked = await prove(http, found["state"])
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


async def test_a_call_from_an_account_needs_the_name_and_an_order_of_that_account(
    phone: Harness,
) -> None:
    async with client() as http:
        yehia, number = await shop_order(http, "yehia")
        _, other = await shop_order(http, "Yehia")  # same name, another customer
        model = phone.agents_on(
            {
                CALLER: [
                    details("محمد", None),
                    details("يحيى", None),
                    details(None, other),
                    details(None, number),
                ],
                NAME: [json.dumps({"same": same}) for same in (False, True, True)],
                OWNER: OWNS,
                INTAKE: [draft(number, "damaged")],
            }
        )
        state = (await http.post("/calls/start")).json()["state"]
        wrong = await say(http, state, "اسمي محمد", account=yehia)
        assert "مش هو الاسم المسجّل" in wrong["say"]
        assert "yehia" not in wrong["say"]  # the right name is not given away
        assert wrong["state"]["caller_name"] is None and wrong["state"]["tries"] == 1
        right = await say(http, wrong["state"], "قصدي يحيى", account=yehia)
        assert "إيه المشكلة" in right["say"] and right["state"]["caller_name"] == "يحيى"
        not_theirs = await say(http, right["state"], f"رقم {other}", account=yehia)
        assert "مش لاقي أوردر" in not_theirs["say"] and not_theirs["state"]["caller"] is None
        theirs = await say(http, not_theirs["state"], f"رقم {number}", account=yehia)
        found = await prove(http, theirs["state"], account=yehia)
        assert caller.verify(found["state"]["caller"], caller.PROCESS_KEY) == yehia
    assert "yehia" not in "".join(r.input_text for r in model.requests_for(WRITER)[:2])


async def test_a_broken_product_is_never_wished_well(phone: Harness) -> None:
    phone.agents_on(
        {
            CALLER: [details("منى", None, "السماعة وصلت مكسورة")],
            WRITER: [json.dumps({"say": "ألف سلامة عليها! رقم الأوردر كام؟"})],
        }
    )
    async with client() as http:
        state = (await http.post("/calls/start")).json()["state"]
        reply = await say(http, state, "أنا منى والسماعة وصلت مكسورة")
    assert "سلامة" not in reply["say"] and "رقم الأوردر" in reply["say"]


async def test_missing_but_recorded_as_delivered_is_asked_about_before_staff(
    phone: Harness,
) -> None:
    """The call of 31 December: one of two came broken, and it went straight to staff."""
    async with client() as http:
        me = await http.post("/demo/customers", json={"name": "ندى"})
        mine = {"X-Demo-Customer-Ref": me.json()["customer_ref"]}
        for answer, issue, last in (
            ("لا وصلت بس بايظة", "damaged", "choose"),
            ("ما وصلتش خالص", "missing_item", "done"),
        ):
            made = await http.post(
                "/demo/orders",
                json={"items": [{"sku": "SKU-SPEAKER", "quantity": 2}], "scenario": "damaged"},
                headers=mine,
            )
            number = made.json()["order_number"]
            phone.agents_on(
                {
                    CALLER: [details("ندى", number.removeprefix("ORD-"), "ناقصة")],
                    OWNER: [bought((SPEAKER, None)), bought((SPEAKER, 2)), paid(3050)],
                    INTAKE: [
                        draft(number, "missing_item"),
                        json.dumps({**json.loads(draft(number, issue)), "quantity": None}),
                    ],
                }
            )
            turn = (await http.post("/calls/start")).json()
            broken = "طلبت اتنين وجات واحدة بايظة"
            for text in (f"أنا ندى، ناقصة، {number}", broken, "سماعة بلوتوث، اتنين", "3050"):
                turn = await say(http, turn["state"], text)
            assert turn["state"]["stage"] == "confirm"
            assert any(
                broken in json.dumps(c, ensure_ascii=False, default=str) or broken in str(c)
                for c in turn["state"]["said"]
            )
            turn = await say(http, turn["state"], "صح كده")
            assert turn["case"] is None and "ولا وصلت بس فيها عيب" in turn["say"]
            turn = await say(http, turn["state"], answer)
            turn = await say(http, turn["state"], "صح كده")
            assert turn["state"]["stage"] == last, turn["say"]
    assert "مسجّل عندنا إن القطعة دي اتسلّمت مع الأوردر يوم" in turn["say"]


async def test_never_arrived_but_recorded_as_delivered_says_what_the_record_shows(
    phone: Harness,
) -> None:
    async with client() as http:
        ref, number = await shop_order(http, "محمد")
        phone.agents_on({INTAKE: [draft(number, "undelivered")]})
        mine = {"X-Demo-Customer-Ref": ref}
        url = "/complaints/conversation"
        first = await http.post(url, json={"text": f"{number} لسه موصلش"}, headers=mine)
        # A rewording that loses the date is not used: the date is the point.
        vague = json.dumps({"say": "اللي حصل مختلف عن المسجّل، وهيكلمك موظف."})
        phone.agents_on({WRITER: [vague]})
        body = {"text": "صح كده", "state": first.json()["state"]}
        turn = (await http.post(url, json=body, headers=mine)).json()
    assert turn["case"]["state"] == "ESCALATED"
    assert re.search(r"مسجّل عندنا إن الأوردر اتسلّم يوم \d+ \w+، وده مختلف", turn["say"])
