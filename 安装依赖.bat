@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "RL_CONDA_ENV=research-library"
call conda run -n %RL_CONDA_ENV% python -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo Creating Conda environment %RL_CONDA_ENV% with Python 3.12...
  call conda create -y -n %RL_CONDA_ENV% python=3.12 pip
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
call conda run --no-capture-output -n %RL_CONDA_ENV% python -m pip install -r requirements.txt playwright
if errorlevel 1 (
  pause
  exit /b 1
)
echo Environment %RL_CONDA_ENV% is ready.
pause
