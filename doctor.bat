@echo off
REM Is this installation complete and current? Run this first when a screen is missing.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" manage.py doctor
exit /b %ERRORLEVEL%
