@echo off
REM The test suite. No make required on Windows.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" -m pytest -q %*
exit /b %ERRORLEVEL%
