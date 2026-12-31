@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -File app\scripts\install_protocol.ps1
pause
if errorlevel 1 pause
