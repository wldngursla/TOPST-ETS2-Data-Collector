@echo off
setlocal
cd /d "%~dp0" || goto :fail
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv || goto :fail
    ) else (
        py -3 -m venv .venv || goto :fail
    )
)
".venv\Scripts\python.exe" -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 11) else 1)" || goto :fail
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt || goto :fail
echo Installation complete. Run start.bat.
exit /b 0

:fail
echo Installation failed. Check the error above and install Windows Python 3.11 or later with Tcl/Tk.
pause
exit /b 1
