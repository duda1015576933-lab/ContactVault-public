param([switch]$NoZip)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "1/3 build frontend"
Push-Location frontend
& npm.cmd run build
Pop-Location

Write-Host "2/3 package backend"
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean ContactVault.spec

# 随包说明（EX-42）：放进冻结目录后再压缩，便携版与安装包都会带上
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "packaging\使用说明与免责.txt") -Destination (Join-Path $PSScriptRoot "dist\ContactVault\使用说明与免责.txt") -Force

if (-not $NoZip) {
    Write-Host "3/3 zip release"
    if (Test-Path ContactVault-win64.zip) { Remove-Item ContactVault-win64.zip -Force }
    Compress-Archive -Path dist\ContactVault -DestinationPath ContactVault-win64.zip -CompressionLevel Optimal
}

# Release hygiene: keep only the current installer version, archive stale packages.
if (Test-Path dist\installer) {
    $ver = (Select-String -Path installer.iss -Pattern '#define MyAppVersion "([^"]+)"').Matches[0].Groups[1].Value
    New-Item -ItemType Directory -Force -Path artifacts\legacy | Out-Null
    Get-ChildItem dist\installer -Filter 'ContactVault-Setup-*.exe' |
        Where-Object { $_.Name -ne "ContactVault-Setup-$ver.exe" } |
        ForEach-Object {
            Move-Item $_.FullName artifacts\legacy\ -Force
            Write-Host ("archived stale installer: " + $_.Name)
        }
}

$size = (Get-ChildItem dist\ContactVault -Recurse | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Done: dist\ContactVault ({0:N1} MB)" -f $size)
