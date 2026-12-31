"""Offline, disposable PostgreSQL review. Run inside the API image via stdin."""
import asyncio
import hashlib
import json
import math
import os
import resource
import statistics as stats
import subprocess
import sys
import time
import uuid
from pathlib import Path

import asyncpg
from sqlalchemy.engine import make_url

base = make_url(os.environ["DATABASE_URL"])
phase = os.getenv("QA_PHASE")
db = "qa_" + (uuid.UUID(os.environ["QA_RUN"]) if phase else uuid.uuid4()).hex + "_test"
os.environ.update(DATABASE_URL=base.set(database=db).render_as_string(hide_password=False),
                  AGENTS_PROVIDER="off", APP_ENV="test")
from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.db import engine
from resolveflow_api.main import app
from resolveflow_api.routes.complaints import agent_workflow, sessions
from resolveflow_api.workflow.agent_graph import AgentWorkflow
from tests.test_agents_routes import client
from tests.test_voice_intake import draft

baseline = os.getenv("QA_BASELINE") == "1"
clock = time.perf_counter
reads = []
if not baseline:
    from resolveflow_api import conversation_memory as mem
    original = mem.lock

    async def timed(*args):
        start = clock()
        row = await original(*args)
        reads.append((clock() - start) * 1000)
        return row

    mem.lock = timed


class Probe:
    answer = None
    payload = {}

    async def complete(self, request):
        if request.instructions.startswith("You help a customer open a complaint"):
            return draft(None, None)
        if "You write the next spoken reply" not in request.instructions:
            raise ValueError("unexpected model request")
        self.payload = json.loads(request.input_text)
        return json.dumps({"say": self.answer or "Please continue."})


probe = Probe()
workflow = AgentWorkflow(sessions, StructuredLLM(probe, retry_delay_seconds=0))
app.dependency_overrides[agent_workflow] = lambda: workflow
url = "/complaints/conversation"


def metrics(values):
    if not values:
        return []
    return [round(x, 2) for x in (stats.mean(values), stats.median(values),
                                  sorted(values)[math.ceil(len(values)*.95)-1])]


