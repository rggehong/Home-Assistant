"""Isolate tests from production data directory by default."""
from tests._env import ensure_isolated_data_dir

ensure_isolated_data_dir()
