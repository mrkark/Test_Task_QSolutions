"""Pytest configuration ensuring the project python/ directory is on sys.path."""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON_DIR = os.path.join(PROJECT_ROOT, "python")
for path in (PYTHON_DIR, PROJECT_ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)
