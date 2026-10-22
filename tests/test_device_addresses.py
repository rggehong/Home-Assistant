import os
import unittest
from pathlib import Path
from unittest.mock import patch


class DeviceAddressTests(unittest.TestCase):
    def test_opple_default_and_pages_use_discovered_address(self):
        with patch.dict(os.environ, {}, clear=True):
            from app import opple

            self.assertEqual(opple.OPPLE_IP, "192.168.0.122")

        static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
        self.assertIn("192.168.0.122", (static_dir / "h5.html").read_text(encoding="utf-8"))
        self.assertIn("192.168.0.122", (static_dir / "index.html").read_text(encoding="utf-8"))

    def test_second_tmall_speaker_uses_mac_verified_address(self):
        from app.tmall import TMALL_DEVICES

        ips = [item["ip"] for item in TMALL_DEVICES]
        self.assertEqual(ips, ["192.168.0.113", "192.168.0.120"])


if __name__ == "__main__":
    unittest.main()
