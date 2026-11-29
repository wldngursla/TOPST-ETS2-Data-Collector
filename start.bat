@echo off
setlocal
cd /d "%~dp0" || goto :fail
if not exist ".venv\Scripts\python.exe" (
    echo Run install.bat first.
    goto :fail
)
set PYTHONUTF8=1
".venv\Scripts\python.exe" pc1_collection_sender.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo PC1 Data Collector could not start. Check the error above.
pause
exit /b 1
