"""Real database and ASGI, no provider network."""

from uuid import uuid4

import pytest

from resolveflow_api.main import app
from resolveflow_api.routes.complaints import complaint_clock
from resolveflow_api.seed import SCENARIO_NOW
from tests.test_staff_api import ANA, BOB, client, desk  # noqa: F401

pytestmark = pytest.mark.usefixtures("desk")


@pytest.mark.parametrize("lang", ["en", "ar"])
async def test_call_to_policy_and_staff(scenarios, lang):
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW
    header = {"X-Demo-Customer-Ref": "CUST-LATE-DELIVERY"}
    async with client() as http:
        intake = {
            "order_number": "ORD-LATE-DELIVERY",
            "order_confirmed": True,
            "issue_type": "late",
            "text": "طلبى اتأخر I need a refund",
            "language": lang,
        }
        response = await http.post("/complaints", json=intake, headers=header)
        assert response.status_code == 201
        view = response.json()
        case = view["case_id"]
        assert view["state"] == "AWAITING_AGREEMENT"
        url = "/complaints/" + case
        if lang == "en":
            offer = next(p for p in view["proposals"] if p["remedy"] == "delivery_fee_refund")
            for kind in ["agree", "advance"]:
                command = {"kind": kind, "expected_version": view["state_version"]}
                if kind == "agree":
                    command["proposal_id"] = offer["proposal_id"]
                view = (await http.post(url + "/continue", headers=header, json=command)).json()
            assert (await http.get(url, headers=header)).json()["state"] == "RESOLVED"
            return
        ticket = {
            "session_id": str(uuid4()),
            "turn_id": str(uuid4()),
            "case_id": case,
            "reason": "requested",
            "language": lang,
            "failures": 0,
        }
        assert (await http.post("/voice/handoffs", headers=header, json=ticket)).status_code == 409
        request = {"kind": "request_human", "expected_version": view["state_version"]}
        assert (await http.post(url + "/continue", headers=header, json=request)).json()[
            "state"
        ] == "ESCALATED"
        assert (await http.post("/voice/handoffs", headers=header, json=ticket)).status_code == 200
        assert (
            await http.post("/staff/cases/" + case + "/claim", headers=ANA, json={})
        ).status_code == 200
        assert (await http.get("/voice/handoffs/" + ticket["session_id"], headers=header)).json()[
            "status"
        ] == "human"


async def test_pre_case_handoff_and_exclusive_owner():
    header = {"X-Demo-Customer-Ref": "demo"}
    key = str(uuid4())
    body = {
        "session_id": key,
        "turn_id": str(uuid4()),
        "language": "ar",
        "reason": "recognition_failed_twice",
        "failures": 2,
    }
    async with client() as http:
        for _ in range(2):
            assert (
                await http.post("/voice/handoffs", json=body, headers=header)
            ).status_code == 200
        rows = (await http.get("/staff/voice", headers=ANA)).json()
        assert len([r for r in rows if r["session_id"] == key]) == 1
        path = "/staff/voice/" + key + "/claim"
        assert (await http.post(path, headers=ANA)).status_code == 200
        assert (await http.post(path, headers=BOB)).status_code == 409
        assert (await http.get("/voice/handoffs/" + key, headers=header)).json()[
            "status"
        ] == "human"
