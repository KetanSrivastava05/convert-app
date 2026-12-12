@echo off
setlocal
rem ---------------------------------------------------------------
rem  Convert App - one-time setup
rem  Creates a private Python environment in %LOCALAPPDATA% and
rem  installs everything the app needs.
rem ---------------------------------------------------------------
set "VENV=%LOCALAPPDATA%\convert_app\venv"

where python >nul 2>nul
if errorlevel 1 (
    echo Python 3.10+ is required. Install it from https://www.python.org/downloads/ and tick "Add to PATH".
    pause
    exit /b 1
)

if not exist "%VENV%\Scripts\python.exe" (
    echo Creating environment in "%VENV%" ...
    python -m venv "%VENV%" || goto :fail
)

rem Trust the same certificates Windows trusts (works behind HTTPS-scanning antivirus/proxies)
set "CA=%LOCALAPPDATA%\convert_app\ca-bundle.pem"
"%VENV%\Scripts\python.exe" "%~dp0scripts\win_ca_bundle.py" "%CA%" || goto :fail

echo Installing packages ...
"%VENV%\Scripts\python.exe" -m pip install --cert "%CA%" --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --cert "%CA%" -r "%~dp0requirements.txt" || goto :fail

echo.
echo Setup complete. Run start.bat to launch Convert App (it lives in the system tray).
exit /b 0

:fail
echo.
echo Setup failed - see the messages above.
pause
exit /b 1
