"""Ensure tests never read or write the production data directory."""
from __future__ import annotations

import atexit
import os
import tempfile
from pathlib import Path

_TEST_DATA_DIR: tempfile.TemporaryDirectory | None = None


def ensure_isolated_data_dir() -> str:
    global _TEST_DATA_DIR
    if _TEST_DATA_DIR is None:
        _TEST_DATA_DIR = tempfile.TemporaryDirectory(prefix="smarthome-tests-")
        atexit.register(_TEST_DATA_DIR.cleanup)
        root = Path(_TEST_DATA_DIR.name)
        # Tests patch the legacy variable per case. Do not let a higher-priority
        # service environment override it or initialize vendor stores at import.
        os.environ.pop("SMARTHOME_DATA_DIR", None)
        os.environ.update(
            GREE_DATA_DIR=str(root),
            EZVIZ_DATA_DIR=str(root / "ezviz"),
            XIAOMI_SCALE_HISTORY_PATH=str(root / "history.jsonl"),
            XIAOMI_SCALE_PREFERENCES_PATH=str(root / "preferences.json"),
        )
    return _TEST_DATA_DIR.name


ensure_isolated_data_dir()
