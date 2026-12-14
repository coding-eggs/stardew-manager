@echo off
setlocal
python -X utf8 "%~dp0src\sdv.py" %*
exit /b %errorlevel%
