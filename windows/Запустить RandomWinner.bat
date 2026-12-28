@echo off
chcp 65001 >nul
title RandomWinner
cd /d "%~dp0"

if not exist "windows\start.py" echo Сначала распакуйте архив: правая кнопка мыши - Извлечь все.
if not exist "windows\start.py" pause
if not exist "windows\start.py" exit /b 1

set "PY="
set "CHECK=import sys; sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))"
py -3.12 -c "%CHECK%" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3 -c "%CHECK%" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "%CHECK%" >nul 2>&1 && set "PY=python"

if not defined PY echo Не найден Python 3.12. Установите его по инструкции и запустите этот файл снова.
if not defined PY pause
if not defined PY exit /b 1

%PY% "windows\start.py"
if errorlevel 1 pause
