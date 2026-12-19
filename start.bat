@echo off
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.10 or newer from python.org, then run this again.
  pause
  exit /b 1
)
python run.py %*
if errorlevel 1 pause
