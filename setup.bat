@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "CHECK=import sys,sysconfig; sys.exit(0 if sys.implementation.name=='cpython' and 12 <= sys.version_info.minor <= 15 and sys.version_info.major==3 and sysconfig.get_platform()=='win-amd64' else 1)"
if exist ".venv\Scripts\python.exe" goto verify
python -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto usepython
py -3 -I -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto missing
py -3 -I -m venv .venv
if errorlevel 1 goto fail
goto verify

:usepython
python -I -m venv .venv
if errorlevel 1 goto fail

:verify
".venv\Scripts\python.exe" -I -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto wrongenv
".venv\Scripts\python.exe" -I -m pip --version >nul 2>&1
if not errorlevel 1 goto install
".venv\Scripts\python.exe" -I -m ensurepip --upgrade
if errorlevel 1 goto fail

:install
".venv\Scripts\python.exe" -I -m pip install --only-binary=:all: -r requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -I -m pip check
if errorlevel 1 goto fail
echo LazyRef is ready. Open run.bat to launch it.
if /i not "%~1"=="--no-pause" pause
exit /b 0

:missing
echo Install 64-bit Python 3.13 or 3.14 for Windows from python.org.
echo Enable the Python launcher or add Python to PATH, then run setup.bat again.
goto fail
:wrongenv
echo The existing .venv cannot run this version. Extract a fresh copy to another folder.
:fail
echo Setup failed. See the messages above and the troubleshooting section in README.md.
if /i not "%~1"=="--no-pause" pause
exit /b 1
