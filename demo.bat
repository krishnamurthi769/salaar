@echo off
REM Seed a demo account: demo@salaar.local / demo-password-123
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" manage.py migrate
"%PY%" manage.py seed_demo %*
exit /b %ERRORLEVEL%
