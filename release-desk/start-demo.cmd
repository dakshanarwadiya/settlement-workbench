@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto launch_py
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto launch_python
uv run --no-project --python 3.12 python -c "import sys" >nul 2>&1
if not errorlevel 1 goto launch_uv
echo Install Python 3.11 or newer, or install uv to run this demo.
set "demo_status=1"
goto finish
:launch_py
py -3 demo.py %*
goto result
:launch_uv
uv run --no-project --python 3.12 python demo.py %*
goto result
:launch_python
python demo.py %*
:result
set "demo_status=%errorlevel%"
:finish
popd
if not "%demo_status%"=="0" if "%~1"=="" pause
exit /b %demo_status%
