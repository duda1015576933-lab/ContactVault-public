<#
.SYNOPSIS
    ContactVault quality gate: backend pytest --cov, frontend vitest --coverage, N stability runs.
.PARAMETER StabilityRuns
    Repeat count. PR: 3, main: 5 (default 5).
.PARAMETER BackendMinLine
    Minimum backend line coverage in percent. Default 85.
.PARAMETER FrontendMinLine
    Minimum frontend line coverage (src only) in percent. Default 58 (debt gate, target 80 in RM-10).
.PARAMETER FrontendMinBranch
    Minimum frontend branch coverage in percent. Default 49 (measured 50.2 minus 1pp buffer).
.PARAMETER SkipStability
    Skip the repeat runs (fast local check).
.PARAMETER CoverageOnly
    Print one canonical "CANONICAL backend-cov ..." line that docs/reviewers can quote.
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\quality-gate.ps1
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\quality-gate.ps1 -StabilityRuns 3
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 20)][int]$StabilityRuns = 5,
    [double]$BackendMinLine = 85.0,
    [double]$FrontendMinLine = 83.0,
    [double]$FrontendMinBranch = 49.0,
    [switch]$SkipStability,
    [switch]$CoverageOnly,
    [string]$LogRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$Backend   = Join-Path $RepoRoot "backend"
$Frontend  = Join-Path $RepoRoot "frontend"

