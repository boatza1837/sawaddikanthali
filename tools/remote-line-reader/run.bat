@echo off
chcp 65001 >nul
title Smart Canteen - QR and LINE Receiver
python "%~dp0bootstrap.py" --run 2>>"%~dp0reader-stderr.log"
if errorlevel 1 echo Setup or reader stopped. Details: install.log / reader-error.log / reader-stderr.log
pause
