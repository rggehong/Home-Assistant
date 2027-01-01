const model = {
  authenticated: false,
  legacyToken: sessionStorage.getItem("greeApiToken") || "",
  devices: [],
  schedules: [],
  tv: null,
  aupu: null,
  plug: null,
  opple: null,
  purifier: null,
  waterHeater: null,
  xiaomiScale: null,
  xiaomiScaleHistory: [],
  xiaomiScaleSummary: null,
  xiaomiScalePreferences: { display_unit: "jin", target_weight_kg: null, target_enabled: false },
  xiaomiScaleDays: 30,
  tmall: null,
  dreame: null,
  ezviz: null,
  hotata: null,
  tvForeground: null,
  aupuTimers: new Map(),
  aupuLinkageTasks: [],
  selectedId: null,
  drafts: new Map(),
};
const climateCommands = createClimateCommands(writeClimateCommand);

const el = (selector) => document.querySelector(selector);
// Some iOS in-app browsers ignore touch-action on blank layout areas.
// Cancel only a second stationary tap on non-controls; keep scrolling,
// buttons and two-finger pinch zoom available.
let lastBlankTap = null;
let touchStartPoint = null;
document.addEventListener("touchstart", (event) => {
  touchStartPoint = event.touches.length === 1
    ? { x: event.touches[0].clientX, y: event.touches[0].clientY }
    : null;
}, { passive: true });
document.addEventListener("touchend", (event) => {
  const touch = event.changedTouches[0];
  const blank = !event.target.closest("button, a, input, select, textarea, label, [role='button']");
  if (!blank || !touchStartPoint || event.touches.length || !touch ||
      Math.hypot(touch.clientX - touchStartPoint.x, touch.clientY - touchStartPoint.y) > 12) {
    lastBlankTap = null;
    return;
  }
  const now = Date.now();
  if (lastBlankTap && now - lastBlankTap.time < 350 &&
      Math.hypot(touch.clientX - lastBlankTap.x, touch.clientY - lastBlankTap.y) < 35) {
    event.preventDefault();
    lastBlankTap = null;
  } else {
    lastBlankTap = { time: now, x: touch.clientX, y: touch.clientY };
  }
}, { passive: false });
const SONY_TV_DEVICE_ID = "sony-living-tv";
const MIJIA_PLUG_DEVICE_ID = "mijia-plug-3";
const AUPU_DEVICE_ID = "aupu-q360a-pro";
const statusLine = el("#statusLine");
const authDialog = el("#authDialog");
const logoutButton = el("#logoutButton");
const toast = el("#toast");
const tvScreenDialog = el("#tvScreenDialog");
const tvRefresh = createTVRefresh(model, {
  visible: () => !document.hidden && document.body.dataset.view === "tv",
  read: (signal) => api("/api/tv/foreground", { headers: requestHeaders(), signal }),
  label: el("#tvForegroundApp"),
  render: renderTV,
  renderApps: renderTVApps,
});
const aupuSetupDialog = el("#aupuSetupDialog");
let purifierPanel;
let purifierSchedulePanel;
let homeDashboard;
let kitchenPanels;
let scenesAlertsPanel;
let automationsPanel;
let timersV2Panel;
let h5ScenesSubTab = "scenes";
let waterHeaterPanel;
let energyPanel;
let alertCenter;
let lockPanel;
const waterHeaterAuthDialog = el("#waterHeaterAuthDialog");
const dreameSetupDialog = el("#dreameSetupDialog");
const hotataSetupDialog = el("#hotataSetupDialog");
let aupuQrPollTimer = null;
let aupuQrGeneration = 0;
let oppleCommandTimer = null;
let opplePendingCommand = {};
let climateStatusLoad = null;
let realtimeRefreshTimer = null;

const realtimeRefreshIntervals = {
  home: 15_000,
  control: 5_000,
  tv: 5_000,
  aupu: 5_000,
  plug: 5_000,
  opple: 8_000,
  "xiaomi-scale": 12_000,
  schedule: 5_000,
  ezviz: 10_000,
  "smart-device": 10_000,
  dreame: 10_000,
  purifier: 10_000,
  "water-heater": 10_000,
  hood: 10_000,
  oven: 10_000,
  hotata: 0,
  scenes: 0,
  automations: 0,
  energy: 0,
  lock: 15_000,
};

const modeToApi = { Auto: "auto", Cool: "cool", Dry: "dry", Fan: "fan", Heat: "heat" };
const MIN_TEMPERATURE = 16;
const MAX_TEMPERATURE = 30;
const TEMPERATURE_STEP = 0.5;
const fanToApi = {
  Auto: "auto", Low: "low", MediumLow: "medium_low",
  Medium: "medium", MediumHigh: "medium_high", High: "high",
};
const verticalToApi = {
  Default: "middle", FullSwing: "full", FixedUpper: "upper",
  FixedUpperMiddle: "upper_middle", FixedMiddle: "middle",
  FixedLowerMiddle: "lower_middle", FixedLower: "lower",
  SwingUpper: "full", SwingUpperMiddle: "full", SwingMiddle: "full",
  SwingLowerMiddle: "full", SwingLower: "full",
};
const horizontalToApi = {
  Default: "center", FullSwing: "full", Left: "left",
  LeftCenter: "left_center", Center: "center",
  RightCenter: "right_center", Right: "right",
};

const verticalLabels = {
  full: "自动扫风",
  upper: "上方定格",
  upper_middle: "偏上定格",
  middle: "中间定格",
  lower_middle: "偏下定格",
  lower: "下方定格",
};
const horizontalLabels = {
  full: "自动扫风",
  left: "左侧定格",
  left_center: "偏左定格",
  center: "中间定格",
  right_center: "偏右定格",
  right: "右侧定格",
};

function requestHeaders(json = false) {
  const headers = {};
  if (json) headers["Content-Type"] = "application/json";
  return headers;
}

function updateAuthControls() {
  logoutButton.hidden = !model.authenticated;
}

function openAuthDialog() {
  el("#passwordInput").value = "";
  el("#authError").textContent = "";
  updateAuthControls();
  if (!authDialog.open) authDialog.showModal();
}

