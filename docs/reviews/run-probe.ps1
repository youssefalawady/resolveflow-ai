# Run from repository root. Extract only the committed API into an ephemeral container directory.
param([switch]$Baseline)
$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$source = Get-Content -Encoding UTF8 -Raw docs/reviews/memory_probe.py
if ($Baseline) {
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = "git"
    $start.Arguments = "archive --format=zip 6eeb6b2:apps/api"
    $start.RedirectStandardOutput = $true
    $start.UseShellExecute = $false
    $process = [System.Diagnostics.Process]::Start($start)
    $archive = [System.IO.MemoryStream]::new()
    $process.StandardOutput.BaseStream.CopyTo($archive)
    $process.WaitForExit()
    if ($process.ExitCode) { throw "Git archive failed" }
    $encoded = [Convert]::ToBase64String($archive.ToArray())
    $source = @"
import base64, io, os, sys, tempfile, zipfile
temp = tempfile.TemporaryDirectory()
zipfile.ZipFile(io.BytesIO(base64.b64decode('$encoded'))).extractall(temp.name)
os.chdir(temp.name)
os.environ.update(QA_BASELINE='1', PYTHONPATH=temp.name+'/src:'+temp.name)
sys.path[:0] = [temp.name+'/src',temp.name]
$source
"@
}
$source | docker compose exec -T -e AZURE_SPEECH_KEY= -e ELEVENLABS_API_KEY= -e ANTHROPIC_API_KEY= api python -
if ($LASTEXITCODE) { throw "Probe failed" }
