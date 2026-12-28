"""Unit tests for the unified life-oriented semantic dictionary, humanized errors, and conflict phrasing."""
from __future__ import annotations

import unittest

from app.automation.semantics import (
    LIFE_SCENE_TEMPLATES,
    OPERATOR_SEMANTICS,
    PROPERTY_SEMANTICS,
    SCENE_CATEGORIES,
    get_semantic_catalog,
    humanize_device_name,
    humanize_error,
    humanize_property_name,
)
from app.automation.validator import analyze_rule_relationships


class AutomationSemanticsTests(unittest.TestCase):
    def test_categories_and_catalog_complete(self):
        cat = get_semantic_catalog()
        self.assertEqual(len(SCENE_CATEGORIES), 12)
        for required in ("回家", "离家", "起床", "睡眠", "洗澡", "观影", "饮水", "舒适环境", "节能", "家庭安防", "设备维护", "自定义场景"):
            self.assertIn(required, cat["categories"])
        self.assertIn("water_heater.preheat", PROPERTY_SEMANTICS)
        self.assertIn("camera.privacy_mask", PROPERTY_SEMANTICS)
        self.assertIn("purifier.heating", PROPERTY_SEMANTICS)

    def test_event_vs_state_operator_separation(self):
        self.assertNotEqual(OPERATOR_SEMANTICS["EQ"]["event_label"], OPERATOR_SEMANTICS["EQ"]["state_label"])
        self.assertNotEqual(OPERATOR_SEMANTICS["IN"]["event_label"], OPERATOR_SEMANTICS["IN"]["state_label"])

    def test_humanize_errors_preserves_raw(self):
        e1 = humanize_error("设备 purifier 当前离线")
        self.assertEqual(e1["code"], "DEVICE_OFFLINE")
        self.assertIn("离线", e1["reason"])
        self.assertIn("purifier", e1["raw"])

        e2 = humanize_error("AI-LiNK 授权已过期")
        self.assertEqual(e2["code"], "AUTH_EXPIRED")

        e3 = humanize_error("镜头遮蔽已开启，无法抓拍")
        self.assertEqual(e3["code"], "PRIVACY_LOCKED")

    def test_life_templates_default_disabled(self):
        self.assertGreaterEqual(len(LIFE_SCENE_TEMPLATES), 7)
        for tpl in LIFE_SCENE_TEMPLATES:
            self.assertFalse(tpl["rule"].get("enabled", True), f"Template {tpl['id']} must default to disabled!")

    def test_validator_conflict_uses_chinese_names(self):
        r1 = {
            "automation_id": "r1",
            "name": "晚间洗浴",
            "enabled": True,
            "triggers": [{"type": "device_state", "device_id": "aupu", "property": "mode", "operator": "IN", "value": [1, 2]}],
            "conditions": {"operator": "TIME_RANGE", "time_windows": [{"enabled": True, "start_time": "20:00", "end_time": "23:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]}]},
            "actions": [{"type": "device_set_value", "device_id": "water-heater", "property": "preheat", "value": True}],
        }
        r2 = {
            "automation_id": "r2",
            "name": "睡前关热水",
            "enabled": True,
            "triggers": [{"type": "schedule", "at_time": "22:00", "weekdays": [1, 2, 3, 4, 5, 6, 7]}],
            "conditions": {"operator": "TIME_RANGE", "time_windows": [{"enabled": True, "start_time": "21:00", "end_time": "23:30", "weekdays": [1, 2, 3, 4, 5, 6, 7]}]},
            "actions": [{"type": "device_set_value", "device_id": "water-heater", "property": "preheat", "value": False}],
        }
        rels = analyze_rule_relationships([r1, r2])
        msg = rels["r1"][0]["message"]
        self.assertIn("燃气热水器的零冷水循环", msg)
        self.assertNotIn("water-heater.preheat", msg)
        self.assertEqual(humanize_device_name("ezviz:cam-living"), "客厅摄像头")
        self.assertEqual(humanize_property_name("ezviz:cam-living", "privacy_mask"), "镜头隐私遮蔽")


if __name__ == "__main__":
    unittest.main()
