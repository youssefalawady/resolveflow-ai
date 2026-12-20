"""Staff and customer talk on an escalated case; staff see the stock, the orders and a guide."""

import re
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.agents import caller
from resolveflow_api.agents.coordinator import AGENT_CONFLICT, AGENT_FAILURE
from resolveflow_api.domain import staff_guide
from resolveflow_api.domain.staff_guide import DEFAULT, GUIDES, guide_for
from resolveflow_api.domain.staff_guide_ar import ARABIC
from resolveflow_api.main import app
from resolveflow_api.routes.complaints import complaint_clock
from resolveflow_api.seed import ScenarioIds
from tests.test_staff_api import ANA, BOB, Desk, client, desk, escalated_case  # noqa: F401
from tests.test_workflow_agents import customer_ref, intake


async def test_a_person_takes_over_and_the_customer_hears_the_outcome(
    desk: Desk,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    app.dependency_overrides[complaint_clock] = lambda: desk.now
    scenario = scenarios["out_of_window_refund"]
    ref = await customer_ref(db_engine, scenario)
    mine = {"X-Demo-Customer-Ref": ref}
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenario)
        staff_case, my_case = f"/staff/cases/{case_id}", f"/desk/cases/{case_id}"

        queued = (await http.get("/staff/queue", headers=ANA)).json()["items"][0]
        detail = (await http.get(staff_case, headers=ANA)).json()
        assert queued["problem"] == detail["guide"]["problem"] == GUIDES["OUTSIDE_WINDOW"].problem
        assert queued["order_number"] == scenario.order_number and queued["customer"]
        assert detail["guide"]["steps"] and detail["messages"] == []
        waiting = (await http.get(my_case, headers=mine)).json()
        assert waiting["state"] == "ESCALATED" and not waiting["with_staff"]

        # Only the person holding the case may speak for the store.
        early = await http.post(f"{staff_case}/message", json={"text": "hi"}, headers=ANA)
        assert early.status_code == 409
        await http.post(f"{staff_case}/claim", json={}, headers=ANA)
        other = await http.post(f"{staff_case}/message", json={"text": "hi"}, headers=BOB)
        assert other.status_code == 409
        sent = await http.post(f"{staff_case}/message", json={"text": "معاك آنا"}, headers=ANA)
        assert sent.status_code == 200 and sent.json()["claimed_by"] == "ana"
        answer = await http.post(f"{my_case}/messages", json={"text": "أهلاً"}, headers=mine)
        assert answer.status_code == 201 and answer.json()["with_staff"]

        before = (await http.get(staff_case, headers=ANA)).json()
        closed = await http.post(
            f"{staff_case}/close",
            json={
                "resolution": "resolved_by_staff",
                "note": "internal: manager agreed",
                "customer_message": "وافقنا على الاسترجاع",
            },
            headers=ANA,
        )
        assert closed.status_code == 200
        seen = await http.get(my_case, headers=mine)
        assert "internal" not in seen.text  # the staff note never reaches the customer
        assert [(m["sender"], m["text"]) for m in seen.json()["messages"]] == [
            ("staff", "معاك آنا"),
            ("customer", "أهلاً"),
            ("staff", "وافقنا على الاسترجاع"),
        ]
        assert seen.json()["closed"]
        late = await http.post(f"{my_case}/messages", json={"text": "؟"}, headers=mine)
        assert late.status_code == 409
        listed = (await http.get("/desk/cases", headers=mine)).json()
        assert [c["case_id"] for c in listed] == [case_id] and listed[0]["closed"]
        after = (await http.get(staff_case, headers=ANA)).json()
    assert before["state"] == after["state"] == "ESCALATED"  # words never move the case


async def test_only_the_owner_reads_or_writes_a_complaint(
    desk: Desk,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    scenario = scenarios["out_of_window_refund"]
    ref = await customer_ref(db_engine, scenario)
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenario)
        url = f"/desk/cases/{case_id}"
        stranger = {"X-Demo-Customer-Ref": "SOMEONE-ELSE"}
        assert (await http.get(url, headers=stranger)).status_code == 404
        post = await http.post(f"{url}/messages", json={"text": "hi"}, headers=stranger)
        assert post.status_code == 404
        assert (await http.get(url)).status_code == 422
        # On a call the signed token decides, whatever the page's own customer is.
        token = caller.sign(ref, caller.PROCESS_KEY)
        on_call = {**stranger, "X-Caller-Token": token}
        assert (await http.get(url, headers=on_call)).status_code == 200
        forged = {"X-Demo-Customer-Ref": ref, "X-Caller-Token": f"{ref}.{'0' * 32}"}
        assert (await http.get(url, headers=forged)).status_code == 403


async def test_a_customer_cannot_message_a_case_staff_do_not_have(
    desk: Desk,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    scenario = scenarios["damaged_item"]
    mine = {"X-Demo-Customer-Ref": await customer_ref(db_engine, scenario)}
    async with client() as http:
        made = await http.post(
            "/complaints", json=intake(scenario).model_dump(mode="json"), headers=mine
        )
        url = f"/desk/cases/{made.json()['case_id']}/messages"
        assert (await http.post(url, json={"text": "hi"}, headers=mine)).status_code == 409


async def test_staff_see_the_stock_and_the_orders(
    desk: Desk,  # noqa: F811
    scenarios: dict[str, ScenarioIds],
) -> None:
    async with client() as http:
        stock = (await http.get("/staff/inventory", headers=ANA)).json()
        orders = (await http.get("/staff/orders", headers=ANA)).json()
        assert (await http.get("/staff/inventory")).status_code == 422  # staff only
    scarce = next(item for item in stock if item["sku"] == "SKU-KETTLE-PRO")
    assert (scarce["on_hand"], scarce["reserved"], scarce["available"]) == (1, 1, 0)
    damaged = next(o for o in orders if o["order_number"] == scenarios["damaged_item"].order_number)
    assert damaged["carrier_damage"] and damaged["paid_minor"] > 0 and damaged["lines"]


def test_every_escalation_reason_in_the_code_has_a_guide() -> None:
    package = Path(staff_guide.__file__).parents[1]
    policy = (package / "policies" / "evaluator.py").read_text(encoding="utf-8")
    execution = (package / "domain" / "complaint_execution.py").read_text(encoding="utf-8")
    reasons = set(re.findall(r'result\("([A-Z_]+)", escalate=True\)', policy))
    reasons |= set(re.findall(r'escalate\(case, "([A-Z_]+)"', execution))
    reasons |= {AGENT_CONFLICT, AGENT_FAILURE, "AUTHORIZATION_CHANGED", "REMEDY_EXECUTION_FAILED"}
    assert len(reasons) > 15  # the patterns above still match the code
    assert reasons <= set(GUIDES), reasons - set(GUIDES)
    assert guide_for("SOMETHING_NEW") is DEFAULT


def test_the_whole_guide_is_in_arabic_too() -> None:
    guides = [*GUIDES.values(), DEFAULT]
    english = {text for guide in guides for text in (guide.problem, *guide.steps)}
    assert english == set(ARABIC)  # nothing missing, nothing left over
