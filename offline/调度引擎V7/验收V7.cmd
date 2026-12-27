@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 run.py --accept
set "v7exit=%errorlevel%"
echo Exit code = %v7exit%
pause
exit /b %v7exit%
