@echo off
chcp 65001 >nul
title Smart Canteen - Offline Display Demo
python "%~dp0reader.py" --demo
pause
