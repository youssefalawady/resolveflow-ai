"""The complaint conversation: confirm, open the case, choose a remedy, confirm it, execute."""

import json
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.agents.dialog import (
    disputes_amount,
    his_sorry,
    money,
    numbers_in,
    pick_proposal,
    wants_human,
    yes_or_no,
)
from resolveflow_api.domain.complaint_contracts import Proposal
from resolveflow_api.main import app
from resolveflow_api.policies.evaluator import Remedy
from resolveflow_api.routes.complaints import asr_client
from resolveflow_api.seed import ScenarioIds
from resolveflow_api.voice.asr import Transcript
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_voice_intake import FakeAsr, draft, reply
from tests.test_workflow_agents import customer_ref

INTAKE = "You help a customer open a complaint"
CHOICE = "The customer was offered numbered options"


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("أيوه صح، هو ده الطلب", "yes"),
        ("ايوه", "yes"),
        ("Iwan.", "yes"),  # speech recognition writing أيوه in Latin letters
        ("aywa", "yes"),
        ("ايوة", "yes"),
        ("تمام", "yes"),
        ("وصح", "yes"),  # speech often joins "and" to the word
        ("ولا", "no"),
        ("Yes, that's right", "yes"),
        ("لا مش ده", "no"),
        ("لأ", "no"),
        ("no", "no"),
        ("مش ده", "no"),
        ("أيوه بس مش الشاحن", None),  # a yes with a "not" in it is not a yes
        ("the charger", None),
        ("", None),
    ],
)
def test_short_replies(said: str, answer: str | None) -> None:
    assert yes_or_no(said) == answer


def offer(*remedies: Remedy) -> tuple[Proposal, ...]:
    return tuple(
        Proposal(
            proposal_id=uuid4(),
            remedy=remedy,
            amount_minor=90000,
            currency="EGP",
            order_line_id=None,
            quantity=1,
            payment_id=None,
            destination_masked="card ending 1111",
        )
        for remedy in remedies
    )


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("عايز الفلوس", 0),
        ("ريفند لو سمحت", 0),
        ("I want a replacement", 1),
        ("ابعتلي واحدة جديدة", 1),
        ("التاني", 1),
        ("option 1", 0),
        ("رجّعولي مصاريف التوصيل", 2),  # names money and delivery; the fee is meant
        ("مش عارف", None),
        ("الأول ولا التاني", None),  # two numbers: unclear
    ],
)
def test_choosing_an_offered_remedy(said: str, expected: int | None) -> None:
    proposals = offer(Remedy.REFUND, Remedy.REPLACEMENT, Remedy.DELIVERY_FEE_REFUND)
    chosen = pick_proposal(said, proposals)
    assert chosen == (proposals[expected] if expected is not None else None)


def test_a_remedy_that_was_not_offered_is_never_picked() -> None:
    assert pick_proposal("عايز الفلوس", offer(Remedy.REPLACEMENT)) is None


def test_human_requests_and_money() -> None:
    assert wants_human("عايز أكلم حد من خدمة العملاء")
    assert wants_human("can I talk to a person")
    assert not wants_human("الغلاية مش شغالة")
    assert money(90000, "EGP", "ar") == "900 جنيه"
    assert money(12345, "EGP", "en") == "EGP 123.45"


