@echo off
cd /d "%~dp0"
call "app\scripts\env.bat"
if errorlevel 1 exit /b 1
start "" /b "%RL_PYTHONW%" -B -X utf8 app\server.py
