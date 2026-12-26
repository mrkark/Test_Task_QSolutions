@echo off
@chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."

echo ====================================================
echo  Running Unit Tests for Web Service and API
echo ====================================================

where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python is not installed or not in PATH!
    pause
    exit /b 1
)

echo [1/3] Running Unit Tests (pytest: zoom, cart agent, address entry, delete videos, watch, pipeline)...
python -m pytest tests/test_zoom.py tests/test_magento_cart_agent.py tests/test_address_entry.py tests/test_delete_videos.py tests/test_watch.py tests/test_pipeline.py -v
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Unit tests failed!
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [2/3] Running Task 3 Impressum & DeepSeek Tests (unittest)...
python -m unittest tests/test_task3.py -v
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Task 3 tests failed!
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [3/3] Running Web Service Video Integration Tests...
python tests/test_service.py -v

echo.
echo ====================================================
echo  Tests finished. Press any key to exit.
echo ====================================================
pause >nul
