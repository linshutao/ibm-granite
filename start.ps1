param(
    [string]$CsvPath,
    [string]$ValueColumn,
    [int]$PredictionLength = 96,
    [int]$ContextLength = 0,
    [double]$ScaleFactor = 1.0,
    [string]$OutputDir = "results\demo",
    [int]$SampleIndex = 42,
    [int]$Threads = 4,
    [string]$CsvEncoding = "auto",
    [switch]$AutoInterpolate,
    [string]$TimeColumn = "auto",
    [string]$DateColumn = "",
    [ValidateScript({
        ($_ -is [int] -or $_ -is [long] -or $_ -is [string]) -and
        [string]$_ -cmatch '^(?:[0-9]|10)$'
    })]
    $DecimalPlaces = 2
)

$ErrorActionPreference = "Stop"
$projectRoot = $PSScriptRoot
$pythonExe = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw "Missing Python environment: $pythonExe"
}
if ($CsvPath) {
    $CsvPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($CsvPath)
}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:HF_HOME = Join-Path $projectRoot ".cache\huggingface"
if (-not $env:HF_ENDPOINT) { $env:HF_ENDPOINT = "https://hf-mirror.com" }
$env:HF_HUB_DISABLE_XET = "1"
$env:HF_HUB_DISABLE_PROGRESS_BARS = "1"
$env:HF_HUB_DISABLE_TELEMETRY = "1"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
$env:MPLCONFIGDIR = Join-Path $projectRoot ".cache\matplotlib"
$env:TEMP = Join-Path (Split-Path -Qualifier $projectRoot) "tmp\granite-flowstate"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null

$runArgs = @(
    (Join-Path $projectRoot "scripts\run_flowstate.py"),
    "--prediction-length", $PredictionLength,
    "--context-length", $ContextLength,
    "--scale-factor", $ScaleFactor.ToString([Globalization.CultureInfo]::InvariantCulture),
    "--decimal-places", $DecimalPlaces,
    "--output-dir", $OutputDir,
    "--sample-index", $SampleIndex,
    "--threads", $Threads
    "--csv-encoding", $CsvEncoding
)
if ($CsvPath) { $runArgs += @("--csv", $CsvPath) }
if ($ValueColumn) { $runArgs += "--value-column=$ValueColumn" }
if ($AutoInterpolate) { $runArgs += "--auto-interpolate" }
$runArgs += "--time-column=$TimeColumn"
if ($DateColumn) { $runArgs += "--date-column=$DateColumn" }
Push-Location $projectRoot
try {
    & $pythonExe @runArgs
    if ($LASTEXITCODE -ne 0) { throw "FlowState exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
