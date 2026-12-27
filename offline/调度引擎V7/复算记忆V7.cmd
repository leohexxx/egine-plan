@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 run.py examples/memory.json --mode memory --evaluations 240 --out results/trials/first
if errorlevel 1 goto failed
python -B -X utf8 run.py examples/memory.json --mode memory --memory-in results/trials/first/memory-memory.record.json --replay --out results/trials/repeat
if errorlevel 1 goto failed
python -B -X utf8 run.py examples/memory_next.json --mode memory --memory-in results/trials/first/memory-memory.record.json --compare --retain --diversify --polish --evaluations 240 --out results/trials/next
if errorlevel 1 goto failed
echo OK - results\trials\next\memory_next-memory.json
pause
exit /b 0
:failed
echo Check input or Python environment.
pause
exit /b 2
