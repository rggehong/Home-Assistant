"""Offline contract checks for the AI-LiNK DR1600HF2 adapter."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from app.purifier import PurifierController, PurifierError, PurifierLoginRequest, PurifierSmsRequest
from app.purifier_data import CHINA


HOME = "/appDevice/getHomepageV2"
DETAIL = "/appDevice/getDeviceCurrInfo"
MODEL = "DR1600HF2"


def home(*entries, room_devices=()):
    return {"status": 200, "info": {
        "devInfoItemInfoList": list(entries),
        "roomInfoItemInfoList": [{"roomName": "厨房", "deviceList": list(room_devices)}],
    }}


def report(device_id="d1", model=MODEL, **overrides):
    readings = {
        "supTds": 1, "nowTDS": 14, "passTDS": 224, "hotWaterTemp": 96,
        "waterDayUse": 14.6, "filterGrade": 2, "filterLifetime1": 91,
        "filterLifetime2": 35, "filterLifetime3": 0, **overrides,
    }
    return {
        "profile": {"deviceType": model, "deviceId": device_id,
                    "eventTime": datetime.now(CHINA).strftime("%Y-%m-%d %H:%M:%S")},
        "events": [{"identifier": "post", "name": "属性上报", "outputData": readings}],
    }


def entry(device_id="d1", model=MODEL, **overrides):
    return {
        "deviceId": device_id, "productName": "净水机", "deviceCategory": "21",
        "devState": "1", "roomName": "厨房",
        "statusInfo": json.dumps(report(device_id, model)), **overrides,
    }


def detail(device_id="d1", model=MODEL):
    return {"status": 200, "info": {
        "deviceId": device_id, "productModel": model, "devState": 1,
        "appDeviceStatusInfoEntity": {"statusInfo": json.dumps(report(device_id, model))},
    }}


def metrics(response):
    return {row["key"]: row["value"] for row in response["metrics"]}


class PurifierTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"GREE_DATA_DIR": folder}))
        self.controller = PurifierController()
        self.config = {"token": "fixture-auth", "user_id": "fixture-user",
                       "family_id": "fixture-home", "uk": "fixture-key"}
        self.controller._save_config(self.config)
        self.request = self.controller._request = AsyncMock()

    async def read(self, *entries):
        self.request.return_value = (home(*entries), "")
        return await self.controller.status()

    async def test_homepage_reports_six_metrics_without_disclosing_private_fields(self):
        data = report()
        data["profile"].update(wifiMAC="private-address", hardwareId="private-hardware")
        alarm = {"identifier": "faultReportEvent", "name": "故障上报",
                 "outputData": {"nowTDS": 999, "filterLifetime1": 1}}
        data["events"].insert(0, alarm)
        data["events"].append(alarm)
        result = await self.read(entry(statusInfo=json.dumps(data), toUrl="https://example.com/private-url"))
        self.request.assert_awaited_once()
        self.assertEqual(self.request.await_args.args[0], HOME)
        self.assertTrue(result["configured"])
        self.assertIs(result["online"], True)
        self.assertEqual(result["state"], "connected")
        self.assertEqual(result["reported_at"], data["profile"]["eventTime"])
        self.assertEqual(result["room"], "厨房")
        self.assertEqual(len(result["metrics"]), 6)
        self.assertEqual(metrics(result), {
            "clean_tds": 14, "raw_tds": 224, "hot_water_temperature": 96,
            "water_today": 14.6, "composite_filter": 91, "ro_filter": 35,
        })
        for marker in (*self.config.values(), "private-address", "private-hardware", "private-url"):
            self.assertNotIn(marker, json.dumps(result))

    async def test_zero_readings_are_distinct_from_missing_or_invalid_values(self):
        data = report(waterDayUse=0, filterLifetime2="0", hotWaterTemp=None, filterLifetime1=101)
        values = metrics(await self.read(entry(statusInfo=json.dumps(data))))
        self.assertEqual(values["water_today"], 0)
        self.assertEqual(values["ro_filter"], 0)
        self.assertNotIn("hot_water_temperature", values)
        self.assertNotIn("composite_filter", values)

    async def test_duplicate_room_entry_is_not_a_second_device(self):
        heater = entry("other", "JSQ31", deviceCategory="18", productName="热水器")
        self.request.return_value = (home(heater, entry(), room_devices=[entry()]), "")
        result = await self.controller.status()
        self.assertEqual(result["state"], "connected")
        self.request.assert_awaited_once()

    async def test_room_only_listing_is_supported(self):
        self.request.return_value = (home(room_devices=[entry()]), "")
        result = await self.controller.status()
        self.assertEqual(metrics(result)["clean_tds"], 14)

    async def test_similar_name_or_unrelated_text_cannot_select_another_model(self):
        result = await self.read(entry(model="DR1600HF2S", desc=MODEL))
        self.assertEqual(result["state"], "not_found")
        self.assertEqual(result["metrics"], [])
        self.request.assert_awaited_once()

    async def test_two_distinct_matches_are_not_resolved_by_list_order(self):
        result = await self.read(entry(), entry("d2"))
        self.assertEqual(result["state"], "ambiguous")
        self.assertEqual(result["metrics"], [])
        self.request.assert_awaited_once()

    async def test_detail_fallback_uses_only_the_identified_purifier(self):
        incomplete = entry(productModel=MODEL, statusInfo="")
        self.request.side_effect = [(home(incomplete), ""), (detail(), "")]
        result = await self.controller.status()
        self.assertEqual([c.args[0] for c in self.request.await_args_list], [HOME, DETAIL])
        self.assertEqual(self.request.await_args.args[1]["deviceId"], "d1")
        self.assertEqual(metrics(result)["water_today"], 14.6)

    async def test_mismatched_detail_id_cannot_supply_measurements(self):
        incomplete = entry(productModel=MODEL, statusInfo="")
        self.request.side_effect = [(home(incomplete), ""), (detail("wrong-id"), "")]
        result = await self.controller.status()
        self.assertEqual(result["metrics"], [])
        self.assertNotEqual(result["state"], "connected")

    async def test_conflicting_profile_id_cannot_supply_measurements(self):
        result = await self.read(entry(statusInfo=json.dumps(report("wrong-id"))))
        self.assertEqual(result["metrics"], [])
        self.assertNotEqual(result["state"], "connected")

    async def test_offline_is_not_connected(self):
        result = await self.read(entry(devState="0"))
        self.assertIs(result["online"], False)
        self.assertEqual(result["state"], "offline")

    async def test_unrecognized_devstate_does_not_claim_offline(self):
        result = await self.read(entry(devState="unrecognized"))
        self.assertIsNone(result["online"])
        self.assertEqual(result["state"], "unknown")

    async def test_concurrent_requests_share_one_cloud_read(self):
        async def delayed(*args, **kwargs):
            await asyncio.sleep(0)
            return home(entry()), ""

        self.request.side_effect = delayed
        results = await asyncio.gather(*(self.controller.status() for _ in range(5)))
        self.assertTrue(all(item["state"] == "connected" for item in results))
        self.request.assert_awaited_once()

    async def test_expired_session_does_not_leak_cloud_message(self):
        self.request.return_value = ({"status": 401, "msg": "登录已过期 private-debug"}, "")
        result = await self.controller.status()
        self.assertEqual(result["state"], "auth_expired")
        self.assertIsNone(result["online"])
        self.assertEqual(result["metrics"], [])
        self.assertNotIn("private-debug", json.dumps(result))

    async def test_missing_family_does_not_send_incomplete_query(self):
        self.controller._save_config({**self.config, "family_id": ""})
        self.assertEqual((await self.controller.status())["state"], "family_required")
        self.request.assert_not_awaited()

    async def test_no_authorization_does_not_contact_cloud(self):
        self.controller._save_config({})
        result = await self.controller.status()
        self.assertFalse(result["configured"])
        self.assertEqual(result["state"], "unconfigured")
        self.request.assert_not_awaited()

    async def test_old_report_not_labelled_as_today_or_realtime(self):
        data = report()
        old = datetime.now(CHINA) - timedelta(days=1)
        data["profile"]["eventTime"] = old.strftime("%Y-%m-%d %H:%M:%S")
        result = await self.read(entry(statusInfo=data))
        self.assertTrue(result["report_delayed"])
        self.assertFalse(result["stale"])
        self.assertNotIn("今日", str(result["metrics"]))

    async def test_short_outage_has_bounded_cache_not_fake_online(self):
        first = await self.read(entry())
        self.controller._cache_until = 0
        self.request.side_effect = PurifierError("private response")
        result = await self.controller.status()
        self.assertTrue(result["stale"])
        self.assertIsNone(result["online"])
        self.assertEqual(result["metrics"], first["metrics"])
        self.assertNotIn("private response", str(result))
        self.controller._cache_until = 0
        self.controller._last_good_at -= 301
        expired = await self.controller.status()
        self.assertEqual(expired["metrics"], [])

    async def test_change_of_family_and_expired_credentials_drop_previous_results(self):
        await self.read(entry())
        self.controller._save_config({**self.config, "family_id": "other"})
        self.request.side_effect = PurifierError("not reachable")
        self.assertFalse((await self.controller.status())["metrics"])
        self.request.side_effect = None
        self.controller._save_config(self.config)
        await self.read(entry())
        self.controller._cache_until = 0
        self.request.return_value = ({"status": 401}, "invalid")
        self.assertEqual((await self.controller.status())["state"], "auth_expired")
        self.assertEqual(self.controller._load_config(), self.config)
        self.assertFalse(self.controller._last_good)

    async def test_login_with_ambiguous_family_does_not_replace_working_auth(self):
        self.request.return_value = ({"status": 200, "info": {"userId": "u", "families": [
            {"familyId": "A", "uk": "a"}, {"familyId": "B", "uk": "b"}
        ]}}, "new")
        with self.assertRaises(PurifierError):
            await self.controller.login(PurifierLoginRequest(mobile="13000000000", captcha="554433"))
        self.assertEqual(self.controller._load_config(), self.config)

    async def test_login_selects_one_family_only_and_rotates_token_after_success(self):
        login = {"status": 200, "info": {"userId": "u", "familyId": "A", "families": [
            {"familyId": "A", "uk": "a"}, {"familyId": "B", "uk": "b"}
        ]}}
        self.request.side_effect = [(login, "new"), (home(entry()), "rotated")]
        result = await asyncio.wait_for(self.controller.login(
            PurifierLoginRequest(mobile="13000000000", captcha="554433")), 1)
        self.assertEqual(result["state"], "connected")
        saved = self.controller._load_config()
        self.assertEqual((saved["token"], saved["family_id"], saved["uk"]), ("rotated", "A", "a"))
        self.assertNotIn("554433", self.controller.path.read_text())
        if os.name == "posix":
            self.assertEqual(self.controller.path.stat().st_mode & 0o777, 0o600)
        await self.controller.status()
        self.assertEqual(self.request.await_count, 2)

    async def test_sms_deduplication_and_rejection_of_false_success(self):
        payload = PurifierSmsRequest(mobile="13000000000", ticket="test-ticket", randstr="test")
        self.request.return_value = ({"status": False, "msg": "unsafe detail"}, "")
        for _ in range(2):
            with self.assertRaises(PurifierError) as error:
                await self.controller.send_captcha(payload)
            self.assertNotIn("unsafe detail", str(error.exception))
        self.request.assert_awaited_once()

    async def test_invalid_tds_does_not_remove_valid_filter_lifetimes(self):
        data = report(passTDS=0, nowTDS=0)
        values = metrics(await self.read(entry(statusInfo=data)))
        self.assertNotIn("raw_tds", values)
        self.assertNotIn("clean_tds", values)
        self.assertEqual(values["ro_filter"], 35)
