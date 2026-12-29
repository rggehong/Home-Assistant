"""Phase P7 engineering documentation & code hygiene verification tests."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestP7DocsAndStandards(unittest.TestCase):
    def test_complete_engineering_doc_suite_exists(self):
        required = [
            ROOT / "AGENTS.md",
            ROOT / "CHANGELOG.md",
            ROOT / "pyproject.toml",
            ROOT / "config.example.env",
            ROOT / "docs" / "architecture.md",
            ROOT / "docs" / "coding-standard.md",
            ROOT / "docs" / "device-integration.md",
            ROOT / "docs" / "device-capabilities.md",
            ROOT / "docs" / "automation-engine.md",
            ROOT / "docs" / "api-standard.md",
            ROOT / "docs" / "testing.md",
            ROOT / "docs" / "deployment.md",
            ROOT / "docs" / "technical-debt.md",
        ]
        for path in required:
            self.assertTrue(path.exists(), f"Missing required engineering doc: {path.relative_to(ROOT)}")
            self.assertGreater(path.stat().st_size, 100, f"Engineering doc is unexpectedly empty: {path.name}")

    def test_main_has_no_silent_except_pass(self):
        main_src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("except Exception:\n            pass", main_src)
        self.assertNotIn("except Exception:\n        pass", main_src)


if __name__ == "__main__":
    unittest.main()
