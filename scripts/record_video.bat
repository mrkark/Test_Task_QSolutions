@echo off
@chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title QSolutions - Video Recorder

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH!
    echo Please install Python 3.9+ from https://python.org
    pause
    exit /b 1
)

if not "%~1"=="" (
    python python\capture_address_video.py %*
    exit /b %ERRORLEVEL%
)

:menu
echo.
echo ======================================================================
echo   QSolutions: Запись видео (Задания 1, 2 и 5)
echo ======================================================================
echo  [1] Записать видео ввода адреса (Задание 5: все компании без видео)
echo  [2] Записать видео ввода адреса для одной компании (Задание 5)
echo  [3] Записать видео ввода адреса без загрузки на сервер (--no-upload)
echo  [4] Автозапись по CSV (Задание 1: data\input.csv)
echo  [5] Интерактивная запись браузера с зумом F5 (Задание 2)
echo  [6] Синхронизировать локальные видео из video\ в Docker-БД
echo  [0] Выход
echo ======================================================================
set /p choice="Выберите режим [0-6]: "

if "%choice%"=="0" exit /b 0
if "%choice%"=="1" (
    echo.
    echo [*] Запуск Task 5: запись видео для компаний без видео в БД...
    python python\capture_address_video.py
    pause
    goto menu
)
if "%choice%"=="2" (
    echo.
    set "comp="
    set /p comp="Введите название компании (например, nutrimmun GmbH): "
    if not defined comp (
        echo [!] Название компании не указано.
        goto menu
    )
    python python\capture_address_video.py --company "%comp%" --stop-on-first
    pause
    goto menu
)
if "%choice%"=="3" (
    echo.
    set "comp="
    set /p comp="Название компании (Enter = все компании без видео): "
    if defined comp (
        python python\capture_address_video.py --company "%comp%" --stop-on-first --no-upload
    ) else (
        python python\capture_address_video.py --no-upload
    )
    pause
    goto menu
)
if "%choice%"=="4" (
    echo.
    set "srv="
    set /p srv="Загрузить на сервер http://127.0.0.1:8000 после записи? (y/n) [y]: "
    if /i "%srv%"=="n" (
        python python\capture_video.py --no-server
    ) else (
        python python\capture_video.py
    )
    pause
    goto menu
)
if "%choice%"=="5" (
    call scripts\record_interactive.bat
    goto menu
)
if "%choice%"=="6" (
    call scripts\sync_videos.bat
    goto menu
)

echo [!] Неверный выбор. Введите число от 0 до 6.
goto menu
