@echo off
title Stock Count Server
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_server.ps1"
echo.
echo Server stopped or failed. Check the message above.
pause
