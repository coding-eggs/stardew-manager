@echo off
setlocal
if exist "%~dp0sdv.exe" (
    "%~dp0sdv.exe" %*
) else (
    python -X utf8 "%~dp0src\sdv.py" %*
)
exit /b %errorlevel%