async function api(path, options = {}) {
  return homeRequest(path, options, async (response) => {
  if (response.status === 401) {
    const body = await response.json().catch(() => ({}));
    model.authenticated = false;
    setStatus("需要登录", "error");
    openAuthDialog();
    const error = new Error(body.detail || "请先登录家庭");
    error.isAuthError = true;
    throw error;
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = new Error(body.detail || `请求失败 (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return response.json();
  });
}

async function apiBlob(path) {
  return homeRequest(path, {}, async (response) => {
  if (response.status === 401) {
    model.authenticated = false;
    openAuthDialog();
    throw new Error("请先登录家庭");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `请求失败 (${response.status})`);
  }
  return response.blob();
  });
}

function ensureCameraViewer() {
  let viewer = document.querySelector("#cameraViewer");
  if (viewer) return viewer;
  viewer = document.createElement("div");
  viewer.id = "cameraViewer";
  viewer.className = "camera-viewer";
  viewer.hidden = true;
  viewer.innerHTML = `
    <section class="camera-viewer-panel" role="dialog" aria-modal="true" aria-label="摄像头直播">
      <header><div><span>本地直连</span><strong data-camera-title></strong></div><button type="button" data-camera-close aria-label="关闭">×</button></header>
      <img data-camera-live alt="">
      <p data-camera-status></p>
    </section>`;
  const close = () => {
    viewer.querySelector("[data-camera-live]").removeAttribute("src");
    viewer.hidden = true;
  };
  viewer.querySelector("[data-camera-close]").addEventListener("click", close);
  viewer.addEventListener("click", (event) => { if (event.target === viewer) close(); });
  document.body.append(viewer);
  return viewer;
}

function openCameraViewer(camera) {
  const viewer = ensureCameraViewer();
  const image = viewer.querySelector("[data-camera-live]");
  viewer.querySelector("[data-camera-title]").textContent = camera.name;
  viewer.querySelector("[data-camera-status]").textContent = "家庭服务器直连 · 约 5 帧/秒";
  image.alt = `${camera.name} 实时直播`;
  image.src = `${camera.live_url}?t=${Date.now()}`;
  viewer.hidden = false;
}


function selectedDevice() {
  return model.devices.find((device) => device.id === model.selectedId);
}

function controllableDevice() {
  const device = selectedDevice();
  return device?.online === false ? null : device;
}

function cancelOfflineAdjustment(device) {
  if (device.online !== false) return;
  climateCommands.cancelTemperature(device.id);
  if (temperatureGesture?.deviceId === device.id) finishTemperatureGesture(temperatureGesture, true);
}

function draftFromDevice(device) {
  return {
    temperature: device.target_temperature || 26,
    mode: modeToApi[device.mode] || "cool",
    fan: fanToApi[device.fan_speed] || "auto",
    vertical: verticalToApi[device.vertical_swing] || "middle",
    horizontal: horizontalToApi[device.horizontal_swing] || "center",
    sleep: Boolean(device.sleep),
    light: Boolean(device.light),
    quiet: Boolean(device.quiet),
    lowerOutlet: Boolean(device.lower_outlet),
    antiDirect: Boolean(device.anti_direct),
    turbo: Boolean(device.turbo),
    health: Boolean(device.health),
    auxiliaryHeat: Boolean(device.auxiliary_heat),
    auxiliaryHeatMode: device.auxiliary_heat_mode || "auto",
  };
}

function kfr72lwModeLocks(device, mode) {
  const none = { temp: false, fan: false, sleep: false, quiet: false, turbo: false, aux: false, hint: "" };
  if (!device?.capabilities?.mode_constraints) return none;
  const m = String(mode || "").toLowerCase();
  if (m === "auto") {
    return { temp: true, fan: false, sleep: true, quiet: true, turbo: true, aux: true, hint: "自动模式不可调温，禁用睡眠/静音/强劲/电辅热" };
  }
  if (m === "dry") {
    return { temp: false, fan: true, sleep: true, quiet: true, turbo: true, aux: true, hint: "除湿模式强制低风速，禁用睡眠/静音/强劲/电辅热" };
  }
  if (m === "fan") {
    return { temp: false, fan: false, sleep: true, quiet: true, turbo: true, aux: true, hint: "送风模式禁用睡眠/静音/强劲/电辅热" };
  }
  if (m === "cool") {
    return { temp: false, fan: false, sleep: false, quiet: false, turbo: false, aux: true, hint: "" };
  }
  return none;
}

function ensureDraft(device, sync = false) {
  const selectedEditing = device.id === model.selectedId
    && (el("#climateCard")?.classList.contains("is-busy")
      || el("#temperatureRing")?.classList.contains("is-dragging")
      || el("#climateCard")?.contains(document.activeElement)
        && document.activeElement.matches("input, select, textarea"));
  if (!model.drafts.has(device.id) || sync && !climateCommands.adjusting(device.id) && !selectedEditing) {
    model.drafts.set(device.id, draftFromDevice(device));
  }
  return model.drafts.get(device.id);
}

async function loadAll(refresh = true, { silent = false } = {}) {
  if (climateStatusLoad) return climateStatusLoad;
  if (!silent) setStatus("正在同步空调状态", "");
  climateStatusLoad = (async () => {
    try {
      const revision = climateCommands.revision;
      const devices = await api(`/api/devices?refresh=${refresh}`, { headers: requestHeaders() });
      model.authenticated = true;
      updateAuthControls();
      if (climateCommands.canApplyRefresh(revision)) {
        model.devices = devices;
        devices.forEach((device) => {
          cancelOfflineAdjustment(device);
          ensureDraft(device, true);
        });
        if (!devices.some((device) => device.id === model.selectedId)) {
          model.selectedId = devices[0]?.id || null;
        }
        render();
      }
      const count = model.devices.filter((device) => device.online !== false).length;
      setStatus(`${count} 台空调本地在线`, count ? "online" : "error");
    } catch (error) {
      if (!error.isAuthError && !silent) {
      setStatus("连接失败", "error");
      showToast(error.message);
      }
    } finally {
      climateStatusLoad = null;
    }
  })();
  return climateStatusLoad;
}

const viewLoads = new Map();
let timerRevision = 0;
let waitingForPlug = false;
let savingSchedule = false;
let hotataDraftDirty = false;

async function loadViewData(view, force = false, { silent = false, realtime = false } = {}) {
  if (!view || view === "control") return;
  if (viewLoads.has(view)) return viewLoads.get(view);

  const request = (async () => {
    try {
      if (view === "home") {
        if (homeDashboard) await homeDashboard.load(force && !realtime);
      } else if (view === "scenes") {
        if (h5ScenesSubTab === "automations" && automationsPanel) await automationsPanel.load();
        else if (scenesAlertsPanel) await scenesAlertsPanel.load(force && !realtime);
      } else if (view === "tv") {
        if (document.hidden || tvRefresh.writing) return;
        const version = tvRefresh.version;
        const tv = await api("/api/tv", { headers: requestHeaders() });
        if (document.body.dataset.view === "tv" && !document.hidden) {
          tvRefresh.status(version, tv, force && !realtime);
        }
      } else if (view === "aupu") {
        const revision = timerRevision;
        const [device, schedules, wh, pendingTasks] = await Promise.all([
          api("/api/aupu", { headers: requestHeaders() }),
          api("/api/schedules", { headers: requestHeaders() }),
          api("/api/water-heater", { headers: requestHeaders() }).catch(() => model.waterHeater),
          api("/api/automations/tasks/list?status=pending", { headers: requestHeaders() }).catch(() => []),
        ]);
        if (revision !== timerRevision) return;
        model.aupu = device;
        model.schedules = schedules;
        if (wh) model.waterHeater = wh;
        model.aupuLinkageTasks = Array.isArray(pendingTasks)
          ? pendingTasks.filter((t) => t.status === "pending" && (t.device_id === "water-heater" || String(t.resource_key || "").startsWith("water-heater")))
          : [];
        renderAupu();
      } else if (view === "opple") {
        model.opple = await api("/api/opple", { headers: requestHeaders() });
        renderOpple();
      } else if (view === "plug") {
        model.plug = await api("/api/plug", { headers: requestHeaders() });
        renderPlug();
      } else if (view === "xiaomi-scale") {
        const statusPath = realtime ? "/api/xiaomi-scale?scan_seconds=4" : "/api/xiaomi-scale";
        [model.xiaomiScale, model.xiaomiScaleHistory, model.xiaomiScaleSummary, model.xiaomiScalePreferences] = await Promise.all([
          api(statusPath, { headers: requestHeaders() }),
          api("/api/xiaomi-scale/history?limit=100", { headers: requestHeaders() }).catch(() => []),
          api(`/api/xiaomi-scale/summary?days=${model.xiaomiScaleDays}`, { headers: requestHeaders() }).catch(() => null),
          api("/api/xiaomi-scale/preferences", { headers: requestHeaders() }).catch(() => model.xiaomiScalePreferences),
        ]);
        renderXiaomiScale();
      } else if (view === "smart-device") {
        model.tmall = await api("/api/tmall", { headers: requestHeaders() });
        renderSmartDevices();
      } else if (view === "dreame") {
        model.dreame = await api("/api/dreame", { headers: requestHeaders() });
        renderSmartDevices();
      } else if (view === "ezviz") {
        model.ezviz = await api("/api/ezviz", { headers: requestHeaders() });
        renderEzviz();
      } else if (view === "purifier") {
        await Promise.all([purifierPanel?.refresh(), purifierSchedulePanel?.load()]);
      } else if (view === "hood") {
        await kitchenPanels?.refreshHood(force && !realtime);
      } else if (view === "oven") {
        await kitchenPanels?.refreshOven(force && !realtime);
      } else if (view === "energy") {
        if (!energyPanel && typeof window.createEnergyPanel === "function") {
          energyPanel = window.createEnergyPanel({
            container: el("#energyPanelMount"),
            api,
            headers: requestHeaders,
            showToast,
            onSummary: (sum) => { model.energySummary = sum; },
          });
        }
        if (energyPanel) await energyPanel.load();
      } else if (view === "lock") {
        if (!lockPanel && typeof window.createLockCenterPanel === "function") {
          lockPanel = window.createLockCenterPanel({
            container: el("#lockPanelMount"),
            api,
            headers: requestHeaders,
            showToast,
            onNavigate: (v, targetId) => switchView(v, targetId || null, { source: "push" }),
            onStatusChange: (st) => {
              model.lock = st;
              homeDashboard?.syncLock?.(st);
            },
          });
        }
        if (lockPanel) await lockPanel.load(Boolean(force && !realtime));
      } else if (view === "water-heater") {
        const whUrl = (force && !realtime) ? "/api/water-heater?refresh=1" : "/api/water-heater";
        model.waterHeater = await api(whUrl, { headers: requestHeaders() });
        renderWaterHeater();
        homeDashboard?.syncWaterHeater?.(model.waterHeater);
      } else if (view === "hotata") {
        model.hotata = await api("/api/hotata", { headers: requestHeaders() });
        renderHotata();
      } else if (view === "schedule") {
        if (timersV2Panel) timersV2Panel.load(realtime);
        const revision = timerRevision;
        const tvVersion = tvRefresh.version;
        const [schedules, tv, plug, aupu] = await Promise.all([
          api("/api/schedules", { headers: requestHeaders() }),
          api("/api/tv", { headers: requestHeaders() }).catch(() => model.tv),
          api("/api/plug", { headers: requestHeaders() }).catch(() => null),
          api("/api/aupu", { headers: requestHeaders() }).catch(() => model.aupu),
        ]);
        if (revision !== timerRevision || viewLoads.get(view) !== request
          || document.body.dataset.view !== view) return;
        if (tvVersion === tvRefresh.version && !tvRefresh.writing) model.tv = tv;
        Object.assign(model, { schedules, plug, aupu });
        renderScheduleTargets();
        if (waitingForPlug) {
          if (plug?.configured && plug.online && typeof plug.on === "boolean") {
            el("#scheduleAction").value = plug.on ? "off" : "on";
            waitingForPlug = false;
            updateScheduleControls();
          } else if (!silent) {
            showToast("未确认智能插座状态，请刷新重试");
          }
        }
        renderSchedules();
      }
    } catch (error) {
      if (!error.isAuthError && !silent) showToast(error.message);
    }
  })();

  viewLoads.set(view, request);
  try {
    await request;
  } finally {
    if (viewLoads.get(view) === request) viewLoads.delete(view);
  }
}

function realtimeRefreshPaused() {
  if (!model.authenticated || document.hidden) return true;
  if (document.querySelector("dialog[open], .is-busy, .is-dragging")) return true;
  return document.activeElement?.matches("input, select, textarea") || false;
}

function scheduleRealtimeRefresh(delay) {
  clearTimeout(realtimeRefreshTimer);
  if (document.hidden) return;
  const view = document.body.dataset.view || "control";
  if (realtimeRefreshIntervals[view] === 0) return;
  realtimeRefreshTimer = setTimeout(runRealtimeRefresh, delay ?? realtimeRefreshIntervals[view] ?? 10_000);
}

async function runRealtimeRefresh() {
  const view = document.body.dataset.view || "control";
  try {
    if (!realtimeRefreshPaused()) {
      if (view === "control") await loadAll(true, { silent: true });
      else await loadViewData(view, true, { silent: true, realtime: true });
    }
  } finally {
    scheduleRealtimeRefresh();
  }
}

function setStatus(text, className) {
  statusLine.className = `status-line ${className}`;
  statusLine.querySelector("span").textContent = text;
}

function render() {
  renderTabs();
  renderDevice();
  renderScheduleTargets();
  renderSchedules();
  renderTV();
  renderAupu();
  renderPlug();
  renderOpple();
  renderXiaomiScale();
  renderWaterHeater();
  renderSmartDevices();
  renderEzviz();
}

function renderEzviz() {
  if (!model.ezviz) return;
  if (window.EzvizCenter) {
    window.EzvizCenter.init({
      model,
      api,
      showToast,
      onStatusUpdated: () => {
        if (typeof renderHomeDashboard === "function") renderHomeDashboard();
      },
    });
    window.EzvizCenter.render(model.ezviz);
    return;
  }
  const summary = el("#ezvizSummary");
  if (summary) {
    const cameras = model.ezviz.cameras || [];
    const online = cameras.filter((camera) => camera.online).length;
    summary.textContent = `${online}/${cameras.length} 路摄像头在线`;
  }
}

function renderSmartDevices() {
  const tmall = model.tmall;
  const dreame = model.dreame;
  if (tmall) {
    el("#tmallSummary").textContent = `${tmall.online_count}/${tmall.devices.length} 台局域网在线`;
    el("#tmallNotice").textContent = tmall.notice || "";
    el("#tmallDeviceList").replaceChildren(...tmall.devices.map((device) => {
      const row = document.createElement("div");
      row.className = "tmall-device";
      row.innerHTML = `<div class="tmall-speaker-left"><span class="tmall-speaker-ico" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="3" width="12" height="18" rx="3"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="7.5" r="1"/></svg></span><div><strong>${device.name}</strong><span>${device.ip}</span></div></div><b class="device-presence ${device.online ? "online" : ""}">${device.online ? "在线" : "离线"}</b>`;
      return row;
    }));
    const bridge = tmall.voice_bridge || {};
    el("#tmallBridgeStatus").textContent = bridge.configured
      ? "家庭服务器技能网关已就绪"
      : "等待生成 AliGenie 技能凭据";
    if (bridge.developer_url) el("#tmallDeveloperLink").href = bridge.developer_url;
  }
  if (dreame) {
    el("#dreameName").textContent = dreame.device_name || dreame.model_name || "追觅 X30";
    el("#dreameStatus").textContent = dreame.configured
      ? `${dreame.ip} · ${dreame.online ? "云端在线" : (dreame.error || "暂时离线")}`
      : `${dreame.ip} · 等待 Dreamehome 授权`;
    el("#dreameBattery").textContent = dreame.battery ?? "—";
    el("#dreameArea").textContent = dreame.cleaned_area ?? "—";
    el("#dreameTime").textContent = dreame.cleaning_time ?? "—";
    el("#dreameCount").textContent = dreame.cleaning_count ?? "—";
    el("#dreameBaseStatus").textContent = dreame.base_status_text || "基站状态未知";
    el("#dreameTankStatus").textContent =
      `${[0, 3].includes(dreame.clean_water_tank_status) ? "清水箱正常" : "请检查清水箱"} · ${dreame.dirty_water_tank_status === 0 ? "污水箱正常" : "请检查污水箱"}`;
    const values = {
      cleaning_mode: dreame.cleaning_mode_value,
      suction_level: dreame.suction_level,
      wetness_level: dreame.wetness_level,
      mop_wash_level: dreame.mop_wash_level,
      volume: dreame.volume,
    };
    document.querySelectorAll("[data-dreame-setting]").forEach((control) => {
      const setting = control.dataset.dreameSetting;
      if (control.type === "checkbox") {
        control.checked = Boolean(dreame[setting]);
      } else if (values[setting] != null) {
        control.value = String(values[setting]);
      }
      control.disabled = !dreame.configured || !dreame.online;
    });
    el("#dreameVolumeValue").textContent = dreame.volume ?? "—";
    const capabilities = new Set(dreame.capabilities || []);
    document.querySelectorAll("[data-dreame-capability]").forEach((item) => {
      item.hidden = !capabilities.has(item.dataset.dreameCapability);
    });
    const consumables = {
      dreameMainBrush: dreame.main_brush_left,
      dreameSideBrush: dreame.side_brush_left,
      dreameFilter: dreame.filter_left,
      dreameSensor: dreame.sensor_dirty_left,
      dreameSilverIon: dreame.silver_ion_left,
    };
    Object.entries(consumables).forEach(([id, value]) => {
      el(`#${id}`).textContent = value ?? "—";
      const bar = el(`#${id}Bar`);
      if (bar?.style) {
        const pct = Number.isFinite(Number(value)) ? Math.max(0, Math.min(100, Number(value))) : 0;
        bar.style.width = `${pct}%`;
        bar.classList?.toggle("is-low", pct > 0 && pct <= 20);
      }
    });
    const baseStop = el("#dreameBaseStop");
    baseStop.hidden = ![1, 2].includes(dreame.base_status);
    baseStop.dataset.dreameAction = dreame.base_status === 2 ? "stop_drying" : "stop_washing";
    el("#dreameSetupButton").textContent = dreame.configured ? "重新连接 Dreamehome" : "连接 Dreamehome";
    document.querySelectorAll("[data-dreame-action]").forEach((button) => {
      button.disabled = !dreame.configured || !dreame.online;
    });
  }
}

async function sendDreameCommand(action) {
  try {
    model.dreame = await api("/api/dreame/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({ action }),
    });
    renderSmartDevices();
    showToast("追觅 X30 指令已发送");
  } catch (error) {
    showToast(error.message);
  }
}

async function sendDreameSetting(setting, value, control) {
  control.disabled = true;
  try {
    model.dreame = await api("/api/dreame/setting", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({ setting, value }),
    });
    renderSmartDevices();
    showToast("追觅 X30 设置已更新");
  } catch (error) {
    renderSmartDevices();
    showToast(error.message);
  } finally {
    control.disabled = false;
  }
}

function renderWaterHeater() {
  const device = model.waterHeater;
  if (!device) return;
  if (waterHeaterPanel) { waterHeaterPanel.render(device); return; }
  el("#waterHeaterStatus").textContent = `${device.ip} · ${device.status_text}`;
  el("#waterHeaterLanStatus").textContent =
    device.reachable ? "局域网在线" : "当前离线";
  el("#waterHeaterCloudStatus").textContent =
    device.control_ready ? "已授权" : "等待华为授权";
  el("#waterHeaterNotice").textContent = device.notice;
  el("#waterHeaterAuthButton").textContent =
    device.control_ready ? "查看云授权" : "配置云授权";
}

function renderHotata() {
  const device = model.hotata;
  if (!device) return;
  el("#hotataStatus").textContent = device.configured
    ? `${device.ip} · ${device.online ? "云端在线" : (device.error || "云端离线")}`
    : `${device.ip} · 等待好太太账号授权`;
  el("#hotataMotorText").textContent = device.motor_text || "状态未知";
  const simPos = Math.max(0, Math.min(100, Number(device.simulated_position ?? 100)));
  const bestPos = Math.max(0, Math.min(95, Number(device.best_position ?? 50)));
  el("#hotataPosition").textContent = `${simPos}%`;
  el("#hotataBestLabel").textContent = `${bestPos}%`;
  const hStage = el("#hotataVisualStage");
  if (hStage?.style?.setProperty) {
    hStage.style.setProperty("--rack-pos", `${simPos}%`);
    hStage.style.setProperty("--best-pos", `${bestPos}%`);
  }
  const active = document.activeElement;
  const editingBest = hotataDraftDirty || active === el("#hotataBestPosition") || active === el("#hotataTravelSeconds");
  if (!editingBest) {
    el("#hotataBestValue").textContent = `${device.best_position ?? 50}%`;
    el("#hotataBestPosition").value = String(device.best_position ?? 50);
    el("#hotataTravelSeconds").value = String(device.full_travel_seconds ?? 0);
  }
  el("#hotataSaveSettings").textContent = hotataDraftDirty ? "保存收衣点*" : "保存收衣点";
  el("#hotataLight").checked = Boolean(device.light);
  el("#hotataDisinfection").checked = Boolean(device.disinfection);
  const ready = Boolean(device.configured && device.online);
  document.querySelectorAll("[data-hotata-action], #hotataLight, #hotataDisinfection")
    .forEach((control) => { control.disabled = !ready; });
  el("#hotataBestButton").disabled = !ready || !(device.full_travel_seconds > 0);
  el("#hotataSetupButton").textContent = device.configured
    ? "重新连接好太太账号"
    : "连接好太太账号";
}

async function sendHotataCommand(action, enabled = null) {
  const view = el("#hotataView");
  view.classList.add("is-busy");
  try {
    model.hotata = await api("/api/hotata/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({ action, enabled }),
    });
    renderHotata();
    showToast(action === "stop" ? "晾衣机已暂停" : "晾衣机指令已发送");
  } catch (error) {
    renderHotata();
    showToast(error.message);
  } finally {
    view.classList.remove("is-busy");
  }
}

