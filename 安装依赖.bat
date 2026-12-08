@echo off
setlocal
chcp 65001 >nul 2>&1
cd /d "%~dp0"
set "PYCMD=py -3"
where py >nul 2>nul || set "PYCMD=python"
echo Installing dependency: websockets ...
%PYCMD% -m pip install --upgrade websockets
echo.
pause
endlocal
