@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Start-App.ps1" %*
set "start_result=%errorlevel%"
echo.
pause
exit /b %start_result%
