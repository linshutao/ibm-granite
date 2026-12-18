param(
    [string]$PythonPath = "python",
    [string]$HfEndpoint = "https://hf-mirror.com"
)

$ErrorActionPreference = "Stop"
$projectRoot = $PSScriptRoot
$pythonExe = Join-Path $projectRoot ".venv\Scripts\python.exe"
$sourceRoot = Join-Path $projectRoot "granite-tsfm"
$sourceCommit = "4033eaee2c5548016bdb7b19f4ab60e4e0971532"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:UV_CACHE_DIR = Join-Path $projectRoot ".cache\uv"
$env:PIP_CACHE_DIR = Join-Path $projectRoot ".cache\pip"
$env:TEMP = Join-Path (Split-Path -Qualifier $projectRoot) "tmp\granite-flowstate"
$env:TMP = $env:TEMP
$env:HF_ENDPOINT = $HfEndpoint
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Executable" }
}

Push-Location $projectRoot
try {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw "Install Git for Windows first."
    }
    $uvCommand = Get-Command uv -ErrorAction SilentlyContinue
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        Invoke-Checked $PythonPath @("-c", "import sys; assert (3,11) <= sys.version_info < (3,15), 'Python 3.11-3.14 required'; assert sys.maxsize > 2**32, '64-bit Python required'")
        if ($uvCommand) {
            Invoke-Checked $uvCommand.Source @("venv", "--python", $PythonPath, ".venv")
        } else {
            Invoke-Checked $PythonPath @("-m", "venv", ".venv")
        }
    }
    Invoke-Checked $pythonExe @("-c", "import sys; assert (3,11) <= sys.version_info < (3,15); assert sys.maxsize > 2**32; print('Python:', sys.version.split()[0], 'Base:', sys.base_prefix)")
    if (-not (Test-Path -LiteralPath $sourceRoot)) {
        Invoke-Checked "git" @("clone", "--filter=blob:none", "--sparse", "--depth", "1", "https://github.com/ibm-granite/granite-tsfm.git", $sourceRoot)
        $headCommit = & git -C $sourceRoot rev-parse HEAD
        if ($LASTEXITCODE -ne 0) { throw "Cannot read source commit." }
        if ($headCommit.Trim() -ne $sourceCommit) {
            Invoke-Checked "git" @("-C", $sourceRoot, "fetch", "--depth", "1", "origin", $sourceCommit)
            Invoke-Checked "git" @("-C", $sourceRoot, "checkout", "--detach", $sourceCommit)
        }
    }
    $headCommit = & git -C $sourceRoot rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $headCommit.Trim() -ne $sourceCommit) {
        throw "Existing granite-tsfm must match commit $sourceCommit. Use a fresh project directory."
    }
    Invoke-Checked "git" @("-C", $sourceRoot, "sparse-checkout", "set", "tsfm_public", "notebooks/hfdemo/flowstate_getting_started.ipynb", "--skip-checks")
    $dependencyFile = "requirements.txt"
    $lockCompatible = & $pythonExe -c "import sys; print(int(sys.version_info[:2] == (3,14)))"
    if ($LASTEXITCODE -ne 0) { throw "Cannot check Python compatibility." }
    if ($lockCompatible.Trim() -eq "1" -and (Test-Path -LiteralPath "requirements-lock.txt")) {
        $dependencyFile = "requirements-lock.txt"
    }
    if ($uvCommand) {
        Invoke-Checked $uvCommand.Source @("pip", "install", "--python", $pythonExe, "--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.10.0")
        Invoke-Checked $uvCommand.Source @("pip", "install", "--python", $pythonExe, "-r", $dependencyFile)
        if ($dependencyFile -eq "requirements-lock.txt") {
            Invoke-Checked $uvCommand.Source @("pip", "install", "--python", $pythonExe, "--no-deps", "-e", $sourceRoot)
        }
        Invoke-Checked $uvCommand.Source @("pip", "check", "--python", $pythonExe)
    } else {
        Invoke-Checked $pythonExe @("-m", "ensurepip", "--upgrade")
        Invoke-Checked $pythonExe @("-m", "pip", "install", "--quiet", "--index-url", "https://download.pytorch.org/whl/cpu", "torch==2.10.0")
        Invoke-Checked $pythonExe @("-m", "pip", "install", "--quiet", "-r", $dependencyFile)
        if ($dependencyFile -eq "requirements-lock.txt") {
            Invoke-Checked $pythonExe @("-m", "pip", "install", "--quiet", "--no-deps", "-e", $sourceRoot)
        }
        Invoke-Checked $pythonExe @("-m", "pip", "check")
    }
    $installOutput = Join-Path "results" ("install_" + (Get-Date -Format "yyyyMMdd_HHmmss_fff"))
    & (Join-Path $projectRoot "start.ps1") -OutputDir $installOutput
    Write-Host "Installation and demo completed. Results: $(Join-Path $projectRoot $installOutput)"
} finally {
    Pop-Location
}
