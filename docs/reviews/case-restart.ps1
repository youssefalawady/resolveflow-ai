# Run from repo root with the API running. Only the generated QA database is disposable.
$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$id = [guid]::NewGuid().ToString('N')
$source = Get-Content -Encoding UTF8 -Raw docs/reviews/memory_probe.py
$result = $source | docker compose exec -T -e QA_RUN=$id -e QA_PHASE=before api python -
if ($LASTEXITCODE -or (($result -join ' ') -notmatch 'CHECKSUM ([a-f0-9]{64})')) { throw "Fixture failed" }
$expected = $Matches[1]
docker compose restart api
if ($LASTEXITCODE) { throw "Restart failed" }
docker compose up -d --no-deps --no-recreate --wait api
if ($LASTEXITCODE) { throw "Readiness failed" }
$source | docker compose exec -T -e QA_RUN=$id -e QA_PHASE=after -e QA_EXPECTED=$expected api python -
if ($LASTEXITCODE) { throw "Recovery failed" }
