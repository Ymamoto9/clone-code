@echo off
chcp 65001 >nul
title Clone Code
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Python-окружение не создано. Запусти установщик CloneCode-Setup.exe - он поставит всё сам.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" klod.py app
