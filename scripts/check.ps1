# 一键回归：离线四套 + 8 个 pipeline 离线套件；可选真机。
#
#   pwsh -File scripts/check.ps1                 # 离线（默认）
#   pwsh -File scripts/check.ps1 -Live           # 加 node tests/live.mjs（自己起停 SketchUp）
#   pwsh -File scripts/check.ps1 -PythonLive     # 加 Python 真机套件（需先 su_ensure，桥在线）
#   pwsh -File scripts/check.ps1 -Artifacts      # 跑完重新打 rbz/zip
#
# 退出码 0 = 全过；非 0 = 有失败（第一个失败即停）。

param(
    [switch]$Live,
    [switch]$PythonLive,
    [switch]$Artifacts,
    [string]$Node = '',
    [string]$Python = '',
    [string]$Plan = ''
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$sw = [System.Diagnostics.Stopwatch]::StartNew()

function Resolve-Tool {
    param([string]$Explicit, [string]$EnvVar, [string]$Fallback)
    if ($Explicit) { return $Explicit }
    if ($EnvVar -and (Get-Item -Path "Env:$EnvVar" -ErrorAction SilentlyContinue)) { return (Get-Item -Path "Env:$EnvVar").Value }
    $cmd = Get-Command $Fallback -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $Fallback
}

$Node = Resolve-Tool $Node 'DSH_STUDIO_NODE' 'node'
$Python = Resolve-Tool $Python 'DSH_STUDIO_PYTHON' 'python'

if (-not (Test-Path -LiteralPath $Node)) { throw "找不到 Node：$Node（用 -Node 指定）" }
if (-not (Test-Path -LiteralPath $Python)) { throw "找不到 Python：$Python（用 -Python 指定）" }

$failed = $null
function Invoke-Step {
    param([string]$Name, [scriptblock]$Body)
    Write-Host "`n===== $Name =====" -ForegroundColor Cyan
    & $Body
    if ($LASTEXITCODE -ne 0) { throw "$Name 失败（exit $LASTEXITCODE）" }
}

try {
    Invoke-Step 'offline: unit / protocol / tools / schema' {
        & $Node (Join-Path $Root 'tests\run.mjs')
    }

    $pipelineTests = @(
        'verify_parts.py',
        'verify_grouping.py',
        'verify_su_kit.py',
        'verify_facade.py',
        'verify_dxf_import.py',
        'verify_openings.py',
        'verify_texture_section.py',
        'verify_views.py',
        'verify_facade_sample.py',
        'verify_stage_dxf.py'
    )
    foreach ($t in $pipelineTests) {
        $path = Join-Path $Root "pipeline\tests\$t"
        Invoke-Step "offline: $t" { & $Python $path }
    }

    if ($Live) {
        if ($Plan) { $env:SU_PIPELINE_PLAN = $Plan }
        Invoke-Step 'live: node tests/live.mjs（自起停 SketchUp）' {
            & $Node (Join-Path $Root 'tests\live.mjs')
        }
        if ($Plan) { Remove-Item Env:SU_PIPELINE_PLAN -ErrorAction SilentlyContinue }
    }

    if ($PythonLive) {
        $probe = "import sys; sys.path.insert(0, r'$($Root)\pipeline'); from sk_client import SC; print(SC(timeout=8).ping().get('pong'))"
        $pong = & $Python -c $probe 2>&1
        if ($LASTEXITCODE -ne 0 -or "$pong".Trim() -ne 'True') {
            throw "桥不在线。先 su_ensure 启动 SketchUp，或去掉 -PythonLive。（$($pong -join ' ')）"
        }
        foreach ($t in $pipelineTests) {
            $path = Join-Path $Root "pipeline\tests\$t"
            Invoke-Step "live: $t --touching-model" { & $Python $path --touching-model }
        }
    }

    if ($Artifacts) {
        Invoke-Step 'artifacts: build rbz + zip' {
            & $Python (Join-Path $Root 'scripts\build-artifacts.py')
        }
    }
}
catch {
    $failed = $_.Exception.Message
}

$elapsed = [math]::Round($sw.Elapsed.TotalSeconds, 1)
if ($failed) {
    Write-Host "`n❌ 失败：$failed（$elapsed s）" -ForegroundColor Red
    exit 1
}
Write-Host "`n✅ 全部通过（$elapsed s）" -ForegroundColor Green
exit 0



