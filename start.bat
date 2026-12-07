@echo off
setlocal
pushd "%~dp0"
where pwsh.exe >nul 2>&1
if errorlevel 1 (
    powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-all.ps1" %*
) else (
    pwsh.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-all.ps1" %*
)
set "startup_exit=%errorlevel%"
popd
if not "%startup_exit%"=="0" (
    echo.
    echo Startup failed. See the message above and logs in data\.
    pause
)
exit /b %startup_exit%