async function saveHotataSettings() {
  const button = el("#hotataSaveSettings");
  button.disabled = true;
  try {
    model.hotata = await api("/api/hotata/settings", {
      method: "PUT",
      headers: requestHeaders(true),
      body: JSON.stringify({
        best_position: Number(el("#hotataBestPosition").value),
        full_travel_seconds: Number(el("#hotataTravelSeconds").value),
      }),
    });
    hotataDraftDirty = false;
    renderHotata();
    showToast("最佳收衣点已保存");
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}


function plugSupports(name) {
  return Boolean(model.plug?.capabilities?.includes(name));
}

function renderPlug() {
  const device = model.plug;
  if (!device) return;
  el("#plugStatus").textContent = device.online
    ? `${device.ip} · ${device.configured ? (device.on ? "已通电" : "已关闭") : "已发现，等待连接"}`
    : `${device.ip} · ${device.error || "离线"}`;
  el("#plugPowerButton").classList.toggle("is-on", Boolean(device.on));
  el("#plugPowerButton").disabled = !device.configured || !device.online;
  el("#plugElectricPower").textContent = device.electric_power ?? "—";
  const maxW = Number(device.max_power) > 0 ? Number(device.max_power) : 2500;
  const curW = Number.isFinite(Number(device.electric_power)) ? Math.max(0, Number(device.electric_power)) : 0;
  const loadPct = Math.min(100, Math.round((curW / maxW) * 100));
  const fillEl = el("#plugLoadFill");
  if (fillEl?.style) {
    fillEl.style.width = `${device.online && device.on ? loadPct : 0}%`;
    fillEl.classList?.toggle("is-warn", loadPct >= 65 && loadPct < 85);
    fillEl.classList?.toggle("is-high", loadPct >= 85);
  }
  const badgeEl = el("#plugLoadBadge");
  if (badgeEl) {
    const pctLabel = curW > 0 && loadPct === 0 ? "<1%" : `${loadPct}%`;
    badgeEl.textContent = !device.online ? "离线" : (device.on ? `负载 ${pctLabel}` : "已断电");
    badgeEl.classList?.toggle("is-online", Boolean(device.online && device.on && loadPct < 65));
    badgeEl.classList?.toggle("is-warm", Boolean(device.online && device.on && loadPct >= 65 && loadPct < 85));
    badgeEl.classList?.toggle("is-danger", Boolean(device.online && device.on && loadPct >= 85));
  }
  const capEl = el("#plugLoadCap");
  if (capEl) capEl.textContent = `上限 ${maxW} W`;
  el("#plugEnergy").textContent = device.energy_kwh ?? "—";
  el("#plugTemperature").textContent = device.temperature ?? "—";
  el("#plugFault").textContent = device.fault_name || "—";
  el("#plugFault").classList.toggle("has-fault", Boolean(device.fault));

  const settings = [
    ["plugDefaultStateField", "default_power_state"],
    ["plugLockCard", "physical_lock"],
    ["plugIndicatorCard", "indicator_light"],
    ["plugChargingCard", "charging_protection"],
    ["plugMaxPowerCard", "max_power_limit"],
    ["plugMaxPowerField", "max_power"],
  ];
  settings.forEach(([id, capability]) => {
    el(`#${id}`).hidden = device.configured && !plugSupports(capability);
  });
  el("#plugDefaultState").value = String(device.default_power_state ?? 0);
  el("#plugLock").checked = Boolean(device.physical_lock);
  el("#plugIndicator").checked = Boolean(device.indicator_light);
  el("#plugCharging").checked = Boolean(device.charging_protection);
  el("#plugMaxPowerEnabled").checked = Boolean(device.max_power_limit);
  el("#plugMaxPower").value = String(device.max_power ?? 2500);
  document.querySelectorAll("#plugView input, #plugView select").forEach((control) => {
    control.disabled = !device.configured || !device.online;
  });
  el("#plugSetupButton").hidden = device.configured;
  el("#plugScheduleButton").hidden = !device.configured;
}

async function sendPlugCommand(payload) {
  el("#plugView").classList.add("is-busy");
  try {
    model.plug = await api("/api/plug/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify(payload),
    });
    renderPlug();
    showToast("智能插座设置已生效");
  } catch (error) {
    renderPlug();
    showToast(error.message);
  } finally {
    el("#plugView").classList.remove("is-busy");
  }
}

function renderOpple() {
  const device = model.opple;
  if (!device) return;
  el("#oppleStatus").textContent = device.online
    ? `${device.ip} · ${device.power ? "已打开" : "已关闭"} · 本地控制`
    : `${device.ip} · ${device.error || "离线"}`;
  const power = el("#opplePowerButton");
  const brightness = el("#oppleBrightness");
  const color = el("#oppleColor");
  power.classList.toggle("is-on", Boolean(device.power));
  power.disabled = !device.online;
  brightness.disabled = !device.online;
  color.disabled = !device.online;
  if (Number.isFinite(device.brightness)) brightness.value = device.brightness;
  if (Number.isFinite(device.color_temperature)) color.value = device.color_temperature;
  el("#oppleBrightnessValue").textContent =
    Number.isFinite(device.brightness) ? device.brightness : "—";
  el("#oppleColorValue").textContent =
    Number.isFinite(device.color_temperature) ? device.color_temperature : "—";
  const glow = el("#oppleGlow");
  glow.classList.toggle("is-on", Boolean(device.power));
  const bright = Number.isFinite(device.brightness) ? device.brightness : 50;
  const kelvin = Number.isFinite(device.color_temperature) ? device.color_temperature : 4200;
  if (glow.style?.setProperty) {
    glow.style.setProperty("--light-opacity", String(Math.max(0.18, bright / 100)));
    const ratio = Math.max(0, Math.min(1, (kelvin - 2700) / (6500 - 2700)));
    const core = ratio < 0.35 ? "#fff4dc" : (ratio < 0.7 ? "#fffcf4" : "#f0f7ff");
    const halo = ratio < 0.35 ? "#f0ba64" : (ratio < 0.7 ? "#eed9a6" : "#a9cef4");
    glow.style.setProperty("--light-core", core);
    glow.style.setProperty("--light-halo", halo);
  }
  if (brightness.style?.setProperty) {
    const pct = Math.max(0, Math.min(100, ((bright - 4) / 96) * 100));
    brightness.style.setProperty("--range-pct", `${pct.toFixed(1)}%`);
  }
  const glowLabel = el("#oppleGlowLabel");
  if (glowLabel) {
    glowLabel.textContent = !device.online ? "离线" : (device.power ? `${bright}% · ${kelvin}K` : "已关闭");
  }
  if (typeof document.querySelectorAll === "function") {
    document.querySelectorAll(".opple-preset-btn").forEach((btn) => {
      btn.disabled = !device.online;
      const pb = Number(btn.dataset?.brightness);
      const pc = Number(btn.dataset?.color);
      const matched = Boolean(device.power) && Math.abs(bright - pb) <= 6 && Math.abs(kelvin - pc) <= 300;
      btn.classList?.toggle("is-active", matched);
    });
  }
}

function formatBeijingTime(value) {
  if (!value) return "—";
  const text = String(value);
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/.test(text) ? text : `${text}+08:00`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return text.replace("T", " ");
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date).replaceAll("/", "-");
}

const scaleUnitLabels = { kg: "千克", jin: "斤", lb: "磅" };
const scaleUnitToKg = { kg: 1, jin: 0.5, lb: 0.45359237 };

function scaleWeightToKg(value, unit) {
  const number = Number(value);
  const factor = scaleUnitToKg[String(unit || "").toLowerCase()];
  return Number.isFinite(number) && factor ? number * factor : null;
}

function scaleWeightFromKg(value, unit) {
  const factor = scaleUnitToKg[unit] || 1;
  return Number(value) / factor;
}

function formatScaleWeight(value, sourceUnit, displayUnit) {
  const kg = scaleWeightToKg(value, sourceUnit);
  if (!Number.isFinite(kg)) return "—";
  return `${scaleWeightFromKg(kg, displayUnit).toFixed(2)} ${scaleUnitLabels[displayUnit] || displayUnit}`;
}

function formatScaleKg(value, displayUnit, signed = false) {
  if (!Number.isFinite(Number(value))) return "—";
  const number = scaleWeightFromKg(Number(value), displayUnit);
  const prefix = signed && number > 0 ? "+" : "";
  return `${prefix}${number.toFixed(2)} ${scaleUnitLabels[displayUnit] || displayUnit}`;
}

function formatScaleShortTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const today = new Date();
  const isToday = date.getFullYear() === today.getFullYear()
    && date.getMonth() === today.getMonth()
    && date.getDate() === today.getDate();
  return new Intl.DateTimeFormat("zh-CN", isToday
    ? { hour: "2-digit", minute: "2-digit", hour12: false }
    : { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })
    .format(date).replaceAll("/", "-");
}

