"""Customer claims must not authorize, or silently retarget, a complaint."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update

from resolveflow_api.agents.claims import Claims
from resolveflow_api.agents.intake import IntakeDraft, OrderContext, check_draft
from resolveflow_api.config import get_settings
from resolveflow_api.models import CustomerSession
from resolveflow_api.seed import ScenarioIds
from tests.test_agents_dialog import INTAKE, turn
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_calls import shop_order
from tests.test_voice_intake import draft
from tests.test_workflow_agents import sessions


@pytest.mark.parametrize(
    "message",
    [
        "I am still waiting for my delivery.",
        "I'm very disappointed",
        "أنا مستني الرد",
        "Please call me back",
        "Actually 2500 EGP was the price.",
        "قصدي ٢٠٠٠ جنيه",
        "Actually 4500",
        "I meant 4000 units",
        "Phone: 01012345678",
        "SKU-55555",
        "الكمية ٤٥٦٧ قطعة",
        "Correction: 2026-12-30",
        "Correction: phone 01412345678",
        "Actually my product ID is 76543",
        "I meant 1234.56 USD",
    ],
)
def test_unrelated(message: str) -> None:
    c = Claims(name="Ahmed", order="12345")
    assert not c.observe(message)
    assert (c.name, c.order) == ("Ahmed", "12345")


@pytest.mark.parametrize(
    ("message", "name"),
    [
        ("My name is Noura el Din and my order is late", "Noura el Din"),
        ("Please call me Mary-Jane O'Neill.", "Mary-Jane O'Neill"),
        ("اسمي مريم عبد الله ورقم الطلب ٤٣٢١٠", "مريم عبد الله"),
        ("اسمي Sara Ali order 55555", "Sara Ali"),
        ("My name is ليلى حسن, my item broke", "ليلى حسن"),
    ],
)
def test_name_correction(message: str, name: str) -> None:
    c = Claims(name="Mona")
    c.observe(message)
    assert c.name == name


@pytest.mark.parametrize(
    "text",
    [
        "I meant 54321, not order 12345.",
        "Not 12345, I meant 54321.",
        "My correct order number is 54321, not 12345.",
        "قصدي ٥٤٣٢١ مش رقم الطلب ١٢٣٤٥",
        "مش ١٢٣٤٥، الأوردر الصح ٥٤٣٢١",
        "Order 54321 costs 12345 EGP",
        "Not ORD-12345, قصدي ٥٤٣٢١",
        "ordre 54321, not 12345",
        "دفعت ١٢٣٤٥ جنيه، رقم الطلب ٥٤٣٢١",
    ],
)
def test_two_owned_orders(text: str) -> None:
    orders = [
        OrderContext(order_number="ORD-" + n, status="DELIVERED", lines=[])
        for n in ("12345", "54321")
    ]
    c = Claims(order="12345")
    assert c.observe(text)
    assert c.order == "54321"
    for proposed in ("ORD-54321", "ORD-12345", None):
        value = IntakeDraft.model_validate_json(draft(proposed, "late"))
        p = check_draft(value, orders, text, reported=c.order)
        assert p.ready and p.fields.order_number == "ORD-54321"
        assert p.read_back and "54321" in p.read_back and "12345" not in p.read_back
        assert not check_draft(value, orders[:1], text).ready


@pytest.mark.parametrize(
    "text",
    [
        "not order 88888",
        "مش ٨٨٨٨٨",
        "order 12345 or 88888",
        "12345 أو 88888",
        "order 45X67",
        "order 12345 and order 88888",
    ],
)
def test_suspend(text: str) -> None:
    c = Claims(order="88888")
    assert c.observe(text)
    assert c.needs_reference and c.order is None
    value = IntakeDraft.model_validate_json(draft("ORD-88888", "late"))
    order = OrderContext(order_number="ORD-88888", status="DELIVERED", lines=[])
    assert not check_draft(value, [order], text).ready
    assert c.observe("Order 11111") and not c.needs_reference


async def test_confirm_and_never_retarget(
    harness: Harness,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
) -> None:
    async with client() as http:
        ref, first = await shop_order(http, "Synthetic QA")
        second = (
            await http.post(
                "/demo/orders",
                headers={"X-Demo-Customer-Ref": ref},
                json={"items": [{"sku": "SKU-SPEAKER", "quantity": 1}], "scenario": "damaged"},
            )
        ).json()["order_number"]
        harness.agents_on({INTAKE: [draft(first, "damaged")] * 2})
        start = await turn(http, ref, None, f"order {first} damaged")
        unsure = await turn(http, ref, start["state"], f"order {first} or {second}")
        assert unsure["state"]["stage"] == "intake" and unsure["state"]["fields"] is None
        blocked = await turn(http, ref, unsure["state"], "yes")
        assert blocked["case"] is None
        fixed = await turn(http, ref, blocked["state"], f"order {second}, not {first}")
        assert second in fixed["say"] and first not in fixed["say"] and fixed["case"] is None
        opened = await turn(http, ref, fixed["state"], "yes")
        assert opened["case"] and opened["state"]["confirmed_order"] == second
        stopped = await turn(http, ref, opened["state"], f"order {first}")
        assert stopped["state"]["case_id"] == opened["case"]["case_id"]
        assert stopped["state"]["confirmed_order"] == second and stopped["state"]["stage"] == "done"


async def test_expired_and_public(
    harness: Harness,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "/complaints/conversation"
    async with client() as http:
        settings = get_settings()
        monkeypatch.setattr(settings, "allow_unsigned_demo", False)
        assert (
            await http.post(url, json={"text": "hello"}, headers={"X-Demo-Customer-Ref": "QA"})
        ).status_code == 401
        account = await http.post(
            "/demo/accounts",
            json={"name": str(uuid4()), "password": "synthetic", "mobile": "01012345678"},
        )
        ref = account.json()["customer_ref"]
        state = (await turn(http, ref, None, "Hello"))["state"]
        async with sessions(harness.engine).begin() as session:
            await session.execute(
                update(CustomerSession).values(expires=datetime.now(UTC) - timedelta(seconds=1))
            )
        for op in ("/resume", "/forget"):
            r = await http.post(
                url + op,
                json={"conversation_id": state["conversation_id"]},
                headers={"X-Demo-Customer-Ref": ref},
            )
            assert r.status_code == 401
        monkeypatch.setattr(settings, "app_env", "production")
        monkeypatch.setattr(settings, "allow_unsigned_demo", True)
        assert (
            await http.post(url, json={"text": "x"}, headers={"X-Demo-Customer-Ref": "QA"})
        ).status_code == 404


@pytest.mark.parametrize("question", ["What did I report?", "فاكر مشكلتي؟", "What was my issue?"])
def test_detail_recall(question: str) -> None:
    from resolveflow_api.agents.claims import is_recall

    claims = Claims()
    claims.observe("My speaker was damaged")
    for _ in range(100):
        claims.observe("I am still waiting")
    assert is_recall(question)
    reply = claims.acknowledge(question, None)
    assert "speaker" in reply and ("damage" in reply or "تلف" in reply)


def test_a_name_ends_where_the_order_begins() -> None:
    claims = Claims()
    claims.observe("أنا اسمي كريم والأوردر 44624 وصل مكسور")
    assert (claims.name, claims.order) == ("كريم", "44624")
