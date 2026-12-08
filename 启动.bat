@echo off
setlocal
chcp 65001 >nul 2>&1
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYCMD=py -3"
where py >nul 2>nul || set "PYCMD=python"
%PYCMD% main.py
if errorlevel 1 (
  echo.
  echo [ERROR] QQ Alert failed to start. Check the messages above.
  pause
)
endlocal
