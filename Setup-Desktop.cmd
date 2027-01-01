@echo off

setlocal

cd /d "%~dp0"

echo Momento Desktop - Windows x64, Python 3.13

echo Sets up packages and speech models in this folder. Initial setup needs internet.

if exist ".venv\Scripts\python.exe" goto dependencies
set "localpy=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
py -3.13 -c "import sys; sys.exit(sys.maxsize < 2**32)" >nul 2>&1
if not errorlevel 1 goto launcher
if exist "%localpy%" goto localpython
if /i "%~1"=="unattended" goto missing
where winget >nul 2>&1
if errorlevel 1 goto missing
choice /c YN /n /m "Python 3.13 x64 is missing. Install it for this account using Windows Package Manager? [Y/N] "
if errorlevel 2 goto missing
if not errorlevel 1 goto missing
winget install --id Python.Python.3.13 --exact --source winget --scope user --architecture x64
if errorlevel 1 goto missing
if not exist "%localpy%" goto missing

:localpython
"%localpy%" -c "import sys; sys.exit(sys.version_info[:2] != (3,13) or sys.maxsize < 2**32)"
if errorlevel 1 goto missing
"%localpy%" -m venv .venv
if errorlevel 1 goto failed
goto dependencies

:launcher
py -3.13 -m venv .venv
if errorlevel 1 goto failed
goto dependencies

:missing
echo Install Python 3.13 x64 with the py launcher, then run Setup-Desktop.cmd again.
goto failed

:dependencies
".venv\Scripts\python.exe" -m pip install -r requirements-meetings.txt

if errorlevel 1 goto failed

if not exist tools\ffmpeg\ffmpeg.exe (

 ".venv\Scripts\python.exe" -m pip install imageio-ffmpeg==0.6.0

 if errorlevel 1 goto failed

)

".venv\Scripts\python.exe" -m pip check

if errorlevel 1 goto failed

".venv\Scripts\python.exe" -m meetings.prepare

if errorlevel 1 goto failed

echo ready>".setup-ready"
echo Ready. Launch Momento-Meetings.cmd.

if "%~1"=="" pause

exit /b 0

:failed

echo Setup incomplete. Check the message above, then retry.

if "%~1"=="" pause

exit /b 1

