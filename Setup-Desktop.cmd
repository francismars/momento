@echo off

setlocal

cd /d "%~dp0"

echo Momento Desktop - Windows x64, Python 3.13

echo Sets up packages and speech models in this folder. Initial setup needs internet.

if not exist ".venv\Scripts\python.exe" (

 py -3.13 -m venv .venv

 if errorlevel 1 goto failed

)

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

if /i not "%~1"=="unattended" pause

exit /b 0

:failed

echo Setup incomplete. Check the message above, then retry.

if /i not "%~1"=="unattended" pause

exit /b 1

