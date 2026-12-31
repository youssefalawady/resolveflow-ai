# Run locally with AGENTS_PROVIDER off. Do not run concurrently with database tests.
$ErrorActionPreference = 'Stop'
$id = [guid]::NewGuid().ToString()
$api = 'http://127.0.0.1:5173/api'
$base = "$api/complaints/conversation"
$headers = @{ 'X-Demo-Customer-Ref' = "QA-$id" }
function Invoke-MemoryCheck($endpoint, $payload) {
    Invoke-RestMethod -Method Post -Uri $endpoint -ContentType application/json -Headers $headers -Body ($payload | ConvertTo-Json -Depth 6)
}
$key = @{ conversation_id = $id }
try {
    $first = Invoke-MemoryCheck $base @{first_id=$id; text='My name is Ahmed and my order ID is 12345.'}
    if ($first.state.claims.order -ne '12345') { throw 'Expected initial claim' }
    docker compose restart db
    if ($LASTEXITCODE) { throw 'Database restart failed' }
    docker compose up -d --no-recreate --wait db
    if ($LASTEXITCODE) { throw 'Database unhealthy' }
    $restored = Invoke-MemoryCheck "$base/resume" $key
    if ($restored.state.revision -ne 1 -or $restored.state.claims.name -ne 'Ahmed') { throw 'Claim recovery failed' }
    $answer = Invoke-MemoryCheck $base @{state=@{conversation_id=$id; revision=1};text='What is my name and order ID?'}
    if ($answer.say -notmatch 'Ahmed.*12345.*verification') { throw 'Recall failed after DB restart' }
    Write-Output 'PASS: name, reference, revision and verification disclaimer after database restart.'
} finally {
    Invoke-MemoryCheck "$base/forget" $key | Out-Null
}
