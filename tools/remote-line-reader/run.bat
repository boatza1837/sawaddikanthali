@echo off
chcp 65001 >nul
title Smart Canteen - QR and LINE Receiver
set "READER_PY=%LOCALAPPDATA%\SmartCanteenReader\.venv\Scripts\python.exe"
if not exist "%READER_PY%" (
 echo Run install.bat on this computer first.
 pause
 exit /b 1
)
"%READER_PY%" "%~dp0reader.py" 2>>"%~dp0reader-stderr.log"
if errorlevel 1 echo Reader stopped. Details: reader-error.log / reader-stderr.log
pause
