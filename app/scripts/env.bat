@echo off
set "RL_CONDA_ENV=research-library"
set "RL_CONDA_BASE="
for /f "usebackq delims=" %%i in (`conda info --base 2^>nul`) do set "RL_CONDA_BASE=%%i"
if not defined RL_CONDA_BASE (
  echo [research-library] Conda was not found in PATH.
  echo Install Miniconda/Anaconda or add conda to PATH, then rerun this script.
  exit /b 1
)
set "RL_PYTHON=%RL_CONDA_BASE%\envs\%RL_CONDA_ENV%\python.exe"
set "RL_PYTHONW=%RL_CONDA_BASE%\envs\%RL_CONDA_ENV%\pythonw.exe"
if not exist "%RL_PYTHON%" (
  echo [research-library] Conda environment "%RL_CONDA_ENV%" not found.
  echo Run the install-dependencies script to create it, or: conda create -n %RL_CONDA_ENV% python=3.12
  exit /b 1
)
exit /b 0
