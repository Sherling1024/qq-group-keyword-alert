# Restore the plain QQ logon entry that was removed so NapCat could own the login.
# The original value was saved to backup\qq-run-entry.txt.

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$backup = Join-Path $root 'backup\qq-run-entry.txt'

if (-not (Test-Path $backup)) {
    Write-Host 'ERROR: backup\qq-run-entry.txt not found.'
    exit 1
}

$value = (Get-Content -Path $backup -Raw).Trim()
if (-not $value) {
    Write-Host 'ERROR: backup file is empty.'
    exit 1
}

$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
New-ItemProperty -Path $runKey -Name 'QQNT' -Value $value -PropertyType String -Force | Out-Null
Write-Host ('Restored QQ logon entry: {0}' -f $value)
Write-Host 'QQ will start by itself again at logon (NapCat may then need it closed before launch).'
