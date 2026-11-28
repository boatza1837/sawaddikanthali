@echo off
chcp 65001 >nul
python "%~dp0bootstrap.py"
if errorlevel 1 goto failed
echo Installed. Open run.bat on the LINE computer.
pause
exit /b 0
:failed
echo Installation failed. Existing FlowTrack files were not changed.
echo Details: install.log
pause
exit /b 1
