"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { buildDeviceTelemetrySummary } = require("../app/static/home_dashboard.js");

test("purifier displays real hot_water_temperature + heating + TDS and never fakes actual temp", () => {
  const s1 = buildDeviceTelemetrySummary("purifier", {
    configured: true, state: "connected", online: true, power: true,
    stale: false,
    control: { heating: true, keep_warm: { value: 80 } },
    metrics: [
      { key: "hot_water_temperature", value: 65, unit: "℃" },
      { key: "clean_tds", value: 22, unit: "" },
    ],
  });
  assert.equal(s1.text, "允许加热 · 整机开启 · 65℃ · TDS 22");
  assert.equal(s1.alert, false);

  // Stopped heating still shows real water temp
  const s2 = buildDeviceTelemetrySummary("purifier", {
    configured: true, state: "connected", online: true, power: false,
    control: { heating: false, keep_warm: { value: 80 } },
    metrics: [
      { key: "hot_water_temperature", value: 58, unit: "℃" },
      { key: "clean_tds", value: 20, unit: "" },
    ],
  });
  assert.equal(s2.text, "加热关闭 · 整机关闭 · 58℃ · TDS 20");

  // Missing actual water temp falls back with explicit "设定" label
  const s3 = buildDeviceTelemetrySummary("purifier", {
    configured: true, state: "connected", online: true, power: null,
    control: { heating: true, keep_warm: { value: 80 } },
    metrics: [{ key: "clean_tds", value: 22, unit: "" }],
  });
  assert.equal(s3.text, "允许加热 · 电源未知 · 设定80℃ · TDS 22");
  for (const heating of [null, undefined, 1, "false"]) {
    const summary = buildDeviceTelemetrySummary("purifier", {
      configured: true, state: "connected", online: true, heating: true, control: { heating },
    });
    assert.equal(summary.text, "加热未知 · 电源未知");
  }
});

test("AC handles capitalized modes, auto-mode lock, defrost/auto_clean, and offline", () => {
  assert.equal(
    buildDeviceTelemetrySummary("ac", {
      online: true, power: true, mode: "Heat", target_temperature: 22, current_temperature: 21,
    }).text,
    "制热 · 22℃ · 室温21℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("ac", {
      online: true, power: false, mode: "Heat", target_temperature: 26, current_temperature: 18,
    }).text,
    "已关闭 · 室温18℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("ac", {
      online: true, power: true, mode: "Auto", target_temperature: 25, current_temperature: 23,
      capabilities: { mode_constraints: true },
    }).text,
    "自动 · 室温23℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("ac", {
      online: true, power: true, mode: "Heat", defrost: true, current_temperature: 20,
    }).text,
    "化霜中 · 室温20℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("ac", { online: false, power: true, current_temperature: 21 }).text,
    "离线"
  );
});

test("water-heater distinguishes standby, burning, zero-cold, and faults", () => {
  assert.equal(
    buildDeviceTelemetrySummary("water-heater", {
      online: true, power: true, burning: false, preheat: false, target_temperature: 45,
    }).text,
    "待机 · 设定45℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("water-heater", {
      online: true, power: true, burning: true, preheat: false, current_temperature: 42, target_temperature: 45,
    }).text,
    "加热中 · 水温42℃"
  );
  assert.equal(
    buildDeviceTelemetrySummary("water-heater", {
      online: true, power: true, burning: false, preheat: true, target_temperature: 45,
    }, { countdown: "4:30" }).text,
    "零冷水 4:30 · 45℃"
  );
  const f = buildDeviceTelemetrySummary("water-heater", {
    online: true, fault_code: "E1",
  });
  assert.equal(f.text, "故障 · E1");
  assert.equal(f.alert, true);
});

test("plug distinguishes 0W from missing watts and flags faults", () => {
  assert.equal(buildDeviceTelemetrySummary("plug", { online: true, on: true, electric_power: 0 }).text, "通电中 · 0W");
  assert.equal(buildDeviceTelemetrySummary("plug", { online: true, on: true, electric_power: null }).text, "通电中");
  assert.equal(buildDeviceTelemetrySummary("plug", { online: true, on: false }).text, "已断电");
  assert.equal(buildDeviceTelemetrySummary("plug", { online: true, fault: 2, fault_name: "过载" }).alert, true);
});

test("other devices format key telemetry honestly", () => {
  assert.equal(
    buildDeviceTelemetrySummary("tv", { configured: true, online: true, power: true, input_title: "HDMI 1" }).text,
    "已开机 · HDMI 1"
  );
  assert.equal(
    buildDeviceTelemetrySummary("opple", { online: true, power: true, brightness: 80, color_temperature: 4000 }).text,
    "已开启 · 80% · 4000K"
  );
  assert.equal(
    buildDeviceTelemetrySummary("hood", { online: true, power: true, wind_speed: 3 }).text,
    "排烟中 · 3档"
  );
  assert.equal(
    buildDeviceTelemetrySummary("oven", { online: true, device_status: 1, work_model_name: "风焙烤", temperature: 180, remaining_minutes: 25 }).text,
    "风焙烤 · 设定180℃ · 25min"
  );
  assert.equal(
    buildDeviceTelemetrySummary("dreame", { online: true, status_text: "清扫中", cleaning_progress: 40, battery: 85 }).text,
    "清扫中 40% · 电量85%"
  );
  assert.equal(
    buildDeviceTelemetrySummary("hotata", { online: true, motor_text: "已停止", light: true }).text,
    "已停止 · 照明开启"
  );
  assert.equal(
    buildDeviceTelemetrySummary("ezviz", { cameras: [{ online: true }, { online: false }] }).text,
    "1/2路在线"
  );
});
