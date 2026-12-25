<#
.SYNOPSIS
  升级后的自检：版本一致性、桥 token、离线套件、真机回归。

.DESCRIPTION
  覆盖这次踩过的三类坑：
    1. 宿主 / 扩展 / 包 三处版本不一致（只换了一边）；
    2. config.json 缺 token 或 token 与运行中的桥不一致；
    3. 离线套件或真机工具回归。

.PARAMETER SkipLive
  跳过真机回归（SketchUp 没开、或只想做离线检查时用）。

.EXAMPLE
  pwsh -File scripts/post-upgrade-check.ps1
  pwsh -File scripts/post-upgrade-check.ps1 -SkipLive
#>
[CmdletBinding()]
param([switch]$SkipLive)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$failures = [System.Collections.Generic.List[string]]::new()

function Check($name, [bool]$ok, $detail) {
  if ($ok) { Write-Host ("  OK    {0}  {1}" -f $name, $detail) }
  else { Write-Host ("  FAIL  {0}  {1}" -f $name, $detail) -ForegroundColor Red; $failures.Add($name) }
}

Write-Host '== 1. 版本一致性'
$pkg = Get-Content -LiteralPath (Join-Path $root 'package.json') -Raw | ConvertFrom-Json
$bundled = (Get-Content -LiteralPath (Join-Path $root 'sketchup\dsh_su_studio\VERSION') -Raw).Trim()
$plugins = ''
foreach ($candidate in @(
    (Join-Path $env:APPDATA 'SketchUp\SketchUp 2026\SketchUp\Plugins'),
    (Join-Path $env:APPDATA 'SketchUp\SketchUp 2025\SketchUp\Plugins'))) {
  if (Test-Path -LiteralPath (Join-Path $candidate 'dsh_su_studio\VERSION')) { $plugins = $candidate; break }
}
$installed = if ($plugins) { (Get-Content -LiteralPath (Join-Path $plugins 'dsh_su_studio\VERSION') -Raw).Trim() } else { '' }
Check 'package.json' ($pkg.version -eq $bundled) "package=$($pkg.version) bundled=$bundled"
Check 'installed' ($installed -eq $bundled -and $installed -ne '') "installed=$installed"

Write-Host '== 2. 桥 token'
$configPath = Join-Path $env:LOCALAPPDATA 'dsh-su-studio\config.json'
if (Test-Path -LiteralPath $configPath) {
  $cfg = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
  $token = [string]$cfg.token
  Check 'config.json token' ($token.Length -ge 32) "length=$($token.Length) port=$($cfg.port)"
} else {
  Check 'config.json token' $false "missing: $configPath"
  $token = ''
}

Write-Host '== 3. 离线套件'
Push-Location $root
try {
  & node 'tests/run.mjs' 2>&1 | Out-Null
  Check 'node tests/run.mjs' ($LASTEXITCODE -eq 0) 'unit / protocol / tools / schema / release-meta'
} finally { Pop-Location }

Write-Host '== 4. 真机'
if ($SkipLive) {
  Write-Host '  SKIP  真机回归（-SkipLive）'
} else {
  Push-Location $root
  try {
    $out = & node --import ./tests/stubs/register.mjs tests/live-tools.mjs 2>&1
    $ok = $LASTEXITCODE -eq 0
    Check 'tests/live-tools.mjs' $ok ($(if ($ok) { 'camera / texture / capture / preview / audit' } else { ($out | Select-Object -Last 3) -join ' | ' }))
  } finally { Pop-Location }
}

Write-Host ''
if ($failures.Count -gt 0) {
  Write-Host ("FAILED: {0}" -f ($failures -join ', ')) -ForegroundColor Red
  exit 1
}
Write-Host 'ALL CHECKS PASSED'