function renderXiaomiScaleTrend(points, displayUnit) {
  const host = el("#xiaomiScaleTrend");
  if (!host) return;
  host.replaceChildren();
  if (!Array.isArray(points) || points.length < 2) {
    const empty = document.createElement("span");
    empty.textContent = "至少需要两次稳定称重才显示趋势";
    host.append(empty);
    return;
  }
  const values = points.map((point) => scaleWeightFromKg(Number(point.weight_kg), displayUnit));
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = Math.max(max - min, 0.1);
  const width = 360;
  const height = 130;
  const padding = 18;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "体重趋势图");
  const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
  const gradient = document.createElementNS("http://www.w3.org/2000/svg", "linearGradient");
  gradient.setAttribute("id", "xiaomiScaleTrendGradient");
  gradient.setAttribute("x1", "0");
  gradient.setAttribute("y1", "0");
  gradient.setAttribute("x2", "0");
  gradient.setAttribute("y2", "1");
  [["0%", ".24"], ["100%", "0"]].forEach(([offset, opacity]) => {
    const stop = document.createElementNS("http://www.w3.org/2000/svg", "stop");
    stop.setAttribute("offset", offset);
    stop.setAttribute("stop-color", "#007aff");
    stop.setAttribute("stop-opacity", opacity);
    gradient.append(stop);
  });
  defs.append(gradient);
  svg.append(defs);
  const area = document.createElementNS("http://www.w3.org/2000/svg", "polygon");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  const coordinates = values.map((value, index) => {
    const x = padding + (width - padding * 2) * (index / Math.max(1, values.length - 1));
    const y = height - padding - ((value - min) / range) * (height - padding * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  path.setAttribute("points", coordinates.join(" "));
  path.setAttribute("fill", "none");
  path.setAttribute("class", "xiaomi-scale-trend-line");
  area.setAttribute("points", `${padding},${height - padding} ${coordinates.join(" ")} ${width - padding},${height - padding}`);
  area.setAttribute("class", "xiaomi-scale-trend-area");
  svg.append(area, path);
  coordinates.forEach((coordinate) => {
    const [x, y] = coordinate.split(",");
    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    circle.setAttribute("cx", x);
    circle.setAttribute("cy", y);
    circle.setAttribute("r", "3.5");
    circle.setAttribute("class", "xiaomi-scale-trend-dot");
    svg.append(circle);
  });
  const label = document.createElement("span");
  label.textContent = `${formatScaleKg(min, displayUnit)} — ${formatScaleKg(max, displayUnit)}`;
  host.append(svg, label);
}

function renderXiaomiScaleInsights() {
  const summary = model.xiaomiScaleSummary || {};
  const preferences = model.xiaomiScalePreferences || {};
  const displayUnit = scaleUnitToKg[preferences.display_unit] ? preferences.display_unit : "jin";
  const average = el("#xiaomiScaleAverage");
  const change = el("#xiaomiScaleChange");
  const range = el("#xiaomiScaleRange");
  const period = el("#xiaomiScaleSummaryPeriod");
  const hasSummary = Number(summary.count || 0) > 0;
  if (average) average.textContent = hasSummary && summary.average_kg != null ? formatScaleKg(summary.average_kg, displayUnit) : "—";
  if (change) change.textContent = hasSummary && summary.change_kg != null ? formatScaleKg(summary.change_kg, displayUnit, true) : "—";
  if (range) {
    if (hasSummary && summary.min_kg != null && summary.max_kg != null) {
      const lo = scaleWeightFromKg(summary.min_kg, displayUnit);
      const hi = scaleWeightFromKg(summary.max_kg, displayUnit);
      const u = displayUnit === "kg" ? "kg" : (displayUnit === "lb" ? "lb" : "斤");
      range.textContent = `${lo.toFixed(1)}–${hi.toFixed(1)}${u}`;
    } else {
      range.textContent = "—";
    }
  }
  if (period) period.textContent = `近 ${summary.days || model.xiaomiScaleDays} 天 · ${summary.count || 0} 条`;
  document.querySelectorAll("[data-scale-days]").forEach((button) => {
    button.classList.toggle("active", Number(button.dataset.scaleDays) === Number(model.xiaomiScaleDays));
  });
  renderXiaomiScaleTrend(summary.points || [], displayUnit);
}

function renderXiaomiScale() {
  const device = model.xiaomiScale;
  if (!device) return;
  const advertisement = device.advertisement || {};
  const hasWeight = Boolean(advertisement.has_weight)
    && Number.isFinite(Number(advertisement.weight));
  const preferences = model.xiaomiScalePreferences || {};
  const displayUnit = scaleUnitToKg[preferences.display_unit] ? preferences.display_unit : "jin";
  const history = Array.isArray(model.xiaomiScaleHistory) ? model.xiaomiScaleHistory : [];
  const latestRecord = history[0] || null;
  const weight = hasWeight
    ? formatScaleWeight(advertisement.weight, advertisement.unit, displayUnit)
    : (latestRecord ? formatScaleWeight(latestRecord.weight, latestRecord.unit, displayUnit) : "—");
  const latestRecordKg = history[0] ? scaleWeightToKg(history[0].weight, history[0].unit) : null;
  const previousRecordKg = history[1] ? scaleWeightToKg(history[1].weight, history[1].unit) : null;

  el("#xiaomiScaleStatus").textContent = device.online
    ? "蓝牙连接正常，读数会自动保存"
    : "暂未发现电子秤，请站上秤面唤醒";
  el("#xiaomiScaleWeight").textContent = weight;
  el("#xiaomiScaleWeightLabel").textContent = hasWeight ? "本次体重" : (latestRecord ? "最近体重" : "本次体重");
  el("#xiaomiScaleReading").textContent = hasWeight
    ? (advertisement.stable ? "读数已稳定并保存" : "正在测量，请保持身体稳定")
    : (latestRecord ? `记录于 ${formatBeijingTime(latestRecord.measured_at || latestRecord.recorded_at)}` : "站上秤面，保持身体稳定");
  const live = el("#xiaomiScaleLive");
  if (live) {
    live.classList.toggle("is-online", Boolean(device.online));
    live.classList.toggle("is-measuring", Boolean(hasWeight && !advertisement.stable));
    live.querySelector("span").textContent = hasWeight
      ? (advertisement.stable ? "已记录" : "测量中")
      : (device.online ? "已连接" : "等待称重");
  }
  el("#xiaomiScaleStability").textContent = hasWeight
    ? (advertisement.stable ? "已稳定" : "测量中")
    : "—";
  const latestStableAt = hasWeight && advertisement.measured_at
    ? advertisement.measured_at
    : history[0]?.measured_at || advertisement.measured_at;
  el("#xiaomiScaleMeasuredAt").textContent = formatBeijingTime(latestStableAt);
  const measuredAt = el("#xiaomiScaleMeasuredAt");
  if (measuredAt) measuredAt.textContent = formatScaleShortTime(latestStableAt);
  el("#xiaomiScaleMac").textContent = device.mac || "—";
  el("#xiaomiScaleRaw").textContent = advertisement.raw
    ? `广播：${advertisement.raw}`
    : "未收到广播数据";

  el("#xiaomiScaleHistorySummary").textContent = history.length ? `${history.length} 条` : "暂无记录";
  const previousChange = el("#xiaomiScalePreviousChange");
  if (previousChange) {
    const delta = Number.isFinite(latestRecordKg) && Number.isFinite(previousRecordKg)
      ? latestRecordKg - previousRecordKg
      : null;
    previousChange.textContent = Number.isFinite(delta) ? formatScaleKg(delta, displayUnit, true) : "首次记录";
    previousChange.classList.toggle("is-good", Number.isFinite(delta) && delta <= 0);
    previousChange.classList.toggle("is-warning", Number.isFinite(delta) && delta > 0);
  }
  const targetProgress = el("#xiaomiScaleTargetProgress");
  if (targetProgress) {
    const targetKg = Number(preferences.target_weight_kg);
    const currentKg = Number.isFinite(latestRecordKg) ? latestRecordKg : scaleWeightToKg(advertisement.weight, advertisement.unit);
    if (preferences.target_enabled && Number.isFinite(targetKg) && Number.isFinite(currentKg)) {
      const delta = currentKg - targetKg;
      targetProgress.textContent = delta <= 0 ? "已达成" : `还差 ${formatScaleKg(delta, displayUnit)}`;
      targetProgress.classList.toggle("is-good", delta <= 0);
    } else {
      targetProgress.textContent = "未设置";
      targetProgress.classList.remove("is-good");
    }
  }

  el("#xiaomiScaleHistoryList").replaceChildren(...history.slice(0, 12).map((record, index) => {
    const row = document.createElement("div");
    row.className = "xiaomi-scale-history-row";
    const weightText = Number.isFinite(Number(record.weight))
      ? formatScaleWeight(record.weight, record.unit, displayUnit)
      : "—";
    const body = document.createElement("div");
    const weight = document.createElement("strong");
    weight.textContent = weightText;
    const time = document.createElement("small");
    time.textContent = formatBeijingTime(record.measured_at || record.recorded_at);
    body.append(weight, time);
    const nextRecord = history[index + 1];
    const recordKg = scaleWeightToKg(record.weight, record.unit);
    const nextKg = nextRecord ? scaleWeightToKg(nextRecord.weight, nextRecord.unit) : null;
    const delta = Number.isFinite(recordKg) && Number.isFinite(nextKg) ? recordKg - nextKg : null;
    const change = document.createElement("span");
    change.textContent = Number.isFinite(delta) ? `较上次 ${formatScaleKg(delta, displayUnit, true)}` : "首次记录";
    change.classList.toggle("is-up", Number.isFinite(delta) && delta > 0);
    change.classList.toggle("is-down", Number.isFinite(delta) && delta < 0);
    row.append(body, change);
    return row;
  }));
  const collector = el("#xiaomiScaleCollector");
  if (collector) {
    const scanText = device.last_scan_at ? `最近扫描：${formatBeijingTime(device.last_scan_at)}` : "尚未扫描";
    const intervalText = device.collector_enabled ? `自动采集：每 ${Math.round((device.poll_seconds || 0) / 60)} 分钟` : "自动采集已关闭";
    collector.textContent = `${intervalText} · ${scanText}${device.last_scan_error ? ` · ${device.last_scan_error}` : ""}`;
  }
  const unitSelect = el("#xiaomiScaleUnit");
  const target = el("#xiaomiScaleTarget");
  const targetEnabled = el("#xiaomiScaleTargetEnabled");
  if (unitSelect) unitSelect.value = displayUnit;
  if (target) target.value = Number.isFinite(Number(preferences.target_weight_kg)) ? preferences.target_weight_kg : "";
  if (targetEnabled) targetEnabled.checked = Boolean(preferences.target_enabled);
  renderXiaomiScaleInsights();
}

async function sendOppleCommand(payload) {
  el("#oppleView").classList.add("is-busy");
  try {
    model.opple = await api("/api/opple/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify(payload),
    });
    renderOpple();
    showToast("欧普灯设置已生效");
  } catch (error) {
    renderOpple();
    showToast(error.message);
  } finally {
    el("#oppleView").classList.remove("is-busy");
  }
}

function queueOppleCommand(payload) {
  opplePendingCommand = { ...opplePendingCommand, ...payload };
  clearTimeout(oppleCommandTimer);
  oppleCommandTimer = setTimeout(() => {
    const command = opplePendingCommand;
    opplePendingCommand = {};
    sendOppleCommand(command);
  }, 220);
}

function renderAupu() {
  const device = model.aupu;
  if (!device) return;
  model.aupuTimers.clear();
  model.schedules
    .filter((item) => item.status === "pending" && item.device_id === AUPU_DEVICE_ID)
    .forEach((item) => {
      const command = item.command || {};
      if (command.mode === 0 && item.label?.includes("浴霸")) {
        const modeMatch = item.label.match(/模式(\d+)/);
        if (modeMatch) model.aupuTimers.set(`mode:${modeMatch[1]}`, item.id);
      }
    });
  el("#aupuStatus").textContent = device.online
    ? `${device.ip} · ${device.configured ? "本地在线" : "已发现，等待连接"}`
    : `${device.ip} · ${device.error || "离线"}`;
  el("#aupuModeName").textContent = device.mode_name || "—";
  const aupuStage = el("#aupuStage");
  if (aupuStage?.dataset) {
    const mn = String(device.mode_name || "");
    const mood = (!device.online || Number(device.mode) === 0 || mn.includes("待机") || mn.includes("关闭"))
      ? "standby"
      : ((mn.includes("暖") || mn.includes("热") || mn.includes("沐浴") || mn.includes("干燥")) ? "heat" : "vent");
    aupuStage.dataset.aupuMood = mood;
  }
  el("#aupuModes").replaceChildren(...device.modes.map((mode) => {
    const row = document.createElement("div");
    row.className = "aupu-mode-action";
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.aupuMode = mode.value;
    button.textContent = mode.label;
    button.classList.toggle("active", mode.value === device.mode);
    button.disabled = !device.configured || !device.online;
    if (Number(mode.value) === 0) {
      row.classList.add("is-standby");
      row.append(button);
      return row;
    }
    const timer = document.createElement("button");
    timer.type = "button";
    timer.className = "aupu-timer-button";
    timer.dataset.aupuTimer = `mode:${mode.value}`;
    timer.setAttribute("aria-label", `${mode.label}开启30分钟后关闭`);
    timer.innerHTML = "<span>30分钟</span>";
    timer.disabled = button.disabled;
    timer.classList.toggle("is-scheduled", model.aupuTimers.has(timer.dataset.aupuTimer));
    row.append(button, timer);
    return row;
  }));
  el("#aupuLight").checked = Boolean(device.light);
  el("#aupuLight").disabled = !device.configured || !device.online;
  el("#aupuSetupButton").hidden = device.configured;

  const canControl = Boolean(device.configured && device.online);
  const modeNum = Number(device.mode || 0);
  const lightOn = Boolean(device.light);
  document.querySelectorAll("#aupuScenes [data-aupu-scene]").forEach((btn) => {
    btn.disabled = !canControl;
    const sc = btn.dataset.aupuScene;
    const active = (
      (sc === "bath" && modeNum === 2 && lightOn) ||
      (sc === "dry" && modeNum === 5) ||
      (sc === "vent" && modeNum === 4) ||
      (sc === "leave" && modeNum === 0 && !lightOn)
    );
    btn.classList.toggle("is-active", active);
  });

  renderAupuLiveBar();
}

let aupuLiveTickId = null;

function fmtAupuRemain(isoStr) {
  if (!isoStr) return "";
  const ms = Date.parse(isoStr) - Date.now();
  if (!Number.isFinite(ms) || ms <= 0) return "即将结束";
  const sec = Math.ceil(ms / 1000);
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return m > 0 ? `${m}分${String(s).padStart(2, "0")}秒` : `${s}秒`;
}

function getPendingAupuSchedule() {
  return (model.schedules || []).find(
    (item) => item.status === "pending" && item.device_id === AUPU_DEVICE_ID && item.command?.mode === 0
  ) || null;
}

function _escAupu(v) { return window.SmartHomeUI && window.SmartHomeUI.esc ? window.SmartHomeUI.esc(v) : String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

function renderAupuLiveBar() {
  const bar = el("#aupuLiveBar");
  if (!bar) return;
  const device = model.aupu;
  const rows = [];
  const pendingSched = getPendingAupuSchedule();
  if (pendingSched && device && Number(device.mode || 0) !== 0) {
    const remain = fmtAupuRemain(pendingSched.run_at);
    const isHeat = [1, 2, 5].includes(Number(device.mode));
    rows.push(`
      <div class="aupu-live-row ${isHeat ? "is-heat" : "is-vent"}">
        <span class="aupu-live-info">
          <span class="aupu-live-dot"></span>
          <span>${_escAupu(device.mode_name || "运行")}倒计时中 · 剩余 <strong>${_escAupu(remain)}</strong></span>
        </span>
        <span class="aupu-live-actions">
          <button type="button" class="aupu-live-btn" data-aupu-live-act="extend">+15分钟</button>
          <button type="button" class="aupu-live-btn" data-aupu-live-act="stop">停止</button>
        </span>
      </div>
    `);
  }
  const whTask = (model.aupuLinkageTasks || [])[0] || null;
  const whPreheat = Boolean(model.waterHeater && model.waterHeater.online && model.waterHeater.preheat);
  if (whTask) {
    const remain = fmtAupuRemain(whTask.scheduled_at);
    rows.push(`
      <div class="aupu-live-row is-heat">
        <span class="aupu-live-info">
          <span class="aupu-live-dot"></span>
          <span>热水器零冷水联动预热中 · 约 <strong>${_escAupu(remain)}</strong> 后自动关</span>
        </span>
        <span class="aupu-live-actions">
          <button type="button" class="aupu-live-btn" data-aupu-live-act="goto-wh">去热水器</button>
        </span>
      </div>
    `);
  } else if (whPreheat) {
    rows.push(`
      <div class="aupu-live-row is-heat">
        <span class="aupu-live-info">
          <span class="aupu-live-dot"></span>
          <span>热水器零冷水运行中</span>
        </span>
        <span class="aupu-live-actions">
          <button type="button" class="aupu-live-btn" data-aupu-live-act="goto-wh">去热水器</button>
        </span>
      </div>
    `);
  }
  bar.hidden = rows.length === 0;
  bar.innerHTML = rows.join("");

  const needTick = Boolean((pendingSched || whTask) && document.body.dataset.view === "aupu" && !document.hidden);
  if (needTick && !aupuLiveTickId) {
    aupuLiveTickId = setInterval(() => {
      if (document.body.dataset.view !== "aupu" || document.hidden) {
        clearInterval(aupuLiveTickId);
        aupuLiveTickId = null;
        return;
      }
      renderAupuLiveBar();
    }, 1000);
  } else if (!needTick && aupuLiveTickId) {
    clearInterval(aupuLiveTickId);
    aupuLiveTickId = null;
  }
}

async function sendAupuCommand(payload, timed = false, toastMsg = "") {
  const view = el("#aupuView");
  if (view.classList.contains("is-busy")) return;
  view.classList.add("is-busy");
  try {
    const result = await api(timed ? "/api/aupu/timed-mode" : "/api/aupu/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify(payload),
    });
    if (timed && (!result.device || !result.schedule?.id
      || result.schedule.device_id !== AUPU_DEVICE_ID || result.schedule.status !== "pending"
      || result.schedule.action !== "off" || result.schedule.command?.mode !== 0)) {
      throw new Error("未收到有效的关机任务");
    }
    timerRevision++;
    model.aupu = timed ? result.device : result;
    if (payload.mode !== undefined && payload.mode !== null) {
      model.schedules = model.schedules.filter((item) =>
        item.status !== "pending" || item.device_id !== AUPU_DEVICE_ID);
      if (timed) model.schedules.unshift(result.schedule);
      renderSchedules();
    }
    renderAupu();
    const mins = Number(payload.minutes || 30);
    showToast(toastMsg || (timed ? `浴霸将在${mins}分钟后自动关闭` : "浴霸设置已生效"));
    return model.aupu;
  } catch (error) {
    renderAupu();
    showToast(timed && !error.message?.includes("浴霸")
      ? "定时未确认，请检查浴霸状态和自动关闭任务" : error.message);
    return null;
  } finally {
    view.classList.remove("is-busy");
  }
}

let tvPowerPending = false;

function renderTV() {
  const tv = model.tv;
  if (!tv) return;
  const online = Boolean(tv.online);
  const powerOn = online && Boolean(tv.power);
  const offline = tv.configured !== false && !online;
  el("#tvName").textContent = `${tv.brand} ${tv.model}`;
  el("#tvStatus").textContent = online
    ? `${tv.ip} · ${powerOn ? "播放中" : "待机"}${tv.input_title ? ` · ${tv.input_title}` : ""}`
    : `${tv.ip} · ${tv.error || "离线（可尝试唤醒）"}`;

  const powerBtn = el("#tvPowerButton");
  if (powerBtn) {
    powerBtn.classList.toggle("is-on", powerOn && !tvPowerPending);
    powerBtn.classList.toggle("is-off", online && !powerOn && !tvPowerPending);
    powerBtn.classList.toggle("is-offline", offline && !tvPowerPending);
    powerBtn.classList.toggle("is-pending", tvPowerPending);
    if (typeof powerBtn.setAttribute === "function") {
      powerBtn.setAttribute("aria-pressed", String(powerOn));
      powerBtn.setAttribute(
        "aria-label",
        tvPowerPending ? "正在执行电视电源指令" : (powerOn ? "关闭电视" : "开启电视"),
      );
    }
    powerBtn.disabled = !tv.configured || tvPowerPending;
  }

  const muteBtn = el("#tvMuteButton");
  if (muteBtn) {
    const isMuted = powerOn && tv.mute === true;
    if (muteBtn.classList) muteBtn.classList.toggle("is-active", isMuted);
    if (typeof muteBtn.setAttribute === "function") {
      muteBtn.setAttribute("aria-pressed", String(isMuted));
    }
  }

  const volLabel = el("#tvVolLabel");
  if (volLabel) {
    volLabel.textContent = (powerOn && tv.volume != null) ? `VOL ${tv.volume}` : "VOL";
  }

  el("#tvScreenButton").disabled = !tv.configured || !online;
  el("#tvScreenNowPlaying").textContent = powerOn
    ? `正在播放：${tv.input_title || "当前电视内容"}`
    : "电视当前处于待机状态";
  const inputSelect = el("#tvInputSelect");
  inputSelect.replaceChildren(...(tv.inputs || []).map((input) => {
    const option = document.createElement("option");
    option.value = input.uri;
    option.textContent = `${input.title}${input.connected ? "" : "（未连接）"}`;
    option.selected = input.uri === tv.input_uri;
    return option;
  }));
  inputSelect.disabled = !tv.configured || !online;
  document.querySelectorAll("[data-tv-remote]").forEach((button) => {
    button.disabled = !tv.configured || !online;
  });
  renderTVApps();
  if (homeDashboard && typeof homeDashboard.render === "function") {
    homeDashboard.render();
  }
}

async function sendTVCommand(payload) {
  const isPowerCmd = payload && Object.prototype.hasOwnProperty.call(payload, "power");
  if (isPowerCmd) {
    if (tvPowerPending) return;
    tvPowerPending = true;
    renderTV();
  }
  try {
    const tv = await tvRefresh.command(() => api("/api/tv/command", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify(payload),
    }));
    if (tv) showToast("电视设置已生效");
  } catch (error) {
    showToast(error.message);
  } finally {
    if (isPowerCmd) {
      tvPowerPending = false;
      renderTV();
    }
  }
}

