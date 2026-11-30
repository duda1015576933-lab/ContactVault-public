# 对安装包与便携包做 Authenticode 签名（可选步骤）
#
# 用法（二选一）：
#   .\scripts\sign-artifacts.ps1 -PfxPath C:\certs\cv.pfx -PfxPassword <pwd>
#   $env:CONTACTVAULT_CERT_THUMBPRINT = "ABCD..."   # 证书已装进当前用户证书库
#   .\scripts\sign-artifacts.ps1
#
# 说明：
# - 需要 Windows SDK 的 signtool.exe（通常随 VS Build Tools / SDK 安装）。
# - 证书需从 CA 购买（OV/EV）；本脚本只做签名与验证，不包含任何证书。
# - 未提供证书时脚本以退出码 2 结束并打印提示，构建流程可继续出未签名包。

param(
    [string]$PfxPath,
    [string]$PfxPassword,
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [string[]]$Files = @(
        "dist\installer\ContactVault-Setup-0.2.0.exe",
        "dist\ContactVault\ContactVault.exe"
    )
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Find-SignTool {
    $candidates = @(
        (Get-Command signtool.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    ) + (Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName)
    return $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}

$signtool = Find-SignTool
if (-not $signtool) {
    Write-Host "未找到 signtool.exe，请安装 Windows SDK 后重试。" -ForegroundColor Yellow
    exit 2
}

$thumb = $env:CONTACTVAULT_CERT_THUMBPRINT
if (-not $PfxPath -and -not $thumb) {
    Write-Host "未提供签名证书：请用 -PfxPath/-PfxPassword 或设置 CONTACTVAULT_CERT_THUMBPRINT。" -ForegroundColor Yellow
    Write-Host "证书需从 CA 购买（OV 约 ¥1–3k/年，EV 可即时通过 SmartScreen）。" -ForegroundColor Yellow
    exit 2
}

foreach ($file in $Files) {
    if (-not (Test-Path $file)) {
        Write-Host ("跳过（不存在）：" + $file) -ForegroundColor Yellow
        continue
    }
    $args = @("sign", "/fd", "SHA256", "/tr", $TimestampUrl, "/td", "SHA256")
    if ($PfxPath) {
        $args += @("/f", $PfxPath)
        if ($PfxPassword) { $args += @("/p", $PfxPassword) }
    } else {
        $args += @("/sha1", $thumb)
    }
    $args += $file

    Write-Host ("签名：" + $file)
    & $signtool @args
    if ($LASTEXITCODE -ne 0) { throw ("签名失败：" + $file) }

    Write-Host ("验证：" + $file)
    & $signtool verify /pa /v $file | Out-Null
    if ($LASTEXITCODE -ne 0) { throw ("签名验证失败：" + $file) }
}

Write-Host "签名完成。" -ForegroundColor Green