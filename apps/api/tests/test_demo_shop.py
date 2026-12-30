"""The demo shop: testers make their own customer and orders, then complain about them."""

from collections.abc import AsyncIterator
from datetime import datetime

import httpx2 as httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from resolveflow_api.config import Settings
from resolveflow_api.main import app
from resolveflow_api.routes import complaints as complaint_routes
from resolveflow_api.routes.complaints import agent_workflow, complaint_clock, complaint_session
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds
from tests.test_agents_case_reads import sessions


@pytest_asyncio.fixture
async def shop(db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]) -> AsyncIterator[None]:
    async def session() -> AsyncIterator[AsyncSession]:
        async with sessions(db_engine)() as opened:
            yield opened

    app.dependency_overrides[complaint_session] = session
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW
    app.dependency_overrides[agent_workflow] = lambda: None
    try:
        yield
    finally:
        app.dependency_overrides.clear()


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def make_customer(http: httpx.AsyncClient, name: str) -> dict[str, str]:
    made = await http.post("/demo/customers", json={"name": name})
    assert made.status_code == 201
    return {"X-Demo-Customer-Ref": made.json()["customer_ref"]}


async def test_a_tester_orders_then_complains_and_the_policy_sees_the_scenario(shop: None) -> None:
    async with client() as http:
        catalog = (await http.get("/demo/catalog")).json()
        speaker = next(p for p in catalog if p["sku"] == "SKU-SPEAKER")
        mona = await make_customer(http, "Mona")
        order = await http.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-SPEAKER", "quantity": 2}], "scenario": "missing_item"},
            headers=mona,
        )
        assert order.status_code == 201
        number = order.json()["order_number"]
        assert order.json()["total_minor"] == 2 * speaker["unit_price_minor"] + 5000
        assert order.json()["lines"][0]["delivered_quantity"] == 1
        listed = (await http.get("/demo/orders", headers=mona)).json()
        assert [o["order_number"] for o in listed] == [number]
        complaint = await http.post(
            "/complaints",
            json={
                "order_number": number,
                "order_confirmed": True,
                "issue_type": "missing_item",
                "line_number": 1,
                "quantity": 1,
                "text": "One speaker is missing.",
                "language": "en",
                "human_requested": False,
            },
            headers=mona,
        )
    assert complaint.status_code == 201
    view = complaint.json()
    assert view["state"] == "AWAITING_AGREEMENT"
    refund = next(p for p in view["proposals"] if p["remedy"] == "refund")
    assert refund["amount_minor"] == speaker["unit_price_minor"]


async def test_each_tester_sees_only_their_own_orders(shop: None) -> None:
    async with client() as http:
        mona = await make_customer(http, "Mona")
        omar = await make_customer(http, "Omar")
        made = await http.post("/demo/orders", json={"items": [{"sku": "SKU-LAMP"}]}, headers=mona)
        assert (await http.get("/demo/orders", headers=omar)).json() == []
        complaint = await http.post(
            "/complaints",
            json={
                "order_number": made.json()["order_number"],
                "order_confirmed": True,
                "issue_type": "damaged",
                "text": "broken",
                "language": "en",
                "human_requested": False,
            },
            headers=omar,
        )
    assert complaint.status_code in {404, 422}


async def test_orders_are_checked(shop: None) -> None:
    async with client() as http:
        mona = await make_customer(http, "Mona")
        one_missing = await http.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-LAMP"}], "scenario": "missing_item"},
            headers=mona,
        )
        unknown = await http.post(
            "/demo/orders", json={"items": [{"sku": "SKU-NOPE"}]}, headers=mona
        )
        nobody = await http.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-LAMP"}]},
            headers={"X-Demo-Customer-Ref": "WEB-NOPE"},
        )
    assert (one_missing.status_code, unknown.status_code, nobody.status_code) == (422, 422, 404)


async def test_the_demo_shop_does_not_exist_in_production(shop: None, monkeypatch: object) -> None:
    app.dependency_overrides.pop(complaint_session)
    setattr(  # noqa: B010
        complaint_routes, "get_settings", lambda: Settings(app_env="production")
    )
    try:
        async with client() as http:
            assert (await http.post("/demo/customers", json={"name": "x"})).status_code == 404
    finally:
        from resolveflow_api.config import get_settings

        setattr(complaint_routes, "get_settings", get_settings)  # noqa: B010


def test_scenario_now_is_a_datetime() -> None:
    assert isinstance(SCENARIO_NOW, datetime)


async def test_agreeing_to_track_a_late_parcel_resolves_the_case(shop: None) -> None:
    async with client() as http:
        mona = await make_customer(http, "Mona")
        order = await http.post(
            "/demo/orders",
            json={"items": [{"sku": "SKU-SPEAKER", "quantity": 2}], "scenario": "late"},
            headers=mona,
        )
        opened = await http.post(
            "/complaints",
            json={
                "order_number": order.json()["order_number"],
                "order_confirmed": True,
                "issue_type": "late",
                "text": "Where is my order?",
                "language": "en",
                "human_requested": False,
            },
            headers=mona,
        )
        view = opened.json()
        assert view["state"] == "AWAITING_AGREEMENT"
        track = next(p for p in view["proposals"] if p["remedy"] == "status_update")
        agreed = await http.post(
            f"/complaints/{view['case_id']}/continue",
            json={
                "kind": "agree",
                "proposal_id": track["proposal_id"],
                "expected_version": view["state_version"],
            },
            headers=mona,
        )
    assert agreed.status_code == 200, agreed.text
    assert agreed.json()["state"] == "RESOLVED"


async def test_one_order_holds_several_products(shop: None) -> None:
    async with client() as http:
        prices = {p["sku"]: p["unit_price_minor"] for p in (await http.get("/demo/catalog")).json()}
        mona = await make_customer(http, "Mona")
        cart = [{"sku": "SKU-LAMP", "quantity": 1}, {"sku": "SKU-SPEAKER", "quantity": 3}]
        made = await http.post(
            "/demo/orders", json={"items": cart, "scenario": "missing_item"}, headers=mona
        )
        assert made.status_code == 201, made.text
        order = made.json()
        assert order["total_minor"] == prices["SKU-LAMP"] + 3 * prices["SKU-SPEAKER"] + 5000
        assert [(x["quantity"], x["delivered_quantity"]) for x in order["lines"]] == [
            (1, 1),
            (3, 2),
        ]
        assert (await http.get("/demo/orders", headers=mona)).json() == [order]
        # The complaint is about one product of the order.
        complaint = await http.post(
            "/complaints",
            json={
                "order_number": order["order_number"],
                "order_confirmed": True,
                "issue_type": "missing_item",
                "line_number": 2,
                "quantity": 1,
                "text": "One speaker is missing.",
                "language": "en",
                "human_requested": False,
            },
            headers=mona,
        )
        assert complaint.json()["state"] == "AWAITING_AGREEMENT", complaint.text
        twice = [{"sku": "SKU-LAMP"}, {"sku": "SKU-LAMP"}]
        for bad in (twice, []):
            refused = await http.post("/demo/orders", json={"items": bad}, headers=mona)
            assert refused.status_code == 422
