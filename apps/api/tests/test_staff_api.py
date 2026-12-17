"""Staff queue, case detail, and the claim / release / close desk."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

import httpx2 as httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.config import Settings
from resolveflow_api.main import app
from resolveflow_api.models import CaseEvent
from resolveflow_api.routes import staff as staff_routes
from resolveflow_api.routes.complaints import agent_workflow, complaint_session
from resolveflow_api.routes.staff import staff_clock, staff_session
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds
from resolveflow_api.workflow.agent_graph import AgentWorkflow
from tests.test_agents_case_reads import sessions
from tests.test_workflow_agents import customer_ref, happy_scripts, intake

ANA = {"X-Staff-Id": "ana"}
BOB = {"X-Staff-Id": "bob"}


class Desk:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.now: datetime = SCENARIO_NOW
        self.workflow: AgentWorkflow | None = None

    def later(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


@pytest_asyncio.fixture
async def desk(db_engine: AsyncEngine) -> AsyncIterator[Desk]:
    state = Desk(db_engine)

    async def session() -> AsyncIterator[AsyncSession]:
        async with sessions(db_engine)() as opened:
            yield opened

    app.dependency_overrides[complaint_session] = session
    app.dependency_overrides[staff_session] = session
    app.dependency_overrides[staff_clock] = lambda: state.now
    app.dependency_overrides[agent_workflow] = lambda: state.workflow
    try:
        yield state
    finally:
        app.dependency_overrides.clear()


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def escalated_case(
    http: httpx.AsyncClient, engine: AsyncEngine, scenario: ScenarioIds
) -> str:
    ref = await customer_ref(engine, scenario)
    body = intake(scenario, "refund_request").model_dump(mode="json")
    created = await http.post("/complaints", json=body, headers={"X-Demo-Customer-Ref": ref})
    assert created.json()["state"] == "ESCALATED"
    return str(created.json()["case_id"])


async def test_the_queue_lists_escalated_cases_only(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        late = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        damaged = scenarios["damaged_item"]  # stays AWAITING_AGREEMENT, so it is not staff work
        ref = await customer_ref(db_engine, damaged)
        await http.post(
            "/complaints",
            json=intake(damaged).model_dump(mode="json"),
            headers={"X-Demo-Customer-Ref": ref},
        )
        items = (await http.get("/staff/queue", headers=ANA)).json()["items"]
    assert [item["case_id"] for item in items] == [late]
    assert items[0]["reason"] == "OUTSIDE_WINDOW"
    assert items[0]["claim"] == {
        "claimed_by": None,
        "lease_expires_at": None,
        "closed_by": None,
        "resolution": None,
    }


async def test_claim_then_a_second_person_is_refused_until_the_lease_ends(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        mine = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=ANA)
        assert mine.status_code == 200 and mine.json()["claimed_by"] == "ana"
        refused = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=BOB)
        assert refused.status_code == 409 and "ana" in refused.json()["detail"]
        queue = (await http.get("/staff/queue", headers=BOB)).json()["items"]
        assert queue[0]["claim"]["claimed_by"] == "ana"
        desk.later(901)  # the default lease is 900 seconds
        taken = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=BOB)
        assert taken.status_code == 200 and taken.json()["claimed_by"] == "bob"
        # ana's old lease is gone, so she can no longer release or close it
        for action, body in (
            ("release", {"note": "back"}),
            ("close", {"resolution": "resolved_by_staff", "note": "done"}),
        ):
            late = await http.post(f"/staff/cases/{case_id}/{action}", json=body, headers=ANA)
            assert late.status_code == 409


async def test_claiming_again_renews_the_lease(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        await http.post(f"/staff/cases/{case_id}/claim", json={"lease_seconds": 60}, headers=ANA)
        desk.later(50)
        renewed = await http.post(
            f"/staff/cases/{case_id}/claim", json={"lease_seconds": 600}, headers=ANA
        )
        desk.later(300)
        still = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=BOB)
    assert renewed.status_code == 200 and still.status_code == 409


async def test_two_people_claiming_at_the_same_moment_only_one_wins(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        results = await asyncio.gather(
            *[
                http.post(f"/staff/cases/{case_id}/claim", json={}, headers={"X-Staff-Id": name})
                for name in ("ana", "bob", "cy", "dee", "eli")
            ]
        )
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409, 409]
    async with sessions(db_engine)() as session:
        claims = (
            await session.scalars(select(CaseEvent).where(CaseEvent.event_type == "staff.claimed"))
        ).all()
        sequences = sorted(
            await session.scalars(
                select(CaseEvent.sequence).where(CaseEvent.case_id == claims[0].case_id)
            )
        )
    assert len(claims) == 1
    assert sequences == list(range(1, len(sequences) + 1))  # the audit trail has no gaps


async def test_release_puts_the_case_back_and_close_removes_it(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        no_claim = await http.post(
            f"/staff/cases/{case_id}/close",
            json={"resolution": "resolved_by_staff", "note": "x"},
            headers=ANA,
        )
        assert no_claim.status_code == 409  # cannot close what you do not hold
        await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=ANA)
        released = await http.post(
            f"/staff/cases/{case_id}/release", json={"note": "need the carrier"}, headers=ANA
        )
        assert released.json()["claimed_by"] is None
        assert (await http.get("/staff/queue", headers=BOB)).json()["items"][0]["claim"][
            "claimed_by"
        ] is None
        await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=BOB)
        body = {"resolution": "customer_contacted", "note": "Called the customer."}
        closed = await http.post(f"/staff/cases/{case_id}/close", json=body, headers=BOB)
        again = await http.post(f"/staff/cases/{case_id}/close", json=body, headers=BOB)
        other = await http.post(f"/staff/cases/{case_id}/close", json=body, headers=ANA)
        reclaim = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=ANA)
        queue = (await http.get("/staff/queue", headers=ANA)).json()["items"]
        everything = (await http.get("/staff/queue?include_closed=true", headers=ANA)).json()[
            "items"
        ]
        detail = (await http.get(f"/staff/cases/{case_id}", headers=ANA)).json()
    assert closed.json()["closed_by"] == "bob" and again.status_code == 200
    assert other.status_code == 409 and reclaim.status_code == 409
    assert queue == [] and everything[0]["claim"]["resolution"] == "customer_contacted"
    assert detail["state"] == "ESCALATED"  # closing never changes the workflow state
    kinds = [entry["event_type"] for entry in detail["timeline"]]
    assert kinds.count("staff.claimed") == 2 and kinds[-1] == "staff.closed"
    assert [entry["sequence"] for entry in detail["timeline"]] == list(range(1, len(kinds) + 1))


async def test_cases_that_are_not_escalated_cannot_be_claimed(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    async with client() as http:
        created = await http.post(
            "/complaints",
            json=intake(damaged).model_dump(mode="json"),
            headers={"X-Demo-Customer-Ref": ref},
        )
        case_id = created.json()["case_id"]
        claim = await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=ANA)
        missing = await http.post(
            "/staff/cases/00000000-0000-0000-0000-000000000000/claim", json={}, headers=ANA
        )
    assert claim.status_code == 409 and missing.status_code == 404


async def test_case_detail_shows_the_handoff_note_and_agent_findings(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    desk.workflow = AgentWorkflow(
        sessions(db_engine),
        StructuredLLM(ScriptedModel(happy_scripts()), retry_delay_seconds=0),
        clock=lambda: SCENARIO_NOW,
    )
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        detail = (await http.get(f"/staff/cases/{case_id}", headers=ANA)).json()
    assert detail["handoff_note"] == "Handoff note."
    assert {note["role"] for note in detail["agent_notes"]} >= {"order_investigator"}
    assert detail["order_number"] == scenarios["out_of_window_refund"].order_number
    assert detail["issue_type"] == "refund_request" and detail["priority"] == "high"
    assert await customer_ref(db_engine, scenarios["out_of_window_refund"]) not in str(detail)


async def test_inputs_are_validated(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    async with client() as http:
        case_id = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        for body in ({"lease_seconds": 5}, {"lease_seconds": 99999}, {"lease_seconds": "9"}):
            assert (
                await http.post(f"/staff/cases/{case_id}/claim", json=body, headers=ANA)
            ).status_code == 422
        await http.post(f"/staff/cases/{case_id}/claim", json={}, headers=ANA)
        assert (
            await http.post(
                f"/staff/cases/{case_id}/close",
                json={"resolution": "refunded", "note": "x"},
                headers=ANA,
            )
        ).status_code == 422
        assert (
            await http.post(f"/staff/cases/{case_id}/release", json={"note": " "}, headers=ANA)
        ).status_code == 422
        assert (await http.get("/staff/queue")).status_code == 422  # no X-Staff-Id


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({}, 401),
        ({"Authorization": "Bearer wrong"}, 401),
        ({"Authorization": "Bearer secret-token"}, 200),
    ],
)
async def test_the_staff_token_is_required_when_configured(
    desk: Desk,
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    status: int,
) -> None:
    configured: Any = Settings(staff_token="secret-token", app_env="production")  # type: ignore[arg-type]
    monkeypatch.setattr(staff_routes, "get_settings", lambda: configured)
    async with client() as http:
        response = await http.get("/staff/queue", headers={**ANA, **headers})
    assert response.status_code == status


async def test_staff_routes_do_not_exist_in_production_without_a_token(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured: Any = Settings(app_env="production")
    monkeypatch.setattr(staff_routes, "get_settings", lambda: configured)
    async with client() as http:
        assert (await http.get("/staff/queue", headers=ANA)).status_code == 404


async def test_operations_view_lists_every_case_with_its_agents_and_a_readable_timeline(
    desk: Desk, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    desk.workflow = AgentWorkflow(
        sessions(db_engine),
        StructuredLLM(ScriptedModel(happy_scripts()), retry_delay_seconds=0),
        clock=lambda: SCENARIO_NOW,
    )
    damaged = scenarios["damaged_item"]
    async with client() as http:
        escalated = await escalated_case(http, db_engine, scenarios["out_of_window_refund"])
        ref = await customer_ref(db_engine, damaged)
        offered = await http.post(
            "/complaints",
            json=intake(damaged).model_dump(mode="json"),
            headers={"X-Demo-Customer-Ref": ref},
        )
        listing = (await http.get("/staff/cases", headers=ANA)).json()["items"]
        detail = (await http.get(f"/staff/cases/{escalated}", headers=ANA)).json()
        open_case = (
            await http.get(f"/staff/cases/{offered.json()['case_id']}", headers=ANA)
        ).json()
    states = {row["case_id"]: row["state"] for row in listing}
    assert states[escalated] == "ESCALATED"
    assert states[offered.json()["case_id"]] == "AWAITING_AGREEMENT"
    row = next(r for r in listing if r["case_id"] == escalated)
    assert row["agents_planned"] >= 1 and row["agents_done"] == row["agents_planned"]
    assert {a["role"] for a in detail["agents"]} >= {"order_investigator"}
    assert all(a["status"] == "done" and a["summary"] for a in detail["agents"])
    plan = next(e for e in detail["timeline"] if e["event_type"] == "agent.plan")
    assert plan["actor_id"] == "coordinator" and plan["detail"]["roles"]
    assert detail["decision"]["eligible"] is False
    assert open_case["offers"] and open_case["offers"][0]["amount_minor"] > 0
    text = str(listing) + str(detail) + str(open_case)
    assert ref not in text and "payment_id" not in text and "evidence_id" not in text