async def run(http):
    async def send(ref, text, state=None):
        data = {"text": text}
        if state:
            data["state"] = state if baseline else {k: state[k] for k in ("conversation_id", "revision")}
        response = await http.post(url, headers={"X-Demo-Customer-Ref": ref}, json=data)
        assert response.status_code == 200, response.status_code
        return response.json()

    async def recall(tag, lines, name, number, question, answer):
        state = None
        for text in lines:
            state = (await send(tag, text, state))["state"]
        probe.answer = answer
        result = await send(tag, question, state)
        probe.answer = None
        history = probe.payload["conversation"] or []
        joined = "\n".join(history)
        print(tag, "writer lines/chars", len(history), sum(map(len, history)),
              "input name/id", name in joined, number in joined, "output name/id",
              name in result["say"], number in result["say"], "old12345", "12345" in joined,
              "reply", result["say"], flush=True)

    en = ["My name is Ahmed and my order ID is 12345.", "The product arrived damaged."]
    ar = ["أنا اسمي أحمد ورقم الأوردر بتاعي 12345.", "المنتج اللي استلمته كان مكسور."]
    await recall("EN", en, "Ahmed", "12345", "What is my name and order ID?", "Ahmed, 12345.")
    await recall("AR", ar, "أحمد", "12345", "فاكر رقم الأوردر بتاعي؟", "أحمد، 12345.")
    await recall("MIX", [ar[0], "My speaker وصل مكسور"], "أحمد", "12345",
                 "What was my order ID?", "أحمد, 12345.")
    for count in (10, 25, 50, 100):
        await recall("L"+str(count), en + [f"follow up {i}" for i in range(count-3)],
                     "Ahmed", "12345", "What was my name and order?", "Ahmed, 12345.")
    await recall("CORRECT", en + ["Correction: my order ID is 54321."], "Ahmed", "54321",
                 "Which is the correct order?", "Ahmed, 54321.")
    await recall("LIMIT", ["x"*990]*3 + en + ["y"*990]*12, "Ahmed", "12345",
                 "What is my name and order?", "Ahmed, 12345.")
    if not baseline:
        aa = await send("A", "Ahmed order 12345 damaged")
        bb = await send("B", "Nora order 54321 missing")
        assert "Ahmed" not in str(bb) and "Nora" not in str(aa)
        key = {"conversation_id": aa["state"]["conversation_id"]}

        async def action(op, who):
            return await http.post(url+"/"+op, headers={"X-Demo-Customer-Ref": who}, json=key)

        assert (await action("resume", "B")).status_code == 404
        assert (await action("forget", "B")).status_code == 204
        assert (await action("resume", "A")).json() == aa
        assert (await action("forget", "A")).status_code == 204
        assert (await action("resume", "A")).status_code == 404
        assert "Ahmed" not in str(await send("A", "fresh"))
        print("scope, wrong-owner delete, reset OK")

    all_times = []
    all_reads = []
    for n in (1, 5, 10, 25, 50):
        latencies = []
        reads.clear()

        async def worker(i):
            state = None
            marker = f"QA-{n}-{i}!"
            for j in range(3):
                start = clock()
                reply = await send(marker, marker+str(j), state)
                latencies.append((clock()-start)*1000)
                state = reply["state"]
                assert [s for s in state["history"] if s.startswith("customer:")] == [
                    f"customer: {marker}{k}" for k in range(j+1)]
                if not baseline:
                    assert state["revision"] == j+1

        start = clock()
        outcomes = await asyncio.gather(*(worker(i) for i in range(n)), return_exceptions=True)
        failed = [type(e).__name__ for e in outcomes if isinstance(e, Exception)]
        print("load", n, len(latencies), "failed", failed, "ms", metrics(latencies),
              "db", metrics(reads), "peakMiB", round(resource.getrusage(0).ru_maxrss/1024, 2),
              "seconds", round(clock()-start, 3), flush=True)
        all_times.extend(latencies)
        all_reads.extend(reads)
    print("pooled", len(all_times), metrics(all_times), metrics(all_reads))
    if baseline:
        return
    from resolveflow_api.seed import load_scenarios
    from resolveflow_api.models import Order
    from sqlalchemy import update
    fixtures = await load_scenarios(engine, "test", ["damaged_item"], reset=False)
    item = fixtures["damaged_item"]
    async with sessions.begin() as session:
        await session.execute(update(Order).where(Order.order_number == item.order_number)
                              .values(order_number="ORD-12345"))
    ref = "CUST-DAMAGED-ITEM"
    first = await send(ref, en[0])
    probe.answer = "Ahmed, 12345."
    verified = await send(ref, "What is my name and order ID?", first["state"])
    print("single-order control", verified["say"], verified["state"]["fields"])
    probe.answer = None
    corrected = await send(ref, "Correction: my order ID is 54321.", verified["state"])
    print("unmatched numeric correction", corrected["say"], corrected["state"]["fields"])
    explicit = await send(ref, "Correction: ORD-54321.", corrected["state"])
    print("prefixed correction", explicit["say"], explicit["state"]["fields"])
    await recall("PRESSURE", ["x"*990]*3 + ["Please call me Ahmed."] +
                 ["My order ID is 12345."] + ["y"*990]*14,
                 "Ahmed", "12345", "Name and order?", "Ahmed, 12345.")


