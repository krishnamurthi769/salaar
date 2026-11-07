@echo off
REM SALAAR - the Windows shortcut that always works.
REM
REM A .bat file is not subject to PowerShell's execution policy, so this runs even when
REM run.ps1 is blocked as "not digitally signed". It calls PowerShell with the policy
REM bypassed for that one process, and nothing on your machine changes.
REM
REM   run.bat

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
