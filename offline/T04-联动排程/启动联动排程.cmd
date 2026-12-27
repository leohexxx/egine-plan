@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "check="
if /i "%~1"=="--check" set "check=1"
set "python_cmd="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
echo 正在检查 T04 排程环境，请稍候...
if exist "..\..\..\调度算法对照\.venv\Scripts\python.exe" call :probe "..\..\..\调度算法对照\.venv\Scripts\python.exe"
if not defined python_cmd if exist ".venv\Scripts\python.exe" call :probe ".venv\Scripts\python.exe"
if not defined python_cmd call :probe python.exe
if not defined python_cmd call :probe py.exe -3
if not defined python_cmd goto missing
if defined check goto verify

"%python_cmd%" %python_args% -B -X utf8 server.py --open
if errorlevel 1 goto failed
goto done

:probe
echo 检查 %~1 %~2
"%~1" %~2 -B -X utf8 -c "import sys, engine_live, ortools; from ortools.sat.python import cp_model; from scipy.optimize import milp; cp_model.CpModel.new_int_var, cp_model.CpSolver.solve; print(sys.executable, sys.version.split()[0], 'OR-Tools', ortools.__version__)"
if errorlevel 1 exit /b 1
set "python_cmd=%~1"
set "python_args=%~2"
exit /b 0

:verify
"%python_cmd%" %python_args% -B -X utf8 -c "import server, engine_live; rows = engine_live._source()[1]; print('T04 基线人数', [p['people'] for p in server.BASES], '工序数', len(rows), '页面字节数', len(server.page()))"
if errorlevel 1 goto failed
echo 环境检查通过，未启动服务。
goto done

:missing
echo 没有找到能加载排程引擎的 Python。请先按《运行环境.md》核对文件和依赖。
echo 如缺少第三方包，可在本目录中手动执行以下命令。
echo   py -3.13 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
:failed
echo 启动或检查失败，请查看上方错误信息。
if not defined check pause
popd
exit /b 1

:done
popd
exit /b 0
