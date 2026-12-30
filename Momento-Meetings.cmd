@echo off

cd /d "%~dp0"

if exist "installed.flag" set "MOMENTO_DATA=%LOCALAPPDATA%\Momento\data"
if not exist ".venv\Scripts\pythonw.exe" (

 echo Run Setup-Desktop.cmd in this folder first.

 pause

 exit /b 1

)

start "" ".venv\Scripts\pythonw.exe" -m meetings