function renderTVApps() {
  const foreground = model.tvForeground;
  const buttons = document.querySelectorAll("[data-tv-app]");
  let activeLabel = "";
  buttons.forEach((button) => {
    const active = Boolean(
      foreground?.available &&
      foreground.package === button.dataset.tvAppPackage
    );
    button.classList.toggle("active", active);
    button.disabled = !model.tv?.configured || !model.tv?.online;
    if (active) activeLabel = button.querySelector("b")?.textContent || "";
  });
  document.querySelectorAll("[data-tv-cleanup]").forEach((button) => {
    button.disabled = !model.tv?.configured || !model.tv?.online;
  });
  el("#tvActiveApp").textContent = activeLabel
    ? `${activeLabel} 正在运行`
    : foreground?.available
      ? foreground.name
      : "选择后立即打开";
}

async function cleanupTVApps() {
  document.querySelectorAll("[data-tv-app], [data-tv-cleanup]").forEach((item) => {
    item.disabled = true;
  });
  showToast("正在清理电视应用");
  try {
    const result = await tvRefresh.command(() => api("/api/tv/cleanup", {
      method: "POST",
      headers: requestHeaders(),
    }), true);
    if (!result) return;
    showToast(
      result.stopped_name
        ? `已关闭 ${result.stopped_name} 并完成清理`
        : "后台进程已清理"
    );
  } catch (error) {
    renderTVApps();
    showToast(error.message);
  }
}

async function launchTVApp(button) {
  const appId = button.dataset.tvApp;
  const label = button.querySelector("b")?.textContent || "应用";
  const wasStandby = !model.tv?.power;
  document.querySelectorAll("[data-tv-app]").forEach((item) => {
    item.disabled = true;
  });
  showToast(wasStandby ? `正在启动电视并打开 ${label}` : `正在打开 ${label}`);
  try {
    const result = await tvRefresh.command(() => api(`/api/tv/apps/${appId}`, {
      method: "POST",
      headers: requestHeaders(),
    }), true);
    if (!result) return;
    showToast(result.powered_on ? `电视已启动并打开 ${label}` : `已打开 ${label}`);
  } catch (error) {
    renderTVApps();
    showToast(error.message);
  }
}

async function captureTVScreen() {
  const image = el("#tvScreenImage");
  const placeholder = el("#tvScreenPlaceholder");
  const button = el("#refreshTvScreen");
  button.disabled = true;
  button.textContent = "正在获取画面…";
  placeholder.hidden = false;
  placeholder.textContent = "正在连接电视并抓取当前画面…";
  image.hidden = true;
  // ADB app detection must not delay an explicit screenshot request.
  tvRefresh.foreground(true);
  try {
    const blob = await apiBlob(`/api/tv/screenshot?t=${Date.now()}`);
    image.src = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.addEventListener("load", () => resolve(reader.result), { once: true });
      reader.addEventListener("error", () => reject(new Error("无法读取电视截图")), { once: true });
      reader.readAsDataURL(blob);
    });
    await image.decode();
    image.hidden = false;
    placeholder.hidden = true;
  } catch (error) {
    placeholder.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "刷新画面";
  }
}

function renderTabs() {
  const tabs = el("#roomTabs");
  tabs.replaceChildren(...model.devices.map((device) => {
    const button = document.createElement("button");
    button.type = "button";
    const isSel = device.id === model.selectedId;
    const isOffline = device.online === false;
    const stateCls = isOffline ? "is-offline" : (device.power ? "is-on" : "is-off");
    button.className = `${isSel ? "active " : ""}${stateCls}`.trim();
    button.setAttribute("aria-selected", String(isSel));
    const dot = document.createElement("i");
    dot.className = "room-tab-dot";
    dot.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.textContent = device.room;
    button.replaceChildren(dot, label);
    button.addEventListener("click", () => {
      model.selectedId = device.id;
      render();
    });
    return button;
  }));
}

function renderDevice() {
  const device = selectedDevice();
  if (!device) return;
  const offline = device.online === false;
  const draft = ensureDraft(device);
  const card = el("#climateCard");
  const modeKey = draft.mode || "auto";
  const modeLabels = { auto: "自动", cool: "制冷", dry: "除湿", fan: "送风", heat: "制热" };
  card.className = `climate-card ${!offline && device.power ? "" : "is-off"}${offline ? " is-offline" : ""}`;
  if (card.dataset) {
    card.dataset.acMode = offline ? "offline" : (device.power ? modeKey : "off");
    card.dataset.selectedMode = modeKey;
  }
  if (document.body.dataset.view === "control") syncAmbientForView("control");
  const modelTag = device.model_name
    ? `${String(device.model_name).includes("LW") ? "格力柜机" : "格力挂机"} · ${device.model_name}`
    : device.room;
  el("#roomName").textContent = modelTag;
  const badge = el("#acStatusBadge");
  if (badge) {
    badge.className = `ac-status-pill ${offline ? "is-offline" : (device.power ? `is-on mode-${modeKey}` : "is-off")}`;
    badge.textContent = offline ? "离线" : (device.power ? `运行中 · ${modeLabels[modeKey] || "运行"}` : "已关闭");
  }
  el("#deviceIp").textContent = device.ip || "—";
  if (el("#acInfoTitle")) el("#acInfoTitle").textContent = `${device.room}空调 · 技术信息`;
  if (el("#acInfoRoom")) el("#acInfoRoom").textContent = device.room || "—";
  if (el("#acInfoModel")) el("#acInfoModel").textContent = device.model_name || device.model || "格力空调";
  if (el("#acInfoOnline")) el("#acInfoOnline").textContent = offline ? "离线（状态待确认）" : "本地局域网在线";
  if (el("#acInfoId")) el("#acInfoId").textContent = device.mac || device.id || "—";
  if (el("#acInfoProto")) el("#acInfoProto").textContent = device.protocol_version ? `Gree LAN UDP v${device.protocol_version}` : "Gree LAN UDP (Port 7000)";
  if (el("#acInfoFirmware")) el("#acInfoFirmware").textContent = device.firmware || "—";
  document.querySelectorAll("#controlView button, #controlView input, #controlView select").forEach((control) => {
    control.disabled = offline;
  });
  temperatureRing.tabIndex = offline ? -1 : 0;
  temperatureRing.setAttribute("aria-disabled", String(offline));
  el("#dialHandle").hidden = offline;
  if (offline) {
    el("#targetTemperature").textContent = "—";
    el("#roomTemperature").textContent = "离线 · 状态待确认";
    temperatureRing.style.setProperty("--dial-fill", "0deg");
    temperatureRing.removeAttribute("aria-valuenow");
    temperatureRing.setAttribute("aria-valuetext", "离线，状态待确认");
  } else {
    updateTemperatureDisplay(draft.temperature);
    el("#roomTemperature").textContent =
      `室温 ${device.current_temperature ?? "—"}° · ${device.power ? "运行中" : "已关闭"}`;
  }
  el("#powerButton").setAttribute("aria-label", offline ? "空调离线" : device.power ? "关闭空调" : "开启空调");

  document.querySelectorAll("#modeStrip button").forEach((button) => {
    button.classList.toggle("active", !offline && button.dataset.mode === draft.mode);
  });
  el("#fanSelect").value = draft.fan;
  fillSelect(el("#verticalSelect"), device.capabilities.vertical_swing, (value) => {
    return verticalLabels[value] || value;
  }, draft.vertical);

  const horizontal = device.capabilities.horizontal_swing || [];
  el("#horizontalField").hidden = horizontal.length === 0;
  fillSelect(el("#horizontalSelect"), horizontal, (value) => horizontalLabels[value] || value, draft.horizontal);

  el("#sleepCard").hidden = !device.capabilities.sleep;
  el("#sleepSwitch").checked = draft.sleep;
  el("#lightCard").hidden = !device.capabilities.light;
  el("#lightSwitch").checked = draft.light;
  el("#quietCard").hidden = !device.capabilities.quiet;
  el("#quietSwitch").checked = draft.quiet;
  el("#lowerOutletCard").hidden = !device.capabilities.lower_outlet;
  el("#lowerOutletSwitch").checked = draft.lowerOutlet;
  el("#antiDirectCard").hidden = !device.capabilities.anti_direct;
  el("#antiDirectSwitch").checked = draft.antiDirect;
  el("#turboCard").hidden = !device.capabilities.turbo;
  el("#turboSwitch").checked = draft.turbo;
  el("#healthCard").hidden = !device.capabilities.health;
  el("#healthSwitch").checked = draft.health;

  // AC-4: KFR-72LW mode constraints, tri-state AssHt selector, and read-only diagnostics
  const locks = kfr72lwModeLocks(device, modeKey);
  const fanSelect = el("#fanSelect");
  if (fanSelect) {
    fanSelect.disabled = offline || locks.fan;
    if (locks.fan && !offline) fanSelect.value = "low";
  }
  const tDown = el("#tempDown");
  const tUp = el("#tempUp");
  if (tDown) tDown.disabled = offline || locks.temp;
  if (tUp) tUp.disabled = offline || locks.temp;
  if (locks.temp && !offline) {
    temperatureRing.tabIndex = -1;
    temperatureRing.setAttribute("aria-disabled", "true");
    el("#dialHandle").hidden = true;
  }
  const applyLock = (cardId, inputId, locked) => {
    const c = el(cardId);
    const inp = el(inputId);
    if (c?.classList) c.classList.toggle("is-mode-disabled", Boolean(!offline && locked));
    if (inp) inp.disabled = offline || Boolean(locked);
  };
  applyLock("#sleepCard", "#sleepSwitch", locks.sleep);
  applyLock("#quietCard", "#quietSwitch", locks.quiet);
  applyLock("#turboCard", "#turboSwitch", locks.turbo);

  const hasTriAux = Boolean(device.capabilities.auxiliary_heat_tri_state);
  el("#auxiliaryHeatCard").hidden = hasTriAux || !device.capabilities.auxiliary_heat;
  el("#auxiliaryHeatSwitch").checked = draft.auxiliaryHeat;
  const auxRow = el("#auxHeatRow");
  if (auxRow) {
    auxRow.hidden = !hasTriAux;
    auxRow.classList.toggle("is-mode-disabled", Boolean(!offline && locks.aux));
    const auxHint = el("#auxHeatHint");
    if (auxHint) auxHint.hidden = !locks.aux;
    auxRow.querySelectorAll("button[data-aux-mode]").forEach((btn) => {
      btn.classList.toggle("active", !offline && btn.dataset.auxMode === draft.auxiliaryHeatMode);
      btn.disabled = offline || locks.aux;
    });
  }
  const modeHint = el("#acModeHint");
  if (modeHint) {
    const showHint = !offline && Boolean(locks.hint);
    modeHint.hidden = !showHint;
    modeHint.textContent = showHint ? locks.hint : "";
  }
  const diagBadges = el("#acDiagBadges");
  if (diagBadges) {
    const tags = [];
    if (!offline && device.defrost === true) tags.push("化霜运行中");
    if (!offline && device.auto_clean === true) tags.push("自动清洁运行中 (CL)");
    if (!offline && device.steady_heat === true) tags.push("8℃保温模式");
    diagBadges.hidden = tags.length === 0;
    diagBadges.replaceChildren(...tags.map((t) => {
      const span = document.createElement("span");
      span.className = "ac-diag-pill";
      span.textContent = t;
      return span;
    }));
  }
}

function fillSelect(select, values, label, selected) {
  select.replaceChildren(...values.map((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label(value);
    option.selected = value === selected;
    return option;
  }));
  if (!values.includes(selected) && values.length) select.value = values[0];
}

function formatTemperature(value) {
  return Number(value) % 1 === 0 ? String(Number(value)) : Number(value).toFixed(1);
}

function normalizeTemperature(value) {
  const stepped = Math.round(Number(value) / TEMPERATURE_STEP) * TEMPERATURE_STEP;
  return Math.min(MAX_TEMPERATURE, Math.max(MIN_TEMPERATURE, stepped));
}

function updateTemperatureDisplay(value) {
  const temperature = normalizeTemperature(value);
  const progress = (temperature - MIN_TEMPERATURE) / (MAX_TEMPERATURE - MIN_TEMPERATURE);
  const angle = (135 + progress * 270) * Math.PI / 180;
  const ring = el("#temperatureRing");
  const handle = el("#dialHandle");

  el("#targetTemperature").textContent = formatTemperature(temperature);
  ring.style.setProperty("--dial-fill", `${progress * 270}deg`);
  handle.style.left = `${50 + Math.cos(angle) * 46.5}%`;
  handle.style.top = `${50 + Math.sin(angle) * 46.5}%`;
  ring.setAttribute("aria-valuenow", String(temperature));
  ring.setAttribute("aria-valuetext", `${formatTemperature(temperature)} 摄氏度`);
}

