"""Ownership validation and write paths, isolated from all device controllers."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import tests._env  # noqa: F401
from tests._t05_asgi import RouteCase
from app.automation.capabilities import STATIC_DEVICE_SPECS
from app.automation.engine import AutomationEngine
from app.automation.models import AutomationRuleCreate, AutomationRuleUpdate, build_night_bath_zero_cold_rule
from app.automation.semantics import LIFE_SCENE_TEMPLATES
from app.automation.store import AutomationStore
from app.automation.validator import build_merge_preview, validate_rule_integrity
from app.core.container import container


def fixture(prop="power", device="fixture"):
    return {
        "name": "联动保护",
        "triggers": [{"type": "device_online", "device_id": "sensor"}],
        "actions": [{"type": "device_set_value", "device_id": device, "property": prop,
                     "value": True, "claim_ownership": True, "skip_if_already_active": True}],
        "exit_conditions": {
            "enabled": True, "verify_real_state": True,
            "triggers": [{"type": "device_state", "device_id": "sensor", "property": "power", "value": False}],
            "actions": [{"type": "device_set_value", "device_id": device, "property": prop,
                         "value": False, "require_ownership": True}],
        },
    }


class SceneValidationTests(unittest.TestCase):
    def test_ownership_requires_real_matching_resource_and_tracking(self):
        for key, value in (("device_id", "other"), ("property", "light"), ("claim_ownership", False)):
            with self.subTest(key=key):
                rule = fixture()
                rule["actions"][0][key] = value
                result = validate_rule_integrity(rule)
                self.assertFalse(result["valid"])
                self.assertIn("exit_conditions.actions[0]", result["errors"][0]["field"])
        for key in ("ownership_tracking", "respect_manual_override"):
            rule = fixture()
            rule["execution_policy"] = {key: False}
            self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule = fixture()
        rule["actions"][0]["require_ownership"] = True
        self.assertFalse(validate_rule_integrity(rule)["valid"])

    def test_switch_alias_and_unconditional_protective_off(self):
        for spec in STATIC_DEVICE_SPECS:
            self.assertEqual(spec.to_legacy_device_dict()["switch_property"], spec.switch_property)
        rule = fixture("heating", "purifier")
        rule["actions"] = [{"type": "device_on", "device_id": "purifier", "claim_ownership": True}]
        self.assertTrue(validate_rule_integrity(rule)["valid"])
        rule["exit_conditions"]["actions"][0]["property"] = "power"
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule["exit_conditions"]["actions"][0]["require_ownership"] = False
        self.assertTrue(validate_rule_integrity(rule)["valid"])

    def test_privacy_guard_applies_even_to_nested_and_immediate_unmask(self):
        for value in (False, 0, "false", None):
            rule = fixture("privacy_mask")
            rule.pop("exit_conditions")
            rule["actions"][0].update(value=value, claim_ownership=False)
            self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule = fixture("privacy_mask")
        rule["exit_conditions"]["verify_real_state"] = False
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        follow = rule.pop("exit_conditions")["actions"]
        follow[0]["require_ownership"] = False
        rule["actions"].append({"type": "delay", "delay_seconds": 20, "then_actions": [
            {"type": "action_group", "actions": [{"type": "wait_until", "else_actions": follow}]},
        ]})
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        follow[0]["require_ownership"] = True
        self.assertFalse(validate_rule_integrity(rule)["valid"])

    def test_unmask_needs_a_live_exit_event_not_a_delayed_or_entry_action(self):
        rule = fixture("privacy_mask")
        self.assertTrue(validate_rule_integrity(rule)["valid"])
        rule["exit_conditions"]["triggers"].append({"type": "device_offline", "device_id": "sensor"})
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule["actions"].extend(rule.pop("exit_conditions")["actions"])
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule = fixture("privacy_mask")
        exit_cfg = rule["exit_conditions"]
        exit_cfg["actions"] = [{"type": "delay", "delay_seconds": 20, "then_actions": exit_cfg["actions"]}]
        self.assertFalse(validate_rule_integrity(rule)["valid"])

    def test_unexecuted_subtrees_cannot_supply_a_claim(self):
        rule = fixture()
        rule["actions"] = [{"type": "execute_scene", "scene_id": "", "then_actions": rule["actions"]}]
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule = fixture()
        rule["actions"] = [{"type": "parallel", "actions": [{"type": "notify"}] * 4 + rule["actions"]}]
        self.assertFalse(validate_rule_integrity(rule)["valid"])

    def test_unreachable_claim_is_rejected_and_uncertain_branches_are_reported(self):
        rule = fixture()
        restore = rule.pop("exit_conditions")["actions"][0]
        rule["actions"].insert(0, restore)
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        rule = fixture()
        rule["actions"] = [{"type": "condition", "then_actions": rule["actions"]}]
        report = validate_rule_integrity(rule)
        self.assertTrue(report["valid"])
        self.assertTrue(report["warnings"])
        rule["actions"] = [{"type": "execute_scene", "scene_id": "fixture"}]
        report = validate_rule_integrity(rule)
        self.assertTrue(report["valid"])
        self.assertTrue(report["warnings"])
        rule["exit_conditions"]["actions"][0]["property"] = "privacy_mask"
        self.assertFalse(validate_rule_integrity(rule)["valid"])
        self.assertTrue(validate_rule_integrity(build_night_bath_zero_cold_rule().model_dump())["valid"])

    def test_templates_do_not_open_lens_without_ownership(self):
        for tpl in LIFE_SCENE_TEMPLATES:
            with self.subTest(template=tpl["id"]):
                self.assertTrue(validate_rule_integrity(tpl["rule"])["valid"])
                for act in tpl["rule"]["actions"] + tpl["rule"].get("exit_conditions", {}).get("actions", []):
                    if act.get("property") == "privacy_mask" and not act.get("value"):
                        self.assertIs(act.get("require_ownership"), True)

    def test_can_schedule_before_claim_but_not_borrow_an_exclusive_branch(self):
        rule = fixture()
        restore = rule.pop("exit_conditions")["actions"]
        delay = {"type": "delay", "delay_seconds": 5, "then_actions": restore}
        rule["actions"].insert(0, delay)
        report = validate_rule_integrity(rule)
        self.assertTrue(report["valid"])
        self.assertTrue(report["warnings"])
        rule["actions"] = [{"type": "condition", "then_actions": [delay], "else_actions": rule["actions"][1:]}]
        self.assertFalse(validate_rule_integrity(rule)["valid"])

    def test_disjunction_and_inclusive_bounds_are_not_contradictions(self):
        rule = fixture()
        leaf = {"device_id": "sensor", "property": "level"}
        rule["conditions"] = {"operator": "AND", "children": [
            {"operator": "OR", "children": [dict(leaf, operator="EQ", value=n) for n in (1, 2)]},
            dict(leaf, operator="LTE", value=2), dict(leaf, operator="GTE", value=2),
        ]}
        self.assertTrue(validate_rule_integrity(rule)["valid"])

    def test_merge_cannot_discard_nested_command_ids_or_zero_priority(self):
        rules = [dict(fixture(), automation_id=str(i), priority=50) for i in range(2)]
        rules[0]["priority"] = 0
        self.assertFalse(build_merge_preview(rules)["eligible"])
        rules[1]["priority"] = 0
        for index, rule in enumerate(rules):
            rule["actions"][0]["params"] = {"id": index}
        self.assertFalse(build_merge_preview(rules)["eligible"])

    def test_merge_preserves_non_time_logic_and_all_disabled_rules(self):
        rules = [dict(fixture(), automation_id=str(i), enabled=False) for i in range(2)]
        self.assertIs(build_merge_preview(rules)["merged_rule"]["enabled"], False)
        for rule in rules:
            rule["conditions"] = {"operator": "OR", "children": [
                {"operator": "EQ", "device_id": "sensor", "property": "power", "value": True},
                {"operator": "TIME_RANGE", "start_time": "09:00", "end_time": "10:00"},
            ]}
        self.assertFalse(build_merge_preview(rules)["eligible"])


class SceneValidationApiTests(RouteCase):
    api_path = "/api/automations"

    def setUp(self):
        super().setUp()
        self.store = AutomationStore(self.root / "automations.db")
        self.engine = AutomationEngine(store=self.store)
        self.enterContext(patch.object(container, "automation_engine", self.engine))

    async def test_validation_and_save_have_identical_guard(self):
        rule = fixture()
        rule["actions"][0]["claim_ownership"] = False
        report = await self.api("POST", self.api_path + "/validate", rule)
        self.assertFalse(report["valid"])
        before = self.store.list_rules()
        response = await self.api("POST", self.api_path, rule, status=422)
        self.assertIn(report["errors"][0]["message"], response["detail"])
        self.assertEqual(self.store.list_rules(), before)

    async def test_patch_validates_merged_tree_and_keeps_omitted_fields(self):
        rule = fixture()
        rule["execution_policy"] = {"timeout_seconds": 42, "overlap_policy": "restart"}
        saved = await self.api("POST", self.api_path, rule)
        path = self.api_path + "/" + saved["automation_id"]
        await self.api("PUT", path, {"execution_policy": {"ownership_tracking": False}}, status=422)
        await self.api("PUT", path, {"actions": [{"type": "notify"}]}, status=422)
        patched = await self.api("PUT", path, {
            "execution_policy": {"cooldown_seconds": 77},
            "exit_conditions": {"cancel_delayed_tasks": False},
            "expected_version": saved["version"],
        })
        self.assertEqual(patched["execution_policy"]["timeout_seconds"], 42)
        self.assertEqual(patched["execution_policy"]["overlap_policy"], "restart")
        self.assertTrue(patched["exit_conditions"]["enabled"])
        self.assertEqual(patched["exit_conditions"]["actions"], saved["exit_conditions"]["actions"])
        self.assertFalse(patched["exit_conditions"]["cancel_delayed_tasks"])
        await self.api("PUT", path, {"name": "覆盖", "expected_version": saved["version"]}, status=409)
        self.assertIsNone((await self.api("PUT", path, {"exit_conditions": None}))["exit_conditions"])

    async def test_legacy_invalid_rule_can_be_paused_but_not_enabled_copied_merged_or_run(self):
        rule = fixture("privacy_mask")
        rule["exit_conditions"]["actions"][0]["require_ownership"] = False
        ids = [self.store.create_rule(AutomationRuleCreate.model_validate(rule))["automation_id"] for _ in range(2)]
        path = self.api_path + "/" + ids[0]
        self.assertFalse((await self.api("PUT", path, {"enabled": False}))["enabled"])
        await self.api("PUT", path, {"enabled": True}, status=422)
        await self.api("POST", path + "/duplicate", status=422)
        await self.api("POST", self.api_path + "/merge/apply", {"rule_ids": ids}, status=422)
        with patch.object(self.engine, "trigger_rule", new_callable=AsyncMock) as trigger:
            await self.api("POST", path + "/run", status=422)
            trigger.assert_not_awaited()
        with patch("app.automation.engine.read_device_state", return_value={"online": True}):
            simulation = await self.api("POST", path + "/simulate")
        self.assertTrue(simulation["dry_run"])
        self.assertFalse(simulation["validation"]["valid"])
        self.assertFalse(self.store.list_ownership())

    async def test_concurrent_writer_wins_even_for_legacy_client(self):
        saved = await self.api("POST", self.api_path, fixture())
        aid = saved["automation_id"]
        update = self.store.update_rule

        def competing_write(target, payload):
            update(target, AutomationRuleUpdate(enabled=False))
            return update(target, payload)

        with patch.object(self.store, "update_rule", competing_write):
            await self.api("PUT", self.api_path + "/" + aid, {"name": "过期修改"}, status=409)
        current = self.store.get_rule(aid)
        self.assertFalse(current["enabled"])
        self.assertEqual(current["name"], saved["name"])

    async def test_merge_and_rollback_preserve_guards(self):
        originals = [await self.api("POST", self.api_path, fixture("privacy_mask")) for _ in range(2)]
        ids = [r["automation_id"] for r in originals]
        result = await self.api("POST", self.api_path + "/merge/apply", {"rule_ids": ids})
        merged = result["merged_rule"]
        self.assertTrue(merged["actions"][0]["claim_ownership"])
        self.assertTrue(merged["exit_conditions"]["actions"][0]["require_ownership"])
        # Model a legacy archived rule that would be dangerous if re-enabled.
        self.store.update_rule(ids[0], AutomationRuleUpdate(actions=[{"type": "notify"}]))
        await self.api("POST", self.api_path + "/merge/" + result["merge_id"] + "/revert", status=422)
        self.assertTrue(self.store.get_rule(merged["automation_id"])["enabled"])
        self.assertTrue(all(not self.store.get_rule(aid)["enabled"] for aid in ids))

    async def test_bad_shape_and_unknown_control_fields_are_not_silently_accepted(self):
        for bad in ({"type": "notify", "requireOwnership": True}, {"type": "delay", "then_actions": ["bad"]}):
            payload = dict(fixture(), actions=[bad], exit_conditions=None)
            report = await self.api("POST", self.api_path + "/validate", payload)
            self.assertFalse(report["valid"])
            await self.api("POST", self.api_path, payload, status=422)

    async def test_advanced_tree_round_trips_and_simulation_never_controls(self):
        rule = fixture()
        rule["actions"][0]["params"] = {"nested": {"id": "preserve"}}
        rule["actions"] = [{"type": "action_group", "actions": rule["actions"]}]
        rule["exitConditions"] = rule.pop("exit_conditions")
        rule["executionPolicy"] = {"timeout_seconds": 30, "max_retries": 0}
        saved = await self.api("POST", self.api_path, rule)
        path = self.api_path + "/" + saved["automation_id"]
        self.assertEqual(saved["execution_policy"]["max_retries"], 0)
        self.assertTrue(saved["exit_conditions"]["actions"][0]["require_ownership"])
        copied = await self.api("POST", path + "/duplicate")
        self.assertFalse(copied["enabled"])
        with patch("app.automation.engine.read_device_state", return_value={"online": True}), \
                patch("app.automation.engine.execute_device_action") as execute:
            simulation = await self.api("POST", path + "/simulate")
            execute.assert_not_awaited()
        self.assertTrue(simulation["validation"]["valid"])
        after = await self.api("GET", path)
        for key in ("actions", "execution_policy", "exit_conditions"):
            self.assertEqual(copied[key], saved[key])
            self.assertEqual(after[key], saved[key])
