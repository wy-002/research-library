@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -Command "Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8876/api/study/stop -Headers @{'X-Library'='shutdown'}"
if errorlevel 1 pause
