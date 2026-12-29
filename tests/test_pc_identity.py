"""PC-13 identity tests. Ephemeral passwords, an isolated SQLite db and no device IO."""
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from app import admin_db, admin_identity as ids, admin_resources
from app.core import auth
from app.core.container import AppContainer
from app.routers import identity as api


class IdentityTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "admin.db"
        self.enterContext(patch.object(admin_db, "database", return_value=path))
        self.enterContext(patch.object(admin_resources, "container", AppContainer(registry=SimpleNamespace(cached=lambda: []))))
        self.secret = secrets.token_urlsafe(30)
        self.enterContext(patch.dict(os.environ, SMARTHOME_API_TOKEN=secrets.token_urlsafe(30),
                                     SMARTHOME_WEB_PASSWORD=self.secret, SMARTHOME_SESSION_SECRET=secrets.token_urlsafe()))
        admin_db.migrate(path)
        self.owner = ids.load_principal("legacy")
        self.password = self.make_password()

    @staticmethod
    def make_password():
        return secrets.token_urlsafe(23) + "Zz7?"

    def create(self, name="alice", role="member", actor=None, **fields):
        payload = api.Create(username=name, name=name, role=role, password=self.password, **fields)
        request = Request({"type": "http", "state": {"principal": actor or self.owner}})
        return api.create(request, payload)["id"]

    def test_legacy_auth_compatible(self):
        self.assertEqual([], ids.directory(self.owner)["sessions"])
        old_cookie = auth._session_value(int(time.time()) + 60)
        self.assertTrue(ids.session(old_cookie))
        self.assertTrue(ids.session(old_cookie, logout=True))
        self.assertIsNone(ids.session(old_cookie))
        self.assertFalse(ids.session("v1:0:invalid"))
        _, cookie, _ = ids.login("", self.secret, 60)
        self.assertEqual("legacy", ids.session(cookie)["id"])
        self.assertEqual("super", ids.session(cookie, logout=True)["role"])
        self.assertIsNone(ids.session(cookie))
        with patch.object(admin_db, "database", return_value=admin_db.database().with_name("absent.db")):
            _, legacy, _ = ids.login("", self.secret, 60)
            self.assertTrue(auth._valid_session(legacy))
            self.assertFalse(admin_db.database().exists())

    def test_no_secrets_and_per_session_revocation(self):
        uid = self.create()
        _, first, _ = ids.login("Alice", self.password, 900)
        _, second, _ = ids.login("alice", self.password, 900)
        directory = ids.directory(self.owner)
        self.assertEqual(2, len(directory["sessions"]))
        self.assertNotIn(first, json.dumps(directory))
        self.assertNotIn(self.password, json.dumps(directory))
        self.assertIsNotNone(ids.load_principal(uid)["last_login"])
        with admin_db.connection() as db:
            self.assertNotIn(self.password, db.execute("SELECT password_hash FROM admin_users").fetchone()[0])
            self.assertNotIn(first, [r[0] for r in db.execute("SELECT digest FROM admin_sessions")])
        ids.revoke(self.owner, ids.session(first)["session_id"])
        self.assertIsNone(ids.session(first))
        self.assertEqual(uid, ids.session(second)["id"])
        new = self.make_password()
        ids.reset_password(self.owner, uid, new)
        self.assertIsNone(ids.session(second))
        self.assertIsNone(ids.login("alice", self.password, 90))
        self.assertTrue(ids.login("alice", new, 90))

    def test_user_revocation_role_and_last_admin(self):
        uid = self.create()
        _, cookie, _ = ids.login("alice", self.password, 600)
        ids.save_role(self.owner, "member", ["device.view"])
        self.assertEqual(["device.view"], ids.load_principal(uid)["permissions"])
        self.assertIsNone(ids.session(cookie))
        ids.save_user(self.owner, {"enabled": False}, uid)
        self.assertIsNone(ids.load_principal(uid))
        self.assertIsNone(ids.login("alice", self.password, 600))
        for action, args in (
            (ids.save_user, (self.owner, {"enabled": False}, "legacy")),
            (ids.save_role, (self.owner, "super", [])),
            (ids.save_role, (self.owner, "viewer", ["device.control", "device.view"])),
            (ids.save_role, (self.owner, "member", ["timer.manage", "device.view"])),
            (ids.save_role, (self.owner, "manager", [])),
        ):
            with self.assertRaises(HTTPException):
                action(*args)

    def test_guest_expiry_caps_session_and_queued_principal(self):
        expires = int(time.time()) + 60
        uid = self.create(role="guest", expires_at=expires, devices=["tv"])
        _, cookie, actual = ids.login("alice", self.password, 6000)
        self.assertEqual(expires, actual)
        with patch.object(ids.time, "time", return_value=expires):
            self.assertIsNone(ids.session(cookie))
            self.assertIsNone(ids.load_principal(uid))
        with self.assertRaises(HTTPException):
            ids.save_user(self.owner, {"expires_at": None}, uid)

    def test_registration_constraints(self):
        with self.assertRaises(ValidationError):
            api.Create(username=" ", role="member", name="name", password=self.password)
        with self.assertRaises(ValidationError):
            api.Edit(all_devices=True)
        with self.assertRaises(HTTPException):
            ids.password_hash(secrets.token_hex(3))
        self.create()
        for username, params in (("Alice", {}), ("legacy", {}), ("bad", {"devices": ["unknown"]}),
                                 ("invalid", {"role": "guest"})):
            with self.assertRaises(HTTPException):
                self.create(name=username, **params)

    def test_manager_cannot_delegate_or_reset_above_own_scope(self):
        manager = ids.load_principal(self.create(name="operator", role="manager"))
        uid = self.create(actor=manager, devices=["tv"])
        with self.assertRaises(HTTPException):
            self.create(name="root", role="super", actor=manager)
        with self.assertRaises(HTTPException):
            ids.save_user(manager, {"role": "manager"}, uid)
        with self.assertRaises(HTTPException):
            ids.save_user(manager, {"name": "new"}, manager["id"])
        with self.assertRaises(HTTPException):
            ids.save_role(manager, "guest", ["device.view"])
        ids.save_role(self.owner, "member", ["device.view", "video.live"])
        with self.assertRaises(HTTPException):
            ids.reset_password(manager, uid, self.make_password())
        self.assertNotIn(uid, {u["id"] for u in ids.directory(manager)["users"]})

    def test_dynamic_room_and_device_grants(self):
        with admin_db.connection() as db:
            room = admin_resources.catalog(db)[0]["tv"]["room_id"]
        uid = self.create(rooms=[room], devices=["purifier"])
        actor = ids.load_principal(uid)
        self.assertTrue({"tv", "purifier"}.issubset(ids.visible_devices(actor)))
        self.assertIsNone(ids.visible_devices(self.owner))
        with admin_db.connection(write=True) as db:
            admin_resources.update_device(db, "tv", {"hidden": True})
            admin_resources.update_device(db, "purifier", {"enabled": False})
        self.assertFalse({"tv", "purifier"}.intersection(ids.visible_devices(actor)))

    def test_every_auth_success_invokes_policy(self):
        self.create()
        _, cookie, _ = ids.login("alice", self.password, 600)
        request = Request({"type": "http"})
        with patch("app.admin_policy.authorize") as authorize:
            for token, session, role in ((None, cookie, "member"),
                                         (None, auth._session_value(int(time.time()) + 60), "super"),
                                         (auth._api_token(), None, "super")):
                auth.require_token(request, None, token, session)
                self.assertEqual(role, request.state.principal["role"])
                authorize.assert_called_with(request, request.state.principal)
        with self.assertRaises(HTTPException):
            auth.require_token(request, None, None, None)
