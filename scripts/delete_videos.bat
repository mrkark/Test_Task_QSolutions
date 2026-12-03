@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title QSolutions - Delete Company Videos

where python >nul 2>nul
if errorlevel 1 goto no_python

if not "%~1"=="" goto cli_mode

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
set "choice="
set /p choice="Выберите действие [0-5]: "

if "%choice%"=="0" exit /b 0
if "%choice%"=="1" goto opt_1
if "%choice%"=="2" goto opt_2
if "%choice%"=="3" goto opt_3
if "%choice%"=="4" goto opt_4
if "%choice%"=="5" goto opt_5

echo [!] Неверный выбор.
goto menu

:no_python
echo [ERROR] Python is not installed or not in PATH!
pause
exit /b 1

:cli_mode
python python\delete_videos.py %*
exit /b %ERRORLEVEL%

:opt_1
python python\delete_videos.py --list
pause
goto menu

:opt_2
set "comp="
set "delfiles="
set /p comp="Введите точное название компании: "
set /p delfiles="Удалить также файлы с диска? (y/n) [n]: "
if /i "%delfiles%"=="y" goto opt_2_files
python python\delete_videos.py --company "%comp%"
goto opt_done

:opt_2_files
python python\delete_videos.py --company "%comp%" --delete-files
goto opt_done

:opt_3
set "pat="
set /p pat="Введите подстроку/шаблон названия компании: "
python python\delete_videos.py --pattern "%pat%" --dry-run
python python\delete_videos.py --pattern "%pat%"
goto opt_done

:opt_4
set "scope="
set /p scope="Введите название компании (или ALL для всех): "
if /i "%scope%"=="ALL" goto opt_4_all
python python\delete_videos.py --company "%scope%" --only-processed
goto opt_done

:opt_4_all
python python\delete_videos.py --all --only-processed
goto opt_done

:opt_5
set "delfiles="
set /p delfiles="Удалить также файлы с диска? (y/n) [n]: "
if /i "%delfiles%"=="y" goto opt_5_files
python python\delete_videos.py --all
goto opt_done

:opt_5_files
python python\delete_videos.py --all --delete-files
goto opt_done

:opt_done
pause
goto menu
