"""Unit tests for Phase P4: full multi-brand BaseDeviceAdapter suite & DeviceExecutor wiring."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app import main
from app.adapters.gree.ac import Command, GreeACAdapter, Registry
from app.adapters.platform import (
    AOSmithPurifierAdapter,
    AilinkKitchenAdapter,
    AupuBathHeaterAdapter,
    DreameVacuumAdapter,
    EzvizCameraAdapter,
    HotataDryerAdapter,
    HuaweiWaterHeaterAdapter,
    MijiaPlugAdapter,
    OppleLightAdapter,
    SonyTVAdapter,
    XiaomiScaleAdapter,
)
from app.core.container import container
from app.domain.adapter import AdapterRegistry
from app.domain.events import DomainEvent, EventBus
from app.domain.executor import DeviceExecutor
from app.domain.models import ActionCommand
from app.routers import web_auth


class TestP4PlatformAdaptersAndExecutor(unittest.IsolatedAsyncioTestCase):
    def test_all_12_platform_adapters_registered_in_container(self):
        expected_ids = {
            "gree",
            "huawei_water_heater",
            "aosmith_purifier",
            "aupu_bath_heater",
            "opple_light",
            "mijia_plug",
            "sony_tv",
            "ailink_kitchen",
            "dreame_vacuum",
            "hotata_dryer",
            "ezviz_camera",
            "xiaomi_scale",
        }
        registered = {item["adapter_id"] for item in container.adapter_registry.list_adapters()}
        self.assertTrue(expected_ids.issubset(registered), f"Missing adapters: {expected_ids - registered}")

        for dev_id in (
            "ac:aabbccddeeff",
            "water-heater",
            "purifier",
            "aupu",
            "opple",
            "plug",
            "tv",
            "hood",
            "oven",
            "dreame",
            "hotata",
            "ezviz",
            "ezviz:cam1",
            "xiaomi-scale",
        ):
            self.assertIsNotNone(container.adapter_registry.resolve(dev_id), f"Failed to resolve {dev_id}")

    async def test_health_endpoint_includes_adapter_diagnostics(self):
        res = await web_auth.health()
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["adapter_count"], 12)
        self.assertIn("gree", res["adapters"])
        self.assertIn("ezviz_camera", res["adapters"])

    async def test_gree_adapter_normalizes_ac_prefix(self):
        fake_reg = Registry()
        fake_snap = {"id": "aabbccddeeff", "online": True, "power": True, "target_temperature": 25.0}
        fake_reg.cached = lambda: [fake_snap]
        fake_reg.command = AsyncMock(return_value={**fake_snap, "power": False})
        adapter = GreeACAdapter(fake_reg)

        snap = await adapter.read_state("ac:aabbccddeeff")
        self.assertTrue(snap.online)
        res = await adapter.execute(ActionCommand(device_id="ac:aabbccddeeff", action_type="device_off"))
        self.assertTrue(res.ok)
        self.assertTrue(res.confirmed)
        fake_reg.command.assert_awaited_once_with("aabbccddeeff", Command(power=False))

    async def test_executor_routes_water_heater_and_emits_event(self):
        wh_ctrl = SimpleNamespace(
            status=AsyncMock(return_value={"online": True, "preheat": False}),
            command=AsyncMock(return_value={"online": True, "preheat": True, "command_confirmed": True}),
        )
        reg = AdapterRegistry()
        bus = EventBus()
        seen: list[DomainEvent] = []
        bus.subscribe("action_executed", lambda ev: seen.append(ev))
        reg.register(HuaweiWaterHeaterAdapter(wh_ctrl), device_ids=("water-heater",))
        executor = DeviceExecutor(registry=reg, bus=bus)

        res = await executor.execute(
            ActionCommand(
                device_id="water-heater",
                action_type="device_set_value",
                property="preheat",
                value=True,
                source="automation",
            )
        )
        self.assertTrue(res.ok)
        self.assertTrue(res.confirmed)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].device_id, "water-heater")
        self.assertTrue(seen[0].payload["ok"])

    async def test_purifier_adapter_aud01_nested_force_readback(self):
        async def fake_status(refresh: bool = False, force: bool = False):
            return {"online": True, "control": {"heating": True}}

        pur_ctrl = SimpleNamespace(
            status=fake_status,
            set_heating=AsyncMock(return_value={"result": "unconfirmed", "status": {}}),
        )
        adapter = AOSmithPurifierAdapter(pur_ctrl)
        with unittest.mock.patch("asyncio.sleep", AsyncMock()):
            res = await adapter.execute(ActionCommand(device_id="purifier", action_type="device_on"))
        self.assertTrue(res.ok)
        self.assertTrue(res.confirmed)

    async def test_other_brand_adapters_smoke(self):
        aupu = AupuBathHeaterAdapter(
            SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "mode": 2}),
                command=AsyncMock(return_value={"online": True, "mode": 0}),
            )
        )
        r_aupu = await aupu.execute(ActionCommand(device_id="aupu", action_type="device_off"))
        self.assertTrue(r_aupu.ok and r_aupu.confirmed)

        opple = OppleLightAdapter(
            SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "power": False}),
                command=AsyncMock(return_value={"online": True, "power": True}),
            )
        )
        r_opple = await opple.execute(ActionCommand(device_id="opple", action_type="device_on"))
        self.assertTrue(r_opple.ok and r_opple.confirmed)

        plug = MijiaPlugAdapter(
            SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "on": True, "electric_power": 12}),
                command=AsyncMock(return_value={"online": True, "on": False, "electric_power": 0}),
            )
        )
        r_plug = await plug.execute(ActionCommand(device_id="plug", action_type="device_off"))
        self.assertTrue(r_plug.ok and r_plug.confirmed)

        tv = SonyTVAdapter(
            SimpleNamespace(
                status=AsyncMock(return_value={"online": True, "power": True}),
                set_power_verified=AsyncMock(return_value={"online": True, "power": False}),
            )
        )
        r_tv = await tv.execute(ActionCommand(device_id="tv", action_type="device_off"))
        self.assertTrue(r_tv.ok and r_tv.confirmed)

        kitchen = AilinkKitchenAdapter(
            SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock(return_value={"online": True, "power": False})),
            SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock(return_value={"online": True, "power": False})),
        )
        r_hood = await kitchen.execute(ActionCommand(device_id="hood", action_type="device_off"))
        r_oven = await kitchen.execute(ActionCommand(device_id="oven", action_type="device_off"))
        self.assertTrue(r_hood.ok and r_oven.ok)

        dreame = DreameVacuumAdapter(
            SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock(return_value={"ok": True}))
        )
        r_dreame = await dreame.execute(ActionCommand(device_id="dreame", action_type="custom", value="charge"))
        self.assertTrue(r_dreame.ok)

        hotata = HotataDryerAdapter(
            SimpleNamespace(status=AsyncMock(return_value={"online": True}), command=AsyncMock(return_value={"light": True}))
        )
        r_hotata = await hotata.execute(ActionCommand(device_id="hotata", action_type="device_set_value", property="light", value=True))
        self.assertTrue(r_hotata.ok and r_hotata.confirmed)

        ez_cloud = SimpleNamespace(
            sync=AsyncMock(),
            set_privacy=AsyncMock(return_value={"ok": True}),
        )
        ez = EzvizCameraAdapter(
            SimpleNamespace(
                cameras=[],
                cloud=ez_cloud,
                _get_camera=lambda cid: SimpleNamespace(id=cid, name="客厅监控"),
                status=AsyncMock(return_value={"configured": True, "cameras": [{"id": "cam1", "name": "客厅监控", "online": True}]}),
            )
        )
        r_ez = await ez.execute(ActionCommand(device_id="ezviz:cam1", action_type="device_set_value", property="privacy_mask", value=True))
        self.assertTrue(r_ez.ok)
        self.assertFalse(r_ez.confirmed)  # ACK without cloud readback.

        scale = XiaomiScaleAdapter(SimpleNamespace(summary=lambda: {"latest_kg": 68.5}))
        r_scale = await scale.execute(ActionCommand(device_id="xiaomi-scale", action_type="device_on"))
        self.assertFalse(r_scale.ok)
        self.assertEqual(r_scale.code, "READ_ONLY")


if __name__ == "__main__":
    unittest.main()