function renderScheduleTargets() {
  const select = el("#scheduleTarget");
  const previous = waitingForPlug ? MIJIA_PLUG_DEVICE_ID : select.value;
  const options = model.devices.map((device) => {
    const option = document.createElement("option");
    option.value = device.id;
    option.textContent = `格力空调 · ${device.room}`;
    return option;
  });
  if (model.tv?.configured) {
    const option = document.createElement("option");
    option.value = SONY_TV_DEVICE_ID;
    option.textContent = "索尼电视";
    options.push(option);
  }
  if (model.plug?.configured) {
    const option = document.createElement("option");
    option.value = MIJIA_PLUG_DEVICE_ID;
    option.textContent = "米家智能插座 3";
    options.push(option);
  }
  if (model.aupu?.configured) {
    const option = document.createElement("option");
    option.value = AUPU_DEVICE_ID;
    option.textContent = "奥普浴霸";
    options.push(option);
  }
  // Losing a device during a background refresh must not silently retarget a timer.
  if (previous && !options.some((option) => option.value === previous)) {
    const unavailable = document.createElement("option");
    unavailable.value = previous;
    unavailable.textContent = `${scheduleTargetName(previous)} · 暂不可用`;
    unavailable.disabled = true;
    options.push(unavailable);
  }
  select.replaceChildren(...options);
  select.value = previous || selectedDevice()?.id || options[0]?.value || "";
  updateScheduleControls();
}

function updateScheduleControls() {
  const target = el("#scheduleTarget");
  const action = el("#scheduleAction");
  const bath = target.value === AUPU_DEVICE_ID;
  const locked = waitingForPlug || savingSchedule || !target.value || target.selectedOptions[0]?.disabled;
  target.disabled = savingSchedule;
  if (bath) action.value = "off";
  action.disabled = Boolean(locked || bath);
  action.querySelector('option[value="on"]').disabled = bath;
  el("#scheduleForm").querySelectorAll("button").forEach((button) => {
    button.disabled = Boolean(locked);
  });
  el('#scheduleForm [type="submit"]').textContent = savingSchedule ? "正在添加…"
    : waitingForPlug ? "等待确认插座状态…" : "添加定时任务";
}

function scheduleTargetName(deviceId) {
  if (deviceId === SONY_TV_DEVICE_ID) return "索尼电视";
  if (deviceId === MIJIA_PLUG_DEVICE_ID) return "米家智能插座 3";
  if (deviceId === AUPU_DEVICE_ID) return "奥普浴霸";
  const device = model.devices.find((item) => item.id === deviceId);
  return device ? `格力空调 · ${device.room}` : "格力空调";
}

function renderSchedules() {
  const list = el("#scheduleList");
  const items = model.schedules
    .filter((item) => item.status === "pending")
    .sort((left, right) => new Date(left.run_at) - new Date(right.run_at));
  if (!items.length) {
    list.innerHTML = '<div class="schedule-empty">暂无待执行任务</div>';
    return;
  }
  list.replaceChildren(...items.map((item) => {
    const row = document.createElement("div");
    row.className = "schedule-item";
    const when = new Date(item.run_at);
    row.innerHTML = `
      <span class="schedule-icon">${item.action === "on" ? "开" : "关"}</span>
      <div><strong>${scheduleTargetName(item.device_id)} · ${item.action === "on" ? "定时开机" : "定时关机"}</strong>
      <small>${when.toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}</small></div>
      <button type="button" aria-label="删除任务">×</button>`;
    row.querySelector("button").addEventListener("click", () => removeSchedule(item.id));
    return row;
  }));
}

async function writeClimateCommand(id, payload) {
  if (!model.devices.some((item) => item.id === id && item.online !== false)) return;
  try {
    const updated = await api(`/api/devices/${id}/command`, {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify(payload),
    });
    const index = model.devices.findIndex((item) => item.id === id);
    if (index < 0 || updated.id !== id) return;
    model.devices[index] = updated;
    cancelOfflineAdjustment(updated);
    if (!climateCommands.adjusting(id) && temperatureGesture?.deviceId !== id) {
      model.drafts.set(id, draftFromDevice(updated));
    }
    if (id === model.selectedId) renderDevice();
    showToast(updated.online === false ? "空调离线，状态待确认" : `设置已发送到${updated.room}空调`);
  } catch (error) {
    const previous = model.devices.find((item) => item.id === id);
    if (previous && !climateCommands.hasNext(id) && temperatureGesture?.deviceId !== id) {
      model.drafts.set(id, draftFromDevice(previous));
      if (id === model.selectedId) renderDevice();
    }
    showToast(error.message);
  }
}

function sendCommand(payload) {
  const device = controllableDevice();
  if (device) climateCommands.send(device.id, payload);
}

function queueCommand(payload, delay = 0) {
  const device = controllableDevice();
  if (device) climateCommands.schedule(device.id, payload, delay);
}


el("#acInfoButton")?.addEventListener("click", () => {
  const dlg = el("#acInfoDialog");
  if (dlg && !dlg.open && typeof dlg.showModal === "function") dlg.showModal();
});
el("#closeAcInfoDialog")?.addEventListener("click", () => {
  const dlg = el("#acInfoDialog");
  if (dlg && dlg.open && typeof dlg.close === "function") dlg.close();
});
el("#acInfoDialog")?.addEventListener("click", (event) => {
  if (event.target === el("#acInfoDialog") && typeof event.target.close === "function") event.target.close();
});
el("#acDiscoverButton")?.addEventListener("click", async () => {
  const btn = el("#acDiscoverButton");
  const label = el("#acDiscoverLabel");
  const hint = el("#acDiscoverHint");
  if (!btn || btn.disabled) return;
  btn.disabled = true;
  if (label) label.textContent = "正在扫描局域网…";
  if (hint) hint.textContent = "正在向局域网发送格力发现请求，请稍候…";
  try {
    const devices = await api("/api/discover", { method: "POST", headers: requestHeaders() });
    const list = Array.isArray(devices) ? devices : [];
    const online = list.filter((d) => d && d.online !== false).length;
    if (list.length) {
      model.devices = list;
      list.forEach((d) => {
        cancelOfflineAdjustment(d);
        ensureDraft(d, true);
      });
      if (!list.some((d) => d.id === model.selectedId)) {
        model.selectedId = list[0]?.id || null;
      }
      render();
      setStatus(`${online} 台空调本地在线`, online ? "online" : "error");
    }
    const msg = `已重新发现 ${list.length} 台空调（${online} 台在线）`;
    if (hint) hint.textContent = msg;
    showToast(msg);
  } catch (error) {
    const msg = error?.message || "重新发现空调失败";
    if (hint) hint.textContent = msg;
    showToast(msg);
  } finally {
    btn.disabled = false;
    if (label) label.textContent = "重新发现空调";
  }
});

el("#powerButton").addEventListener("click", () => {
  const device = controllableDevice();
  if (!device) return;
  if (temperatureGesture?.deviceId === device.id) finishTemperatureGesture(temperatureGesture, true);
  sendCommand({ power: !device.power });
});
el("#tempDown").addEventListener("click", () => adjustTemperature(-1));
el("#tempUp").addEventListener("click", () => adjustTemperature(1));
function adjustTemperature(amount) {
  const device = controllableDevice();
  if (!device) return;
  const draft = ensureDraft(device);
  if (kfr72lwModeLocks(device, draft.mode).temp) {
    showToast("自动模式下不可调节设定温度");
    return;
  }
  draft.temperature = normalizeTemperature(draft.temperature + amount * TEMPERATURE_STEP);
  updateTemperatureDisplay(draft.temperature);
  queueCommand({ power: true, target_temperature: draft.temperature }, 350);
}

const temperatureRing = el("#temperatureRing");
let temperatureGesture = null;

function temperatureFromPointer(event, currentTemperature) {
  const bounds = temperatureRing.getBoundingClientRect();
  const x = event.clientX - (bounds.left + bounds.width / 2);
  const y = event.clientY - (bounds.top + bounds.height / 2);
  let pointerAngle = Math.atan2(y, x) * 180 / Math.PI;
  if (pointerAngle < 0) pointerAngle += 360;

  const progress =
    (normalizeTemperature(currentTemperature) - MIN_TEMPERATURE) /
    (MAX_TEMPERATURE - MIN_TEMPERATURE);
  const currentAngle = 135 + progress * 270;
  const unwrappedAngle = [pointerAngle - 360, pointerAngle, pointerAngle + 360]
    .reduce((closest, candidate) =>
      Math.abs(candidate - currentAngle) < Math.abs(closest - currentAngle)
        ? candidate
        : closest
    );
  const boundedAngle = Math.min(405, Math.max(135, unwrappedAngle));
  return normalizeTemperature(
    MIN_TEMPERATURE + ((boundedAngle - 135) / 270) * (MAX_TEMPERATURE - MIN_TEMPERATURE)
  );
}

function previewTemperatureFromPointer(event) {
  if (!temperatureGesture) return;
  const device = controllableDevice();
  if (!device || device.id !== temperatureGesture.deviceId) return;
  const draft = ensureDraft(device);
  const temperature = temperatureFromPointer(event, draft.temperature);
  if (temperature === draft.temperature) return;
  draft.temperature = temperature;
  temperatureGesture.changed = true;
  updateTemperatureDisplay(temperature);
}

temperatureRing.addEventListener("pointerdown", (event) => {
  const device = controllableDevice();
  if (device && kfr72lwModeLocks(device, ensureDraft(device).mode).temp) {
    showToast("自动模式下不可调节设定温度");
    return;
  }
  if (!device) return;
  const draft = ensureDraft(device);
  climateCommands.cancelTemperature(device.id);
  temperatureGesture = {
    pointerId: event.pointerId,
    deviceId: device.id,
    startTemperature: draft.temperature,
    changed: false,
  };
  temperatureRing.setPointerCapture(event.pointerId);
  temperatureRing.classList.add("is-dragging");
  previewTemperatureFromPointer(event);
  event.preventDefault();
});

temperatureRing.addEventListener("pointermove", (event) => {
  if (!temperatureGesture || event.pointerId !== temperatureGesture.pointerId) return;
  previewTemperatureFromPointer(event);
  event.preventDefault();
});

function finishTemperatureGesture(event, cancelled = false) {
  if (!temperatureGesture || event.pointerId !== temperatureGesture.pointerId) return;
  const gesture = temperatureGesture;
  const device = controllableDevice();
  temperatureGesture = null;
  temperatureRing.classList.remove("is-dragging");

  if (!device || device.id !== gesture.deviceId) return;
  const draft = ensureDraft(device);
  if (cancelled) {
    draft.temperature = gesture.startTemperature;
    updateTemperatureDisplay(draft.temperature);
    return;
  }
  if (gesture.changed) {
    queueCommand({ power: true, target_temperature: draft.temperature }, 0);
  }
}

temperatureRing.addEventListener("pointerup", (event) => finishTemperatureGesture(event));
temperatureRing.addEventListener("pointercancel", (event) => finishTemperatureGesture(event, true));
temperatureRing.addEventListener("keydown", (event) => {
  const keySteps = {
    ArrowUp: 1,
    ArrowRight: 1,
    ArrowDown: -1,
    ArrowLeft: -1,
    PageUp: 2,
    PageDown: -2,
  };
  if (event.key === "Home" || event.key === "End") {
    const device = controllableDevice();
    if (!device) return;
    const draft = ensureDraft(device);
    draft.temperature = event.key === "Home" ? MIN_TEMPERATURE : MAX_TEMPERATURE;
    updateTemperatureDisplay(draft.temperature);
    queueCommand({ power: true, target_temperature: draft.temperature }, 250);
    event.preventDefault();
    return;
  }
  if (!(event.key in keySteps)) return;
  adjustTemperature(keySteps[event.key]);
  event.preventDefault();
});

el("#modeStrip").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-mode]");
  const device = controllableDevice();
  if (!button || !device) return;
  ensureDraft(device).mode = button.dataset.mode;
  renderDevice();
  sendCommand({ power: true, mode: button.dataset.mode });
});

el("#fanSelect").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).fan = event.target.value;
  sendCommand({ fan_speed: event.target.value });
});
el("#verticalSelect").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).vertical = event.target.value;
  sendCommand({ vertical_swing: event.target.value });
});
el("#horizontalSelect").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).horizontal = event.target.value;
  sendCommand({ horizontal_swing: event.target.value });
});
el("#sleepSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).sleep = event.target.checked;
  sendCommand({ sleep: event.target.checked });
});
el("#lightSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).light = event.target.checked;
  sendCommand({ light: event.target.checked });
});
el("#quietSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) {
    const d = ensureDraft(device);
    d.quiet = event.target.checked;
    if (event.target.checked && device.capabilities?.mode_constraints) d.turbo = false;
  }
  sendCommand({ quiet: event.target.checked });
});
el("#lowerOutletSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).lowerOutlet = event.target.checked;
  sendCommand({ lower_outlet: event.target.checked });
});
el("#antiDirectSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).antiDirect = event.target.checked;
  sendCommand({ anti_direct: event.target.checked });
});
el("#turboSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) {
    const d = ensureDraft(device);
    d.turbo = event.target.checked;
    if (event.target.checked && device.capabilities?.mode_constraints) d.quiet = false;
  }
  sendCommand({ turbo: event.target.checked });
});
el("#healthSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).health = event.target.checked;
  sendCommand({ health: event.target.checked });
});
el("#auxiliaryHeatSwitch").addEventListener("change", (event) => {
  const device = controllableDevice();
  if (device) ensureDraft(device).auxiliaryHeat = event.target.checked;
  sendCommand({ auxiliary_heat: event.target.checked });
});
el("#auxHeatRow")?.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-aux-mode]");
  const device = controllableDevice();
  if (!btn || !device || btn.disabled) return;
  const nextMode = btn.dataset.auxMode;
  if (kfr72lwModeLocks(device, ensureDraft(device).mode).aux) {
    showToast("电辅热仅可在制热模式下设置");
    return;
  }
  ensureDraft(device).auxiliaryHeatMode = nextMode;
  renderDevice();
  sendCommand({ auxiliary_heat_mode: nextMode });
});

