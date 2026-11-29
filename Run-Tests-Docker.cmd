@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Run-Tests.ps1" -Mode Docker
set "test_result=%errorlevel%"
echo.
pause
exit /b %test_result%
