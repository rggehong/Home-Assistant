// Commercial-grade Smart Home Overview Dashboard for H5 (Apple Home x Mi Home x Aqara Home)
// Uses only existing read/write APIs and keeps all legacy views 100% intact.

// Unified Device Card Telemetry Summary (Priority: fault > offline > state > core telemetry > secondary)
const HOME_AC_MODE_CN = { auto: "自动", cool: "制冷", dry: "除湿", fan: "送风", heat: "制热" };
const HOME_LOCK_METHOD_CN = {
  FACE: "人脸",
  FINGERPRINT: "指纹",
  PASSWORD: "密码",
  TEMP_PASSWORD: "临时密码",
  CARD: "门卡",
  PALM_VEIN: "掌静脉",
  MECHANICAL_KEY: "机械钥匙",
  KEY: "机械钥匙",
  INDOOR_BUTTON: "门内按键",
  INDOOR_LEVER: "门内把手",
  INDOOR: "门内",
  REMOTE: "远程",
  PHONE: "手机",
};

function joinSummaryParts(parts, maxItems = 3) {
  return parts.filter((p) => p !== null && p !== undefined && String(p).trim() !== "").slice(0, maxItems).join(" · ");
}

function extractLockPayload(data) {
  if (!data || typeof data !== "object") {
    return { authorized: null, device: null, alerts: [], ws: null, activeCall: null };
  }
  const topActive = data.active_call && typeof data.active_call === "object"
    ? (data.active_call.call && typeof data.active_call.call === "object" ? data.active_call.call : (data.active_call.active === false ? null : data.active_call))
    : null;
  if (Array.isArray(data.devices)) {
    return {
      authorized: data.authorized !== false,
      device: data.devices[0] || null,
      alerts: Array.isArray(data.alerts) ? data.alerts : [],
      ws: data.ws || null,
      activeCall: topActive,
    };
  }
  if (data.authorized === false && !data.device_id) {
    return { authorized: false, device: null, alerts: Array.isArray(data.alerts) ? data.alerts : [], ws: data.ws || null, activeCall: topActive };
  }
  return {
    authorized: true,
    device: data,
    alerts: Array.isArray(data.alerts) ? data.alerts : [],
    ws: data.ws || null,
    activeCall: topActive,
  };
}

function isLockDoorbellRinging(dev, alerts, activeCall) {
  const callObj = activeCall || (dev && dev.active_call);
  if (callObj && typeof callObj === "object") {
    const callState = String(callObj.state || callObj.status || "").toLowerCase();
    if (callState === "ringing") return true;
  }
  if (dev && dev.ringing === true) {
    return true;
  }
  if (Array.isArray(alerts) && alerts.some((a) => String(a?.id || "").startsWith("lock_doorbell:"))) {
    return true;
  }
  if (dev && dev.last_event_type === "doorbell_ring") {
    const ts = Date.parse(dev.last_live_event_at || dev.last_event_at || "");
    if (Number.isFinite(ts) && Date.now() - ts <= 180_000) return true;
  }
  return false;
}

function formatLockShortTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return sameDay ? hm : `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
}

function formatLockRecentUnlock(dev) {
  if (!dev || dev.last_event_type !== "lock_unlocked") return "";
  const methodKey = String(dev.last_auth_method || "").trim().toUpperCase();
  const methodCn = HOME_LOCK_METHOD_CN[methodKey] || "";
  const stamp = formatLockShortTime(dev.last_event_at);
  if (!stamp && !methodCn) return "";
  const action = methodCn ? `${methodCn}开锁` : "开锁";
  return stamp ? `${stamp} ${action}` : action;
}

function buildDeviceTelemetrySummary(kind, data, ctx = {}) {
  if (!data && kind !== "hotata" && kind !== "xiaomi-scale" && kind !== "smart-device" && kind !== "tv" && kind !== "ezviz" && kind !== "lock") {
    return { text: "读取中…", alert: false };
  }
  switch (kind) {
    case "purifier": {
      const telemetry = typeof module !== "undefined" && module.exports
        ? require("./purifier.js").purifierTelemetry : purifierTelemetry;
      return { text: telemetry(data).text, alert: false };
    }
    case "ac": {
      if (data.online === false) return { text: "离线", alert: false };
      const on = Boolean(data.power);
      const modeKey = String(data.mode || "").toLowerCase();
      const modeText = HOME_AC_MODE_CN[modeKey] || "";
      const rawRoom = data.current_temperature ?? data.ambient_temperature;
      const roomText = rawRoom != null ? `室温${rawRoom}℃` : "";
      if (data.defrost === true) {
        return { text: joinSummaryParts(["化霜中", roomText], 2), alert: false };
      }
      if (data.auto_clean === true) {
        return { text: joinSummaryParts(["自动清洁中", roomText], 2), alert: false };
      }
      if (data.steady_heat === true) {
        return { text: joinSummaryParts(["8℃保温", roomText], 2), alert: false };
      }
      if (!on) {
        return { text: joinSummaryParts(["已关闭", roomText], 2), alert: false };
      }
      const hideAutoTarget = modeKey === "auto" && Boolean(data.capabilities?.mode_constraints);
      const targetText = (!hideAutoTarget && data.target_temperature != null) ? `${data.target_temperature}℃` : "";
      return {
        text: joinSummaryParts([modeText || "运行中", targetText, roomText], 3),
        alert: false,
      };
    }
    case "tv": {
      if (!data) return { text: "待机", alert: false };
      if (data.configured === false) return { text: "待配置", alert: false };
      if (!data.online || !data.power) return { text: "待机", alert: false };
      const src = data.input_title || ctx.foregroundName || "";
      return { text: joinSummaryParts(["已开机", src], 2), alert: false };
    }
    case "opple": {
      if (!data.online) return { text: "离线", alert: false };
      if (!data.power) return { text: "已关闭", alert: false };
      const br = data.brightness != null ? `${data.brightness}%` : "";
      const ct = data.color_temperature != null ? `${data.color_temperature}K` : "";
      return { text: joinSummaryParts(["已开启", br, ct], 3), alert: false };
    }
    case "plug": {
      if (!data.online) return { text: "离线", alert: false };
      if (data.fault != null && data.fault !== 0) {
        return { text: joinSummaryParts(["异常", data.fault_name || "故障"], 2), alert: true };
      }
      const on = Boolean(data.on ?? data.power);
      if (!on) return { text: "已断电", alert: false };
      const watts = data.electric_power ?? data.power_watts;
      const wText = watts != null ? `${Number(watts)}W` : "";
      return { text: joinSummaryParts(["通电中", wText], 2), alert: false };
    }
    case "water-heater": {
      const online = Boolean(data.online || data.reachable);
      if (!online) return { text: data.control_ready ? "离线" : "待授权", alert: false };
      if (data.fault_code || data.gas_safe === false || data.machine_safe === false) {
        return { text: joinSummaryParts(["故障", data.fault_code || "安全告警"], 2), alert: true };
      }
      const zeroCold = Boolean(data.preheat ?? data.zero_cold);
      const burning = Boolean(data.burning);
      const countdown = ctx.countdown || "";
      const curT = data.current_temperature;
      const tgtT = data.target_temperature;
      if (burning) {
        const tempPart = curT != null ? `水温${curT}℃` : (tgtT != null ? `设定${tgtT}℃` : "");
        return {
          text: joinSummaryParts([countdown ? `加热中 ${countdown}` : "加热中", tempPart], 2),
          alert: false,
        };
      }
      if (zeroCold || data.looping) {
        return {
          text: joinSummaryParts([countdown ? `零冷水 ${countdown}` : "零冷水运行中", tgtT != null ? `${tgtT}℃` : ""], 2),
          alert: false,
        };
      }
      if (data.power === false) return { text: "已关机", alert: false };
      return {
        text: joinSummaryParts(["待机", tgtT != null ? `设定${tgtT}℃` : ""], 2),
        alert: false,
      };
    }
    case "hood": {
      if (!data.online) return { text: data.configured ? "离线" : "待授权", alert: false };
      if (Array.isArray(data.faults) && data.faults.length > 0) {
        return { text: joinSummaryParts(["异常", String(data.faults[0])], 2), alert: true };
      }
      const on = Boolean(data.power);
      if (on) {
        const speedText = data.wind_speed != null && Number(data.wind_speed) > 0
          ? `${data.wind_speed}档`
          : (data.wind_label && data.wind_label !== "关闭" ? data.wind_label : "");
        return { text: joinSummaryParts(["排烟中", speedText, data.light ? "照明" : ""], 3), alert: false };
      }
      if (data.light) return { text: "照明开启", alert: false };
      return { text: "已关闭", alert: false };
    }
    case "oven": {
      if (!data.online) return { text: data.configured ? "离线" : "待授权", alert: false };
      if (data.hot_warning) return { text: "高温提醒", alert: true };
      if (data.door_open) return { text: "炉门已打开", alert: false };
      if (data.device_status === 1) {
        const t = data.temperature != null ? `设定${data.temperature}℃` : "";
        const m = data.remaining_minutes != null ? `${data.remaining_minutes}min` : "";
        return { text: joinSummaryParts([data.work_model_name || "运行中", t, m], 3), alert: false };
      }
      if (data.descaling_needed) return { text: "待机 · 建议除垢", alert: false };
      return { text: data.status_label || "待机", alert: false };
    }
    case "aupu": {
      if (!data.online) return { text: data.configured ? "离线" : "待配置", alert: false };
      const modeOn = data.mode != null && data.mode !== 0;
      const lightOn = Boolean(data.light);
      const modeText = data.mode_name || data.mode_label || "待机";
      if (modeOn) return { text: joinSummaryParts([modeText, lightOn ? "照明" : ""], 2), alert: false };
      if (lightOn) return { text: "照明开启", alert: false };
      return { text: "待机", alert: false };
    }
    case "hotata": {
      if (!data) return { text: "阳台 · 按需连接", alert: false };
      if (data.online === false) return { text: "离线", alert: false };
      const motor = data.motor_text || "已停止";
      return {
        text: joinSummaryParts([motor, data.light ? "照明开启" : "", data.disinfection ? "除菌中" : ""], 3),
        alert: false,
      };
    }
    case "dreame": {
      if (!data.online) return { text: data.configured ? "离线" : "待配置", alert: false };
      const bat = data.battery != null ? `电量${data.battery}%` : "";
      const hasErr = Boolean(data.error) || (Array.isArray(data.faults) && data.faults.length > 0);
      if (hasErr) return { text: joinSummaryParts(["异常", bat], 2), alert: true };
      const statusText = data.status_text || data.state_text || (data.charging_status === 1 ? "充电中" : "待机");
      const cleaning = /清扫|扫拖|拖地|工作/.test(statusText);
      const prog = cleaning && data.cleaning_progress != null && Number(data.cleaning_progress) > 0
        ? `${statusText} ${data.cleaning_progress}%`
        : statusText;
      return { text: joinSummaryParts([prog, bat], 2), alert: false };
    }
    case "ezviz": {
      if (!data || !Array.isArray(data.cameras) || data.cameras.length === 0) {
        return { text: "查看实时画面", alert: false };
      }
      const total = data.cameras.length;
      const onlineCnt = data.cameras.filter((c) => c && c.online !== false).length;
      if (onlineCnt === 0) return { text: "全部离线", alert: true };
      const privCnt = data.cameras.filter((c) => c && c.privacy_mask === true).length;
      const armedCnt = data.cameras.filter((c) => c && c.defence === true).length;
      const parts = [onlineCnt < total ? `${onlineCnt}/${total}路在线` : `${onlineCnt}路在线`];
      if (privCnt === total) parts.push("隐私遮蔽中");
      else if (privCnt > 0) parts.push(`${privCnt}路隐私遮蔽`);
      if (armedCnt > 0) parts.push(armedCnt === total ? "全部布防" : `${armedCnt}路布防`);
      return { text: joinSummaryParts(parts, 3), alert: onlineCnt < total };
    }
    case "lock": {
      if (!data) return { text: "未连接", alert: false };
      const { authorized, device: dev, alerts, activeCall } = extractLockPayload(data);
      if (authorized === false) return { text: "未授权", alert: false };
      if (!dev) return { text: "未连接", alert: false };

      const conn = String(dev.connection_state || "unknown").toLowerCase();
      const connText = { online: "在线", sleeping: "休眠", offline: "离线", unknown: "未连接" }[conn] || "未连接";
      const lockSt = String(dev.lock_state || "unknown").toLowerCase();
      const lockText = { locked: "已上锁", deadbolted: "已反锁", unlocked: "最近开锁", unknown: "未知" }[lockSt] || "未知";
      const batt = typeof dev.battery_pct === "number" && Number.isFinite(dev.battery_pct)
        ? Math.round(dev.battery_pct)
        : null;
      const peepBatt = typeof dev.battery_peephole_pct === "number" && Number.isFinite(dev.battery_peephole_pct)
        ? Math.round(dev.battery_peephole_pct)
        : null;
      const lowBatt = dev.low_battery === true || (batt !== null && batt <= 20) || (peepBatt !== null && peepBatt <= 20);
      const battText = batt !== null
        ? (lowBatt ? `低电量${batt}%` : `电量${batt}%`)
        : (peepBatt !== null ? (lowBatt ? `猫眼低电量${peepBatt}%` : `猫眼${peepBatt}%`) : (lowBatt ? "低电量" : ""));
      const recentUnlock = formatLockRecentUnlock(dev);
      const ringing = isLockDoorbellRinging(dev, alerts, activeCall);

      if (ringing) {
        return { text: joinSummaryParts(["门铃呼叫中", battText || connText], 2), alert: true };
      }
      if (conn === "offline") {
        return { text: joinSummaryParts(["离线", battText], 2), alert: true };
      }
      if (lowBatt) {
        return { text: joinSummaryParts([lockText, battText, connText], 3), alert: true };
      }
      return {
        text: joinSummaryParts([lockText, connText, battText || recentUnlock], 3),
        alert: false,
      };
    }
    case "xiaomi-scale": {
      if (data && data.history_count != null && Number(data.history_count) > 0) {
        return { text: `体脂趋势 · ${data.history_count}条记录`, alert: false };
      }
      return { text: "蓝牙体脂趋势", alert: false };
    }
    default:
      return { text: "语音桥接与灯控", alert: false };
  }
}

function createHomeDashboard({ model, api, headers, showToast, purifierPanel, switchView, selectAcRoom, onWaterHeaterUpdate, onOpenAlerts, onOverviewUpdate }) {
  const container = document.querySelector("#homeView");
  if (!container || typeof container.querySelectorAll !== "function") {
    return { load: async () => {}, render: () => {}, updateHeader: () => {}, syncWaterHeater: () => {}, syncLock: () => {}, syncAlertState: () => {} };
  }

  const ICONS = {
    home: '<path d="M3 10.5L12 3l9 7.5"/><path d="M5.5 9.5V19a1.5 1.5 0 0 0 1.5 1.5h10A1.5 1.5 0 0 0 18.5 19V9.5"/>',
    ac: '<rect x="3" y="5" width="18" height="8" rx="2.5"/><path d="M6.5 9.5h11"/><path d="M7.5 16c0 1.5-.8 2.5-1.5 3"/><path d="M12 16v3.2"/><path d="M16.5 16c0 1.5.8 2.5 1.5 3"/>',
    light: '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-3.8 10.6c.7.6 1.2 1.4 1.3 2.4h5c.1-1 .6-1.8 1.3-2.4A6 6 0 0 0 12 3Z"/>',
    plug: '<path d="M9 3v4"/><path d="M15 3v4"/><path d="M6 7h12v4a6 6 0 0 1-12 0V7Z"/><path d="M12 17v4"/>',
    bath: '<path d="M4 12h16"/><path d="M6 12v4a4 4 0 0 0 4 4h4a4 4 0 0 0 4-4v-4"/><path d="M8 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M12 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M16 7c0-1.4 1.2-2.2 1.2-3.5"/>',
    purifier: '<path d="M12 3.2C9 7.4 6.5 10.7 6.5 14a5.5 5.5 0 0 0 11 0c0-3.3-2.5-6.6-5.5-10.8Z"/><path d="M9.5 14.5a2.5 2.5 0 0 0 2.5 2.2"/>',
    heater: '<path d="M12 3.5c2.2 2.4 4.5 5.1 4.5 8.5a4.5 4.5 0 1 1-9 0c0-1.8.8-3.4 2-5 .3 1.4 1.1 2.2 2 2.4-.3-2.2.1-4.1.5-5.9Z"/>',
    hood: '<path d="M9 4h6v4l5 4.5V15H4v-2.5L9 8V4Z"/><path d="M8 18.5h8"/><path d="M9.5 15v3.5"/><path d="M14.5 15v3.5"/>',
    oven: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 9h17"/><rect x="7" y="11.5" width="10" height="5" rx="1"/><circle cx="7.5" cy="6.8" r=".7"/><circle cx="11.5" cy="6.8" r=".7"/>',
    tv: '<rect x="3" y="5" width="18" height="12" rx="2.2"/><path d="M8.5 20h7"/><path d="M12 17v3"/>',
    vacuum: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.5"/><path d="M12 4v2.5"/>',
    rack: '<path d="M4 7h16"/><path d="M12 4v3"/><path d="M7 7v4"/><path d="M17 7v4"/><path d="M5.5 14.5h13a1.5 1.5 0 0 1 0 3h-13a1.5 1.5 0 0 1 0-3Z"/>',
    camera: '<rect x="3" y="7" width="13" height="10" rx="2.2"/><path d="M16 10.5l5-2.5v8l-5-2.5"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1"/>',
    scale: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M8.5 9.5a4.5 4.5 0 0 1 7 0"/><path d="M12 10.5l1.5-2"/>',
    speaker: '<rect x="6" y="3.5" width="12" height="17" rx="3"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="7.5" r="1"/>',
    power: '<path d="M12 3.5v7"/><path d="M7.2 6.5a7 7 0 1 0 9.6 0"/>',
    chevron: '<path d="M9.5 6.5L15 12l-5.5 5.5"/>',
    away: '<path d="M9 20H5.5A1.5 1.5 0 0 1 4 18.5v-13A1.5 1.5 0 0 1 5.5 4H9"/><path d="M15 16l4-4-4-4"/><path d="M19 12H9"/>',
    sleep: '<path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10Z"/>',
    cool: '<path d="M12 3v18"/><path d="M4.2 7.5l15.6 9"/><path d="M19.8 7.5l-15.6 9"/>',
    heat: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2.2"/><path d="M12 18.8V21"/><path d="M4.9 4.9l1.6 1.6"/><path d="M17.5 17.5l1.6 1.6"/><path d="M3 12h2.2"/><path d="M18.8 12H21"/><path d="M4.9 19.1l1.6-1.6"/><path d="M17.5 6.5l1.6-1.6"/>',
    bell: '<path d="M6.5 15.5h11l-1.3-2.2V10a4.2 4.2 0 1 0-8.4 0v3.3l-1.3 2.2Z"/><path d="M10 18.5a2 2 0 0 0 4 0"/>',
  };

  const ROOM_TABS = [
    { id: "all", label: "全部" },
    { id: "living", label: "客厅" },
    { id: "bedroom", label: "卧室" },
    { id: "bath_kitchen", label: "厨卫" },
    { id: "utility", label: "阳台与安防" },
  ];

  const AC_MODE_CN = { auto: "自动", cool: "制冷", dry: "除湿", fan: "送风", heat: "制热" };

  let activeRoom = "all";
  let loading = true;
  let scenes = [];
  let overview = null;
  let snapshot = {
    opple: null,
    plug: null,
    aupu: null,
    tv: null,
    waterHeater: null,
    hood: null,
    oven: null,
    dreame: null,
    ezviz: null,
    lock: null,
    tmall: null,
  };
  let busyKeys = new Set();
  let runningSceneId = null;
  let whSeq = 0;
  let whFollowUpTimer = null;
  let whCountdownTimer = null;
  let whExpiryRefreshPending = false;
  let savedScenesScroll = 0;
  let savedRoomsScroll = 0;

  function formatCountdown(isoAt) {
    if (!isoAt) return "";
    const ms = Date.parse(isoAt) - Date.now();
    if (!Number.isFinite(ms) || ms <= 0) return "";
    const totalSec = Math.ceil(ms / 1000);
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function syncWhCountdownTimer() {
    const wh = snapshot.waterHeater || model.waterHeater;
    const active = Boolean(wh && (wh.preheat ?? wh.zero_cold) && wh.preheat_auto_off_at);
    if (!active) {
      if (whCountdownTimer) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
      }
      whExpiryRefreshPending = false;
      return;
    }
    if (whCountdownTimer) return;
    whCountdownTimer = setInterval(() => {
      const cur = snapshot.waterHeater || model.waterHeater;
      const isoAt = cur?.preheat_auto_off_at;
      if (!cur || !(cur.preheat ?? cur.zero_cold) || !isoAt) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
        whExpiryRefreshPending = false;
        return;
      }
      const remMs = Date.parse(isoAt) - Date.now();
      if (remMs <= 0) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
        if (!whExpiryRefreshPending) {
          whExpiryRefreshPending = true;
          const expSeq = whSeq;
          setTimeout(async () => {
            whExpiryRefreshPending = false;
            if (whSeq !== expSeq) return;
            const fresh = await safeGet("/api/water-heater?refresh=1");
            if (fresh && whSeq === expSeq) {
              snapshot.waterHeater = fresh;
              model.waterHeater = fresh;
              if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(fresh);
              render();
            }
          }, 1800);
        }
      }
      render();
    }, 1000);
  }

  function svg(name, size = 20) {
    return `<svg class="ln-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.home}</svg>`;
  }

  function esc(val) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.escHtml === "function") {
      return window.SmartHomeUI.escHtml(val);
    }
    return String(val == null ? "" : val).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function classifyAcRoom(roomName) {
    const text = String(roomName || "");
    if (text.includes("客")) return "living";
    if (text.includes("卧") || text.includes("房")) return "bedroom";
    return "living";
  }

  function sceneIcon(id) {
    if (id === "away") return "away";
    if (id === "sleep") return "sleep";
    if (id === "home_cool") return "cool";
    if (id === "home_heat") return "heat";
    if (id === "bath_prep") return "bath";
    if (id === "cinema") return "tv";
    if (id === "cooking") return "hood";
    if (id === "kitchen_clear") return "oven";
    return "home";
  }

  function buildTiles() {
    const tiles = [];

    // 0. Sony TV (pinned first with quick power toggle)
    const tv = snapshot.tv || model.tv;
    const tvConfigured = tv ? tv.configured !== false : true;
    const tvOnline = Boolean(tv && tv.online);
    const tvOn = tvOnline && Boolean(tv.power);
    const tvSum = buildDeviceTelemetrySummary("tv", tv, { foregroundName: model.tvForeground?.name });
    tiles.push({
      key: "tv",
      name: "索尼电视",
      roomLabel: "客厅",
      roomGroup: "living",
      icon: "tv",
      tone: tvOn ? "sage" : "neutral",
      online: tv ? tvConfigured : true,
      on: tvOn,
      stateText: tvSum.text,
      alert: tvSum.alert,
      canQuickToggle: tvConfigured,
      actionView: "tv",
    });

    // 1. Gree Air Conditioners (live from model.devices)
    const acList = Array.isArray(model.devices) ? model.devices : [];
    for (const dev of acList) {
      const online = dev.online !== false;
      const on = online && Boolean(dev.power);
      const acSum = buildDeviceTelemetrySummary("ac", dev);
      tiles.push({
        key: `ac:${dev.id}`,
        name: `${dev.room || "空调"}空调`,
        roomLabel: dev.room || "房间",
        roomGroup: classifyAcRoom(dev.room),
        icon: "ac",
        tone: on ? "sage" : "neutral",
        online,
        on,
        stateText: acSum.text,
        alert: acSum.alert,
        canQuickToggle: online,
        actionView: "control",
        acId: dev.id,
      });
    }

    // 2. Opple Smart Ceiling Light
    const opple = snapshot.opple || model.opple;
    const oppleOnline = Boolean(opple && opple.online);
    const oppleOn = oppleOnline && Boolean(opple.power);
    const oppleSum = buildDeviceTelemetrySummary("opple", opple);
    tiles.push({
      key: "opple",
      name: "欧普照明",
      roomLabel: "客厅",
      roomGroup: "living",
      icon: "light",
      tone: oppleOn ? "warm" : "neutral",
      online: opple ? oppleOnline : true,
      on: oppleOn,
      stateText: oppleSum.text,
      alert: oppleSum.alert,
      canQuickToggle: oppleOnline,
      actionView: "opple",
    });

    // 3. Mijia Smart Plug (/api/plug uses `on` and `electric_power`)
    const plug = snapshot.plug || model.plug;
    const plugOnline = Boolean(plug && plug.online);
    const plugOn = plugOnline && Boolean(plug.on ?? plug.power);
    const plugSum = buildDeviceTelemetrySummary("plug", plug);
    tiles.push({
      key: "plug",
      name: "米家智能插座",
      roomLabel: "客厅",
      roomGroup: "living",
      icon: "plug",
      tone: plugOn ? "sage" : "neutral",
      online: plug ? plugOnline : true,
      on: plugOn,
      stateText: plugSum.text,
      alert: plugSum.alert,
      canQuickToggle: plugOnline,
      actionView: "plug",
    });

    // 4. A.O. Smith Purifier (real hot_water_temperature + clean_tds + heating)
    tiles.push({
      key: "purifier",
      name: "史密斯净水机",
      roomLabel: "厨房",
      roomGroup: "bath_kitchen",
      icon: "purifier",
      ...(purifierPanel?.tile() ?? { online: false, tone: "neutral", stateText: "状态未知" }),
      actionView: "purifier",
    });

    // 5. A.O. Smith Gas Water Heater (/api/water-heater uses `preheat` for zero-cold)
    const wh = snapshot.waterHeater || model.waterHeater;
    const whOnline = Boolean(wh && (wh.online || wh.reachable));
    const whZeroCold = Boolean(wh && (wh.preheat ?? wh.zero_cold));
    const whBurning = Boolean(wh && wh.burning);
    const whCanPreheat = Boolean(wh && whOnline && wh.control_ready);
    const whCountdown = whZeroCold ? formatCountdown(wh?.preheat_auto_off_at) : "";
    const whSum = buildDeviceTelemetrySummary("water-heater", wh, { countdown: whCountdown });
    tiles.push({
      key: "water-heater",
      name: "燃气热水器",
      roomLabel: "厨卫",
      roomGroup: "bath_kitchen",
      icon: "heater",
      tone: (whZeroCold || whBurning) ? "warm" : (whOnline ? "sage" : "neutral"),
      online: wh ? whOnline : true,
      on: whZeroCold || whBurning,
      quickOn: whZeroCold,
      quickLabel: "零冷水",
      stateText: whSum.text,
      alert: whSum.alert,
      canQuickToggle: whCanPreheat,
      actionView: "water-heater",
    });

    // 5b. A.O. Smith Range Hood (CXW-350-Q2CAi/Wi)
    const hood = snapshot.hood;
    const hoodOnline = Boolean(hood && hood.online);
    const hoodOn = hoodOnline && Boolean(hood.power);
    const hoodSum = buildDeviceTelemetrySummary("hood", hood);
    tiles.push({
      key: "hood",
      name: "史密斯油烟机",
      roomLabel: "厨房",
      roomGroup: "bath_kitchen",
      icon: "hood",
      tone: (hoodOn || hood?.light) ? "sage" : "neutral",
      online: hood ? hoodOnline : true,
      on: hoodOn || Boolean(hoodOnline && hood?.light),
      stateText: hoodSum.text,
      alert: hoodSum.alert,
      canQuickToggle: Boolean(hoodOnline && hood?.can_write),
      actionView: "hood",
    });

    // 5c. A.O. Smith Steam Oven (KZQ45-M1Wi)
    const oven = snapshot.oven;
    const ovenOnline = Boolean(oven && oven.online);
    const ovenWorking = ovenOnline && oven.device_status === 1;
    const ovenOn = ovenOnline && (ovenWorking || Boolean(oven.power));
    const ovenSum = buildDeviceTelemetrySummary("oven", oven);
    tiles.push({
      key: "oven",
      name: "史密斯蒸烤箱",
      roomLabel: "厨房",
      roomGroup: "bath_kitchen",
      icon: "oven",
      tone: ovenWorking ? "warm" : (ovenOn ? "sage" : "neutral"),
      online: oven ? ovenOnline : true,
      on: ovenOn,
      stateText: ovenSum.text,
      alert: ovenSum.alert,
      canQuickToggle: false,
      actionView: "oven",
    });

    // 6. Aupu Bath Heater (/api/aupu uses `mode_name` and `light`)
    const aupu = snapshot.aupu || model.aupu;
    const aupuOnline = Boolean(aupu && aupu.online);
    const aupuModeNum = aupuOnline ? Number(aupu.mode || 0) : 0;
    const aupuModeOn = aupuOnline && aupuModeNum !== 0;
    const aupuLightOn = aupuOnline && Boolean(aupu.light);
    const aupuActive = aupuModeOn || aupuLightOn;
    const aupuSum = buildDeviceTelemetrySummary("aupu", aupu);
    const whNow = snapshot.waterHeater || model.waterHeater;
    const whLinkActive = Boolean(aupuOnline && (aupuModeNum === 1 || aupuModeNum === 2) && whNow && whNow.online && (whNow.preheat || whNow.zero_cold));
    const aupuStateText = whLinkActive ? `${aupu.mode_name || "暖风"} · 零冷水联动` : aupuSum.text;
    tiles.push({
      key: "aupu",
      name: "奥普浴霸",
      roomLabel: "卫生间",
      roomGroup: "bath_kitchen",
      icon: "bath",
      tone: aupuActive ? "warm" : "neutral",
      online: aupu ? aupuOnline : true,
      on: aupuActive,
      stateText: aupuStateText,
      alert: aupuSum.alert,
      canQuickToggle: false,
      actionView: "aupu",
      aupuQuickPills: aupuOnline ? [
        { id: "bath", label: "洗澡", active: aupuModeNum === 2 && aupuLightOn },
        { id: "dry", label: "干燥", active: aupuModeNum === 5 },
        { id: "leave", label: "全关", active: aupuModeNum === 0 && !aupuLightOn },
      ] : null,
    });

    // 8. Hotata Drying Rack (Never background-polled to protect official app session)
    const hotata = model.hotata;
    const hotataSum = buildDeviceTelemetrySummary("hotata", hotata);
    tiles.push({
      key: "hotata",
      name: "好太太晾衣机",
      roomLabel: "阳台",
      roomGroup: "utility",
      icon: "rack",
      tone: "neutral",
      online: hotata ? hotata.online !== false : true,
      on: Boolean(hotata && (hotata.light || hotata.disinfection || (hotata.motor_mode && hotata.motor_mode !== 0))),
      stateText: hotataSum.text,
      alert: hotataSum.alert,
      canQuickToggle: false,
      actionView: "hotata",
    });

    // 9. Dreame Vacuum (/api/dreame)
    const dreame = snapshot.dreame || model.dreame;
    const dreameOnline = Boolean(dreame && dreame.online);
    const dreameText = dreame?.status_text || dreame?.state_text || "";
    const dreameCleaning = dreameOnline && /清扫|扫拖|拖地|工作/.test(dreameText);
    const dreameSum = buildDeviceTelemetrySummary("dreame", dreame);
    tiles.push({
      key: "dreame",
      name: "追觅扫地机",
      roomLabel: "全屋",
      roomGroup: "living",
      icon: "vacuum",
      tone: dreameCleaning ? "sage" : "neutral",
      online: dreame ? dreameOnline : true,
      on: dreameCleaning,
      stateText: dreameSum.text,
      alert: dreameSum.alert,
      canQuickToggle: false,
      actionView: "dreame",
    });

    // 10. Ezviz Cameras (count real online cameras, never expose stream URLs)
    const ez = snapshot.ezviz || model.ezviz;
    const ezOnlineCount = ez && Array.isArray(ez.cameras)
      ? ez.cameras.filter((c) => c && c.online !== false).length
      : 0;
    const ezSum = buildDeviceTelemetrySummary("ezviz", ez);
    tiles.push({
      key: "ezviz",
      name: "萤石摄像头",
      roomLabel: "安防",
      roomGroup: "utility",
      icon: "camera",
      tone: ezOnlineCount > 0 ? "sage" : "neutral",
      online: ez ? ezOnlineCount > 0 : true,
      on: ezOnlineCount > 0,
      stateText: ezSum.text,
      alert: ezSum.alert,
      canQuickToggle: false,
      actionView: "ezviz",
    });

    // 10b. Smart Lock (ZERO one-tap unlock on Home; sleeping is healthy standby, NEVER offline)
    const lockRaw = snapshot.lock || model.lock;
    const lockInfo = extractLockPayload(lockRaw);
    const lockDev = lockInfo.device;
    const lockConn = lockDev ? String(lockDev.connection_state || "unknown").toLowerCase() : "unknown";
    const lockBatt = lockDev && typeof lockDev.battery_pct === "number" && Number.isFinite(lockDev.battery_pct)
      ? Math.round(lockDev.battery_pct)
      : null;
    const lockPeepBatt = lockDev && typeof lockDev.battery_peephole_pct === "number" && Number.isFinite(lockDev.battery_peephole_pct)
      ? Math.round(lockDev.battery_peephole_pct)
      : null;
    const lockLowBatt = Boolean(lockDev && (lockDev.low_battery === true || (lockBatt !== null && lockBatt <= 20) || (lockPeepBatt !== null && lockPeepBatt <= 20)));
    const lockRinging = isLockDoorbellRinging(lockDev, lockInfo.alerts, lockInfo.activeCall);
    const lockSum = buildDeviceTelemetrySummary("lock", lockRaw);
    const lockRecentUnlock = formatLockRecentUnlock(lockDev);
    let lockBadge = null;
    if (lockRinging) {
      lockBadge = { text: "门铃呼叫", tone: "ringing" };
    } else if (lockLowBatt) {
      const minBatt = lockBatt !== null ? lockBatt : lockPeepBatt;
      lockBadge = {
        text: minBatt !== null ? `低电量 ${minBatt}%` : "低电量",
        tone: (minBatt !== null && minBatt <= 10) ? "danger" : "warn",
      };
    }
    const lockTileName = (lockDev && lockDev.name && lockDev.name !== "智能门锁")
      ? lockDev.name
      : "入户门智能门锁";
    tiles.push({
      key: "lock",
      name: lockTileName,
      roomLabel: "入户",
      roomGroup: "utility",
      icon: "lock",
      tone: lockConn === "online" ? "sage" : "neutral",
      online: lockConn !== "offline",
      on: lockConn === "online" || lockRinging,
      ringing: lockRinging,
      lockBadge,
      subMeta: (lockBatt !== null && lockRecentUnlock) ? lockRecentUnlock : "",
      stateText: lockSum.text,
      alert: lockSum.alert,
      canQuickToggle: false,
      actionView: "lock",
    });

    // 11. Xiaomi Scale
    const scaleSum = buildDeviceTelemetrySummary("xiaomi-scale", model.xiaomiScale);
    tiles.push({
      key: "xiaomi-scale",
      name: "小米电子秤",
      roomLabel: "健康",
      roomGroup: "bedroom",
      icon: "scale",
      tone: "neutral",
      online: true,
      on: false,
      stateText: scaleSum.text,
      alert: scaleSum.alert,
      canQuickToggle: false,
      actionView: "xiaomi-scale",
    });

    // 12. Tmall Genie
    tiles.push({
      key: "smart-device",
      name: "天猫精灵",
      roomLabel: "客厅",
      roomGroup: "living",
      icon: "speaker",
      tone: "neutral",
      online: true,
      on: false,
      stateText: "语音桥接与灯控",
      canQuickToggle: false,
      actionView: "smart-device",
    });

    return tiles;
  }

  function computeEnvSummary(tiles) {
    const acs = Array.isArray(model.devices) ? model.devices : [];
    const temps = acs
      .map((d) => {
        if (!d || d.online === false) return NaN;
        const cur = d.current_temperature;
        const amb = d.ambient_temperature;
        const raw = (cur !== null && cur !== undefined && cur !== "")
          ? cur
          : ((amb !== null && amb !== undefined && amb !== "") ? amb : null);
        return raw === null ? NaN : Number(raw);
      })
      .filter((v) => Number.isFinite(v) && v > -20 && v < 60);
    const avgTemp = temps.length ? `${(temps.reduce((a, b) => a + b, 0) / temps.length).toFixed(1)}°C` : "—";
    const onlineCount = tiles.filter((t) => t.online).length;
    const activeCount = tiles.filter((t) => t.on).length;
    const alerts = overview && Array.isArray(overview.alerts) ? overview.alerts : [];
    const activeAlertCount = alerts.length;
    const unreadAlertCount = overview && overview.summary && Number.isFinite(Number(overview.summary.unread_alert_count))
      ? Math.max(0, Number(overview.summary.unread_alert_count))
      : alerts.filter((a) => !a.read).length;
    return {
      avgTemp,
      onlineCount,
      totalCount: tiles.length,
      activeCount,
      alertCount: activeAlertCount,
      activeAlertCount,
      unreadAlertCount,
    };
  }

  function updateHeader(summary) {
    const envEl = document.querySelector("#homeEnvSummary");
    const badgeEl = document.querySelector("#alertBellBadge");
    const navDot = document.querySelector("#scenesNavDot");
    const unread = summary ? Math.max(0, Number(summary.unreadAlertCount) || 0) : 0;
    const activeAlerts = summary ? Math.max(0, Number(summary.activeAlertCount) || 0) : 0;
    if (envEl && summary) {
      const parts = [];
      if (summary.avgTemp !== "—") parts.push(`室温 ${summary.avgTemp}`);
      parts.push(`${summary.activeCount} 台运行中`);
      if (unread > 0) parts.push(`${unread} 条未读`);
      else if (activeAlerts > 0) parts.push(`${activeAlerts} 条已知晓`);
      envEl.textContent = parts.join(" · ");
    }
    if (badgeEl && summary) {
      badgeEl.hidden = unread === 0;
      badgeEl.textContent = unread > 99 ? "99+" : (unread > 0 ? String(unread) : "");
    }
    if (navDot) {
      navDot.hidden = true;
    }
  }

  async function quickToggle(tile) {
    if (tile.key === "purifier") return tile.toggle?.();
    if (busyKeys.has(tile.key)) return;
    busyKeys.add(tile.key);
    render();
    try {
      if (tile.key.startsWith("ac:") && tile.acId) {
        const nextPower = !tile.on;
        const updated = await api(`/api/devices/${encodeURIComponent(tile.acId)}/command`, {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        if (updated && Array.isArray(model.devices)) {
          model.devices = model.devices.map((d) => (d.id === tile.acId ? { ...d, ...updated } : d));
        }
        showToast(`${tile.name}${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "opple") {
        const nextPower = !tile.on;
        const updated = await api("/api/opple/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        snapshot.opple = updated;
        model.opple = updated;
        showToast(`欧普照明${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "plug") {
        const nextOn = !tile.on;
        const updated = await api("/api/plug/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ on: nextOn }),
        });
        snapshot.plug = updated;
        model.plug = updated;
        showToast(`智能插座${nextOn ? "已通电" : "已断电"}`);
      } else if (tile.key === "hood") {
        const nextPower = !tile.on;
        const updated = await api("/api/hood/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        snapshot.hood = updated;
        showToast(`史密斯油烟机${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "tv") {
        const nextPower = !tile.on;
        const updated = await api("/api/tv/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        if (updated) {
          snapshot.tv = updated;
          model.tv = updated;
        }
        showToast(`索尼电视${nextPower ? "已唤醒开机" : "已切至待机"}`);
      } else if (tile.key === "water-heater") {
        const nextPre = !tile.quickOn;
        if (whFollowUpTimer) {
          clearTimeout(whFollowUpTimer);
          whFollowUpTimer = null;
        }
        const mySeq = ++whSeq;
        const cmdBody = nextPre ? { preheat: true, auto_off_minutes: 5 } : { preheat: false };
        const updated = await api("/api/water-heater/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify(cmdBody),
        });
        if (updated && typeof updated === "object") {
          snapshot.waterHeater = updated;
          model.waterHeater = updated;
          if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(updated);
        }
        const actualOn = Boolean(updated && (updated.preheat ?? updated.zero_cold));
        if (updated?.command_confirmed === false || actualOn !== nextPre) {
          showToast(nextPre ? "零冷水已下发（5 分钟后自动关闭），同步状态中…" : "零冷水关闭指令已下发，同步状态中…");
          whFollowUpTimer = setTimeout(async () => {
            whFollowUpTimer = null;
            if (whSeq !== mySeq) return;
            const fresh = await safeGet("/api/water-heater?refresh=1");
            if (fresh && whSeq === mySeq) {
              snapshot.waterHeater = fresh;
              model.waterHeater = fresh;
              if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(fresh);
              render();
            }
          }, 2200);
        } else {
          showToast(actualOn ? "已开启一键零冷水（5 分钟后自动关闭）" : "燃气热水器一键零冷水已关闭");
        }
      }
    } catch (err) {
      showToast(err?.message || `${tile.name}操作失败`);
    } finally {
      busyKeys.delete(tile.key);
      render();
    }
  }

  async function executeScene(scene) {
    if (!scene || runningSceneId) return;
    if (scene.confirm && !window.confirm(scene.confirm)) return;
    runningSceneId = scene.id;
    render();
    try {
      const res = await api(`/api/scenes/${encodeURIComponent(scene.id)}/run`, {
        method: "POST",
        headers: headers(true),
      });
      const failed = Array.isArray(res?.results) ? res.results.filter((r) => r.status === "failed").length : 0;
      showToast(failed > 0 ? `「${scene.name}」完成（${failed} 项未成功）` : `已执行「${scene.name}」`);
      await load(true);
    } catch (err) {
      showToast(err?.message || `「${scene.name}」执行失败`);
    } finally {
      runningSceneId = null;
      render();
    }
  }

  function render() {
    syncWhCountdownTimer();
    const tiles = buildTiles();
    const summary = computeEnvSummary(tiles);
    updateHeader(summary);

    const visibleTiles = activeRoom === "all"
      ? tiles
      : tiles.filter((t) => t.roomGroup === activeRoom);

    const sceneCards = scenes.length
      ? scenes.map((sc) => {
          const isRunning = runningSceneId === sc.id;
          return `
            <button type="button" class="hd-scene-pill${isRunning ? " is-busy" : ""}" data-hd-scene="${esc(sc.id)}" ${runningSceneId ? "disabled" : ""}>
              <span class="hd-scene-ico">${svg(sceneIcon(sc.id), 17)}</span>
              <span class="hd-scene-text">
                <strong>${esc(sc.name)}</strong>
                <small>${isRunning ? "执行中…" : "一键执行"}</small>
              </span>
            </button>
          `;
        }).join("")
      : (loading
          ? `<div class="hd-scene-skeleton"></div><div class="hd-scene-skeleton"></div><div class="hd-scene-skeleton"></div>`
          : `<div class="hd-inline-empty">暂无快捷场景</div>`);

    const roomPills = ROOM_TABS.map((r) => {
      const count = r.id === "all" ? tiles.length : tiles.filter((t) => t.roomGroup === r.id).length;
      return `<button type="button" class="hd-room-pill${activeRoom === r.id ? " active" : ""}" data-hd-room="${esc(r.id)}">${esc(r.label)}<span>${count}</span></button>`;
    }).join("");

    const tileHtml = visibleTiles.length
      ? visibleTiles.map((t) => {
          const isBusy = busyKeys.has(t.key);
          const classes = [
            "hd-tile",
            t.on ? "is-on" : "is-off",
            !t.online ? "is-offline" : "",
            t.ringing ? "is-ringing" : "",
            isBusy ? "is-busy" : "",
            `tone-${t.tone}`,
          ].filter(Boolean).join(" ");
          const qOn = typeof t.quickOn === "boolean" ? t.quickOn : t.on;
          const badgeHtml = t.lockBadge
            ? `<span class="lk-tile-badge is-${esc(t.lockBadge.tone)}">${esc(t.lockBadge.text)}</span>`
            : "";
          const rightControl = t.canQuickToggle
            ? (t.quickLabel
                ? `<button type="button" class="hd-tile-power is-labeled${qOn ? " is-on" : ""}" data-hd-toggle="${esc(t.key)}" aria-label="${qOn ? "关闭" : "开启"}${esc(t.name)}${esc(t.quickLabel)}" ${isBusy ? "disabled" : ""}>${svg("power", 13)}<span>${esc(t.quickLabel)}</span></button>`
                : `<button type="button" class="hd-tile-power${qOn ? " is-on" : ""}" data-hd-toggle="${esc(t.key)}" aria-label="${qOn ? "关闭" : "开启"}${esc(t.name)}" ${isBusy ? "disabled" : ""}>${svg("power", 16)}</button>`)
            : `<span class="hd-tile-trail">${badgeHtml}<span class="hd-tile-arrow" aria-hidden="true">${svg("chevron", 15)}</span></span>`;
          return `
            <article class="${classes}" data-hd-open="${esc(t.key)}" tabindex="0" role="button" aria-label="打开${esc(t.name)}">
              <div class="hd-tile-top">
                <span class="hd-tile-icon">${svg(t.icon, 20)}</span>
                ${rightControl}
              </div>
              <div class="hd-tile-body">
                <strong class="hd-tile-name">${esc(t.name)}</strong>
                <span class="hd-tile-status${t.alert ? " is-alert" : ""}">
                  <i class="hd-dot${t.alert ? " is-alert" : (t.online ? (t.on ? " is-on" : " is-idle") : " is-off")}"></i>
                  <span>${esc(isBusy ? "执行中…" : t.stateText)}</span>
                </span>
                ${t.subMeta ? `<span class="hd-tile-sub">${esc(t.subMeta)}</span>` : ""}
              </div>
              ${t.aupuQuickPills ? `
                <div class="hd-aupu-pills" role="group" aria-label="浴霸快捷场景">
                  ${t.aupuQuickPills.map((p) => `<button type="button" class="hd-aupu-pill${p.active ? " is-active" : ""}" data-hd-aupu-scene="${esc(p.id)}" ${isBusy ? "disabled" : ""}>${esc(p.label)}</button>`).join("")}
                </div>
              ` : ""}
            </article>
          `;
        }).join("")
      : `<div class="hd-empty-card">当前房间暂无设备</div>`;

    const prevScenesRow = container.querySelector(".hd-scenes-row");
    if (prevScenesRow) savedScenesScroll = prevScenesRow.scrollLeft;
    const prevRoomsRow = container.querySelector(".hd-rooms-row");
    if (prevRoomsRow) savedRoomsScroll = prevRoomsRow.scrollLeft;

    container.innerHTML = `
      <section class="hd-env-strip" aria-label="家庭环境概览">
        <div class="hd-env-item">
          <span class="hd-env-label">室内均温</span>
          <strong class="hd-env-val">${esc(summary.avgTemp)}</strong>
        </div>
        <div class="hd-env-item">
          <span class="hd-env-label">运行中</span>
          <strong class="hd-env-val">${summary.activeCount} <em>台</em></strong>
        </div>
        <button type="button" class="hd-env-item hd-env-btn${summary.unreadAlertCount > 0 ? " has-alert" : ""}" data-hd-open-alerts="1">
          <span class="hd-env-label">提醒状态</span>
          <strong class="hd-env-val">${summary.unreadAlertCount > 0 ? `${summary.unreadAlertCount} 条未读` : (summary.activeAlertCount > 0 ? `${summary.activeAlertCount} 条已知晓` : "一切正常")}</strong>
        </button>
      </section>

      <section class="hd-section" aria-label="常用智能场景">
        <div class="hd-section-head">
          <h2>常用场景</h2>
          <button type="button" class="hd-link-btn" data-hd-goto="scenes">全部场景</button>
        </div>
        <div class="hd-scenes-row">${sceneCards}</div>
      </section>

      <section class="hd-section" aria-label="全屋设备">
        <div class="hd-section-head">
          <h2>全屋设备</h2>
          <span class="hd-count-note">${summary.onlineCount}/${summary.totalCount} 在线</span>
        </div>
        <div class="hd-rooms-row" role="tablist" aria-label="房间筛选">${roomPills}</div>
        <div class="hd-tile-grid">${tileHtml}</div>
      </section>
    `;

    const newScenesRow = container.querySelector(".hd-scenes-row");
    if (newScenesRow) {
      if (savedScenesScroll > 0) newScenesRow.scrollLeft = savedScenesScroll;
      newScenesRow.addEventListener("scroll", () => {
        savedScenesScroll = newScenesRow.scrollLeft;
      }, { passive: true });
    }
    const newRoomsRow = container.querySelector(".hd-rooms-row");
    if (newRoomsRow) {
      if (savedRoomsScroll > 0) newRoomsRow.scrollLeft = savedRoomsScroll;
      newRoomsRow.addEventListener("scroll", () => {
        savedRoomsScroll = newRoomsRow.scrollLeft;
      }, { passive: true });
    }

    container.querySelectorAll("[data-hd-goto]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.hdGoto));
    });

    container.querySelectorAll("[data-hd-open-alerts]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (typeof onOpenAlerts === "function") onOpenAlerts();
        else switchView("scenes");
      });
    });

    container.querySelectorAll("[data-hd-room]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeRoom = btn.dataset.hdRoom;
        render();
      });
    });

    container.querySelectorAll("[data-hd-scene]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sc = scenes.find((item) => item.id === btn.dataset.hdScene);
        if (sc) executeScene(sc);
      });
    });

    container.querySelectorAll("[data-hd-toggle]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const tile = tiles.find((item) => item.key === btn.dataset.hdToggle);
        if (tile) quickToggle(tile);
      });
    });

    container.querySelectorAll("[data-hd-aupu-scene]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const sc = btn.dataset.hdAupuScene;
        if (!sc || busyKeys.has("aupu")) return;
        busyKeys.add("aupu");
        render();
        try {
          let url = "/api/aupu/command";
          let body = { mode: 0, light: false };
          let msg = "浴霸已全部关闭";
          if (sc === "bath") {
            body = { mode: 2, light: true };
            msg = "已开启准备洗澡（强暖风 + 主照明）";
          } else if (sc === "dry") {
            url = "/api/aupu/timed-mode";
            body = { mode: 5, light: false, minutes: 30 };
            msg = "已开启干燥 30 分钟，到时自动关闭";
          }
          const res = await api(url, {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify(body),
          });
          const dev = (res && res.device) ? res.device : res;
          if (dev) {
            snapshot.aupu = dev;
            model.aupu = dev;
          }
          showToast(msg);
        } catch (err) {
          showToast(err && err.message ? err.message : "浴霸操作失败");
        } finally {
          busyKeys.delete("aupu");
          render();
        }
      });
    });

    container.querySelectorAll("[data-hd-open]").forEach((card) => {
      const openTile = () => {
        const tile = tiles.find((item) => item.key === card.dataset.hdOpen);
        if (!tile) return;
        if (tile.acId && typeof selectAcRoom === "function") {
          selectAcRoom(tile.acId);
        }
        switchView(tile.actionView);
      };
      card.addEventListener("click", openTile);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openTile();
        }
      });
    });
  }

  async function safeGet(url) {
    try {
      return await api(url, { headers: headers() });
    } catch {
      return null;
    }
  }

  function syncWaterHeater(updated) {
    if (!updated || typeof updated !== "object") return;
    whSeq += 1;
    snapshot.waterHeater = updated;
    model.waterHeater = updated;
    render();
  }

  function syncLock(updated) {
    if (!updated || typeof updated !== "object") return;
    snapshot.lock = updated;
    model.lock = updated;
    render();
  }

  function syncAlertState(nextUnread, nextActive) {
    const unread = Math.max(0, Number(nextUnread) || 0);
    if (!overview) {
      overview = { summary: { alert_count: Math.max(0, Number(nextActive) || 0), unread_alert_count: unread }, alerts: [] };
    } else {
      overview = {
        ...overview,
        summary: {
          ...(overview.summary || {}),
          unread_alert_count: unread,
          ...(nextActive !== undefined && Number.isFinite(Number(nextActive))
            ? { alert_count: Math.max(0, Number(nextActive)) }
            : {}),
        },
        alerts: unread === 0 && Array.isArray(overview.alerts)
          ? overview.alerts.map((a) => ({ ...a, read: true }))
          : overview.alerts,
      };
    }
    render();
  }

  async function load(force = false) {
    render();
    const whLoadSeq = whSeq;
    const url = force ? "/api/overview?include_snapshots=1&refresh=1" : "/api/overview?include_snapshots=1";
    const bundled = await safeGet(url);
    if (bundled && bundled.snapshots) {
      const s = bundled.snapshots;
      loading = false;
      overview = bundled;
      if (Array.isArray(bundled.scenes)) scenes = bundled.scenes;
      if (s.opple) { snapshot.opple = s.opple; model.opple = s.opple; }
      if (s.plug) { snapshot.plug = s.plug; model.plug = s.plug; }
      if (s.aupu) { snapshot.aupu = s.aupu; model.aupu = s.aupu; }
      if (s.tv) snapshot.tv = s.tv;
      if (s.water_heater && whLoadSeq === whSeq) {
        snapshot.waterHeater = s.water_heater;
        model.waterHeater = s.water_heater;
      }
      if (s.hood) snapshot.hood = s.hood;
      if (s.oven) snapshot.oven = s.oven;
      if (s.purifier) model.purifier = s.purifier;
      if (s.dreame) { snapshot.dreame = s.dreame; model.dreame = s.dreame; }
      if (s.ezviz) { snapshot.ezviz = s.ezviz; model.ezviz = s.ezviz; }
      if (s.lock) { snapshot.lock = s.lock; model.lock = s.lock; }
      if (typeof onOverviewUpdate === "function") onOverviewUpdate(overview);
      render();
      return;
    }

    // Graceful fallback if an older server/mock does not return snapshots
    const [scenesData, oppleData, plugData, aupuData, tvData, whData, hoodData, ovenData, dreameData, ezvizData, lockData] = await Promise.all([
      safeGet("/api/scenes"),
      safeGet("/api/opple"),
      safeGet("/api/plug"),
      safeGet("/api/aupu"),
      safeGet("/api/tv"),
      safeGet(force ? "/api/water-heater?refresh=1" : "/api/water-heater"),
      safeGet("/api/hood"),
      safeGet("/api/oven"),
      safeGet("/api/dreame"),
      safeGet("/api/ezviz"),
      safeGet("/api/lock/status"),
      purifierPanel?.refresh(),
    ]);
    loading = false;
    if (Array.isArray(scenesData)) scenes = scenesData;
    if (oppleData) { snapshot.opple = oppleData; model.opple = oppleData; }
    if (plugData) { snapshot.plug = plugData; model.plug = plugData; }
    if (aupuData) { snapshot.aupu = aupuData; model.aupu = aupuData; }
    if (tvData) snapshot.tv = tvData;
    if (whData && whLoadSeq === whSeq) {
      snapshot.waterHeater = whData;
      model.waterHeater = whData;
    }
    if (hoodData) snapshot.hood = hoodData;
    if (ovenData) snapshot.oven = ovenData;
    if (dreameData) { snapshot.dreame = dreameData; model.dreame = dreameData; }
    if (ezvizData) { snapshot.ezviz = ezvizData; model.ezviz = ezvizData; }
    if (lockData) { snapshot.lock = lockData; model.lock = lockData; }
    if (bundled) {
      overview = bundled;
      if (typeof onOverviewUpdate === "function") onOverviewUpdate(overview);
    }
    render();
  }

  return { load, render, updateHeader, syncWaterHeater, syncLock, syncAlertState };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { buildDeviceTelemetrySummary, createHomeDashboard };
}