async def handoff(http):
    from datetime import timedelta
    from sqlalchemy import select
    from resolveflow_api.agents.llm.scripted import ScriptedModel
    from resolveflow_api.models import Conversation, Case
    from resolveflow_api.routes.complaints import complaint_clock
    from resolveflow_api.seed import load_scenarios, SCENARIO_NOW
    from tests.test_calls import shop_order
    from tests.test_workflow_agents import COORDINATOR, FINANCE, happy_scripts
    from tests.agent_helpers import pick
    from resolveflow_api.config import get_settings

    assert get_settings().database_url == os.environ["DATABASE_URL"]
    await load_scenarios(engine, "test", reset=False)
    ref, number = await shop_order(http, "Ahmed")
    scripts = happy_scripts()
    scripts[COORDINATOR] = [pick(["order_investigator"]), pick(["finance"]), pick([])]
    scripts["You help a customer open a complaint"] = [draft(number, "damaged")]
    scripts["You write the next spoken reply"] = [json.dumps({"say":"Please confirm."})]*2
    model = ScriptedModel(scripts)
    flow = AgentWorkflow(sessions, StructuredLLM(model, retry_delay_seconds=0))
    app.dependency_overrides[agent_workflow] = lambda: flow
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW
    headers = {"X-Demo-Customer-Ref":ref}
    first = (await http.post(url, headers=headers, json={"text":f"Ahmed, {number}, speaker damaged"})).json()
    assert first["state"]["stage"] == "confirm"
    reply = (await http.post(url, headers=headers, json={"state":first["state"],"text":"yes"})).json()
    case = uuid.UUID(reply["state"]["case_id"])
    cid = uuid.UUID(reply["state"]["conversation_id"])
    brief = json.loads(model.requests_for(FINANCE)[0].input_text)["case_brief"]
    assert brief["issue"]["sku"] == "SKU-SPEAKER"
    assert brief["prior_findings"][0]["role"] == "order_investigator"
    assert "Ahmed" not in str(brief)
    print("handoff", reply["case"]["state"], brief)
    key = {"conversation_id":str(cid)}
    assert (await http.post(url+"/resume", headers=headers, json=key)).json() == reply
    if phase == "before":
        print("CHECKSUM", checksum(reply))
        return
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW+timedelta(hours=25)
    assert (await http.post(url+"/resume", headers=headers, json=key)).status_code == 404
    async with sessions() as session:
        assert await session.get(Conversation, cid)
    assert (await http.post("/calls/start")).status_code == 200
    async with sessions() as session:
        assert await session.get(Conversation, cid) is None
        assert await session.get(Case, case)
    print("expired snapshot inaccessible, retained until sweep, case still present")


def checksum(reply):
    return hashlib.sha256(json.dumps(reply, sort_keys=True).encode()).hexdigest()


async def recover(http):
    from sqlalchemy import select
    from resolveflow_api.models import Conversation, Case
    from resolveflow_api.routes.complaints import complaint_clock
    from resolveflow_api.seed import SCENARIO_NOW
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW
    async with sessions() as session:
        row = (await session.scalars(select(Conversation))).one()
        result = await http.post(url+"/resume",
                                 headers={"X-Demo-Customer-Ref":row.scope.removeprefix("text:")},
                                 json={"conversation_id":str(row.id)})
        assert result.status_code == 200
        reply = result.json()
        assert checksum(reply) == os.environ["QA_EXPECTED"]
        record = await session.get(Case, uuid.UUID(reply["state"]["case_id"]))
        assert record is not None and record.state == reply["case"]["state"]
        print("post-restart case and reply match", record.state, "revision", row.revision)


async def main():
    admin = await asyncpg.connect(host=base.host, port=base.port, user=base.username,
                                  password=base.password, database="postgres")
    if phase != "after":
        await admin.execute(f'CREATE DATABASE "{db}"')
    keep = False
    try:
        if phase == "after":
            async with client() as http:
                await recover(http)
            return
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        print("baseline", baseline, sys.version.split()[0], admin.get_server_version(),
              Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
              Path("/sys/fs/cgroup/memory.max").read_text().strip(), flush=True)
        async with client() as http:
            if phase == "before" or os.getenv("QA_HANDOFF"):
                await handoff(http)
                keep = phase == "before"
            else:
                await run(http)
    finally:
        await engine.dispose()
        if not keep:
            await admin.execute(f'DROP DATABASE "{db}"')
        await admin.close()


asyncio.run(main())
