"""Ensure tests never read or write the production data directory."""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile

_TEST_DATA_DIR: str | None = None


def ensure_isolated_data_dir() -> str:
    global _TEST_DATA_DIR
    existing = os.environ.get("GREE_DATA_DIR")
    if existing:
        return existing
    if _TEST_DATA_DIR is None:
        _TEST_DATA_DIR = tempfile.mkdtemp(prefix="gree-ac-control-tests-")
        atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)
    os.environ["GREE_DATA_DIR"] = _TEST_DATA_DIR
    return _TEST_DATA_DIR


ensure_isolated_data_dir()
