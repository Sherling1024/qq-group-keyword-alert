@echo off
setlocal
chcp 65001 >nul 2>&1
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restore-qq-autostart.ps1"
echo.
pause
endlocal
