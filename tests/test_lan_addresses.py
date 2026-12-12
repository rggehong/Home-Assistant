import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import lan_addresses as lan


class AddressTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": root}))
        self.settings = Path(root, "lan_identities.json")
        self.seed = "192.168.1.25"
        self.mac = "021020304050"
        self.settings.write_text(json.dumps({self.seed: "02:10:20:30:40:50"}))

    def test_migration_preserves_identity_and_excludes_other_networks(self):
        with patch.object(lan, "_neighbors", return_value={
            self.seed: "021020304099", "192.168.2.25": self.mac, "192.168.1.70": self.mac
        }):
            self.assertEqual(lan.bound_ip(self.seed), "192.168.1.70")
            self.assertEqual(lan.candidate_ips(self.mac, self.seed), ["192.168.1.70"])

    def test_missing_neighbor_is_only_a_hint_not_a_proof(self):
        with patch.object(lan, "_neighbors", return_value={}):
            self.assertEqual(lan.bound_ip(self.seed), self.seed)
            self.assertFalse(lan.neighbor_matches(self.mac, self.seed))

    def test_rejects_conflicting_and_ambiguous_hosts(self):
        for table in ({self.seed: "021020304099"}, {self.seed: self.mac, "192.168.1.26": self.mac}):
            with patch.object(lan, "_neighbors", return_value=table), self.assertRaises(ValueError):
                lan.bound_ip(self.seed)

    def test_bad_binding_never_silently_enables_unrestricted_mode(self):
        for table in ([self.seed], {self.seed: "bad"}, {self.seed: self.mac, "192.168.1.30": self.mac}):
            self.settings.write_text(json.dumps(table))
            with self.assertRaises(ValueError):
                lan.identities()
