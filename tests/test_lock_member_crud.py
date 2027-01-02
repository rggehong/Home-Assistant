"""Unit tests for Smart Lock family member CRUD & credential linking."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import tests._env  # noqa: F401
from app.smart_lock.client import SmartLockError, _assert_authorized_write_request
from app.smart_lock.service import SmartLockService
from app.smart_lock.store import SmartLockStore


class SmartLockMemberCrudTests(unittest.TestCase):
    def test_authorized_write_allowlist(self) -> None:
        _assert_authorized_write_request("POST", "/api/locks/ABC123/federal_users")
        _assert_authorized_write_request("PUT", "/api/locks/ABC123/federal_users/7/alias")
        _assert_authorized_write_request("DELETE", "/api/locks/ABC123/federal_users/7")
        _assert_authorized_write_request("PUT", "/api/locks/ABC123/users/CARD/10/federal_user_id")
        _assert_authorized_write_request("PUT", "/api/locks/ABC123/users/CARD/10/alias")
        with self.assertRaises(SmartLockError):
            _assert_authorized_write_request("DELETE", "/api/locks/ABC123/users/CARD/10")
        with self.assertRaises(SmartLockError):
            _assert_authorized_write_request("POST", "/api/locks/ABC123/unlock")

    def test_store_and_service_member_crud(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "smart_lock.db"
            vault_path = Path(td) / "vault.json"
            media_dir = Path(td) / "media"
            store = SmartLockStore(db_path=db_path)
            svc = SmartLockService(store=store, data_dir=Path(td))
            dev_id = "lock:testmember01"
            store.upsert_device(
                **{
                    "device_id": dev_id,
                    "vendor_did": "AABBCCDD1122",
                    "group_id": "g1",
                    "group_name": "我的家",
                    "name": "测试门锁",
                    "brand": "优智云家",
                    "model": "4",
                    "product_id": "65316",
                    "product_key": "100200001604",
                    "verify_flag": True,
                }
            )
            store.upsert_users(
                dev_id,
                [
                    {
                        "auth_method": "CARD",
                        "user_slot_id": "10",
                        "vendor_alias": "NFC2",
                        "role": "member",
                        "federal_user_id": "",
                    }
                ],
            )

            svc.ensure_access_token = AsyncMock(return_value="tok_test")  # type: ignore[method-assign]
            svc.is_authorized = lambda: False  # type: ignore[method-assign]
            svc.client.create_federal_user = AsyncMock(return_value={"id": "9", "alias": "爷爷"})  # type: ignore[method-assign]
            svc.client.update_federal_user_alias = AsyncMock(return_value=True)  # type: ignore[method-assign]
            svc.client.link_lock_user_federal = AsyncMock(return_value=True)  # type: ignore[method-assign]
            svc.client.delete_federal_user = AsyncMock(return_value=True)  # type: ignore[method-assign]

            principal = {"id": "admin1", "name": "管理员", "role": "super"}

            async def _flow() -> None:
                c = await svc.create_family_member(device_id=dev_id, alias="爷爷", principal=principal)
                self.assertTrue(c["ok"])
                self.assertEqual(c["federal_user_id"], "9")
                self.assertEqual(len(c["members"]["federal_users"]), 1)

                r = await svc.rename_family_member(device_id=dev_id, federal_user_id="9", alias="外公2", principal=principal)
                self.assertTrue(r["ok"])
                self.assertEqual(r["members"]["federal_users"][0]["alias"], "外公2")

                l = await svc.link_user_to_family_member(
                    device_id=dev_id,
                    auth_method="CARD",
                    user_slot_id="10",
                    federal_user_id="9",
                    principal=principal,
                )
                self.assertTrue(l["ok"])
                self.assertEqual(l["user"]["federal_user_id"], "9")
                self.assertEqual(len(l["members"]["federal_users"][0]["credentials"]), 1)
                self.assertEqual(len(l["members"]["ungrouped_users"]), 0)

                d = await svc.delete_family_member(device_id=dev_id, federal_user_id="9", principal=principal)
                self.assertTrue(d["ok"])
                self.assertEqual(len(d["members"]["federal_users"]), 0)
                self.assertEqual(len(d["members"]["ungrouped_users"]), 1)
                self.assertEqual(d["members"]["ungrouped_users"][0]["federal_user_id"], "")

            asyncio.run(_flow())


if __name__ == "__main__":
    unittest.main()
