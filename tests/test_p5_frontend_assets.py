"""Phase P5 frontend asset integrity, JS syntax, and design-token governance tests."""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


class TestP5FrontendAssets(unittest.TestCase):
    def test_all_js_files_pass_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in test environment")
        js_files = sorted(STATIC_DIR.rglob("*.js"))
        self.assertGreaterEqual(len(js_files), 15)
        for js in js_files:
            proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"JS syntax error in {js.name}: {proc.stderr}")

    def test_html_referenced_static_assets_exist(self):
        asset_re = re.compile(r'(?:src|href)="/static/([^"?#]+)')
        for html_name in ("h5.html", "index.html", "admin/index.html"):
            html_path = STATIC_DIR / html_name
            content = html_path.read_text(encoding="utf-8")
            refs = asset_re.findall(content)
            self.assertGreater(len(refs), 5, f"No static assets found in {html_name}")
            for rel in refs:
                target = STATIC_DIR / rel
                self.assertTrue(target.exists(), f"Missing static asset {rel} referenced by {html_name}")
            self.assertIn("ui_utils.js", refs, f"ui_utils.js should be loaded in {html_name}")

    def test_index_html_has_no_legacy_gree_meta_description(self):
        content = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("格力空调局域网控制台", content)

    def test_design_tokens_define_core_variables(self):
        css = (STATIC_DIR / "design_tokens.css").read_text(encoding="utf-8")
        for token in ("--ds-bg-page", "--ds-surface-card", "--ds-text-primary", "--ds-brand", "--ds-border"):
            self.assertIn(token, css)

    def test_ui_utils_runtime_behavior(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in test environment")
        script = (
            f"require({str(STATIC_DIR / 'ui_utils.js')!r});"
            "const u = globalThis.SmartHomeUI;"
            "if (!u) process.exit(2);"
            "if (u.escHtml('<img onerror=1>') !== '&lt;img onerror=1&gt;') process.exit(3);"
            "if (u.formatError({detail: '权限不足'}) !== '权限不足') process.exit(4);"
            "if (u.formatError({}) !== '操作失败，请稍后重试') process.exit(5);"
            "if (u.statusTone('confirmed') !== 'success') process.exit(6);"
            "if (u.statusTone('failed') !== 'danger') process.exit(7);"
            "console.log('UI_UTILS_OK');"
        )
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, f"ui_utils runtime check failed: {proc.stderr}")
        self.assertIn("UI_UTILS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
