@echo off
REM The labelled eval sets. Prints PASS/FAIL per set with today's date.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" evals\run.py %*
exit /b %ERRORLEVEL%
