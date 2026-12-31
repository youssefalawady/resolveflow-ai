# Run from the repository root. No provider calls or changes to agent configuration.
param([switch]$RestartApi)
$ErrorActionPreference = 'Stop'
$id = [guid]::NewGuid().ToString()
$headers = @{ 'X-Demo-Customer-Ref' = "QA-$id" }
$key = @{ conversation_id = $id } | ConvertTo-Json -Compress
$base = 'http://localhost:5173/api/complaints/conversation'
function Read-SyntheticDialog {
    Invoke-RestMethod -Method Post -Uri "$base/resume" -ContentType application/json -Headers $headers -Body $key
}

# Use the real ASGI routes and configured development DB in a separate process.
# Only that process gets a scripted LLM. The public server remains unchanged.
$probe = @'
import asyncio, json, sys
from resolveflow_api.config import get_settings
from resolveflow_api.main import app
from resolveflow_api.routes.complaints import agent_workflow, sessions
from resolveflow_api.agents.llm import StructuredLLM
from resolveflow_api.agents.llm.scripted import ScriptedModel
from resolveflow_api.workflow.agent_graph import AgentWorkflow
from tests.test_agents_routes import client
from tests.test_voice_intake import draft

async def check(cid):
    assert get_settings().app_env == "development"
    marker = "You help a customer open a complaint"
    writer = "You write the next spoken reply"
    model = ScriptedModel({
        marker: [draft(None, None)] * 2,
        writer: [json.dumps({"say": "Which item?"}), json.dumps({"say": "The speaker?"})],
    })
    workflow = AgentWorkflow(sessions, StructuredLLM(model, retry_delay_seconds=0))
    app.dependency_overrides[agent_workflow] = lambda: workflow
    headers = {"X-Demo-Customer-Ref": "QA-" + cid}
    async with client() as http:
        async def send(body):
            response = await http.post("/complaints/conversation", headers=headers, json=body)
            assert response.status_code == 200, response.status_code
            return response.json()
        first = await send({"first_id": cid, "text": "My name is QA, order ORD-12345"})
        body = {"state": {"conversation_id": cid, "revision": 1}, "text": "\u0645\u0643\u0633\u0648\u0631 speaker"}
        second = await send(body)
        assert second == await send(body)
        assert second["state"]["revision"] == 2
        assert second["say"] == "The speaker?"
        assert "ORD-12345" in model.requests_for(writer)[1].input_text
        requests = model.requests_for(marker)
        assert len(requests) == 2
        history = json.loads(requests[-1].input_text)["memory"]["conversation"]
        assert "ORD-12345" in history[0] and first["say"] in history[1]

asyncio.run(check(sys.argv[1]))
'@
try {
    $probe | docker compose exec -T api python - $id
    if ($LASTEXITCODE) { throw 'Synthetic turn check failed.' }
    $before = Read-SyntheticDialog
    if ($before.state.revision -ne 2 -or $before.state.history.Count -ne 4) {
        throw 'Expected two ordered exchanges.'
    }
    if ($RestartApi) {
        docker compose restart api
        if ($LASTEXITCODE) { throw 'API restart failed.' }
        docker compose up -d --no-deps --no-recreate --wait api
        if ($LASTEXITCODE) { throw 'API readiness failed.' }
    }
    $after = Read-SyntheticDialog
    if (($before | ConvertTo-Json -Depth 30) -cne ($after | ConvertTo-Json -Depth 30)) {
        throw 'Saved reply changed during recovery.'
    }
    Write-Output 'Verified two turns, model context, duplicate replay and live HTTP recovery.'
} finally {
    Invoke-RestMethod -Method Post -Uri "$base/forget" -ContentType application/json -Headers $headers -Body $key | Out-Null
}
try {
    Read-SyntheticDialog | Out-Null
    throw 'Deleted conversation still available.'
} catch {
    if ($_.Exception.Response.StatusCode -ne 404) { throw }
}
Write-Output 'Verified synthetic conversation deletion.'
