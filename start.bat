@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\trailytics.exe" (
    ".venv\Scripts\trailytics.exe" serve %*
) else (
    ".venv\Scripts\python.exe" -m cli.main serve %*
)