if ([string]::IsNullOrWhiteSpace($LogRoot)) {
    $LogRoot = Join-Path $RepoRoot ("artifacts\quality-gate\" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
New-Item -ItemType Directory -Path $LogRoot -Force | Out-Null

$script:Failures = New-Object System.Collections.Generic.List[string]
$script:Step     = 0

function Write-Step { param([string]$Message) $script:Step++; Write-Host ("[{0:00}] {1}" -f $script:Step, $Message) -ForegroundColor Cyan }
function Write-Ok   { param([string]$Message) Write-Host ("      OK   " + $Message) -ForegroundColor Green }
function Write-Bad  { param([string]$Message) Write-Host ("      FAIL " + $Message) -ForegroundColor Red; $script:Failures.Add($Message) }

function Resolve-Python {
    $candidates = @(
        (Join-Path $RepoRoot ".venv\Scripts\python.exe"),
        (Join-Path $Backend  ".venv\Scripts\python.exe")
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $cmd) { return $cmd.Source }
    throw "python not found; create .venv or put python on PATH"
}

function Invoke-Captured {
    param([string]$Label, [string]$Exe, [string[]]$Arguments, [string]$WorkingDir)
    $log = Join-Path $LogRoot (($Label -replace '[^\w\-]', '_') + ".log")
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    Push-Location $WorkingDir
    try {
        $output = @(& $Exe @Arguments 2>&1)
        $code   = $LASTEXITCODE
    } finally {
        Pop-Location
        $ErrorActionPreference = $prevEap
    }
    $output | Set-Content -Path $log -Encoding UTF8
    if ($code -ne 0) {
        Write-Host ("      --- tail of " + (Split-Path -Leaf $log) + " ---") -ForegroundColor DarkYellow
        ($output | Select-Object -Last 40) | ForEach-Object { Write-Host ("      | " + $_) -ForegroundColor DarkYellow }
    }
    return @{ Code = $code; Output = $output; Log = $log }
}

function Invoke-PythonHelper {
    param([string]$Python, [string]$HelperPath, [string]$JsonPath)
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $raw = @(& $Python $HelperPath $JsonPath 2>&1)
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($code -ne 0) { throw ("python helper failed (exit " + $code + "): " + ($raw -join " / ")) }
    return $raw
}

function New-PythonHelper {
    param([string]$Name, [string]$Body)
    $path = Join-Path $LogRoot $Name
    Set-Content -Path $path -Value $Body -Encoding UTF8
    return $path
}

function Get-BackendCoverage {
    param([string]$JsonPath, [string]$Python, [string]$HelperPath)
    if (-not (Test-Path $JsonPath)) { throw "backend coverage json missing: $JsonPath" }
    $raw = @(Invoke-PythonHelper -Python $Python -HelperPath $HelperPath -JsonPath $JsonPath)
    if ($raw.Count -lt 3) { throw ("cannot parse backend coverage json (got " + $raw.Count + " lines)") }
    $first = ($raw[0] -split '\s+')
    return [pscustomobject]@{
        CoveredLines = [int]$first[0]
        Lines        = [int]$first[1]
        CoveredBranches = [int]$first[2]
        Branches     = [int]$first[3]
        PartialBranches = [int]$first[4]
        LinePct      = [double]$first[5]
        BranchPctPytestCov = [double]$raw[1]
        BranchPctStrict    = [double]$raw[2]
    }
}

function Get-FrontendCoverage {
    param([string]$JsonPath, [string]$Python, [string]$HelperPath)
    if (-not (Test-Path $JsonPath)) { throw "frontend coverage json missing: $JsonPath" }
    $raw = @(Invoke-PythonHelper -Python $Python -HelperPath $HelperPath -JsonPath $JsonPath)
    $first = ($raw[0] -split '\s+')
    return [pscustomobject]@{
        CoveredLines = [int]$first[0]
        Lines        = [int]$first[1]
        Files        = [int]$first[2]
        LinePct      = [double]$first[3]
        BranchPct    = [double]$first[4]
    }
}

# ---------------------------------------------------------------- 1. env
Write-Step "check environment"
$python = Resolve-Python
Write-Ok ("python = " + $python)
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$probe = @(& $python -c "import pytest, pytest_cov; print(pytest.__version__ + ' ' + pytest_cov.__version__)" 2>&1)
$probeCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($probeCode -ne 0) {
    Write-Bad ("pytest / pytest-cov missing: " + ($probe -join " "))
} else {
    Write-Ok ("pytest / pytest-cov = " + ($probe -join " "))
}
$vitest = Join-Path $Frontend "node_modules\.bin\vitest.cmd"
if (-not (Test-Path $vitest)) {
    Write-Bad ("vitest.cmd not found: " + $vitest + " (run npm ci in frontend)")
} else {
    Write-Ok "vitest found"
}

$backendHelper = New-PythonHelper -Name "backend-cov.py" -Body @'
import json, sys
t = json.load(open(sys.argv[1], encoding="utf-8"))["totals"]
ls, lc = t["num_statements"], t["covered_lines"]
bs, bc, bp = t["num_branches"], t["covered_branches"], t["num_partial_branches"]
print("%d %d %d %d %d %.2f" % (lc, ls, bc, bs, bp, (100.0 * lc / ls) if ls else 100.0))
print("%.2f" % ((100.0 * (bs - bp) / bs) if bs else 100.0))
print("%.2f" % ((100.0 * bc / bs) if bs else 100.0))
'@

$frontendHelper = New-PythonHelper -Name "frontend-cov.py" -Body @'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
tot = hit = files = branches = branch_hit = 0
for path, f in d.items():
    p = path.replace(chr(92), "/")
    if "/src/" not in p or p.endswith("/src/main.tsx"):
        continue
    files += 1
    seen = {}
    for k, loc in f["statementMap"].items():
        ln = loc["start"]["line"]
        seen[ln] = seen.get(ln, False) or f["s"][k] > 0
    tot += len(seen)
    hit += sum(1 for v in seen.values() if v)
    for k, counts in f["b"].items():
        branches += len(counts)
        branch_hit += sum(1 for c in counts if c > 0)
print("%d %d %d %.2f %.2f" % (hit, tot, files, (100.0 * hit / tot) if tot else 0.0, (100.0 * branch_hit / branches) if branches else 100.0))
'@

# ------------------------------------------------------- 2. backend coverage
Write-Step "backend: pytest --cov=app --cov-branch"
$covJson = Join-Path $LogRoot "backend-coverage.json"
$r = Invoke-Captured -Label "backend-cov" -Exe $python `
     -Arguments @("-m","pytest","--cov=app","--cov-branch","-q",
                  ("--cov-report=json:" + $covJson),"--cov-report=") -WorkingDir $Backend
if ($r.Code -ne 0) { Write-Bad ("backend pytest failed (exit " + $r.Code + ")") }
$b = $null
try { $b = Get-BackendCoverage -JsonPath $covJson -Python $python -HelperPath $backendHelper }
catch { Write-Bad ("backend coverage parse failed: " + $_.Exception.Message) }
if ($null -ne $b) {
    # Keep this script ASCII-only: Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
    $lineMsg = ("line {0}% ({1}/{2})" -f $b.LinePct, $b.CoveredLines, $b.Lines)
    if ($b.LinePct -lt $BackendMinLine) { Write-Bad ("backend " + $lineMsg + " < BackendMinLine " + $BackendMinLine + "%") }
    else { Write-Ok ("backend " + $lineMsg + " >= BackendMinLine " + $BackendMinLine + "%") }
    # Branch coverage is observation-only here and does not gate the build.
    Write-Host ("      INFO backend branch {0}% (pytest-cov: {1}/{2} non-partial, {3} partial) | coverage.py strict {4}% (observation only, not gated)" -f `
            $b.BranchPctPytestCov, ($b.Branches - $b.PartialBranches), $b.Branches, $b.PartialBranches, $b.BranchPctStrict)
    if ($CoverageOnly) {
        Write-Host ("CANONICAL backend-cov " + $b.LinePct + "% (" + $b.CoveredLines + "/" + $b.Lines + ") branch " + $b.BranchPctPytestCov + "%")
    }
}

