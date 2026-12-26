#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."

echo "===================================================="
echo " Running Unit Tests for Web Service and API"
echo "===================================================="

if ! command -v python3 &> /dev/null; then
    echo "[ERROR] python3 could not be found."
    exit 1
fi

echo "[1/3] Running Unit Tests (pytest: zoom, cart agent, address entry, delete videos, watch, pipeline)..."
python3 -m pytest tests/test_zoom.py tests/test_magento_cart_agent.py tests/test_address_entry.py tests/test_delete_videos.py tests/test_watch.py tests/test_pipeline.py -v

echo ""
echo "[2/3] Running Task 3 Impressum & DeepSeek Tests (unittest)..."
python3 -m unittest tests/test_task3.py -v

echo ""
echo "[3/3] Running Web Service Integration Tests..."
python3 tests/test_service.py -v

echo "===================================================="
echo " Tests finished."
echo "===================================================="
