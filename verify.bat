@echo off
REM One real call per Sarvam capability. No make required on Windows.
REM Usage: verify.bat            (all checks)
REM        verify.bat --only chat tts
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" manage.py verify_sarvam %*
exit /b %ERRORLEVEL%
