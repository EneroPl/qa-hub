$ErrorActionPreference = 'Stop'
$marker = Join-Path $PSScriptRoot 'work\pid'
$parentId = [int](Get-Content -LiteralPath $marker -Raw)
$parent = Get-CimInstance Win32_Process -Filter "ProcessId = $parentId"
$expected = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not $parent -or $parent.ExecutablePath -ne $expected -or $parent.CommandLine -notmatch '\s-B\s+serve\.py$') {
    throw 'No matching QA Hub launcher. Nothing was stopped.'
}
$worker = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $parentId AND Name = 'python.exe'" |
    Where-Object { $_.CommandLine -match '\s-B\s+serve\.py$' })
if ($worker.Count -ne 1) {throw 'QA Hub process not identified. Nothing was stopped.'}
Stop-Process -Id $worker[0].ProcessId
Wait-Process -Id $worker[0].ProcessId -Timeout 5 -ErrorAction SilentlyContinue
Write-Output 'QA Hub stopped'
