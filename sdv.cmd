@echo off
setlocal
python -X utf8 "%~dp0sdv.py" %*
exit /b %errorlevel%
