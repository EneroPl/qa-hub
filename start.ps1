$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ required' }
}
& $python -c "import importlib.util as u,sys; sys.exit(0 if u.find_spec('waitress') and u.find_spec('websockets') else 1)"
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
}
$port = if ($env:QA_PORT) { [int]$env:QA_PORT } else {8180}
$addr = "http://127.0.0.1:$port"
$state = Join-Path $PSScriptRoot 'work'
[void][System.IO.Directory]::CreateDirectory($state)
$listener = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
    Where-Object { $_.Port -eq $port -and $_.Address.ToString() -in '127.0.0.1','0.0.0.0' }
if ($listener) {
    $res = Invoke-WebRequest -UseBasicParsing -Uri "$addr/brand.svg" -TimeoutSec 4
    if ($res.Content -notmatch '285AF0' -and [Text.Encoding]::UTF8.GetString([byte[]]$res.Content) -notmatch '285AF0') {
        throw 'Port occupied by another application'
    }
    Write-Output "Already running: $addr"
    return
}
$server = Start-Process -FilePath $python -ArgumentList '-B','serve.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardError "$state\server.err" -RedirectStandardOutput "$state\server.log" -PassThru
Set-Content -LiteralPath "$state\pid" -Value $server.Id -Encoding ascii
for ($i=0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 200
    if ($server.HasExited) { Get-Content -LiteralPath "$state\server.err"; throw 'Server stopped' }
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "$addr/" -TimeoutSec 2
        if ($response.StatusCode -eq 200) { Write-Output "Started: $addr"; return }
    } catch { }
}
throw 'Could not contact server. See work\server.err'
