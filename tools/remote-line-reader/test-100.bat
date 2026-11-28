@echo off
chcp 65001 >nul
title Smart Canteen - LINE 100 Messages Test - No Wallet Changes
python "%~dp0bootstrap.py"
if errorlevel 1 goto done
"%LOCALAPPDATA%\SmartCanteenReader\.venv\Scripts\python.exe" "%~dp0line_load_test.py" 2>>"%~dp0load-test-stderr.log"
:done
pause
