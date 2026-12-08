# Install the logon auto-start without admin rights:
#   - writes a shortcut to launch.vbs into the current user's Startup folder
#   - launch.vbs runs autostart.ps1 with a hidden window
# Scheduled Tasks are not used because task creation is blocked for this account.
# Keep this file ASCII-only: Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI.

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$startup = [Environment]::GetFolderPath('Startup')
$linkPath = Join-Path $startup 'QQAlert-Autostart.lnk'
$vbs = Join-Path $root 'launch.vbs'
$auto = Join-Path $root 'autostart.ps1'

if (-not (Test-Path $auto)) {
    Write-Host 'ERROR: autostart.ps1 not found next to this installer.'
    exit 1
}
if (-not (Test-Path $vbs)) {
    Write-Host 'ERROR: launch.vbs not found next to this installer.'
    exit 1
}

$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut($linkPath)
$shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
$shortcut.Arguments = '"' + $vbs + '"'
$shortcut.WorkingDirectory = $root
$shortcut.Description = 'Start NapCat and QQ keyword alert at logon'
$shortcut.Save()

if (Test-Path $linkPath) {
    Write-Host ('OK: shortcut created at {0}' -f $linkPath)
    Write-Host 'NapCat + the alert tool will start automatically the next time you log on.'
} else {
    Write-Host 'ERROR: shortcut was not created.'
    exit 1
}
