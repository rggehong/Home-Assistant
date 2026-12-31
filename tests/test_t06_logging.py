"""Keep fallback logging observable without exposing request or vendor data."""
import ast
import logging
from pathlib import Path
import unittest
from unittest.mock import patch

import tests._env  # noqa: F401
from app import main  # noqa: F401 - initialize shared service bindings
from app.core.logging import get_logger
from app.routers import web_auth


class LoggingContracts(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / "app"
        cls.silent = []
        cls.legacy = []
        for path in root.rglob("*.py"):
            if "sgcc" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.ExceptHandler) and len(node.body) == 1
                        and isinstance(node.body[0], ast.Pass)):
                    cls.silent.append((path.name, node.lineno))
                if (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "getLogger"
                        and node.args and str(getattr(node.args[0], "value", "")).startswith("gree_home.")):
                    cls.legacy.append((path.name, node.lineno))

    def test_no_silent_handlers(self):
        self.assertEqual(self.silent, [])

    def test_no_legacy_loggers(self):
        self.assertEqual(self.legacy, [])

    def test_format_before_scrubbing_and_keep_numeric_formats(self):
        log = get_logger("log_contract")
        self.assertIs(log, get_logger("log_contract"))
        marker = "do-not-emit"
        with self.assertLogs(log, level=logging.DEBUG) as messages:
            log.debug("status=%d Authorization: Bearer %s", 503, marker)
            log.info("token=%s", marker)
            log.warning("response: %s", {"password": marker})
        self.assertNotIn(marker, str(messages.output))
        self.assertIn("status=503", messages.output[0])

    async def test_diagnostic_fallback_logs_type_without_exception_message(self):
        with patch.object(web_auth.container.automation_engine.store, "rule_counts",
                          side_effect=RuntimeError("do-not-emit")), self.assertLogs("smarthome", "DEBUG") as logs:
            result = await web_auth.system_diagnostics()
        self.assertIsNone(result["schedulers"]["automation_rules"])
        self.assertIn("RuntimeError", str(logs.output))
        self.assertNotIn("do-not-emit", str(logs.output))
