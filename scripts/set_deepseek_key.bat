@echo off
@chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title QSolutions - Set DeepSeek API Key

echo ======================================================================
echo   QSolutions: Сохранение DeepSeek API Key в config\.env для Docker
echo ======================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в переменной PATH.
    echo Пожалуйста, установите Python 3.9+ с https://python.org
    pause
    exit /b 1
)

python python\set_deepseek_key.py %*

echo.
pause
