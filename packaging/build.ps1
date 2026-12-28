# 打包脚本：PyInstaller onedir + Inno Setup 安装程序。
# 用法：在某一分支的工作树里执行
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Branch main
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Branch lite
param(
    [ValidateSet("main", "lite")]
    [string]$Branch = "main"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$versionLine = Select-String -Path "qq_alert\__init__.py" -Pattern '__version__\s*=\s*"([^"]+)"'
if (-not $versionLine) { throw "未找到 __version__" }
$version = $versionLine.Matches[0].Groups[1].Value
Write-Host "Building QQAlert branch=$Branch version=$version"

& py -3 -m PyInstaller --noconfirm --clean --windowed --onedir --name QQAlert `
    --icon (Join-Path $root "packaging\app.ico") `
    --paths $root `
    --distpath (Join-Path $root "dist") --workpath (Join-Path $root "build\pyinstaller") --specpath (Join-Path $root "build") `
    --exclude-module tests `
    (Join-Path $root "main.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败（退出码 $LASTEXITCODE）" }

$pf86 = [Environment]::GetFolderPath("ProgramFilesX86")
$isccCandidates = @(
    (Join-Path $pf86 "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "未找到 Inno Setup 的 ISCC.exe，请先安装 Inno Setup 6" }

& $iscc "/DBranch=$Branch" "/DAppVersion=$version" "packaging\installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败（退出码 $LASTEXITCODE）" }

$installer = Get-ChildItem "dist\installer\QQ消息提醒-$Branch-Setup-$version.exe" -ErrorAction Stop
Write-Host "OK: $($installer.FullName) ($([math]::Round($installer.Length / 1MB, 1)) MB)"
