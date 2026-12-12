@echo off
setlocal
rem Builds dist\ConvertApp\ConvertApp.exe and dist\ConvertApp-Windows.zip
rem Needs setup.bat to have been run once, plus:  pip install pyinstaller
set "PY=%LOCALAPPDATA%\convert_app\venv\Scripts\python.exe"
cd /d "%~dp0"

"%PY%" scripts\make_icon.py || goto :fail
"%PY%" -m PyInstaller --noconfirm --clean --distpath "%LOCALAPPDATA%\convert_app\dist" --workpath "%LOCALAPPDATA%\convert_app\build" ConvertApp.spec || goto :fail
copy /y "FRIENDS_README.txt" "%LOCALAPPDATA%\convert_app\dist\ConvertApp\README.txt" >nul

powershell -NoProfile -Command "Compress-Archive -Force -Path '%LOCALAPPDATA%\convert_app\dist\ConvertApp' -DestinationPath '%LOCALAPPDATA%\convert_app\dist\ConvertApp-Windows.zip'; (Get-FileHash '%LOCALAPPDATA%\convert_app\dist\ConvertApp-Windows.zip' -Algorithm SHA256).Hash" || goto :fail
echo.
echo Built: %LOCALAPPDATA%\convert_app\dist\ConvertApp-Windows.zip
exit /b 0

:fail
echo Build failed.
exit /b 1