el("#tvPowerButton").addEventListener("click", () => {
  if (model.tv) sendTVCommand({ power: !model.tv.power });
});
el("#tvInputSelect").addEventListener("change", (event) => {
  sendTVCommand({ input_uri: event.target.value });
});
document.querySelectorAll("[data-tv-remote]").forEach((button) => {
  button.addEventListener("click", () => {
    sendTVCommand({ remote: button.dataset.tvRemote });
  });
});
document.querySelectorAll("[data-tv-app]").forEach((button) => {
  button.addEventListener("click", () => launchTVApp(button));
});
document.querySelectorAll("[data-tv-cleanup]").forEach((button) => {
  button.addEventListener("click", cleanupTVApps);
});
el("#tvScreenButton").addEventListener("click", () => {
  if (!tvScreenDialog.open) tvScreenDialog.showModal();
  captureTVScreen();
});
el("#refreshTvScreen").addEventListener("click", captureTVScreen);
el("#closeTvScreenDialog").addEventListener("click", () => tvScreenDialog.close());

el("#aupuModes").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-aupu-mode]");
  if (button) sendAupuCommand({ mode: Number(button.dataset.aupuMode) });
  const timer = event.target.closest("button[data-aupu-timer^='mode:']");
  if (timer) {
    const mode = Number(timer.dataset.aupuTimer.split(":")[1]);
    if (Number.isInteger(mode) && mode >= 1 && mode <= 6) sendAupuCommand({ mode }, true);
  }
});
el("#aupuLight").addEventListener("change", (event) => {
  sendAupuCommand({ light: event.target.checked });
});
el("#aupuScenes")?.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-aupu-scene]");
  if (!btn || btn.disabled) return;
  const sc = btn.dataset.aupuScene;
  if (sc === "bath") {
    sendAupuCommand({ mode: 2, light: true }, false, "已开启准备洗澡（强暖风 + 主照明）");
  } else if (sc === "dry") {
    sendAupuCommand({ mode: 5, light: false, minutes: 30 }, true, "已开启干燥 30 分钟，到时自动关闭");
  } else if (sc === "vent") {
    sendAupuCommand({ mode: 4, light: true, minutes: 15 }, true, "已开启换气 15 分钟，到时自动关闭");
  } else if (sc === "leave") {
    sendAupuCommand({ mode: 0, light: false }, false, "已全部关闭并回到待机");
  }
});
el("#aupuLiveBar")?.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-aupu-live-act]");
  if (!btn) return;
  const act = btn.dataset.aupuLiveAct;
  if (act === "stop") {
    sendAupuCommand({ mode: 0 }, false, "已停止浴霸运行");
  } else if (act === "extend") {
    const device = model.aupu;
    const sched = getPendingAupuSchedule();
    const mode = Number(device?.mode || 0);
    if (mode >= 1 && mode <= 6) {
      const remMin = sched ? Math.max(1, Math.ceil((Date.parse(sched.run_at) - Date.now()) / 60000)) : 0;
      const nextMin = Math.min(120, Math.max(5, remMin + 15));
      sendAupuCommand({ mode, minutes: nextMin }, true, `已延长至 ${nextMin} 分钟后自动关闭`);
    }
  } else if (act === "goto-wh") {
    switchView("water-heater", null, { source: "push" });
  }
});
document.querySelectorAll("[data-xiaomi-setup]").forEach((button) => button.addEventListener("click", () => {
  aupuQrGeneration += 1;
  el("#aupuSetupError").textContent = "";
  el("#aupuQrBox").hidden = true;
  el("#aupuQrStart").disabled = false;
  clearTimeout(aupuQrPollTimer);
  if (!aupuSetupDialog.open) aupuSetupDialog.showModal();
}));
el("#closeAupuSetupDialog").addEventListener("click", () => {
  aupuQrGeneration += 1;
  clearTimeout(aupuQrPollTimer);
  aupuSetupDialog.close();
});
async function pollAupuQr(sessionId, generation) {
  try {
    const result = await api(`/api/aupu/qr/${sessionId}`, {
      headers: requestHeaders(),
    });
    if (generation !== aupuQrGeneration) return;
    if (result.status === "connected") {
      model.aupu = result.device;
      model.plug = await api("/api/plug", { headers: requestHeaders() });
      clearTimeout(aupuQrPollTimer);
      aupuSetupDialog.close();
      renderAupu();
      renderPlug();
      showToast("米家设备已连接");
      return;
    }
    if (result.status === "error" || result.status === "expired") {
      el("#aupuSetupError").textContent = result.error || "二维码已失效，请重新生成";
      el("#aupuQrStatus").textContent = "二维码已失效";
      el("#aupuQrStart").disabled = false;
      return;
    }
    el("#aupuQrStatus").textContent = "等待在米家 App 中确认…";
    aupuQrPollTimer = setTimeout(() => pollAupuQr(sessionId, generation), 1800);
  } catch (error) {
    if (generation !== aupuQrGeneration) return;
    el("#aupuSetupError").textContent = error.message;
    el("#aupuQrStart").disabled = false;
  }
}
el("#aupuSetupForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  const generation = ++aupuQrGeneration;
  clearTimeout(aupuQrPollTimer);
  submit.disabled = true;
  el("#aupuSetupError").textContent = "";
  try {
    const result = await api("/api/aupu/qr/start", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({
        locale: el("#aupuLocale").value,
      }),
    });
    el("#aupuQrImage").src = result.qr_image;
    el("#aupuQrBox").hidden = false;
    el("#aupuQrStatus").textContent = "请使用米家 App 扫码并确认";
    pollAupuQr(result.session_id, generation);
  } catch (error) {
    if (generation !== aupuQrGeneration) return;
    el("#aupuSetupError").textContent = error.message;
    submit.disabled = false;
  }
});
el("#plugPowerButton").addEventListener("click", () => {
  if (model.plug) sendPlugCommand({ on: !model.plug.on });
});
el("#plugDefaultState").addEventListener("change", (event) => {
  sendPlugCommand({ default_power_state: Number(event.target.value) });
});
el("#plugLock").addEventListener("change", (event) => {
  sendPlugCommand({ physical_lock: event.target.checked });
});
el("#plugIndicator").addEventListener("change", (event) => {
  sendPlugCommand({ indicator_light: event.target.checked });
});
el("#plugCharging").addEventListener("change", (event) => {
  sendPlugCommand({ charging_protection: event.target.checked });
});
el("#plugMaxPowerEnabled").addEventListener("change", (event) => {
  sendPlugCommand({ max_power_limit: event.target.checked });
});
el("#plugMaxPower").addEventListener("change", (event) => {
  sendPlugCommand({ max_power: Number(event.target.value) });
});
el("#opplePowerButton").addEventListener("click", () => {
  if (model.opple?.online) sendOppleCommand({ power: !model.opple.power });
});
el("#oppleBrightness").addEventListener("input", (event) => {
  el("#oppleBrightnessValue").textContent = event.target.value;
  el("#oppleGlow").style.setProperty("--light-opacity", String(Math.max(.18, Number(event.target.value) / 100)));
  queueOppleCommand({ brightness: Number(event.target.value) });
});
el("#oppleColor").addEventListener("input", (event) => {
  el("#oppleColorValue").textContent = event.target.value;
  queueOppleCommand({ color_temperature: Number(event.target.value) });
});
if (typeof document.querySelectorAll === "function") {
  document.querySelectorAll(".opple-preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const b = Number(btn.dataset?.brightness);
      const c = Number(btn.dataset?.color);
      if (!Number.isFinite(b) || !Number.isFinite(c)) return;
      sendOppleCommand({ power: true, brightness: b, color_temperature: c });
    });
  });
}
// Handled by waterHeaterPanel.openAuth()
el("#dreameSetupButton").addEventListener("click", () => {
  el("#dreameSetupError").textContent = "";
  el("#dreamePassword").value = "";
  if (!dreameSetupDialog.open) dreameSetupDialog.showModal();
});
el("#closeDreameSetupDialog").addEventListener("click", () => {
  dreameSetupDialog.close();
});
el("#dreameSetupForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  el("#dreameSetupError").textContent = "";
  try {
    model.dreame = await api("/api/dreame/login", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({
        username: el("#dreameUsername").value.trim(),
        password: el("#dreamePassword").value,
        country: el("#dreameCountry").value,
      }),
    });
    el("#dreamePassword").value = "";
    dreameSetupDialog.close();
    renderSmartDevices();
    showToast("追觅 X30 已接入");
  } catch (error) {
    el("#dreameSetupError").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
document.querySelectorAll("[data-dreame-action]").forEach((button) => {
  button.addEventListener("click", () => sendDreameCommand(button.dataset.dreameAction));
});
document.querySelectorAll("[data-dreame-setting]").forEach((control) => {
  if (control.type === "range") {
    control.addEventListener("input", () => {
      el("#dreameVolumeValue").textContent = control.value;
    });
  }
  control.addEventListener("change", () => {
    const value = control.type === "checkbox" ? control.checked : Number(control.value);
    sendDreameSetting(control.dataset.dreameSetting, value, control);
  });
});
el("#closeWaterHeaterAuthDialog").addEventListener("click", () => {
  waterHeaterAuthDialog.close();
});
el("#hotataSetupButton").addEventListener("click", () => {
  el("#hotataSetupError").textContent = "";
  el("#hotataPassword").value = "";
  if (!hotataSetupDialog.open) hotataSetupDialog.showModal();
});
el("#closeHotataSetupDialog").addEventListener("click", () => hotataSetupDialog.close());
el("#hotataSetupForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  const error = el("#hotataSetupError");
  error.textContent = "";
  submit.disabled = true;
  try {
    model.hotata = await api("/api/hotata/login", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({
        username: el("#hotataUsername").value.trim(),
        password: el("#hotataPassword").value,
      }),
    });
    el("#hotataPassword").value = "";
    hotataSetupDialog.close();
    renderHotata();
    showToast("好太太晾衣机已接入");
  } catch (requestError) {
    error.textContent = requestError.message;
  } finally {
    submit.disabled = false;
  }
});
document.querySelectorAll("[data-hotata-action]").forEach((button) => {
  button.addEventListener("click", () => sendHotataCommand(button.dataset.hotataAction));
});
el("#hotataLight").addEventListener("change", (event) => {
  sendHotataCommand("light", event.target.checked);
});
el("#hotataDisinfection").addEventListener("change", (event) => {
  sendHotataCommand("disinfection", event.target.checked);
});
el("#hotataBestPosition").addEventListener("input", (event) => {
  hotataDraftDirty = true;
  el("#hotataBestValue").textContent = `${event.target.value}%`;
  el("#hotataSaveSettings").textContent = "保存收衣点*";
});
el("#hotataTravelSeconds").addEventListener("input", () => {
  hotataDraftDirty = true;
  el("#hotataSaveSettings").textContent = "保存收衣点*";
});
el("#hotataSaveSettings").addEventListener("click", saveHotataSettings);

const SUBPAGE_TITLES = {
  tv: "索尼电视",
  aupu: "奥普浴霸",
  opple: "欧普照明",
  plug: "米家智能插座",
  ezviz: "萤石摄像头",
  "xiaomi-scale": "小米电子秤",
  dreame: "追觅扫地机",
  hotata: "好太太晾衣机",
  "smart-device": "天猫精灵",
  purifier: "史密斯净水机",
  "water-heater": "燃气热水器",
  energy: "家庭用电",
  lock: "入户门智能门锁",
  hood: "史密斯油烟机",
  oven: "史密斯蒸烤箱",
};

const TAB_TITLES = {
  control: "空调控制",
  scenes: "智能场景",
  schedule: "定时任务",
};

let appNav = null;

function syncHeaderChrome(view) {
  if (appNav && typeof appNav.renderAppBar === "function") {
    appNav.renderAppBar();
    return;
  }
  const isSubpage = Boolean(SUBPAGE_TITLES[view]);
  document.body.dataset.subpage = isSubpage ? "true" : "false";
  document.body.dataset.hasStatus = view === "control" ? "true" : "false";
  const subTitle = document.querySelector("#subpageTitle");
  if (subTitle) subTitle.textContent = SUBPAGE_TITLES[view] || "";
  const todayEl = document.querySelector("#today");
  if (todayEl && TAB_TITLES[view]) todayEl.textContent = TAB_TITLES[view];
  const navKey = view === "energy" ? "" : (isSubpage ? "home" : view);
  document.querySelectorAll(".view-nav button").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === navKey);
  });
}

function syncAmbientForView(view) {
  const tm = typeof window !== "undefined" ? window.smartHomeTheme : globalThis.smartHomeTheme;
  if (!tm || typeof tm.setAmbient !== "function") return;
  const v = view || document.body.dataset.view || "home";
  if (v === "control") {
    const dev = typeof selectedDevice === "function" ? selectedDevice() : null;
    if (dev && dev.online !== false && dev.power) {
      const draft = model.drafts.get(dev.id);
      const m = String((draft && draft.mode) || dev.mode || "").toLowerCase();
      if (m === "cool") { tm.setAmbient("ac-cool"); return; }
      if (m === "heat") { tm.setAmbient("ac-heat"); return; }
      if (m === "dry") { tm.setAmbient("ac-dry"); return; }
    }
    tm.setAmbient("");
    return;
  }
  if (v === "opple") {
    tm.setAmbient(model.opple && model.opple.online && model.opple.power ? "light-on" : "");
    return;
  }
  if (v === "aupu" || v === "water-heater") {
    tm.setAmbient("bath-warm");
    return;
  }
  tm.setAmbient("");
}

async function activateView(view, { targetId = null } = {}) {
  if (view !== "tv") tvRefresh.suspend();
  if (view !== "ezviz" && window.EzvizCenter) window.EzvizCenter.onLeave();
  if (view === "schedule" && targetId === MIJIA_PLUG_DEVICE_ID) {
    // A pending refresh from an earlier visit may predate a plug power change.
    viewLoads.delete("schedule");
    waitingForPlug = true;
  }
  if (view === "schedule") renderScheduleTargets();
  document.body.dataset.view = view;
  syncHeaderChrome(view);
  syncAmbientForView(view);
  await loadViewData(view);
  if (document.body.dataset.view !== view) return;
  scheduleRealtimeRefresh(realtimeRefreshIntervals[view] ?? 10_000);
}

async function switchView(view, targetId = null, navOptions = null) {
  if (appNav && typeof appNav.navigate === "function") {
    const source = navOptions && navOptions.source ? navOptions.source : "push";
    return appNav.navigate(view, { targetId, source, replace: Boolean(navOptions && navOptions.replace) });
  }
  return activateView(view, { targetId });
}

if (typeof createAppNavigation === "function") {
  appNav = createAppNavigation({ onViewActivate: activateView });
  if (typeof window !== "undefined") window.smartHomeNav = appNav;
}

