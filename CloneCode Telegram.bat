@echo off
chcp 65001 >nul
title Clone Code Telegram
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-окружение не создано. Запусти установщик CloneCode-Setup.exe - он поставит всё сам.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" klod.py telegram
echo.
echo Бот остановлен. Код выше - причина, если она была.
pause
