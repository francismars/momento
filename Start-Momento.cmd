@echo off
setlocal
cd /d "%~dp0"
if not exist ".setup-ready" (
    call Setup-Desktop.cmd unattended
    if errorlevel 1 (
        echo Installation incomplete. Review the error above.
        pause
        exit /b 1
    )
)
call Momento-Meetings.cmd
