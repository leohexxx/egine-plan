@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "mode=--open"
if /i "%~1"=="--check" set "mode=--check"
set "python_cmd="
set "python_args="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
echo 正在检查 V8.5 自适应调度环境，请稍候...
if exist "..\..\..\调度算法对照\.venv\Scripts\python.exe" call :probe "..\..\..\调度算法对照\.venv\Scripts\python.exe"
if not defined python_cmd if exist ".venv\Scripts\python.exe" call :probe ".venv\Scripts\python.exe"
if not defined python_cmd call :probe python.exe
if not defined python_cmd call :probe py.exe -3
if not defined python_cmd goto missing
"%python_cmd%" %python_args% -B -X utf8 serve85.py %mode%
if errorlevel 1 goto failed
popd
exit /b 0

:probe
"%~1" %~2 -B -X utf8 -c "import sys, ortools, numpy, scipy; from ortools.sat.python import cp_model; from scipy.optimize import milp; cp_model.CpModel.new_int_var, cp_model.CpSolver.solve; print(sys.executable, sys.version.split()[0], 'OR-Tools', ortools.__version__)"
if errorlevel 1 exit /b 1
set "python_cmd=%~1"
set "python_args=%~2"
exit /b 0

:missing
echo 未找到含 OR-Tools 和 SciPy 的 Python。请先检查解压目录和运行环境。
echo 也可直接打开同目录的 V8.5借调调度.html 查看离线对比。
:failed
echo 启动或检查失败，请查看上方错误。
if /i not "%mode%"=="--check" pause
popd
exit /b 1
