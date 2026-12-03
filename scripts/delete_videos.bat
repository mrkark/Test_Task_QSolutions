@echo off
@chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title QSolutions - Delete Company Videos

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH!
    pause
    exit /b 1
)

if not "%~1"=="" (
    python python\delete_videos.py %*
    exit /b %ERRORLEVEL%
)

:menu
echo ======================================================================
echo   QSolutions: Удаление видео компаний из PostgreSQL (таблица videos)
echo ======================================================================
echo  [1] Показать список всех видео в БД (--list)
echo  [2] Частичное удаление: по названию компании (--company)
echo  [3] Частичное удаление: по шаблону названия (--pattern)
echo  [4] Частичное удаление: только zoomed-версии (--only-processed)
echo  [5] Полное удаление ВСЕХ видео из БД (--all)
echo  [0] Выход
echo ======================================================================
set /p choice="Выберите действие [0-5]: "

if "%choice%"=="0" exit /b 0
if "%choice%"=="1" (
    python python\delete_videos.py --list
    pause
    goto menu
)
if "%choice%"=="2" (
    set /p comp="Введите точное название компании: "
    set /p delfiles="Удалить также файлы с диска? (y/n) [n]: "
    if /i "%delfiles%"=="y" (
        python python\delete_videos.py --company "%comp%" --delete-files
    ) else (
        python python\delete_videos.py --company "%comp%"
    )
    pause
    goto menu
)
if "%choice%"=="3" (
    set /p pat="Введите подстроку/шаблон названия компании: "
    python python\delete_videos.py --pattern "%pat%" --dry-run
    python python\delete_videos.py --pattern "%pat%"
    pause
    goto menu
)
if "%choice%"=="4" (
    set /p scope="Введите название компании (или ALL для всех): "
    if /i "%scope%"=="ALL" (
        python python\delete_videos.py --all --only-processed
    ) else (
        python python\delete_videos.py --company "%scope%" --only-processed
    )
    pause
    goto menu
)
if "%choice%"=="5" (
    set /p delfiles="Удалить также файлы с диска? (y/n) [n]: "
    if /i "%delfiles%"=="y" (
        python python\delete_videos.py --all --delete-files
    ) else (
        python python\delete_videos.py --all
    )
    pause
    goto menu
)

echo [!] Неверный выбор.
goto menu