# ------------------------------------------------------ 3. frontend coverage
Write-Step "frontend: vitest run --coverage"
if (Test-Path $vitest) {
    $r = Invoke-Captured -Label "frontend-cov" -Exe $vitest `
         -Arguments @("run","--coverage","--no-file-parallelism","--coverage.reporter=text","--coverage.reporter=json") -WorkingDir $Frontend
    if ($r.Code -ne 0) { Write-Bad ("frontend vitest failed (exit " + $r.Code + ")") }
    $fJson = Join-Path $Frontend "coverage\coverage-final.json"
    $f = $null
    try { $f = Get-FrontendCoverage -JsonPath $fJson -Python $python -HelperPath $frontendHelper }
    catch { Write-Bad ("frontend coverage parse failed: " + $_.Exception.Message) }
    if ($null -ne $f) {
        # Line and branch coverage carry their own threshold labels, never merged.
        $lineMsg = ("line {0}% ({1}/{2}) over {3} src files" -f $f.LinePct, $f.CoveredLines, $f.Lines, $f.Files)
        if ($f.LinePct -lt $FrontendMinLine) { Write-Bad ("frontend " + $lineMsg + " < FrontendMinLine " + $FrontendMinLine + "%") }
        else { Write-Ok ("frontend " + $lineMsg + " >= FrontendMinLine " + $FrontendMinLine + "%") }
        if ($FrontendMinBranch -gt 0 -and $f.BranchPct -lt $FrontendMinBranch) {
            Write-Bad ("frontend branch " + $f.BranchPct + "% < FrontendMinBranch " + $FrontendMinBranch + "%")
        }
        elseif ($FrontendMinBranch -gt 0) {
            Write-Ok ("frontend branch " + $f.BranchPct + "% >= FrontendMinBranch " + $FrontendMinBranch + "%")
        }
        else {
            Write-Host ("      INFO frontend branch " + $f.BranchPct + "% (observation only, not gated)")
        }
        if ($f.LinePct -ge 79.5 -and $f.LinePct -lt 80.0) {
            Write-Host ("      NOTE frontend is close to the 80% target, raise -FrontendMinLine next patch") -ForegroundColor Yellow
        }
    }
} else {
    Write-Bad "frontend coverage skipped (vitest missing)"
}

# ------------------------------------------------------------ 4. stability
if ($SkipStability) {
    Write-Step "stability skipped (-SkipStability)"
} else {
    for ($i = 1; $i -le $StabilityRuns; $i++) {
        Write-Step ("stability run " + $i + "/" + $StabilityRuns)
        $rb = Invoke-Captured -Label ("stability-backend-" + $i) -Exe $python -Arguments @("-m","pytest","-q") -WorkingDir $Backend
        if ($rb.Code -ne 0) { Write-Bad ("backend stability run " + $i + " failed (exit " + $rb.Code + ")") }
        else { Write-Ok ("backend run " + $i + " pass") }
        if (Test-Path $vitest) {
            $rf = Invoke-Captured -Label ("stability-frontend-" + $i) -Exe $vitest -Arguments @("run") -WorkingDir $Frontend
            if ($rf.Code -ne 0) { Write-Bad ("frontend stability run " + $i + " failed (exit " + $rf.Code + ")") }
            else { Write-Ok ("frontend run " + $i + " pass") }
        }
    }
}

# -------------------------------------------------------------- 5. summary
Write-Step "summary"
Write-Host ("      logs: " + $LogRoot)
if ($script:Failures.Count -gt 0) {
    Write-Host ("      RESULT: FAIL (" + $script:Failures.Count + " issue(s))") -ForegroundColor Red
    foreach ($item in $script:Failures) { Write-Host ("        - " + $item) }
    exit 1
}
Write-Host "      RESULT: PASS" -ForegroundColor Green
exit 0