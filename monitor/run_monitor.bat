@echo off
rem First run: creates .venv and installs requirements. Then starts the monitor.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto :err
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :err
)
rem Existing .venv from an older version: install packages added since (e.g. paho-mqtt).
".venv\Scripts\python.exe" -c "import paho.mqtt" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" run_monitor.py %*
goto :eof
:err
echo Setup failed. Check that Python 3.10+ is installed and on PATH.
pause
