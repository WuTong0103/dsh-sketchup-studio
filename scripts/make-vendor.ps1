<#
.SYNOPSIS
  把 ODA File Converter 解包到插件目录，供 pipeline/tools/cad/oda_convert.py 使用。

.DESCRIPTION
  ODA File Converter 需要到 ODA 官网注册后下载 MSI（免费）。本脚本不下载，
  只做「解包 + 校验 + 落位」：

    vendor\oda\app\ODAFileConverter.exe

  用 msiexec /a 做管理安装解包，不写 Program Files、不写注册表。

.PARAMETER Msi
  ODA File Converter 的 .msi 路径。

.PARAMETER Force
  目标目录已存在时先删除。

.EXAMPLE
  pwsh -File scripts/make-vendor.ps1 -Msi C:\Downloads\ODAFileConverter.msi
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Msi,
  [switch]$Force
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$vendor = Join-Path $root 'vendor\oda'
$target = Join-Path $vendor 'app\ODAFileConverter.exe'

if (-not (Test-Path -LiteralPath $Msi)) { throw "找不到 MSI：$Msi" }

if (Test-Path -LiteralPath $vendor) {
  if (-not $Force) { throw "目标已存在：$vendor（加 -Force 覆盖）" }
  Remove-Item -LiteralPath $vendor -Recurse -Force
}
New-Item -ItemType Directory -Path $vendor -Force | Out-Null

Write-Host "extracting $Msi -> $vendor"
$log = Join-Path $env:TEMP 'oda-extract.log'
$p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/a', "`"$Msi`"", '/qn', "TARGETDIR=`"$vendor`"", '/l*v', "`"$log`"") -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "msiexec 退出码 $($p.ExitCode)，日志：$log" }

$found = Get-ChildItem -LiteralPath $vendor -Recurse -Filter 'ODAFileConverter.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $found) { throw "解包后没找到 ODAFileConverter.exe，检查 $log" }

# 统一成 vendor\oda\app\ 这一层，pipeline 的探测路径是固定的。
# msiexec /a 的落点有两种：直接在 vendor 根，或落在某个子目录里。
$appDir = Join-Path $vendor 'app'
New-Item -ItemType Directory -Path $appDir -Force | Out-Null
if ((Split-Path -Parent $found.FullName) -eq (Resolve-Path -LiteralPath $vendor).Path) {
  Get-ChildItem -LiteralPath $vendor -Force | Where-Object { $_.Name -ne 'app' } | ForEach-Object {
    if ($_.Name -like '*.msi') { Remove-Item -LiteralPath $_.FullName -Force }
    else { Move-Item -LiteralPath $_.FullName -Destination (Join-Path $appDir $_.Name) -Force }
  }
} elseif ((Split-Path -Parent $found.FullName) -ne (Resolve-Path -LiteralPath $appDir).Path) {
  $container = Split-Path -Parent $found.FullName
  Get-ChildItem -LiteralPath $container -Force | ForEach-Object {
    if ($_.Name -like '*.msi') { Remove-Item -LiteralPath $_.FullName -Force }
    else { Move-Item -LiteralPath $_.FullName -Destination (Join-Path $appDir $_.Name) -Force }
  }
}
# 解包时被一起拷进来的 MSI 不要留在 vendor 里
Get-ChildItem -LiteralPath $vendor -Recurse -Filter '*.msi' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

$target = Join-Path $vendor 'app\ODAFileConverter.exe'
if (-not (Test-Path -LiteralPath $target)) { throw "规范化后仍缺少：$target" }
Write-Host "OK: $target"
Write-Host 'su_status.pipeline.oda.present 现在应为 true。'