document.querySelectorAll(".view-nav button").forEach((button) => {
  button.addEventListener("click", () => switchView(button.dataset.view, null, { source: "tab" }));
});
document.querySelector("#subpageBackBtn")?.addEventListener("click", () => {
  if (appNav && typeof appNav.goBack === "function") {
    appNav.goBack();
  } else {
    switchView("home", null, { source: "tab" });
  }
});
document.querySelector("#alertBellButton")?.addEventListener("click", () => (alertCenter ? alertCenter.open() : switchView("scenes", null, { source: "push" })));

el("#plugScheduleButton").addEventListener("click", () => {
  switchView("schedule", MIJIA_PLUG_DEVICE_ID);
});

el("#scheduleForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (document.body.dataset.view !== "schedule" || waitingForPlug || savingSchedule) return;
  const timeValue = el("#scheduleTime").value;
  const targetId = el("#scheduleTarget").value;
  if (!targetId || !timeValue || el("#scheduleTarget").selectedOptions[0]?.disabled) return;
  const action = el("#scheduleAction").value;
  if (targetId === AUPU_DEVICE_ID && action !== "off") {
    showToast("浴霸仅支持定时关机，请在浴霸面板选择运行模式");
    return;
  }
  savingSchedule = true;
  updateScheduleControls();
  try {
    const created = await api("/api/schedules", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({
        device_id: targetId,
        action,
        ...(targetId === AUPU_DEVICE_ID ? { command: { mode: 0 } } : {}),
        run_at: new Date(timeValue).toISOString(),
        label: `${scheduleTargetName(targetId)}定时任务`,
      }),
    });
    timerRevision++;
    model.schedules = [
      created,
      ...model.schedules.filter((item) => item.id !== created.id),
    ];
    setScheduleTimeAfterMinutes(10);
    renderSchedules();
    showToast("定时任务已添加");
  } catch (error) {
    showToast(error.message);
  } finally {
    savingSchedule = false;
    updateScheduleControls();
  }
});
el("#scheduleTarget").addEventListener("change", (event) => {
  waitingForPlug = false;
  updateScheduleControls();
  if (event.target.value === AUPU_DEVICE_ID) showToast("浴霸仅支持定时关机，请在浴霸面板选择运行模式");
});

async function removeSchedule(id) {
  try {
    await api(`/api/schedules/${id}`, {
      method: "DELETE",
      headers: requestHeaders(),
    });
    timerRevision++;
    model.schedules = model.schedules.filter((item) => item.id !== id);
    renderAupu();
    renderSchedules();
    showToast("定时任务已删除");
  } catch (error) {
    showToast(error.message);
  }
}

async function saveXiaomiScalePreferences() {
  const button = el("#xiaomiScaleSavePreferences");
  const targetValue = el("#xiaomiScaleTarget").value.trim();
  button.disabled = true;
  try {
    model.xiaomiScalePreferences = await api("/api/xiaomi-scale/preferences", {
      method: "PUT",
      headers: requestHeaders(true),
      body: JSON.stringify({
        display_unit: el("#xiaomiScaleUnit").value,
        target_weight_kg: targetValue ? Number(targetValue) : null,
        target_enabled: el("#xiaomiScaleTargetEnabled").checked,
      }),
    });
    renderXiaomiScale();
    showToast("电子秤设置已保存");
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}

async function downloadXiaomiScaleExport(format) {
  try {
    const response = await fetch(`/api/xiaomi-scale/export?format=${encodeURIComponent(format)}`, {
      headers: requestHeaders(),
    });
    if (!response.ok) throw new Error(`导出失败（${response.status}）`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `xiaomi-scale-history.${format}`;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(`已导出 ${format.toUpperCase()} 历史记录`);
  } catch (error) {
    showToast(error.message);
  }
}

el("#xiaomiScaleUnit").addEventListener("change", (event) => {
  model.xiaomiScalePreferences = {
    ...model.xiaomiScalePreferences,
    display_unit: event.target.value,
  };
  renderXiaomiScale();
});
el("#xiaomiScaleSavePreferences").addEventListener("click", saveXiaomiScalePreferences);
el("#xiaomiScaleExportCsv").addEventListener("click", () => downloadXiaomiScaleExport("csv"));
el("#xiaomiScaleExportJson").addEventListener("click", () => downloadXiaomiScaleExport("json"));
document.querySelectorAll("[data-scale-days]").forEach((button) => {
  button.addEventListener("click", async () => {
    const days = Number(button.dataset.scaleDays);
    if (!Number.isFinite(days) || days === model.xiaomiScaleDays) return;
    model.xiaomiScaleDays = days;
    document.querySelectorAll("[data-scale-days]").forEach((item) => item.classList.toggle("active", item === button));
    try {
      model.xiaomiScaleSummary = await api(`/api/xiaomi-scale/summary?days=${days}`, { headers: requestHeaders() });
      renderXiaomiScaleInsights();
    } catch (error) {
      showToast(error.message);
    }
  });
});

el("#xiaomiScaleRefresh").addEventListener("click", async () => {
  const button = el("#xiaomiScaleRefresh");
  button.disabled = true;
  button.textContent = "正在寻找电子秤…";
  await loadViewData("xiaomi-scale", true);
  button.disabled = false;
  button.textContent = "开始称重";
});

el("#syncButton").addEventListener("click", async () => {
  const curView = document.body.dataset.view || "control";
  if (curView === "energy") {
    if (energyPanel && typeof energyPanel.syncNow === "function") {
      await energyPanel.syncNow();
    } else {
      await loadViewData("energy", true);
    }
    return;
  }
  if (curView === "lock") {
    if (lockPanel && typeof lockPanel.syncNow === "function") {
      await lockPanel.syncNow();
    } else {
      await loadViewData("lock", true);
    }
    return;
  }
  await loadAll(true);
  await loadViewData(curView, true);
  scheduleRealtimeRefresh();
});
el("#openEnergyFromAuth")?.addEventListener("click", () => {
  if (authDialog.open) authDialog.close();
  switchView("energy", null, { source: "push" });
});
el("#authButton").addEventListener("click", openAuthDialog);
el("#closeDialog").addEventListener("click", () => authDialog.close());
el("#authForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = el("#passwordInput").value;
  try {
    await api("/api/auth/login", {
      method: "POST",
      headers: requestHeaders(true),
      body: JSON.stringify({ password }),
    });
    model.authenticated = true;
    model.legacyToken = "";
    sessionStorage.removeItem("greeApiToken");
    authDialog.close();
    await loadAll(true);
    await loadViewData(document.body.dataset.view || "control", true);
  } catch (error) {
    el("#authError").textContent = error.message;
  }
});
logoutButton.addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } finally {
    model.authenticated = false;
    sessionStorage.removeItem("greeApiToken");
    location.reload();
  }
});

async function bootstrap() {
  if (typeof createWaterHeaterPanel === "function") {
    waterHeaterPanel = createWaterHeaterPanel({
      mobile: true,
      api,
      headers: requestHeaders,
      showToast,
      onUpdate: (updated) => {
        if (!updated || typeof updated !== "object") return;
        model.waterHeater = updated;
        homeDashboard?.syncWaterHeater?.(updated);
      },
    });
  }
  const h5ScenesHost = el("#h5ScenesHost") || el("#scenesView");
  const h5AutoHost = el("#h5AutomationsHost");
  const navigateFromSheet = (view, targetId = null) => {
    if (view === "control" && targetId) {
      model.selectedId = targetId;
      if (typeof renderTabs === "function") renderTabs();
      if (typeof renderDevice === "function") renderDevice();
    }
    switchView(view, targetId || null, { source: "push" });
  };
  if (window.LockCallOverlay && typeof window.LockCallOverlay.init === "function") {
    window.LockCallOverlay.init({
      surface: "h5",
      useOwnSse: true,
      onOpenLockPage: () => switchView("lock", null, { source: "push" }),
    });
  }
  if (typeof createAlertCenter === "function") {
    alertCenter = createAlertCenter({
      api,
      headers: requestHeaders,
      showToast,
      onNavigate: navigateFromSheet,
      onUnreadChange: (unread, active) => {
        homeDashboard?.syncAlertState?.(unread, active);
      },
    });
  }
  if (typeof createScenesAlertsPanel === "function") {
    scenesAlertsPanel = createScenesAlertsPanel({
      container: h5ScenesHost,
      mobile: true,
      api,
      headers: requestHeaders,
      showToast,
      onNavigate: navigateFromSheet,
    });
  }
  if (typeof createAutomationsPanel === "function" && h5AutoHost) {
    automationsPanel = createAutomationsPanel({ container: h5AutoHost, mobile: true, api, headers: requestHeaders, showToast });
  }
  const timerCenterRoot = el("#timerCenterRoot");
  if (typeof createTimerCenterPanel === "function" && timerCenterRoot) {
    timersV2Panel = createTimerCenterPanel({
      container: timerCenterRoot,
      dialog: el("#timerEditorDialog"),
      api,
      headers: requestHeaders,
      showToast,
    });
  }
  const h5ScenesModeBar = el("#h5ScenesModeBar");
  if (h5ScenesModeBar && h5ScenesHost && h5AutoHost) {
    h5ScenesModeBar.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-scenes-tab]");
      if (!btn) return;
      const tab = btn.dataset.scenesTab;
      h5ScenesSubTab = tab === "automations" ? "automations" : "scenes";
      h5ScenesModeBar.querySelectorAll("[data-scenes-tab]").forEach((b) => {
        const act = b.dataset.scenesTab === h5ScenesSubTab;
        b.classList.toggle("is-active", act);
        b.setAttribute("aria-selected", act ? "true" : "false");
      });
      h5ScenesHost.hidden = h5ScenesSubTab !== "scenes";
      h5AutoHost.hidden = h5ScenesSubTab !== "automations";
      if (h5ScenesSubTab === "automations") automationsPanel?.load?.();
      else scenesAlertsPanel?.load?.(false);
    });
  }
  if (typeof createPurifierPanel === "function") {
    purifierPanel = createPurifierPanel(model, {
      mobile: true, api, headers: requestHeaders, showToast, onChange: () => homeDashboard?.render(),
    });
  } else {
    el("#purifierStatus").textContent = "加载失败，请刷新页面";
    el("#purifierSetupButton").disabled = true;
  }
  if (typeof createPurifierSchedulePanel === "function") {
    purifierSchedulePanel = createPurifierSchedulePanel({ mobile: true, api, headers: requestHeaders, showToast, purifierPanel });
  }
  if (typeof createKitchenPanels === "function") {
    kitchenPanels = createKitchenPanels({ mobile: true, api, headers: requestHeaders, showToast });
  }
  if (typeof createHomeDashboard === "function") {
    homeDashboard = createHomeDashboard({
      purifierPanel,
      model,
      api,
      headers: requestHeaders,
      showToast,
      switchView,
      selectAcRoom: (id) => {
        model.selectedId = id;
        if (typeof renderTabs === "function") renderTabs();
        if (typeof renderDevice === "function") renderDevice();
      },
      onOpenAlerts: () => {
        if (alertCenter) alertCenter.open();
        else switchView("scenes", null, { source: "push" });
      },
      onOverviewUpdate: (ov) => {
        alertCenter?.syncFromOverview?.(ov);
      },
      onWaterHeaterUpdate: (updated) => {
        if (!updated || typeof updated !== "object") return;
        model.waterHeater = updated;
        waterHeaterPanel?.render?.(updated);
      },
    });
  }
  if (model.legacyToken) {
    const legacyToken = model.legacyToken;
    model.legacyToken = "";
    sessionStorage.removeItem("greeApiToken");
    try {
      await api("/api/auth/login", {
        method: "POST",
        headers: requestHeaders(true),
        body: JSON.stringify({ password: legacyToken }),
      });
      model.authenticated = true;
    } catch {
      model.authenticated = false;
    }
  }
  const initialView = appNav ? appNav.getInitialView() : (document.body.dataset.view || "control");
  document.body.dataset.view = initialView;
  syncHeaderChrome(initialView);
  syncAmbientForView(initialView);
  await loadAll(true);
  await loadViewData(initialView);
  if (initialView !== "home") {
    alertCenter?.refreshBadge?.();
  }
  scheduleRealtimeRefresh();
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove("show"), 2500);
}

function localScheduleValue(date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function applyScheduleTime(value) {
  const [date, time] = value.split("T");
  const [hour, minute] = time.split(":");
  el("#scheduleDay").value = date;
  el("#scheduleHour").value = hour;
  el("#scheduleMinute").value = minute;
  el("#scheduleTime").value = value;
}

function syncScheduleTimeFromSelects() {
  el("#scheduleTime").value =
    `${el("#scheduleDay").value}T${el("#scheduleHour").value}:${el("#scheduleMinute").value}`;
}

function setScheduleTimeAfterMinutes(minutes) {
  const next = new Date(Math.ceil(Date.now() / 60_000) * 60_000 + minutes * 60_000);
  applyScheduleTime(localScheduleValue(next));
}

function initializeScheduleTime() {
  const daySelect = el("#scheduleDay");
  daySelect.innerHTML = Array.from({ length: 8 }, (_, index) => {
    const date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() + index);
    const value = localScheduleValue(date).slice(0, 10);
    const label = index === 0 ? "今天" : index === 1 ? "明天" :
      date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric", weekday: "short" });
    return `<option value="${value}">${label}</option>`;
  }).join("");
  el("#scheduleHour").innerHTML = Array.from({ length: 24 }, (_, hour) => {
    const value = String(hour).padStart(2, "0");
    return `<option value="${value}">${value}时</option>`;
  }).join("");
  el("#scheduleMinute").innerHTML = Array.from({ length: 60 }, (_, minute) => {
    const value = String(minute).padStart(2, "0");
    return `<option value="${value}">${value}分</option>`;
  }).join("");
  setScheduleTimeAfterMinutes(10);
}

document.querySelectorAll("[data-schedule-delay]").forEach((button) => {
  button.addEventListener("click", () => {
    if (button.disabled) return;
    setScheduleTimeAfterMinutes(Number(button.dataset.scheduleDelay));
    el("#scheduleForm").requestSubmit();
  });
});
["#scheduleDay", "#scheduleHour", "#scheduleMinute"].forEach((selector) => {
  el(selector).addEventListener("change", syncScheduleTimeFromSelects);
});

el("#today").textContent = new Date().toLocaleDateString("zh-CN", {
  month: "long", day: "numeric", weekday: "long",
});
initializeScheduleTime();
bootstrap();
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    tvRefresh.suspend();
    clearTimeout(realtimeRefreshTimer);
  } else {
    scheduleRealtimeRefresh(0);
  }
});
