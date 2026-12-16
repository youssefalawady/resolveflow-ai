"""The agent review wired into the HTTP complaint routes (scripted model, test database)."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx2 as httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from resolveflow_api.agents.llm import StructuredLLM, TransientModelError
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.main import app
from resolveflow_api.routes import complaints
from resolveflow_api.routes.complaints import agent_workflow, complaint_session
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds
from resolveflow_api.workflow.agent_graph import AgentWorkflow
from tests.test_agents_case_reads import sessions
from tests.test_workflow_agents import COORDINATOR, FINANCE, customer_ref, happy_scripts, intake


class Harness:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.workflow: AgentWorkflow | None = None
        self.model: ScriptedModel | None = None

    def agents_on(self, scripts: dict[str, list[Any]]) -> ScriptedModel:
        self.model = ScriptedModel(scripts)
        self.workflow = AgentWorkflow(
            sessions(self.engine),
            StructuredLLM(self.model, retry_delay_seconds=0),
            clock=lambda: SCENARIO_NOW,
        )
        return self.model


@pytest_asyncio.fixture
async def harness(db_engine: AsyncEngine) -> AsyncIterator[Harness]:
    state = Harness(db_engine)

    async def session() -> AsyncIterator[AsyncSession]:
        async with sessions(db_engine)() as opened:
            yield opened

    app.dependency_overrides[complaint_session] = session
    app.dependency_overrides[agent_workflow] = lambda: state.workflow
    try:
        yield state
    finally:
        app.dependency_overrides.clear()


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def submit(
    http: httpx.AsyncClient, ref: str, scenario: ScenarioIds, issue: str = "damaged"
) -> httpx.Response:
    body = intake(scenario, issue).model_dump(mode="json")
    return await http.post("/complaints", json=body, headers={"X-Demo-Customer-Ref": ref})


async def test_agents_are_off_unless_switched_on(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    async with client() as http:
        created = await submit(http, ref, damaged)
        assert created.status_code == 201
        case_id = created.json()["case_id"]
        review = await http.get(
            f"/complaints/{case_id}/agents", headers={"X-Demo-Customer-Ref": ref}
        )
        assert review.json() == {
            "enabled": False,
            "complete": False,
            "case_state": None,
            "rounds": [],
            "findings": [],
            "traces": [],
            "failures": {},
            "escalation_reason": None,
            "handoff_fallback": None,
        }
        forced = await http.post(
            f"/complaints/{case_id}/agents/review", headers={"X-Demo-Customer-Ref": ref}
        )
        assert forced.status_code == 503


async def test_submitting_a_complaint_starts_the_review_and_the_result_can_be_read(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    harness.agents_on(happy_scripts())
    async with client() as http:
        created = await submit(http, ref, damaged)
        assert created.status_code == 201
        # The customer's answer is A3's alone; it does not wait for or show agent output.
        assert created.json()["state"] == "AWAITING_AGREEMENT"
        assert "findings" not in created.json()
        case_id = created.json()["case_id"]
        review = (
            await http.get(f"/complaints/{case_id}/agents", headers={"X-Demo-Customer-Ref": ref})
        ).json()
    assert review["enabled"] and review["complete"]
    assert review["case_state"] == "AWAITING_AGREEMENT"
    assert {finding["role"] for finding in review["findings"]} == {
        "order_investigator",
        "warehouse",
        "finance",
    }
    assert review["failures"] == {} and review["escalation_reason"] is None
    assert all(trace["latency_ms"] >= 0 for trace in review["traces"])


async def test_pending_review_blocks_remedy_until_reconciliation(
    harness: Harness,
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    damaged = scenarios["damaged_item"]
    headers = {"X-Demo-Customer-Ref": await customer_ref(db_engine, damaged)}
    harness.agents_on(happy_scripts())
    paused: asyncio.Future[UUID] = asyncio.get_running_loop().create_future()
    resume = asyncio.Event()

    async def pause_review(workflow: AgentWorkflow, case_id: UUID) -> None:
        paused.set_result(case_id)
        await resume.wait()
        await workflow.review(case_id)

    monkeypatch.setattr(complaints, "review_in_background", pause_review)
    async with client() as http:
        submission = asyncio.create_task(submit(http, headers["X-Demo-Customer-Ref"], damaged))
        try:
            case_id = await asyncio.wait_for(paused, timeout=5)
            url = f"/complaints/{case_id}"
            case = (await http.get(url, headers=headers)).json()
            agree = {
                "kind": "agree",
                "proposal_id": case["proposals"][0]["proposal_id"],
                "expected_version": case["state_version"],
            }
            early = await http.post(f"{url}/continue", json=agree, headers=headers)
            assert early.status_code == 409
            assert "review is pending" in early.json()["detail"]
        finally:
            resume.set()
            await submission
        agreed = await http.post(f"{url}/continue", json=agree, headers=headers)
        assert agreed.status_code == 200
        assert agreed.json()["state"] == "EXECUTE"


async def test_a_duplicate_submission_costs_no_extra_model_calls(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on(happy_scripts())
    async with client() as http:
        first = await submit(http, ref, damaged)
        calls = len(model.requests)
        again = await submit(http, ref, damaged)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["case_id"] == first.json()["case_id"]
    assert len(model.requests) == calls


async def test_a_failing_agent_review_never_breaks_the_customer_answer(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    scripts = happy_scripts()
    scripts[FINANCE] = [TransientModelError("down")] * 3
    harness.agents_on(scripts)
    async with client() as http:
        created = await submit(http, ref, damaged)
        assert created.status_code == 201
        review = (
            await http.get(
                f"/complaints/{created.json()['case_id']}/agents",
                headers={"X-Demo-Customer-Ref": ref},
            )
        ).json()
    assert review["failures"] == {"finance": "ModelUnavailable"}
    assert review["escalation_reason"] == "AGENT_FAILURE"
    assert review["case_state"] == "ESCALATED"


async def test_a_broken_coordinator_is_recorded_not_raised(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    scripts = happy_scripts()
    scripts[COORDINATOR] = ["not json"]
    harness.agents_on(scripts)
    async with client() as http:
        created = await submit(http, ref, damaged)
    assert created.status_code == 201


async def test_another_customer_cannot_read_the_review_or_start_one(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on(happy_scripts())
    async with client() as http:
        case_id = (await submit(http, ref, damaged)).json()["case_id"]
        calls = len(model.requests)
        other = {"X-Demo-Customer-Ref": "CUST-SOMEONE-ELSE"}
        assert (await http.get(f"/complaints/{case_id}/agents", headers=other)).status_code == 404
        assert (
            await http.post(f"/complaints/{case_id}/agents/review", headers=other)
        ).status_code == 404
    assert len(model.requests) == calls


async def test_the_review_can_be_run_again_and_changes_nothing(
    harness: Harness, db_engine: AsyncEngine, scenarios: dict[str, ScenarioIds]
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on(happy_scripts())
    headers = {"X-Demo-Customer-Ref": ref}
    async with client() as http:
        case_id = (await submit(http, ref, damaged)).json()["case_id"]
        before = (await http.get(f"/complaints/{case_id}/agents", headers=headers)).json()
        calls = len(model.requests)
        forced = await http.post(f"/complaints/{case_id}/agents/review", headers=headers)
    assert forced.status_code == 200 and forced.json()["findings"] == before["findings"]
    assert len(model.requests) == calls


async def test_an_unexpected_crash_in_the_review_still_leaves_the_customer_answer_intact(
    harness: Harness,
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
    caplog: pytest.LogCaptureFixture,
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    scripts = happy_scripts()
    scripts[FINANCE] = []  # the scripted model raises AssertionError: an unplanned crash
    harness.agents_on(scripts)
    async with client() as http:
        created = await submit(http, ref, damaged)
        again = await http.get(
            f"/complaints/{created.json()['case_id']}", headers={"X-Demo-Customer-Ref": ref}
        )
    assert created.status_code == 201 and again.status_code == 200
    assert again.json()["state"] == "AWAITING_AGREEMENT"
    assert "AssertionError" in caplog.text
    assert "No scripted response" not in caplog.text  # only the error type is logged
