# 生成发布资产：SHA256SUMS.txt + 对外文档包（EX-43/EX-46）
#
# 产物落在 dist\release\：
#   ContactVault-Setup-0.2.0.exe（拷贝）
#   ContactVault-win64.zip（拷贝）
#   SHA256SUMS.txt
#   ContactVault-0.2.0-文档.zip（合规摘要 / 取消语义 / FAQ / 数据位置）
#
# 用法：powershell -ExecutionPolicy Bypass -File .\scripts\release-assets.ps1

param(
    [string]$Version = "0.2.0",
    [string]$DocsDir = "docs\对外说明"
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$out = Join-Path (Get-Location) ("dist\release")
New-Item -ItemType Directory -Force -Path $out | Out-Null

$installer = "dist\installer\ContactVault-Setup-$Version.exe"
$portable = "ContactVault-win64.zip"

foreach ($file in @($installer, $portable)) {
    if (-not (Test-Path $file)) { throw ("缺少产物：" + $file + "，请先运行 build.ps1 与 ISCC。") }
    Copy-Item -LiteralPath $file -Destination $out -Force
}

$lines = foreach ($name in @("ContactVault-Setup-$Version.exe", "ContactVault-win64.zip")) {
    $hash = (Get-FileHash (Join-Path $out $name) -Algorithm SHA256).Hash
    "$hash  $name"
}
$lines -join "`n" | Set-Content (Join-Path $out "SHA256SUMS.txt") -Encoding ascii

if (Test-Path $DocsDir) {
    $zip = Join-Path $out "ContactVault-$Version-文档.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path (Join-Path $DocsDir "*") -DestinationPath $zip -CompressionLevel Optimal
    Write-Host ("文档包：" + $zip)
} else {
    Write-Host ("跳过文档包：目录不存在 " + $DocsDir) -ForegroundColor Yellow
}

Write-Host "`n发布资产：" -ForegroundColor Green
Get-ChildItem $out | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 2) } } | Format-Table -AutoSize
Get-Content (Join-Path $out "SHA256SUMS.txt")