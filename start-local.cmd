@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8126
) else (
    where uv >nul 2>&1
    if errorlevel 1 (
        echo Follow the Python setup in README.md, then open this launcher again.
        pause
        exit /b 1
    )
    uv run --no-project --python 3.12 --with-requirements requirements.txt python -m uvicorn main:app --host 127.0.0.1 --port 8126
)
if errorlevel 1 pause
