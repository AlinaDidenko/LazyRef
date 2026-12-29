@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.bat in this folder first.
    goto fail
)
".venv\Scripts\python.exe" -B -X utf8 app.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo LazyRef could not start. See README.md for help.
if /i not "%~1"=="--no-pause" pause
exit /b 1
