@echo off
setlocal
set "LAUNCHER_DIR=%~dp0"
if "%SQUISHY_LAUNCHER_SYNC%"=="1" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER_DIR%launch.ps1"
    exit /b %ERRORLEVEL%
)
start "" /B wscript.exe //Nologo "%LAUNCHER_DIR%launch_hidden.vbs" "%LAUNCHER_DIR%launch.ps1"
exit /b 0
