@echo off
setlocal
cd /d "%~dp0"
set "P=.venv\Scripts\python.exe"
if not exist "%P%" set "P=python"
"%P%" -B -X utf8 qa.py || goto failed
"%P%" -B -X utf8 verify.py || goto failed
"%P%" -B -X utf8 timelines.py || goto failed
"%P%" -B -X utf8 report.py || goto failed
echo OK - replay and report completed.
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo Replay failed. Check README.md and the messages above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
