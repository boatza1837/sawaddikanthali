@echo off
chcp 65001 >nul
set "LOCAL_READER=%LOCALAPPDATA%\SmartCanteenReader"
if not exist "%LOCAL_READER%\.venv\Scripts\python.exe" python -m venv "%LOCAL_READER%\.venv"
if errorlevel 1 goto failed
"%LOCAL_READER%\.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto failed
echo Installed. Open run.bat on the LINE computer.
pause
exit /b 0
:failed
echo Installation failed. Existing FlowTrack files were not changed.
pause
exit /b 1
