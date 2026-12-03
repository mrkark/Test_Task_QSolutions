@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title QSolutions - Video Recorder

where python >nul 2>nul
if errorlevel 1 goto no_python

if not "%~1"=="" goto cli_mode

:menu
echo.
echo ======================================================================
echo   QSolutions: Запись видео (Задания 1, 2 и 5)
echo ======================================================================
echo  [1] Записать видео ввода адреса (Задание 5: новые компании без видео)
echo  [2] Записать видео ввода адреса для одной компании (Задание 5)
echo  [3] Записать видео ввода адреса без загрузки на сервер (--no-upload)
echo  [4] Повторить запись для компаний с прошлыми ошибками (--retry-failed)
echo  [5] Автозапись по CSV (Задание 1: data\input.csv)
echo  [6] Интерактивная запись браузера с зумом F5 (Задание 2)
echo  [7] Синхронизировать локальные видео из video\ в Docker-БД
echo  [0] Выход
echo ======================================================================
set "choice="
set /p choice="Выберите режим [0-7]: "

if "%choice%"=="0" exit /b 0
if "%choice%"=="1" goto mode_1
if "%choice%"=="2" goto mode_2
if "%choice%"=="3" goto mode_3
if "%choice%"=="4" goto mode_4
if "%choice%"=="5" goto mode_5
if "%choice%"=="6" goto mode_6
if "%choice%"=="7" goto mode_7

echo [!] Неверный выбор. Введите число от 0 до 7.
goto menu

:cli_mode
python python\capture_address_video.py %*
exit /b %ERRORLEVEL%

:no_python
echo [ERROR] Python is not installed or not in PATH!
echo Please install Python 3.9+ from https://python.org
pause
exit /b 1

:mode_1
echo.
call :ensure_db
if errorlevel 1 goto after_run
echo [*] Запуск Task 5: запись видео для новых компаний без видео в БД...
python python\capture_address_video.py
goto after_run

:mode_2
echo.
call :ensure_db
if errorlevel 1 goto after_run
set "comp="
set /p comp="Введите название компании (например, nutrimmun GmbH): "
if not defined comp goto missing_comp
python python\capture_address_video.py --company "%comp%" --stop-on-first
goto after_run

:missing_comp
echo [!] Название компании не указано.
goto menu

:mode_3
echo.
call :ensure_db
if errorlevel 1 goto after_run
set "comp="
set /p comp="Название компании (Enter = все новые компании без видео): "
if defined comp python python\capture_address_video.py --company "%comp%" --stop-on-first --no-upload
if not defined comp python python\capture_address_video.py --no-upload
goto after_run

:mode_4
echo.
call :ensure_db
if errorlevel 1 goto after_run
echo [*] Повторная попытка записи для компаний со статусом failed...
python python\capture_address_video.py --retry-failed
goto after_run

:mode_5
echo.
set "srv="
set /p srv="Загрузить на сервер http://127.0.0.1:8000 после записи? (y/n) [y]: "
if /i "%srv%"=="n" goto mode_5_no_srv
python python\capture_video.py
goto after_run

:mode_5_no_srv
python python\capture_video.py --no-server
goto after_run

:mode_6
call scripts\record_interactive.bat
goto after_run

:mode_7
call scripts\sync_videos.bat
goto after_run

:after_run
echo.
set "next_act="
set /p next_act="Введите M для возврата в меню (или Enter для выхода): "
if /i "%next_act%"=="M" goto menu
exit /b 0

:ensure_db
python -c "import socket; s=socket.create_connection(('127.0.0.1', 5432), 1.5); s.close()" >nul 2>nul
if not errorlevel 1 exit /b 0
echo [!] PostgreSQL на localhost:5432 не отвечает. Проверяю Docker...
docker info >nul 2>nul
if errorlevel 1 goto db_docker_down
echo [*] Docker запущен. Поднимаю контейнеры db и web...
if exist "config\.env" docker compose --env-file config\.env -f docker/docker-compose.yml up -d
if not exist "config\.env" docker compose -f docker/docker-compose.yml up -d
if errorlevel 1 exit /b 1
exit /b 0

:db_docker_down
echo [ERROR] Docker Desktop не запущен, а PostgreSQL на порту 5432 недоступен!
echo [*] Запустите Docker Desktop и повторите попытку (или выполните scripts\docker_setup.bat).
exit /b 1
