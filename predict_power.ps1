param(
    [Parameter(Mandatory = $true)]
    [string]$CsvPath,
    [string]$TargetDate = "2026-12-18",
    [int]$BacktestDays = 7,
    [int]$Threads = 4,
    [string]$OutputDir
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$pythonExe = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $pythonExe)) { throw "Python environment is missing: $pythonExe" }
if ($CsvPath) { $CsvPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($CsvPath) }
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:HF_HOME = Join-Path $root ".cache\huggingface"
$env:HF_HUB_OFFLINE = "1"
$env:HF_HUB_DISABLE_PROGRESS_BARS = "1"
$env:HF_HUB_DISABLE_TELEMETRY = "1"
$env:TEMP = Join-Path ([IO.Path]::GetPathRoot($root)) "tmp\granite-flowstate"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$runArgs = @((Join-Path $root "scripts\power_forecast.py"), "--target-date", $TargetDate,
    "--backtest-days", $BacktestDays, "--threads", $Threads)
if ($CsvPath) { $runArgs += @("--csv", $CsvPath) }
if ($OutputDir) { $runArgs += @("--output-dir", $OutputDir) }
Push-Location $root
try {
    & $pythonExe @runArgs
    if ($LASTEXITCODE -ne 0) { throw "Power forecast exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