async def turn(http: Any, ref: str, state: dict[str, Any] | None, text: str) -> dict[str, Any]:
    body: dict[str, Any] = {"text": text}
    if state is not None:
        body["state"] = state
    response = await http.post(
        "/complaints/conversation", json=body, headers={"X-Demo-Customer-Ref": ref}
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_a_whole_conversation_ends_with_the_chosen_remedy_done(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")], CHOICE: []})
    async with client() as http:
        first = await turn(http, ref, None, "السماعة وصلت مكسورة")
        assert first["state"]["stage"] == "confirm"
        assert first["say"].startswith("فهمت إن الأوردر")

        opened = await turn(http, ref, first["state"], "أيوه صح")
        assert opened["state"]["stage"] == "choose"
        assert opened["case"]["state"] == "AWAITING_AGREEMENT"
        assert "تختار" in opened["say"] and "1)" in opened["say"]

        chosen = await turn(http, ref, opened["state"], "الأول")
        first_option = opened["case"]["proposals"][0]
        assert chosen["state"]["stage"] == "confirm_choice"
        assert chosen["state"]["proposal_id"] == first_option["proposal_id"]
        assert chosen["case"]["state"] == "AWAITING_AGREEMENT"  # nothing done before the yes

        done = await turn(http, ref, chosen["state"], "أيوه")
        assert done["state"]["stage"] == "done"
        assert done["case"]["state"] == "RESOLVED"
        assert done["say"].startswith("تمام، خلصنا.")

        after = await turn(http, ref, done["state"], "أيوه")
        assert after["say"].startswith("الشكوى دي خلصت")
    assert len(model.requests_for(INTAKE)) == 1
    assert model.requests_for(CHOICE) == []  # a clear choice needs no model


async def test_a_correction_reads_everything_again(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on(
        {
            INTAKE: [
                draft(damaged.order_number, "damaged"),
                draft(damaged.order_number, "missing_item"),
            ]
        }
    )
    async with client() as http:
        first = await turn(http, ref, None, "السماعة وصلت مكسورة")
        bare_no = await turn(http, ref, first["state"], "لا")
        assert bare_no["state"]["stage"] == "intake" and bare_no["case"] is None
        corrected = await turn(http, ref, bare_no["state"], "لا قصدي إنها ما وصلتش خالص")
    assert corrected["state"]["stage"] == "confirm"
    assert corrected["state"]["said"] == ["السماعة وصلت مكسورة", "لا قصدي إنها ما وصلتش خالص"]
    second = json.loads(model.requests_for(INTAKE)[1].input_text)["customer_text"]
    assert second == "السماعة وصلت مكسورة\nلا قصدي إنها ما وصلتش خالص"


async def opened_case(http: Any, ref: str, damaged: ScenarioIds) -> dict[str, Any]:
    first = await turn(http, ref, None, "my speaker arrived broken")
    return await turn(http, ref, first["state"], "yes")


async def test_an_unclear_choice_asks_the_model_and_checks_its_answer(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    picks = [
        json.dumps({"intent": "choose", "option": 9}),  # not offered
        json.dumps({"intent": "choose", "option": 1}),
    ]
    model = harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")], CHOICE: picks})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
        unclear = await turn(http, ref, opened["state"], "hmm whatever works best")
        assert unclear["state"]["stage"] == "choose" and unclear["say"].startswith("Sorry")
        picked = await turn(http, ref, unclear["state"], "hmm you decide for me")
    assert picked["state"]["stage"] == "confirm_choice"
    assert picked["state"]["proposal_id"] == opened["case"]["proposals"][0]["proposal_id"]
    assert len(model.requests_for(CHOICE)) == 2


async def test_saying_no_to_the_remedy_changes_nothing(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
        chosen = await turn(http, ref, opened["state"], "1")
        refused = await turn(http, ref, chosen["state"], "no wait")
    assert refused["state"]["stage"] == "choose" and refused["state"]["proposal_id"] is None
    assert refused["case"]["state"] == "AWAITING_AGREEMENT"
    assert refused["case"]["state_version"] == opened["case"]["state_version"]


@pytest.mark.parametrize(
    ("said", "disputed"),
    [
        ("المفروض ترجعلي ألف جنيه مش تسعمية", True),
        ("مش المفروض يبقى 1000 مش 900", True),
        ("the amount is wrong, it should be more", True),
        ("أيوه الـ 900 تمام", False),
        ("عايز الفلوس", False),
        ("المفروض تبعتولي واحدة جديدة", False),
    ],
)
def test_a_disputed_amount_is_noticed(said: str, disputed: bool) -> None:
    assert disputes_amount(said, offer(Remedy.REFUND, Remedy.REPLACEMENT)) is disputed
    assert not disputes_amount(said, offer(Remedy.REPLACEMENT)[:0])


async def test_disputing_the_amount_explains_it_and_changes_nothing(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
        first = await turn(http, ref, opened["state"], "the amount should be 5000")
        chosen = await turn(http, ref, first["state"], "1")
        again = await turn(http, ref, chosen["state"], "no, it should be 5000 pounds")
    assert "cannot change it myself" in first["say"] and first["state"]["stage"] == "choose"
    assert "cannot change it myself" in again["say"]
    assert again["state"]["stage"] == "confirm_choice"
    assert again["case"]["state"] == "AWAITING_AGREEMENT"
    assert again["case"]["state_version"] == opened["case"]["state_version"]


async def test_asking_for_a_person_escalates_the_case(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
        human = await turn(http, ref, opened["state"], "I want to talk to a person")
    assert human["state"]["stage"] == "done" and human["case"]["state"] == "ESCALATED"


async def test_a_state_naming_another_customers_case_gets_nothing(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged, late = scenarios["damaged_item"], scenarios["late_delivery"]
    ref = await customer_ref(db_engine, damaged)
    other = await customer_ref(db_engine, late)
    harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
        stolen = await http.post(
            "/complaints/conversation",
            json={"state": opened["state"], "text": "1"},
            headers={"X-Demo-Customer-Ref": other},
        )
        forged = await http.post(
            "/complaints/conversation",
            json={"state": {**opened["state"], "stage": "confirm_choice",
                            "proposal_id": str(uuid4())}, "text": "yes"},
            headers={"X-Demo-Customer-Ref": ref},
        )  # fmt: skip
    assert stolen.status_code == 404
    assert forged.status_code == 200 and forged.json()["case"]["state"] == "AWAITING_AGREEMENT"


async def test_speech_is_transcribed_with_its_other_reading(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ref = await customer_ref(db_engine, scenarios["damaged_item"])
    heard = Transcript.model_validate(reply(english="Order was broken"))
    async with client() as http:
        app.dependency_overrides[asr_client] = lambda: None
        off = await http.post(
            "/complaints/speech", content=b"RIFF", headers={"X-Demo-Customer-Ref": ref}
        )
        app.dependency_overrides[asr_client] = lambda: FakeAsr(heard)
        on = await http.post(
            "/complaints/speech", content=b"RIFF", headers={"X-Demo-Customer-Ref": ref}
        )
    assert off.status_code == 503
    assert on.json()["text"] == "الأوردر وصل مكسور"
    assert on.json()["alternatives"] == ["Order was broken"]


WRITER = "You write the next spoken reply"


async def test_the_model_words_the_reply_but_cannot_change_an_amount(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        opened = await opened_case(http, ref, damaged)
    amount = opened["case"]["proposals"][0]["amount_minor"] // 100
    words = [
        json.dumps({"say": f"Sorry about that! Option 1 refunds EGP {amount:,}. Which one?"}),
        json.dumps({"say": "Sure, we can refund EGP 5,000 right away."}),  # an amount not offered
    ]
    model = harness.agents_on(
        {CHOICE: [json.dumps({"intent": "question", "option": None})] * 2, WRITER: words}
    )
    async with client() as http:
        worded = await turn(http, ref, opened["state"], "why do I have to choose anything?")
        held = await turn(http, ref, worded["state"], "can you just give me five thousand?")
    assert worded["say"].startswith("Sorry about that!")
    assert "5,000" not in held["say"] and held["say"].startswith("Sorry, I did not catch")
    assert held["case"]["state_version"] == opened["case"]["state_version"]
    sent = json.loads(model.requests_for(WRITER)[0].input_text)
    assert sent["customer_said"] == "why do I have to choose anything?"
    assert worded["state"]["history"][-2:] == [
        "customer: why do I have to choose anything?",
        f"agent: {worded['say']}",
    ]


def test_mostafa_is_sorry_as_a_man_and_only_once() -> None:
    for draft_text in (
        "آسفة... أقصد آسف إن ده حصل يا منى",
        "آسفة... لا، آسف إن ده حصل يا منى",
        "آسفة... آسف إن ده حصل يا منى",
        "آسفة إن ده حصل يا منى",
        "آسف إن ده حصل يا منى",
    ):
        assert his_sorry(draft_text) == "آسف إن ده حصل يا منى"
    said = "معلش يا سارة، قصدي إني محتاجة... لأ، قصدي محتاج رقم الأوردر، وأنا معاكي."
    assert his_sorry(said) == "معلش يا سارة، قصدي إني محتاج رقم الأوردر، وأنا معاكي."
    assert his_sorry("وأنا مش شايفة الأوردر") == "وأنا مش شايف الأوردر"
    about_her = "لو محتاجة حاجة تانية قوليلي، حضرتك عايزة كام واحدة؟"
    assert his_sorry(about_her) == about_her


def test_numbers_in_reads_both_digit_sets() -> None:
    assert numbers_in("نرجّعلك ٩٠٠ جنيه أو 1,000") == {"900", "1000"}


async def test_the_reply_writer_learns_how_the_voice_sounds_and_keeps_it(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    said = json.dumps({"say": "معلش، قوليلي إيه اللي حصل؟"})
    model = harness.agents_on(
        {INTAKE: [draft(damaged.order_number, None)] * 2, WRITER: [said, said]}
    )
    async with client() as http:
        headers = {"X-Demo-Customer-Ref": ref}
        body = {"text": "عندي مشكلة في الأوردر", "voice": "female"}
        first = await http.post("/complaints/conversation", json=body, headers=headers)
        assert first.status_code == 200, first.text
        state = first.json()["state"]
        await turn(http, ref, state, "أيوه")  # too short to tell; the earlier turn still counts
    assert state["voice"] == "female"
    heard = [json.loads(r.input_text)["customer_voice"] for r in model.requests_for(WRITER)]
    assert heard == ["female", "female"]
