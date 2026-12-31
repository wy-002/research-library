@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "app\scripts\env.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
"%RL_PYTHON%" -B -X utf8 app\cli.py index-all
pause
if errorlevel 1 pause
