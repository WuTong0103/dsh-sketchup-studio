<#
.SYNOPSIS
  重建插件自带的 Python 环境（.venv）。

.DESCRIPTION
  pipeline 与网格体检优先使用插件自己的 .venv：
    numpy / Pillow / trimesh / python-fcl
  DSH 数据目录迁移后（例如 DSH_HOME 指向新位置），
  原先的 dsh-runtimes 可能扫不到，这份环境就是兜底。

.PARAMETER Force
  删除已有 .venv 后重建。

.EXAMPLE
  pwsh -File scripts/make-venv.ps1
  pwsh -File scripts/make-venv.ps1 -Force
#>
[CmdletBinding()]
param(
  [switch]$Force,
  [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'

function Find-BasePython {
  if ($Python) { return $Python }
  $candidates = @()
  if ($env:DSH_PYTHON) { $candidates += $env:DSH_PYTHON }
  if ($env:DSH_HOME) { $candidates += (Join-Path $env:DSH_HOME 'dsh-runtimes\dsh-next-primary-runtime\dependencies\python\python.exe') }
  $candidates += @('python', 'py')
  foreach ($candidate in $candidates) {
    if ($candidate -like '*\*' -and -not (Test-Path -LiteralPath $candidate)) { continue }
    try {
      $version = & $candidate -c "import sys; print(sys.version.split()[0])" 2>$null
      if ($LASTEXITCODE -eq 0) { return $candidate }
    } catch { }
  }
  throw '找不到可用的 Python；用 -Python <path> 指定，或安装 Python 3.12。'
}

if ($Force -and (Test-Path -LiteralPath $venv)) {
  Write-Host "removing $venv"
  Remove-Item -LiteralPath $venv -Recurse -Force
}

if (-not (Test-Path -LiteralPath $venvPython)) {
  $base = Find-BasePython
  Write-Host "base python: $base"
  & $base -m venv $venv
  if ($LASTEXITCODE -ne 0) { throw "创建 venv 失败：$base" }
}

Write-Host 'installing wheels (numpy, Pillow, trimesh, python-fcl) ...'
& $venvPython -m pip install --disable-pip-version-check --no-input --only-binary=:all: numpy Pillow trimesh python-fcl
if ($LASTEXITCODE -ne 0) { throw 'pip 安装失败（可能需要网络或代理）' }

& $venvPython -c "import trimesh, numpy, PIL, fcl; print('trimesh', trimesh.__version__, '| numpy', numpy.__version__, '| Pillow', PIL.__version__, '| fcl ok')"
if ($LASTEXITCODE -ne 0) { throw 'venv 自检失败' }
Write-Host "OK: $venvPython"

