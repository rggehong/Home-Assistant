/* PC Admin Smart Lock Center — Home-First 5-Tab Console (overview / visitors / members / settings / audit) */
(() => {
  "use strict";

  const pages = (window.AdminPages = window.AdminPages || {});
  const esc = (...args) => SmartHomeUI.escHtml(...args);

  const TABS = [
    ["overview", "总览与记录"],
    ["visitors", "访客相册"],
    ["members", "成员与临时密码"],
    ["settings", "门锁与通知设置"],
    ["audit", "操作记录"],
  ];
  const VALID_TABS = new Set(TABS.map(([k]) => k));
  const TAB_ALIASES = {
    events: "overview",
    security: "settings",
    auth: "settings",
  };

  const PAGE_SIZE = 20;
  const AUDIT_PAGE_SIZE = 50;

  const ROLE_LABELS = {
    super: "超级管理员",
    manager: "家庭管理员",
    member: "普通家庭成员",
    guest: "访客",
    viewer: "只读用户",
  };

  const AUDIT_OUTCOME_FILTERS = [
    ["", "全部结果"],
    ["success", "成功"],
    ["failed", "失败或拒绝"],
  ];

  const AUDIT_ACTION_LABELS = {
    remote_unlock: "门铃远程开锁",
    remote_unlock_begin: "发起远程开锁",
    remote_unlock_complete: "确认远程开锁",
    remote_unlock_attempt: "远程开锁尝试",
    remote_unlock_execute: "执行远程开锁",
    unlock: "远程开锁",
    policy_update: "更新门锁开锁设置",
    policy_updated: "更新门锁开锁设置",
    update_policy: "更新门锁开锁设置",
    grant_update: "调整成员开锁权限",
    grant_granted: "允许成员远程开锁",
    grant_revoked: "取消成员远程开锁",
    grant_set: "调整成员开锁权限",
    setting_updated: "修改门锁硬件参数",
    setting_downgrade_denied: "安全参数修改被拒",
    temp_password_created: "创建临时密码",
    temp_password_revoked: "撤销临时密码",
    active_snapshot_ready: "主动猫眼抓拍",
    active_snapshot_failed: "主动猫眼抓拍失败",
    active_snapshot_timeout: "主动猫眼抓拍超时",
    alias_synced: "同步成员别名到云端",
    call_dismiss: "忽略门铃呼叫",
    call_ring: "访客按门铃",
    call_expired: "门铃呼叫超时",
    media_delete: "删除本地抓拍",
    media_settings_update: "更新抓拍设置",
    auth_login: "绑定优智云家账号",
    auth_logout: "解绑优智云家账号",
    sync: "手动同步门锁台账",
    user_nickname_update: "更新成员本地备注",
  };

  const SURFACE_LABELS = {
    desktop: "PC 管理端",
    admin: "PC 管理端",
    mobile: "手机 H5",
    h5: "手机 H5",
    api: "API",
    system: "系统",
  };

  const EVENT_FILTERS = [
    ["", "全部事件"],
    ["lock_unlocked", "开锁"],
    ["doorbell_ring", "门铃"],
    ["human_wandering", "门口徘徊"],
    ["active_monitor", "查看猫眼"],
    ["__alarms__", "安全告警"],
  ];

  const VISITOR_MEDIA_FILTERS = [
    ["", "全部"],
    ["doorbell_ring", "门铃呼叫"],
    ["active_monitor", "主动猫眼"],
    ["human_wandering", "门口徘徊"],
    ["alarm", "异常告警"],
  ];

  const ROTATION_OPTIONS = [0, 90, 180, 270];
  const RETENTION_OPTIONS = [0, 7, 15, 30];
  const RETENTION_LABELS = {
    0: "关闭本地保存（仅按需）",
    7: "7 天（默认）",
    14: "14 天（旧配置）",
    15: "15 天",
    30: "30 天",
  };

  const FETCH_STATUS_MAP = {
    ready: ["已就绪", "green"],
    ok: ["已就绪", "green"],
    cached: ["已缓存", "green"],
    pending: ["拉取中", "amber"],
    fetching: ["拉取中", "amber"],
    on_demand: ["按需加载", "blue"],
    ephemeral: ["临时预览", "blue"],
    failed: ["拉取失败", "red"],
    error: ["拉取失败", "red"],
    expired: ["已过期", "gray"],
    deleted: ["已清理", "gray"],
  };

  const SETTING_CATEGORY_LABELS = {
    audio: "语音与静音",
    security: "安全防护",
    alert: "异常告警",
    peephole: "猫眼与侦测",
  };

  const PASSCODE_TYPE_LABELS = {
    one_time: "一次性",
    timed: "限时",
    periodic: "周期",
  };

  const PASSCODE_STATUS_MAP = {
    active: ["有效", "green"],
    pending_sync: ["待同步", "amber"],
    used: ["已使用", "gray"],
    revoked: ["已撤销", "gray"],
    expired: ["已过期", "gray"],
    failed: ["下发失败", "red"],
  };

  const LOCK_NOTIFY_CATEGORIES = [
    ["doorbell_ring", "访客按门铃"],
    ["member_home", "家庭成员回家"],
    ["unlocked_outside", "门外开锁"],
    ["remote_unlock", "远程授权开锁"],
    ["human_wandering", "门口徘徊"],
    ["auth_failed", "多次验证失败"],
    ["tamper_alarm", "防撬异常"],
    ["low_battery", "门锁低电量"],
    ["door_open_too_long", "门未关闭"],
    ["offline", "门锁离线"],
  ];

  const GROUP_ROLE_LABELS = {
    owner: ["家庭拥有者", "purple"],
    manager: ["家庭管理员", "blue"],
    admin: ["家庭管理员", "blue"],
    member: ["家庭成员", "green"],
    guest: ["访客", "gray"],
  };

  const WEEKDAY_LABELS = [
    [1, "周一"],
    [2, "周二"],
    [4, "周三"],
    [8, "周四"],
    [16, "周五"],
    [32, "周六"],
    [64, "周日"],
  ];

  const AUTH_METHOD_LABELS = {
    FINGERPRINT: "指纹",
    FACE: "人脸识别",
    PALM_VEIN: "掌静脉",
    PASSWORD: "密码",
    TEMP_PASSWORD: "临时密码",
    CARD: "门禁卡",
    KEY: "机械钥匙",
    INDOOR: "室内按钮/把手",
    INDOOR_BUTTON: "门内按键",
    INDOOR_LEVER: "门内把手",
    MECHANICAL_KEY: "机械钥匙",
    REMOTE: "远程开锁",
    PHONE: "手机蓝牙/App",
    DEFAULT: "默认凭证",
    UNKNOWN: "未区分",
  };

  const DIRECTION_LABELS = {
    outside: "门外",
    inside: "门内",
    remote: "远程",
    unknown: "未知",
  };

  const CONNECTION_MAP = {
    online: ["在线", "green"],
    sleeping: ["休眠", "blue"],
    offline: ["离线", "red"],
    unknown: ["未知", "gray"],
  };

  const LOCK_STATE_MAP = {
    locked: ["已上锁", "green"],
    unlocked: ["已开锁", "amber"],
    deadbolted: ["已反锁", "blue"],
    unknown: ["未知", "gray"],
  };

  const DOOR_STATE_MAP = {
    open: ["门已开启", "amber"],
    closed: ["门已关闭", "green"],
    unknown: ["未上报", "gray"],
  };

  const WS_HEALTH_EVENT_MAP = {
    connected: ["连接建立", "green"],
    disconnected: ["连接断开", "amber"],
    reconnecting: ["退避重连", "amber"],
    auth_refreshed: ["令牌续签", "blue"],
    auth_failed: ["鉴权失败", "red"],
    heartbeat_timeout: ["心跳超时", "red"],
    error: ["连接异常", "red"],
    stopped: ["已停止监听", "gray"],
  };

  function badge(text, tone = "gray") {
    return `<span class="pc-badge ${esc(tone)}">${esc(text)}</span>`;
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    if (typeof iso === "number" && Number.isFinite(iso)) {
      const ms = iso > 1e12 ? iso : iso * 1000;
      const shifted = new Date(ms + 8 * 3600 * 1000);
      return shifted.toISOString().slice(0, 19).replace("T", " ");
    }
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return String(iso);
    const shifted = new Date(dt.getTime() + 8 * 3600 * 1000);
    return shifted.toISOString().slice(0, 19).replace("T", " ");
  }

  function shanghaiDateStr(val) {
    const dt = val instanceof Date ? val : new Date(val);
    if (Number.isNaN(dt.getTime())) return "";
    return new Date(dt.getTime() + 8 * 3600 * 1000).toISOString().slice(0, 10);
  }

  function safeMediaUrl(raw) {
    const val = String(raw || "").trim();
    if (!val) return "";
    if (val.startsWith("/") && !val.startsWith("//")) return val;
    if (/^https?:\/\//i.test(val)) return val;
    return "";
  }

  function formatBytes(bytes) {
    const n = Number(bytes);
    if (!Number.isFinite(n) || n <= 0) return "—";
    if (n < 1024) return `${Math.round(n)} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1).replace(/\.0$/, "")} KB`;
    return `${(n / (1024 * 1024)).toFixed(2).replace(/\.?0+$/, "")} MB`;
  }

  function formatDimensions(w, h, fallback = "") {
    const wn = Number(w);
    const hn = Number(h);
    if (Number.isFinite(wn) && wn > 0 && Number.isFinite(hn) && hn > 0) {
      return `${Math.round(wn)}×${Math.round(hn)}`;
    }
    const fb = String(fallback || "").trim();
    return fb || "—";
  }

  function authMethodLabel(method) {
    const key = String(method || "").toUpperCase();
    return Object.hasOwn(AUTH_METHOD_LABELS, key) ? AUTH_METHOD_LABELS[key] : (key ? "其他凭证" : "未区分");
  }

  function directionLabel(dir) {
    const key = String(dir || "").toLowerCase();
    return Object.hasOwn(DIRECTION_LABELS, key) ? DIRECTION_LABELS[key] : "未知";
  }

  function eventTypeMeta(normalizedType) {
    const t = String(normalizedType || "");
    switch (t) {
      case "lock_unlocked": return ["开锁", "green"];
      case "lock_locked": return ["上锁", "blue"];
      case "lock_deadbolted": return ["反锁", "blue"];
      case "doorbell_ring": return ["按门铃", "purple"];
      case "human_wandering": return ["门口徘徊", "amber"];
      case "active_monitor": return ["查看猫眼", "blue"];
      case "door_open": return ["门被打开", "amber"];
      case "door_closed": return ["门已关闭", "gray"];
      case "door_ajar": return ["门未关好告警", "red"];
      case "alarm_low_battery": return ["低电量告警", "amber"];
      case "alarm_tamper_alarm":
      case "alarm_lock_tamper":
      case "alarm_pry_alarm": return ["防撬告警", "red"];
      case "alarm_try_and_error_alarm":
      case "alarm_wrong_password_alarm": return ["试错告警", "red"];
      case "alarm_hijack_alarm":
      case "alarm_duress_unlock": return ["挟持告警", "red"];
      case "device_online": return ["设备上线", "green"];
      case "device_sleeping": return ["进入休眠", "blue"];
      case "device_offline": return ["设备离线", "red"];
      default:
        if (t.startsWith("alarm_")) return ["安全告警", "red"];
        return ["门锁事件", "gray"];
    }
  }

  function mediaSourceMeta(rawSource) {
    const s = String(rawSource || "").toLowerCase();
    if (
      s.includes("keyframe") ||
      s.includes("key_frame") ||
      s.includes("cat_eye") ||
      s.includes("cateye") ||
      s.includes("peephole") ||
      s.includes("stream") ||
      s.includes("video") ||
      s.includes("hls") ||
      s.includes("webrtc") ||
      s.includes("猫眼关键帧")
    ) {
      return ["猫眼关键帧", "purple"];
    }
    return ["事件抓拍", "blue"];
  }

  function isAlarmEvent(ev) {
    const t = String(ev?.normalized_type || "");
    return t.startsWith("alarm_") || t === "door_ajar" || String(ev?.vendor_level || "").toUpperCase() === "CRITICAL";
  }

  function supportsPeepholeSnapshot(dev) {
    if (!dev || typeof dev !== "object") return false;
    if (dev.supports_peephole_snapshot === true) return true;
    if (dev.capabilities && dev.capabilities.supports_peephole_snapshot === true) return true;
    const mask = Number(dev.cmrfunc_mask);
    if (Number.isFinite(mask) && mask > 0) return true;
    const ab4364 = Number(dev.abilities && dev.abilities["4364"]);
    if (Number.isFinite(ab4364) && ab4364 > 0) return true;
    return false;
  }

  function batteryDisplay(dev) {
    if (!dev) return { text: "未上报", tone: "gray", sub: "暂无电量信息" };
    if (dev.battery_pct !== null && dev.battery_pct !== undefined && !Number.isNaN(Number(dev.battery_pct))) {
      const pct = Math.round(Number(dev.battery_pct));
      const tone = pct <= 10 ? "red" : (pct <= 20 || dev.low_battery ? "amber" : "green");
      const sub = pct <= 20 || dev.low_battery ? "电量偏低，请及时更换或充电" : "锁体电量正常";
      return { text: `${pct}%`, tone, sub };
    }
    if (dev.low_battery === true) {
      return { text: "电量偏低", tone: "amber", sub: "触发低电量提醒（未上报具体百分比）" };
    }
    return { text: "未上报", tone: "gray", sub: "等待设备上报电量" };
  }

  function peepholeBatteryDisplay(dev) {
    const val = dev?.battery_peephole_pct;
    if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) return null;
    const pct = Math.round(Number(val));
    const tone = pct <= 10 ? "red" : (pct <= 20 ? "amber" : "green");
    return { text: `${pct}%`, tone };
  }

  function wifiRssiDisplay(dev) {
    const val = dev?.wifi_rssi;
    if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) return null;
    const rssi = Math.round(Number(val));
    if (rssi >= -60) return { text: `${rssi} dBm`, label: "信号强", tone: "green" };
    if (rssi >= -75) return { text: `${rssi} dBm`, label: "信号良", tone: "blue" };
    return { text: `${rssi} dBm`, label: "信号偏弱", tone: "amber" };
  }

  function fetchStatusMeta(rawStatus) {
    const k = String(rawStatus || "ready").trim().toLowerCase();
    return Object.hasOwn(FETCH_STATUS_MAP, k) ? FETCH_STATUS_MAP[k] : [rawStatus || "未知", "gray"];
  }

  function topStatusBadgeMeta(status, policy) {
    if (!status?.authorized) return ["未绑定", "gray"];
    const pol = status?.unlock_policy || status?.policy || policy || null;
    const explicit = String(status?.control_mode || "").trim().toLowerCase();
    if (
      Boolean(pol?.remote_unlock_enabled) ||
      explicit === "remote_unlock_ready" ||
      explicit === "doorbell_unlock_ready"
    ) {
      return ["门铃开锁已开启", "green"];
    }
    return ["已连接", "blue"];
  }

  function wsDisplay(ws, authorized) {
    if (!authorized) return ["未绑定", "gray", "绑定账号后自动建立实时推送"];
    if (ws?.connected) {
      const sub = `心跳 ${ws.pong_received ?? 0}/${ws.ping_sent ?? 0} · 推送 ${ws.event_notify_count ?? 0} 条`;
      return ["已连接", "green", sub];
    }
    if (ws?.running) {
      const sub = ws.last_error ? `最近异常：${ws.last_error}` : `重连 ${ws.reconnect_count ?? 0} 次`;
      return ["重连中", "amber", sub];
    }
    return ["未连接", "red", ws?.last_error || "WebSocket 未运行"];
  }

  function normalizeMediaItem(raw, fallbackDevName = "智能门锁") {
    if (!raw || typeof raw !== "object") return null;
    const mediaId = String(raw.media_id ?? raw.id ?? "").trim();
    if (!mediaId) return null;
    const url = safeMediaUrl(raw.url || raw.image_url || `/api/lock/media/${encodeURIComponent(mediaId)}`);
    const thumbUrl = safeMediaUrl(raw.thumb_url || url);
    const downloadUrl = safeMediaUrl(raw.download_url || url);
    const eventType = String(raw.normalized_type || raw.event_type || "").trim();
    const [fallbackTitle] = eventType ? eventTypeMeta(eventType) : ["访客抓拍"];
    const eventTitle = String(raw.event_title || raw.title || fallbackTitle || "访客抓拍").trim();
    const sourceRaw = String(raw.source_type || raw.source || raw.media_source || raw.kind || "").trim();
    const [sourceLabel, sourceTone] = mediaSourceMeta(sourceRaw);
    const capturedAt = raw.event_occurred_at || raw.captured_at || raw.event_created_at || raw.created_at || raw.timestamp || "";
    const rotVal = Number(raw.rotation ?? raw.rotation_deg ?? 0);
    const fetchStatus = String(raw.fetch_status || "ready").trim();
    const [fetchStatusLabel, fetchStatusTone] = fetchStatusMeta(fetchStatus);
    return {
      raw,
      mediaId,
      url,
      thumbUrl,
      downloadUrl,
      eventType,
      eventTitle,
      sourceRaw,
      sourceLabel,
      sourceTone,
      capturedAt,
      sizeBytes: raw.size_bytes ?? raw.file_size ?? raw.bytes ?? raw.size ?? null,
      width: raw.width ?? null,
      height: raw.height ?? null,
      dimensions: String(raw.dimensions || ""),
      rotation: ROTATION_OPTIONS.includes(rotVal) ? rotVal : 0,
      deviceId: String(raw.device_id || ""),
      deviceName: String(raw.device_name || fallbackDevName || "智能门锁"),
      eventId: raw.event_id != null && raw.event_id !== "" ? String(raw.event_id) : "",
      actorName: String(raw.actor_name || raw.user_display_name || "").trim(),
      fetchStatus,
      fetchStatusLabel,
      fetchStatusTone,
    };
  }

  function parseMediaSettings(raw) {
    const obj = raw && typeof raw === "object" ? raw : {};
    let rotationKey = "rotation";
    for (const k of ["rotation", "rotation_deg", "rotate_deg", "orientation_deg", "orientation"]) {
      if (Object.hasOwn(obj, k)) {
        rotationKey = k;
        break;
      }
    }
    let retentionKey = "retention_days";
    for (const k of ["retention_days", "media_retention_days", "keep_days"]) {
      if (Object.hasOwn(obj, k)) {
        retentionKey = k;
        break;
      }
    }
    const rawRot = Number(obj[rotationKey]);
    const rotation = ROTATION_OPTIONS.includes(rawRot) ? rawRot : 0;
    const rawRetVal = obj[retentionKey];
    const rawRet = rawRetVal === null || rawRetVal === undefined || rawRetVal === "" ? NaN : Number(rawRetVal);
    const retention = RETENTION_OPTIONS.includes(rawRet) || rawRet === 14 ? rawRet : 7;
    return { rotation, retention, rotationKey, retentionKey };
  }

  function defaultPolicy() {
    return {
      remote_unlock_enabled: false,
      require_vendor_pin: true,
      call_ttl_seconds: 60,
      cooldown_seconds: 10,
      updated_at: null,
      updated_by: "",
    };
  }

  function normalizePolicy(raw) {
    const obj = raw && typeof raw === "object" ? (raw.policy && typeof raw.policy === "object" ? raw.policy : raw) : {};
    const ttl = Number(obj.call_ttl_seconds);
    const cd = Number(obj.cooldown_seconds);
    return {
      remote_unlock_enabled: Boolean(obj.remote_unlock_enabled),
      require_vendor_pin: obj.require_vendor_pin === undefined ? true : Boolean(obj.require_vendor_pin),
      call_ttl_seconds: Number.isFinite(ttl) && ttl >= 30 && ttl <= 90 ? Math.round(ttl) : 60,
      cooldown_seconds: Number.isFinite(cd) && cd >= 0 && cd <= 300 ? Math.round(cd) : 10,
      updated_at: obj.updated_at || null,
      updated_by: String(obj.updated_by || ""),
    };
  }

  function normalizeGrantRow(raw) {
    if (!raw || typeof raw !== "object") return null;
    const principalId = String(raw.principal_id ?? raw.user_id ?? raw.id ?? "").trim();
    if (!principalId) return null;
    return {
      principal_id: principalId,
      username: String(raw.username || principalId),
      display_name: String(raw.display_name || raw.name || raw.username || principalId),
      role: String(raw.role || "").toLowerCase(),
      granted: Boolean(raw.granted),
      auto_granted: Boolean(raw.auto_granted),
      granted_by: String(raw.granted_by || ""),
      granted_at: raw.granted_at || null,
    };
  }

  function roleLabel(role) {
    const k = String(role || "").toLowerCase();
    return Object.hasOwn(ROLE_LABELS, k) ? ROLE_LABELS[k] : (role || "—");
  }

  function settingOptionLabel(key, opt) {
    if (key === "volume") {
      return ({ 0: "静音", 1: "低音量", 2: "中音量", 3: "高音量" }[Number(opt)] || String(opt));
    }
    if (key === "video_resolution") {
      return ({ 1: "标清", 2: "高清", 3: "超清" }[Number(opt)] || String(opt));
    }
    if (key === "human_detect_distance") {
      const n = Number(opt);
      return n === 0 ? "关闭" : `${(n / 10).toFixed(1)} 米`;
    }
    if (
      key === "delay_auto_lock" ||
      key === "door_unclosed_alert" ||
      key === "wandering_alert" ||
      key === "human_detect_time" ||
      key === "human_detect_interval"
    ) {
      const n = Number(opt);
      return n === 0 ? "关闭" : `${n} 秒`;
    }
    return String(opt);
  }

  function isSettingSecurityDowngrade(item, value) {
    if (!item || !item.security_sensitive) return false;
    const k = String(item.key || "");
    if (item.value_type === "bool") return !Boolean(value);
    if (k === "door_unclosed_alert") {
      const n = Number(value);
      return !Number.isFinite(n) || n === 0 || n === 65535;
    }
    if (k === "delay_auto_lock") {
      const n = Number(value);
      return !Number.isFinite(n) || n === 0;
    }
    return false;
  }

  function minutesToHHMM(mins) {
    const n = Number(mins);
    if (!Number.isFinite(n) || n < 0 || n >= 1440) return "23:00";
    const h = String(Math.floor(n / 60)).padStart(2, "0");
    const m = String(Math.floor(n % 60)).padStart(2, "0");
    return `${h}:${m}`;
  }

  function hhmmToMinutes(str, fallback = 0) {
    const m = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(String(str || "").trim());
    if (!m) return fallback;
    return Number(m[1]) * 60 + Number(m[2]);
  }

  function localDatetimeToIso(str) {
    const clean = String(str || "").trim();
    if (!clean) return null;
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(clean)) return `${clean}:00+08:00`;
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(clean)) return `${clean}+08:00`;
    return clean;
  }

  function auditActionLabel(action) {
    const raw = String(action || "").trim();
    const k = raw.toLowerCase();
    if (Object.hasOwn(AUDIT_ACTION_LABELS, k)) return AUDIT_ACTION_LABELS[k];
    const clean = k.replace(/^lock[._]/, "");
    if (Object.hasOwn(AUDIT_ACTION_LABELS, clean)) return AUDIT_ACTION_LABELS[clean];
    return raw || "门锁操作";
  }

  function auditOutcomeMeta(outcome) {
    const k = String(outcome || "").toLowerCase();
    if (k === "success" || k === "ok" || k === "confirmed" || k === "allowed") return ["成功", "green"];
    if (k === "accepted" || k === "pending") return ["已受理", "blue"];
    if (k === "denied" || k === "blocked" || k === "rejected" || k === "forbidden") return ["拒绝", "red"];
    if (k === "failed" || k === "error" || k === "timeout" || k === "expired") return ["失败", "red"];
    return [outcome || "未知", "gray"];
  }

  function isAuditSuccess(row) {
    const k = String(row?.outcome || row?.status || "").toLowerCase();
    return k === "success" || k === "ok" || k === "confirmed" || k === "allowed";
  }

  function surfaceLabel(raw) {
    const k = String(raw || "").toLowerCase();
    return Object.hasOwn(SURFACE_LABELS, k) ? SURFACE_LABELS[k] : (raw || "");
  }

  function buildAuditNote(row) {
    const parts = [];
    const reason = String(row.failure_code || row.reason_code || row.error_code || row.reason || "").trim();
    if (reason) parts.push(reason);
    const surf = surfaceLabel(row.surface || row.source || "");
    if (surf) parts.push(surf);
    if (row.call_id) parts.push(`呼叫 ${String(row.call_id).slice(0, 12)}`);
    return parts.join(" · ") || "—";
  }

  function csvCell(v) {
    const s = String(v ?? "");
    return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  }

  function resolveTab(rawTab) {
    const clean = String(rawTab || "").trim().toLowerCase();
    const mapped = Object.hasOwn(TAB_ALIASES, clean) ? TAB_ALIASES[clean] : clean;
    return VALID_TABS.has(mapped) ? mapped : "overview";
  }

  function readTabFromUrl() {
    return resolveTab(new URLSearchParams(location.search).get("tab"));
  }

  function syncTabUrl(tab) {
    const url = new URL(location.href);
    url.searchParams.set("tab", tab);
    if (url.search !== location.search) {
      history.replaceState(history.state, "", url.pathname + url.search);
    }
  }

  pages.locks = async (ctx) => {
    const { root, get, send, toast, confirm, on, panel, close, cleanup, principal, can } = ctx;
    const canManage = can("lock.manage") && principal?.all_devices === true;
    const canSystem = can("system.manage") && principal?.all_devices === true;
    const canAuth = canSystem && canManage;
    const canPolicyEdit = canSystem && canManage;

    const state = {
      tab: readTabFromUrl(),
      status: null,
      activeCall: null,
      activeCallFetchedAt: 0,
      callDismissing: false,
      selectedDeviceId: "",
      deviceDetail: null,
      todayEventsCount: 0,
      events: [],
      eventsHasMore: false,
      eventsOffset: 0,
      eventsFilterType: "",
      eventsIncludeBackfill: true,
      eventsLoading: false,
      eventsError: "",
      mediaItems: [],
      mediaTotal: 0,
      mediaFilterType: "",
      mediaDateFrom: "",
      mediaDateTo: "",
      mediaViewMode: "grid",
      visitorsLoading: false,
      visitorsError: "",
      mediaSettings: { rotation: 0, retention: 7 },
      mediaSettingsKeys: { rotationKey: "rotation", retentionKey: "retention_days" },
      mediaSettingsSaving: false,
      users: [],
      usersLoading: false,
      usersError: "",
      membersData: null,
      savingUserKey: "",
      syncingAliasKey: "",
      linkingUserKey: "",
      creatingMember: false,
      editingMemberId: "",
      busyMemberId: "",
      tempPasswords: [],
      tempPasswordsSupported: false,
      tempPasswordsReason: "",
      tempPasswordsLoading: false,
      tempPasswordsError: "",
      revokingPasscodeId: "",
      policy: defaultPolicy(),
      policyDraft: defaultPolicy(),
      policyLoading: false,
      policyError: "",
      policySaving: false,
      grants: [],
      togglingGrantId: "",
      deviceSettings: [],
      settingsLoading: false,
      settingsError: "",
      savingSettingKey: "",
      ringtones: [],
      ringtonesCount: 0,
      alertsConfig: null,
      alertsConfigDraft: null,
      alertsLoading: false,
      alertsError: "",
      alertsSaving: false,
      wsHealth: null,
      wsLoading: false,
      wsError: "",
      auditItems: [],
      auditTotal: 0,
      auditHasMore: false,
      auditOffset: 0,
      auditOutcomeFilter: "",
      auditLoading: false,
      auditError: "",
      syncing: false,
      snapshotting: false,
      authBusy: false,
      loadError: "",
    };

    let renderSeq = 0;
    let callTimer = null;

    function stopCallTimer() {
      if (callTimer !== null) {
        clearInterval(callTimer);
        callTimer = null;
      }
    }

    cleanup(stopCallTimer);
    cleanup(() => {
      if (window.LockLivePlayer && typeof window.LockLivePlayer.close === "function") {
        window.LockLivePlayer.close("leave");
      }
    });

    function currentDevice() {
      const list = state.status?.devices || [];
      if (!list.length) return null;
      return list.find((d) => d.device_id === state.selectedDeviceId) || list[0];
    }

    function getActiveCall() {
      const candidate =
        state.status?.active_call ||
        state.status?.overview?.active_call ||
        state.deviceDetail?.active_call ||
        state.activeCall;
      if (!candidate || candidate.active !== true) return null;
      const inner = candidate.call && typeof candidate.call === "object" ? candidate.call : candidate;
      const st = String(inner.state || inner.status || "ringing").toLowerCase();
      if (st && st !== "ringing") return null;
      if (!inner.call_id && !inner.id) return null;
      return {
        ...inner,
        active: true,
        status: st || "ringing",
        call_id: String(inner.call_id || inner.id),
      };
    }

    function computeCallRemaining(call) {
      if (!call) return null;
      if (call.expires_at != null && call.expires_at !== "") {
        const expMs = typeof call.expires_at === "number"
          ? (call.expires_at > 1e12 ? call.expires_at : call.expires_at * 1000)
          : Date.parse(call.expires_at);
        if (Number.isFinite(expMs)) {
          return Math.max(0, Math.ceil((expMs - Date.now()) / 1000));
        }
      }
      const rawRem = call.remaining_seconds ?? call.remaining_sec ?? call.ttl_seconds;
      if (rawRem != null && Number.isFinite(Number(rawRem))) {
        const elapsed = state.activeCallFetchedAt ? (Date.now() - state.activeCallFetchedAt) / 1000 : 0;
        return Math.max(0, Math.ceil(Number(rawRem) - elapsed));
      }
      return null;
    }

    function syncCallTimer() {
      const call = getActiveCall();
      if (!call || computeCallRemaining(call) === null) {
        stopCallTimer();
        return;
      }
      const updateTick = () => {
        if (!ctx.current()) {
          stopCallTimer();
          return;
        }
        const cur = getActiveCall();
        if (!cur) {
          stopCallTimer();
          return;
        }
        const rem = computeCallRemaining(cur);
        if (rem === null) {
          stopCallTimer();
          return;
        }
        const node = root.querySelector("[data-lock-call-remaining]");
        if (node) node.textContent = String(rem);
        if (rem <= 0) {
          stopCallTimer();
          state.activeCall = null;
          if (state.status && state.status.active_call) state.status.active_call = null;
          reloadAll(true);
        }
      };
      if (callTimer === null) {
        callTimer = setInterval(updateTick, 1000);
      }
    }

    function isEditingInput() {
      const active = document.activeElement;
      return !!(active && root.contains(active) && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName));
    }

    async function loadBase(background = false, signal = null) {
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      try {
        const status = await readFn("/api/lock/status");
        if (!ctx.current()) return false;
        state.status = status;
        state.loadError = "";
        if (status?.unlock_policy && typeof status.unlock_policy === "object") {
          const pol = normalizePolicy(status.unlock_policy);
          state.policy = pol;
          if (!state.policySaving) state.policyDraft = { ...pol };
        } else if (status?.policy && typeof status.policy === "object") {
          const pol = normalizePolicy(status.policy);
          state.policy = pol;
          if (!state.policySaving) state.policyDraft = { ...pol };
        }
        if (status?.media_settings && typeof status.media_settings === "object") {
          const parsedCfg = parseMediaSettings(status.media_settings);
          state.mediaSettings = { rotation: parsedCfg.rotation, retention: parsedCfg.retention };
          state.mediaSettingsKeys = { rotationKey: parsedCfg.rotationKey, retentionKey: parsedCfg.retentionKey };
        }
        if (status && Object.hasOwn(status, "active_call")) {
          state.activeCall = status.active_call || null;
          state.activeCallFetchedAt = Date.now();
        } else {
          const callRes = await readFn("/api/lock/calls/active").catch(() => null);
          if (!ctx.current()) return false;
          const resolved = callRes?.active_call ?? (callRes?.active === true ? callRes : null);
          state.activeCall = resolved && resolved.active === true ? resolved : null;
          state.activeCallFetchedAt = Date.now();
        }
        const devices = status?.devices || [];
        if (devices.length) {
          if (!devices.some((d) => d.device_id === state.selectedDeviceId)) {
            state.selectedDeviceId = devices[0].device_id;
          }
        } else {
          state.selectedDeviceId = "";
          state.deviceDetail = null;
          state.todayEventsCount = 0;
        }
        return true;
      } catch (err) {
        if (!ctx.current()) return false;
        if (!background) {
          state.loadError = err?.message || "无法获取智能门锁状态";
        }
        return false;
      }
    }

    async function loadEventsPage(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
        state.events = [];
        state.eventsHasMore = false;
        return;
      }
      if (!background) {
        state.eventsLoading = true;
        state.eventsError = "";
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      try {
        if (state.eventsFilterType === "__alarms__") {
          const qs = new URLSearchParams({
            limit: "200",
            offset: "0",
            include_backfill: String(state.eventsIncludeBackfill),
          });
          const res = await readFn(`/api/lock/devices/${did}/events?${qs}`);
          if (!ctx.current()) return;
          const allAlarms = (res?.items || []).filter(isAlarmEvent);
          const slice = allAlarms.slice(state.eventsOffset, state.eventsOffset + PAGE_SIZE + 1);
          state.eventsHasMore = slice.length > PAGE_SIZE;
          state.events = slice.slice(0, PAGE_SIZE);
        } else {
          const qs = new URLSearchParams({
            limit: String(PAGE_SIZE + 1),
            offset: String(state.eventsOffset),
            include_backfill: String(state.eventsIncludeBackfill),
          });
          if (state.eventsFilterType) qs.set("event_type", state.eventsFilterType);
          const res = await readFn(`/api/lock/devices/${did}/events?${qs}`);
          if (!ctx.current()) return;
          const items = res?.items || [];
          state.eventsHasMore = items.length > PAGE_SIZE;
          state.events = items.slice(0, PAGE_SIZE);
        }
        state.eventsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.eventsError = err?.message || "加载事件记录失败";
      } finally {
        if (ctx.current()) state.eventsLoading = false;
      }
    }

    async function loadOverviewData(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
        state.deviceDetail = null;
        state.todayEventsCount = 0;
        state.events = [];
        state.eventsHasMore = false;
        return;
      }
      if (!background) {
        state.eventsLoading = true;
        state.eventsError = "";
        render();
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      const [detailRes, todayRes, mediaRes] = await Promise.all([
        readFn(`/api/lock/devices/${did}`).catch(() => null),
        readFn(`/api/lock/devices/${did}/events?limit=200&offset=0&include_backfill=true`).catch(() => null),
        readFn("/api/lock/media?limit=48").catch(() => null),
        loadEventsPage(background, signal),
      ]);
      if (!ctx.current()) return;
      if (detailRes?.device) state.deviceDetail = detailRes.device;
      if (detailRes?.active_call) {
        state.activeCall = detailRes.active_call;
        state.activeCallFetchedAt = Date.now();
      }
      if (todayRes && Array.isArray(todayRes.items)) {
        const todayStr = shanghaiDateStr(new Date());
        state.todayEventsCount = todayRes.items.filter(
          (ev) => shanghaiDateStr(ev.event_created_at || ev.platform_received_at) === todayStr
        ).length;
      }
      if (mediaRes) {
        const rawList = Array.isArray(mediaRes.items) ? mediaRes.items : (Array.isArray(mediaRes.media) ? mediaRes.media : []);
        const fallbackName = dev.name || "智能门锁";
        state.mediaItems = rawList.map((item) => normalizeMediaItem(item, fallbackName)).filter(Boolean);
      }
    }

    async function loadVisitorsData(background = false, signal = null) {
      const dev = currentDevice();
      if (!background) {
        state.visitorsLoading = true;
        state.visitorsError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      try {
        const mediaQs = new URLSearchParams();
        if (state.mediaFilterType) mediaQs.set("event_type", state.mediaFilterType);
        if (state.mediaDateFrom) mediaQs.set("date_from", state.mediaDateFrom);
        if (state.mediaDateTo) mediaQs.set("date_to", state.mediaDateTo);
        mediaQs.set("limit", "48");

        const mediaRes = await readFn(`/api/lock/media?${mediaQs}`);
        if (!ctx.current()) return;

        const rawList = Array.isArray(mediaRes?.items)
          ? mediaRes.items
          : (Array.isArray(mediaRes?.media) ? mediaRes.media : []);
        const fallbackDevName = dev?.name || "智能门锁";
        state.mediaItems = rawList
          .map((item) => normalizeMediaItem(item, fallbackDevName))
          .filter(Boolean);
        const totalNum = Number(mediaRes?.total);
        state.mediaTotal = Number.isFinite(totalNum) ? totalNum : state.mediaItems.length;

        const hasInlineSettings =
          mediaRes &&
          typeof mediaRes === "object" &&
          (mediaRes.settings || Object.hasOwn(mediaRes, "rotation") || Object.hasOwn(mediaRes, "retention_days"));
        const settingsObj = hasInlineSettings
          ? (mediaRes.settings || mediaRes)
          : (await readFn("/api/lock/media/settings").catch(() => null));
        if (!ctx.current()) return;
        if (settingsObj) {
          const parsed = parseMediaSettings(settingsObj.settings || settingsObj);
          state.mediaSettings = { rotation: parsed.rotation, retention: parsed.retention };
          state.mediaSettingsKeys = { rotationKey: parsed.rotationKey, retentionKey: parsed.retentionKey };
        }
        state.visitorsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.visitorsError = err?.message || "加载访客相册失败";
      } finally {
        if (ctx.current()) state.visitorsLoading = false;
      }
    }

    async function loadMembersTabData(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
        state.users = [];
        state.membersData = null;
        state.tempPasswords = [];
        state.tempPasswordsSupported = false;
        state.tempPasswordsReason = "";
        return;
      }
      if (!background) {
        state.usersLoading = true;
        state.tempPasswordsLoading = true;
        state.usersError = "";
        state.tempPasswordsError = "";
        render();
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      const [usersOut, membersOut, passcodesOut] = await Promise.allSettled([
        readFn(`/api/lock/devices/${did}/users`),
        readFn(`/api/lock/devices/${did}/members`),
        readFn(`/api/lock/devices/${did}/temp-passwords`),
      ]);
      if (!ctx.current()) return;

      if (usersOut.status === "fulfilled" && usersOut.value) {
        state.users = usersOut.value.items || [];
        state.usersError = "";
      } else if (usersOut.status === "rejected" && !background) {
        state.usersError = usersOut.reason?.message || "加载家庭成员槽位失败";
      }

      if (membersOut.status === "fulfilled" && membersOut.value && typeof membersOut.value === "object") {
        state.membersData = membersOut.value;
      }

      if (passcodesOut.status === "fulfilled" && passcodesOut.value) {
        const pr = passcodesOut.value;
        state.tempPasswordsSupported = Boolean(pr.supported);
        state.tempPasswordsReason = String(pr.unsupported_reason || "");
        state.tempPasswords = Array.isArray(pr.items) ? pr.items : [];
        state.tempPasswordsError = "";
      } else if (passcodesOut.status === "rejected" && !background) {
        state.tempPasswordsError = passcodesOut.reason?.message || "加载临时密码失败";
      }

      state.usersLoading = false;
      state.tempPasswordsLoading = false;
    }

    async function loadSettingsTabData(background = false, signal = null) {
      const dev = currentDevice();
      if (!background) {
        state.policyLoading = true;
        state.settingsLoading = Boolean(dev);
        state.alertsLoading = canSystem;
        state.wsLoading = true;
        state.policyError = "";
        state.settingsError = "";
        state.alertsError = "";
        state.wsError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      const did = dev ? encodeURIComponent(dev.device_id) : "";

      const [policyOut, grantsOut, settingsOut, ringtonesOut, alertsOut, wsOut] = await Promise.allSettled([
        readFn("/api/lock/policy"),
        canManage ? readFn("/api/lock/grants") : Promise.resolve(null),
        dev ? readFn(`/api/lock/devices/${did}/settings`) : Promise.resolve(null),
        dev ? readFn(`/api/lock/devices/${did}/ringtones`) : Promise.resolve(null),
        canSystem ? readFn("/api/alerts/config") : Promise.resolve(null),
        readFn("/api/lock/health/ws?limit=20"),
      ]);
      if (!ctx.current()) return;

      if (policyOut.status === "fulfilled" && policyOut.value) {
        const pol = normalizePolicy(policyOut.value);
        state.policy = pol;
        if (!state.policySaving) state.policyDraft = { ...pol };
        state.policyError = "";
      } else if (policyOut.status === "rejected" && !background) {
        state.policyError = policyOut.reason?.message || "加载远程开锁设置失败";
      }

      if (canManage && grantsOut.status === "fulfilled" && grantsOut.value) {
        const gRes = grantsOut.value;
        const rawGrants = Array.isArray(gRes.items)
          ? gRes.items
          : (Array.isArray(gRes.grants) ? gRes.grants : (Array.isArray(gRes.users) ? gRes.users : []));
        state.grants = rawGrants.map(normalizeGrantRow).filter(Boolean);
      }

      if (dev) {
        if (settingsOut.status === "fulfilled" && settingsOut.value) {
          state.deviceSettings = Array.isArray(settingsOut.value.items) ? settingsOut.value.items : [];
          state.settingsError = "";
        } else if (settingsOut.status === "rejected" && !background) {
          state.settingsError = settingsOut.reason?.message || "加载门锁硬件参数失败";
        }
        if (ringtonesOut.status === "fulfilled" && ringtonesOut.value) {
          const rItems = Array.isArray(ringtonesOut.value.items) ? ringtonesOut.value.items : [];
          state.ringtones = rItems;
          state.ringtonesCount = Number.isFinite(Number(ringtonesOut.value.count)) ? Number(ringtonesOut.value.count) : rItems.length;
        }
      } else {
        state.deviceSettings = [];
        state.ringtones = [];
        state.ringtonesCount = 0;
      }

      if (canSystem) {
        if (alertsOut.status === "fulfilled" && alertsOut.value) {
          const cfg = alertsOut.value;
          state.alertsConfig = cfg;
          if (!state.alertsSaving) {
            state.alertsConfigDraft = {
              upload_visitor_photo_to_feishu: Boolean(cfg.upload_visitor_photo_to_feishu),
              lock_notify_categories: { ...(cfg.lock_notify_categories || {}) },
            };
          }
          state.alertsError = "";
        } else if (alertsOut.status === "rejected" && !background) {
          state.alertsError = alertsOut.reason?.message || "加载通知与飞书配置失败";
        }
      }

      if (wsOut.status === "fulfilled" && wsOut.value) {
        state.wsHealth = wsOut.value;
        state.wsError = "";
      } else if (wsOut.status === "rejected" && !background) {
        state.wsError = wsOut.reason?.message || "加载连接日志失败";
      }

      state.policyLoading = false;
      state.settingsLoading = false;
      state.alertsLoading = false;
      state.wsLoading = false;
    }

    async function loadAuditData(background = false, signal = null) {
      if (!background) {
        state.auditLoading = true;
        state.auditError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      try {
        let res;
        if (state.auditOutcomeFilter === "failed") {
          const qs = new URLSearchParams({ limit: "200", offset: "0" });
          res = await readFn(`/api/lock/audit?${qs}`);
          if (!ctx.current()) return;
          const rawItems = Array.isArray(res?.items) ? res.items : (Array.isArray(res?.records) ? res.records : []);
          const filtered = rawItems.filter((r) => !isAuditSuccess(r));
          state.auditTotal = filtered.length;
          state.auditHasMore = state.auditOffset + AUDIT_PAGE_SIZE < filtered.length;
          state.auditItems = filtered.slice(state.auditOffset, state.auditOffset + AUDIT_PAGE_SIZE);
        } else {
          const qs = new URLSearchParams({
            limit: String(AUDIT_PAGE_SIZE),
            offset: String(state.auditOffset),
          });
          if (state.auditOutcomeFilter === "success") qs.set("outcome", "success");
          res = await readFn(`/api/lock/audit?${qs}`);
          if (!ctx.current()) return;
          const rawItems = Array.isArray(res?.items) ? res.items : (Array.isArray(res?.records) ? res.records : []);
          const items = state.auditOutcomeFilter === "success" ? rawItems.filter(isAuditSuccess) : rawItems;
          state.auditItems = items;
          const totalNum = Number(res?.total);
          state.auditTotal = Number.isFinite(totalNum) ? totalNum : items.length;
          state.auditHasMore =
            typeof res?.has_more === "boolean"
              ? res.has_more
              : (Number.isFinite(totalNum) ? state.auditOffset + items.length < totalNum : items.length >= AUDIT_PAGE_SIZE);
        }
        state.auditError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.auditError = err?.message || "加载操作记录失败";
      } finally {
        if (ctx.current()) state.auditLoading = false;
      }
    }

    async function loadActiveTab(background = false, signal = null) {
      const seq = ++renderSeq;
      if (state.tab === "overview") {
        await loadOverviewData(background, signal);
      } else if (state.tab === "visitors") {
        await loadVisitorsData(background, signal);
      } else if (state.tab === "members") {
        await loadMembersTabData(background, signal);
      } else if (state.tab === "settings") {
        await loadSettingsTabData(background, signal);
      } else if (state.tab === "audit") {
        await loadAuditData(background, signal);
      }
      if (!ctx.current() || seq !== renderSeq || signal?.aborted) return;
      render();
    }

    async function reloadAll(background = false, signal = null) {
      const ok = await loadBase(background, signal);
      if (!ctx.current() || signal?.aborted) return;
      if (!ok) {
        if (!background) render();
        return;
      }
      await loadActiveTab(background, signal);
    }

    function renderActiveCallBanner() {
      const call = getActiveCall();
      if (!call) return "";
      const rem = computeCallRemaining(call);
      const remHtml = rem !== null
        ? ` · 剩余 <span data-lock-call-remaining>${esc(String(rem))}</span>s`
        : "";
      const devName = call.device_name || currentDevice()?.name || "智能门锁";
      const started = fmtTime(call.created_at || call.started_at || call.triggered_at);
      const metaText = started && started !== "—" ? `${devName} · 呼叫时间 ${started}` : devName;
      return `<section class="lock-call-banner" role="alert" aria-live="polite">
        <div class="lock-call-info">
          <span class="lock-call-dot" aria-hidden="true"></span>
          <span class="lock-call-title">正在进行访客门铃呼叫${remHtml}</span>
          <span class="lock-call-meta">${esc(metaText)}</span>
        </div>
        <div class="lock-call-actions">
          <button type="button" class="pc-btn primary" data-lock-act="show-call">查看呼叫浮窗</button>
          <button type="button" class="pc-btn" data-lock-act="dismiss-call"${state.callDismissing ? " disabled" : ""}>${state.callDismissing ? "处理中…" : "忽略"}</button>
        </div>
      </section>`;
    }

    function renderTopBar() {
      const status = state.status;
      const devices = status?.devices || [];
      const dev = currentDevice();
      const [statusLabel, statusTone] = topStatusBadgeMeta(status, state.policy);
      const statusBadge = badge(statusLabel, statusTone);
      const deviceControl =
        devices.length > 1
          ? `<label class="lock-device-pill"><span>当前门锁</span><select data-lock-device aria-label="选择智能门锁">
              ${devices.map((d) => `<option value="${esc(d.device_id)}"${d.device_id === dev?.device_id ? " selected" : ""}>${esc(d.name || d.device_id)}</option>`).join("")}
            </select>${statusBadge}</label>`
          : dev
            ? `<span class="lock-device-pill"><strong>${esc(dev.name || "智能门锁")}</strong>${statusBadge}</span>`
            : `<span class="lock-device-pill">${statusBadge}</span>`;
      const canLive = Boolean(status?.authorized && dev && supportsPeepholeSnapshot(dev));
      const canSnap = Boolean(canManage && canLive);

      return `<section class="pc-box">
        <div class="lock-head-bar">
          <div class="pc-tabs lock-tabs" role="tablist" aria-label="智能门锁功能视图">
            ${TABS.map(([k, label]) =>
              `<button type="button" role="tab" aria-pressed="${state.tab === k ? "true" : "false"}" data-lock-tab="${esc(k)}">${esc(label)}</button>`
            ).join("")}
          </div>
          <span class="pc-push"></span>
          ${deviceControl}
          ${canLive ? `<button type="button" class="pc-btn primary" data-lock-act="open-live">实时猫眼 / 对讲</button>` : ""}
          ${canSnap ? `<button type="button" class="pc-btn" data-lock-act="active-snapshot"${state.snapshotting ? " disabled" : ""}>${state.snapshotting ? "抓拍中…" : "主动猫眼抓拍"}</button>` : ""}
          ${canManage && status?.authorized ? `<button type="button" class="pc-btn" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "手动同步"}</button>` : ""}
          <button type="button" class="pc-btn" data-lock-act="reload">刷新</button>
        </div>
      </section>`;
    }

    function renderUnboundPrompt() {
      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>尚未绑定智能门锁账号</h2>
          ${badge("未绑定", "gray")}
        </div>
        <p class="pc-muted">请先前往「门锁与通知设置」绑定优智云家账号（推荐使用家庭共享子账号）。绑定成功后即可查看门锁状态、开锁记录、访客相册与门铃呼叫。</p>
        <div>
          <button type="button" class="pc-btn primary" data-lock-tab="settings">前往绑定账号</button>
        </div>
      </section>`;
    }

    function resolveEventMedia(ev, mediaByEventId, mediaById) {
      if (ev?.media_id && mediaById.has(String(ev.media_id))) {
        return mediaById.get(String(ev.media_id));
      }
      if (ev?.id != null && mediaByEventId.has(String(ev.id))) {
        return mediaByEventId.get(String(ev.id));
      }
      const directMid = String(ev?.media_id || "").trim();
      const directUrl = safeMediaUrl(ev?.media_url || ev?.snapshot_url || (directMid ? `/api/lock/media/${encodeURIComponent(directMid)}` : ""));
      const directThumb = safeMediaUrl(ev?.thumb_url || (directMid ? `/api/lock/media/${encodeURIComponent(directMid)}?thumb=1` : "") || directUrl);
      if (directMid && directThumb) {
        return normalizeMediaItem(
          {
            media_id: directMid,
            url: directUrl || directThumb,
            thumb_url: directThumb,
            event_id: ev.id,
            event_type: ev.normalized_type,
            captured_at: ev.event_created_at || ev.platform_received_at,
            actor_name: ev.user_display_name || "",
          },
          currentDevice()?.name || "智能门锁"
        );
      }
      return null;
    }

    function renderOverviewTab() {
      const status = state.status;
      const dev = state.deviceDetail || currentDevice();
      if (!status?.authorized && !dev) return renderUnboundPrompt();
      if (!dev) {
        return `<section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>未发现门锁设备</h2>
            ${canManage ? `<button type="button" class="pc-btn primary" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "立即同步"}</button>` : ""}
          </div>
          <p class="pc-muted">当前账号下暂未同步到门锁设备，请确认在优智云家 App 中已共享门锁权限后点击「立即同步」。</p>
        </section>`;
      }

      const [lockLabel, lockTone] = LOCK_STATE_MAP[dev.lock_state] || LOCK_STATE_MAP.unknown;
      const [connLabel] = CONNECTION_MAP[dev.connection_state] || CONNECTION_MAP.unknown;
      const [doorLabel] = DOOR_STATE_MAP[dev.door_state] || DOOR_STATE_MAP.unknown;
      const batt = batteryDisplay(dev);
      const peepBatt = peepholeBatteryDisplay(dev);
      const wifiInfo = wifiRssiDisplay(dev);
      const [wsLabel] = wsDisplay(status?.ws, status?.authorized);
      const alerts = status?.alerts || [];

      const battSub = peepBatt ? `猫眼电量 ${peepBatt.text}` : batt.sub;
      const lockSub = dev.door_state && dev.door_state !== "unknown"
        ? `连接：${connLabel} · 门磁：${doorLabel}`
        : `连接状态：${connLabel}`;

      const alertBox = alerts.length
        ? `<section class="pc-box pc-stack">
            <div class="pc-toolbar">
              <h2>当前提醒</h2>
              ${badge(`${alerts.length} 条`, "amber")}
            </div>
            <div class="lock-alert-list">
              ${alerts.map((a) => {
                const sevTone = a.severity === "error" ? "red" : (a.severity === "warning" ? "amber" : "blue");
                return `<div class="lock-alert-item">
                  <span>${badge(a.severity === "error" ? "告警" : (a.severity === "warning" ? "提醒" : "通知"), sevTone)} <strong>${esc(a.title)}</strong></span>
                  <span class="pc-muted">${esc(a.detail || "")}</span>
                </div>`;
              }).join("")}
            </div>
          </section>`
        : "";

      const syncErrBox = status?.last_sync_error
        ? `<div class="lock-notice lock-notice-warn"><span>最近一次同步异常：${esc(status.last_sync_error)}</span></div>`
        : "";

      const mediaByEventId = new Map();
      const mediaById = new Map();
      for (const m of state.mediaItems) {
        if (m.mediaId) mediaById.set(m.mediaId, m);
        if (m.eventId && !mediaByEventId.has(m.eventId)) mediaByEventId.set(m.eventId, m);
      }

      const pageNum = Math.floor(state.eventsOffset / PAGE_SIZE) + 1;
      const eventsBody = state.eventsLoading
        ? `<div class="pc-empty">正在读取门锁事件记录…</div>`
        : state.eventsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.eventsError)}</span></div>`
          : state.events.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>发生时间</th>
                      <th>事件类型</th>
                      <th>开锁方式</th>
                      <th>方向</th>
                      <th>家庭成员</th>
                      <th>抓拍</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.events.map((ev) => {
                      const [typeLabel, typeTone] = eventTypeMeta(ev.normalized_type);
                      const memberText = ev.user_display_name || (ev.user_slot_id ? `槽位 #${ev.user_slot_id}` : "—");
                      const linked = resolveEventMedia(ev, mediaByEventId, mediaById);
                      const mediaCell = linked
                        ? `<button type="button" class="lock-event-thumb-btn" data-lock-media-id="${esc(linked.mediaId)}" title="点击查看抓拍原图">
                            <img class="lock-event-thumb" src="${esc(linked.thumbUrl || linked.url)}" alt="${esc(linked.eventTitle)}" loading="lazy">
                          </button>`
                        : (ev.has_image || ev.has_media ? badge("含抓拍", "blue") : `<span class="pc-muted">—</span>`);
                      return `<tr>
                        <td>${esc(fmtTime(ev.event_created_at || ev.platform_received_at))}</td>
                        <td>${badge(typeLabel, typeTone)}${ev.is_backfill ? ` ${badge("历史", "gray")}` : ""}</td>
                        <td>${esc(authMethodLabel(ev.auth_method))}</td>
                        <td>${esc(directionLabel(ev.direction))}</td>
                        <td class="lock-wrap-cell">${esc(memberText)}</td>
                        <td>${mediaCell}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>
              <div class="pc-pages">
                <span class="pc-muted">第 ${esc(String(pageNum))} 页 · 当前显示 ${esc(String(state.events.length))} 条</span>
                <button type="button" class="pc-btn" data-lock-page="prev"${state.eventsOffset <= 0 ? " disabled" : ""}>上一页</button>
                <button type="button" class="pc-btn" data-lock-page="next"${!state.eventsHasMore ? " disabled" : ""}>下一页</button>
              </div>`
            : `<div class="pc-empty">当前筛选条件下暂无事件记录</div>`;

      return `
        <section class="pc-box pc-stack">
          <div class="pc-facts">
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">锁具状态</span>
              <div class="lock-kpi-value">${badge(lockLabel, lockTone)}</div>
              <span class="lock-kpi-sub">${esc(lockSub)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">电池电量</span>
              <div class="lock-kpi-value">${badge(batt.text, batt.tone)}</div>
              <span class="lock-kpi-sub">${esc(battSub)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">Wi-Fi 信号</span>
              <div class="lock-kpi-value">${wifiInfo ? badge(wifiInfo.text, wifiInfo.tone) : badge("未上报", "gray")}</div>
              <span class="lock-kpi-sub">${wifiInfo ? `无线链路：${esc(wifiInfo.label)}` : `实时推送：${esc(wsLabel)}`}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">固件版本</span>
              <div class="lock-kpi-value">${esc(dev.firmware_version || "未上报")}</div>
              <span class="lock-kpi-sub">型号：${esc(dev.model || dev.product_id || "智能门锁")}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">今日事件数</span>
              <div class="lock-kpi-value">${esc(String(state.todayEventsCount))} 条</div>
              <span class="lock-kpi-sub">最近同步：${esc(fmtTime(status?.last_sync_at || dev.updated_at))}</span>
            </div>
          </div>
          ${syncErrBox}
        </section>
        ${alertBox}
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>门锁事件记录</h2>
            <span class="pc-muted">点击缩略图可直接预览抓拍原图</span>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-tab="visitors">进入访客相册</button>
          </div>
          <div class="pc-toolbar">
            <label class="pc-field">
              <span>事件类型</span>
              <select data-lock-filter="type" aria-label="按事件类型筛选">
                ${EVENT_FILTERS.map(([val, label]) =>
                  `<option value="${esc(val)}"${state.eventsFilterType === val ? " selected" : ""}>${esc(label)}</option>`
                ).join("")}
              </select>
            </label>
            <label class="lock-check">
              <input type="checkbox" data-lock-filter="backfill"${state.eventsIncludeBackfill ? " checked" : ""}>
              <span>包含历史补发</span>
            </label>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reset-events">重置筛选</button>
            <button type="button" class="pc-btn" data-lock-act="reload-events">刷新</button>
          </div>
          ${eventsBody}
        </section>
      `;
    }

    function renderVisitorsTab() {
      const dev = currentDevice();
      if (!state.status?.authorized && !dev && !state.mediaItems.length) {
        return renderUnboundPrompt();
      }

      const retentionValues = state.mediaSettings.retention === 14
        ? [0, 7, 14, 15, 30]
        : RETENTION_OPTIONS;

      const filterBar = `<div class="lock-media-filters">
        <label class="pc-field">
          <span>事件类型</span>
          <select data-lock-media-filter="event_type" aria-label="按访客事件类型筛选">
            ${VISITOR_MEDIA_FILTERS.map(([val, label]) =>
              `<option value="${esc(val)}"${state.mediaFilterType === val ? " selected" : ""}>${esc(label)}</option>`
            ).join("")}
          </select>
        </label>
        <label class="pc-field">
          <span>开始日期</span>
          <input type="date" data-lock-media-filter="date_from" value="${esc(state.mediaDateFrom)}" aria-label="开始日期">
        </label>
        <label class="pc-field">
          <span>结束日期</span>
          <input type="date" data-lock-media-filter="date_to" value="${esc(state.mediaDateTo)}" aria-label="结束日期">
        </label>
        <button type="button" class="pc-btn primary" data-lock-act="apply-media-filters"${state.visitorsLoading ? " disabled" : ""}>筛选</button>
        <button type="button" class="pc-btn" data-lock-act="reset-media-filters"${state.visitorsLoading ? " disabled" : ""}>重置</button>
        <span class="pc-push"></span>
        <div class="pc-tabs lock-media-view-toggle" role="group" aria-label="抓拍视图模式">
          <button type="button" aria-pressed="${state.mediaViewMode === "grid" ? "true" : "false"}" data-lock-media-view="grid">缩略图模式</button>
          <button type="button" aria-pressed="${state.mediaViewMode === "list" ? "true" : "false"}" data-lock-media-view="list">列表模式</button>
        </div>
      </div>`;

      const settingsBar = canManage
        ? `<div class="lock-media-toolbar">
            <label class="lock-media-control">
              <span>猫眼画面方向</span>
              <select data-lock-media-setting="rotation" aria-label="猫眼画面方向"${state.mediaSettingsSaving ? " disabled" : ""}>
                ${ROTATION_OPTIONS.map((deg) =>
                  `<option value="${esc(String(deg))}"${state.mediaSettings.rotation === deg ? " selected" : ""}>${esc(String(deg))}°</option>`
                ).join("")}
              </select>
            </label>
            <label class="lock-media-control">
              <span>本地抓拍保留周期</span>
              <select data-lock-media-setting="retention" aria-label="本地抓拍保留周期"${state.mediaSettingsSaving ? " disabled" : ""}>
                ${retentionValues.map((days) =>
                  `<option value="${esc(String(days))}"${state.mediaSettings.retention === days ? " selected" : ""}>${esc(RETENTION_LABELS[days] || `${days} 天`)}</option>`
                ).join("")}
              </select>
            </label>
            <button type="button" class="pc-btn primary" data-lock-act="save-media-settings"${state.mediaSettingsSaving ? " disabled" : ""}>${state.mediaSettingsSaving ? "保存中…" : "保存设置"}</button>
          </div>`
        : "";

      const renderMediaGrid = () => `<div class="lock-media-grid">
        ${state.mediaItems.map((item) => {
          const thumbSrc = item.thumbUrl || item.url;
          const thumbHtml = thumbSrc
            ? `<img src="${esc(thumbSrc)}" alt="${esc(item.eventTitle)}" loading="lazy">`
            : `<div class="lock-media-thumb-empty">抓拍预览不可用</div>`;
          const sizeText = formatBytes(item.sizeBytes);
          const dimText = formatDimensions(item.width, item.height, item.dimensions);
          const specText = sizeText !== "—" && dimText !== "—"
            ? `${sizeText} · ${dimText}`
            : (sizeText !== "—" ? sizeText : dimText);
          const showFetchBadge = item.fetchStatus && item.fetchStatus.toLowerCase() !== "ready";
          return `<button type="button" class="lock-media-card" data-lock-media-id="${esc(item.mediaId)}">
            <div class="lock-media-thumb">${thumbHtml}</div>
            <div class="lock-media-body">
              <div class="lock-media-top">
                <span class="lock-media-title">${esc(item.eventTitle)}</span>
                ${badge(item.sourceLabel, item.sourceTone)}
              </div>
              <span class="lock-media-time">${esc(fmtTime(item.capturedAt))}</span>
              ${(item.actorName || showFetchBadge)
                ? `<div class="lock-media-actor">
                    <span>${item.actorName ? esc(item.actorName) : ""}</span>
                    ${showFetchBadge ? badge(item.fetchStatusLabel, item.fetchStatusTone) : ""}
                  </div>`
                : ""}
              <div class="lock-media-meta">
                <span>${esc(specText)}</span>
                <span>查看原图</span>
              </div>
            </div>
          </button>`;
        }).join("")}
      </div>`;

      const renderMediaList = () => `<div class="pc-scroll lock-table-wrap">
        <table class="pc-table">
          <thead>
            <tr>
              <th>缩略图</th>
              <th>发生时间</th>
              <th>事件标题</th>
              <th>来源</th>
              <th>成员 / 访客</th>
              <th>状态</th>
              <th>规格</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            ${state.mediaItems.map((item) => {
              const thumbSrc = item.thumbUrl || item.url;
              const thumbCell = thumbSrc
                ? `<img class="lock-media-list-thumb" src="${esc(thumbSrc)}" alt="${esc(item.eventTitle)}" loading="lazy">`
                : `<span class="lock-media-list-thumb-empty">无图</span>`;
              const sizeText = formatBytes(item.sizeBytes);
              const dimText = formatDimensions(item.width, item.height, item.dimensions);
              const specText = sizeText !== "—" && dimText !== "—"
                ? `${sizeText} · ${dimText}`
                : (sizeText !== "—" ? sizeText : dimText);
              return `<tr>
                <td>${thumbCell}</td>
                <td>${esc(fmtTime(item.capturedAt))}</td>
                <td class="lock-wrap-cell"><strong>${esc(item.eventTitle)}</strong></td>
                <td>${badge(item.sourceLabel, item.sourceTone)}</td>
                <td>${esc(item.actorName || "—")}</td>
                <td>${badge(item.fetchStatusLabel, item.fetchStatusTone)}</td>
                <td>${esc(specText)}</td>
                <td><button type="button" class="pc-btn" data-lock-media-id="${esc(item.mediaId)}">查看原图</button></td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>`;

      const mediaBody = state.visitorsLoading
        ? `<div class="pc-empty">正在读取访客相册…</div>`
        : state.visitorsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.visitorsError)}</span></div>`
          : state.mediaItems.length
            ? (state.mediaViewMode === "list" ? renderMediaList() : renderMediaGrid())
            : `<div class="pc-empty">暂无访客抓拍。按门铃、门口徘徊或主动抓拍时，静态抓拍将自动保存在这里。</div>`;

      const countBadgeText = state.mediaTotal > state.mediaItems.length
        ? `${state.mediaItems.length} / ${state.mediaTotal} 张`
        : `${state.mediaItems.length} 张`;
      const canLive = Boolean(state.status?.authorized && dev && supportsPeepholeSnapshot(dev));
      const canSnap = Boolean(canManage && canLive);

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>访客相册</h2>
          ${badge(countBadgeText, state.mediaItems.length ? "blue" : "gray")}
          <span class="pc-muted">静态抓拍记录 · 点击「实时猫眼 / 对讲」可实时查看门口画面并通话</span>
          <span class="pc-push"></span>
          ${canLive ? `<button type="button" class="pc-btn primary" data-lock-act="open-live">实时猫眼 / 对讲</button>` : ""}
          ${canSnap ? `<button type="button" class="pc-btn" data-lock-act="active-snapshot"${state.snapshotting ? " disabled" : ""}>${state.snapshotting ? "抓拍中…" : "主动猫眼抓拍"}</button>` : ""}
          <button type="button" class="pc-btn" data-lock-act="reload-visitors">刷新</button>
        </div>
        ${filterBar}
        ${settingsBar}
        ${mediaBody}
      </section>`;
    }

    function openMediaDrawer(mediaId) {
      let idx = state.mediaItems.findIndex((m) => m.mediaId === mediaId);
      let item = idx >= 0 ? state.mediaItems[idx] : null;
      if (!item) {
        const matchedEv = state.events.find((e) => String(e.media_id || "") === mediaId);
        if (matchedEv) {
          item = resolveEventMedia(matchedEv, new Map(), new Map());
        }
      }
      if (!item) return;

      const total = state.mediaItems.length;
      const prevItem = idx > 0 ? state.mediaItems[idx - 1] : null;
      const nextItem = idx >= 0 && idx < total - 1 ? state.mediaItems[idx + 1] : null;
      const safeStamp = fmtTime(item.capturedAt).replace(/[^\d]/g, "").slice(0, 14) || item.mediaId;
      const downloadName = `lock-snapshot-${safeStamp}.jpg`;

      const html = `<div class="lock-drawer">
        <div class="lock-notice lock-notice-info">
          <span>${badge(item.sourceLabel, item.sourceTone)} <strong>${esc(item.eventTitle)}</strong></span>
          <span class="pc-muted">抓拍时间：${esc(fmtTime(item.capturedAt))}</span>
        </div>
        <div class="lock-drawer-frame">
          ${item.url ? `<img src="${esc(item.url)}" alt="${esc(item.eventTitle)}">` : `<span class="pc-muted">原图暂不可用</span>`}
        </div>
        <dl class="lock-meta-grid">
          <div><dt>抓拍时间</dt><dd>${esc(fmtTime(item.capturedAt))}</dd></div>
          <div><dt>抓拍来源</dt><dd>${badge(item.sourceLabel, item.sourceTone)}</dd></div>
          <div><dt>关联事件</dt><dd>${esc(item.eventTitle)}</dd></div>
          <div><dt>成员 / 访客</dt><dd>${esc(item.actorName || "—")}</dd></div>
          <div><dt>画面尺寸</dt><dd>${esc(formatDimensions(item.width, item.height, item.dimensions))}</dd></div>
          <div><dt>文件大小</dt><dd>${esc(formatBytes(item.sizeBytes))}</dd></div>
        </dl>
        <div class="lock-drawer-actions">
          ${idx >= 0 && total > 1 ? `<button type="button" class="pc-btn" data-lock-drawer-nav="${esc(prevItem ? prevItem.mediaId : "")}"${prevItem ? "" : " disabled"}>上一张</button>` : ""}
          ${idx >= 0 && total > 1 ? `<button type="button" class="pc-btn" data-lock-drawer-nav="${esc(nextItem ? nextItem.mediaId : "")}"${nextItem ? "" : " disabled"}>下一张</button>` : ""}
          <span class="pc-push"></span>
          ${item.downloadUrl ? `<a class="pc-btn primary" href="${esc(item.downloadUrl)}" download="${esc(downloadName)}">下载原图</a>` : ""}
          ${canManage ? `<button type="button" class="pc-btn danger" data-lock-drawer-delete="${esc(item.mediaId)}">删除抓拍</button>` : ""}
        </div>
      </div>`;

      const box = panel(`抓拍详情 · ${item.eventTitle}`, html, { drawer: true });
      on(box, "click", async (ev) => {
        const navBtn = ev.target.closest("[data-lock-drawer-nav]");
        if (navBtn && !navBtn.disabled && navBtn.dataset.lockDrawerNav) {
          openMediaDrawer(navBtn.dataset.lockDrawerNav);
          return;
        }
        const delBtn = ev.target.closest("[data-lock-drawer-delete]");
        if (delBtn && !delBtn.disabled) {
          const targetId = delBtn.dataset.lockDrawerDelete;
          if (!canManage || !targetId) return;
          const ok = await confirm("确认永久删除这张本地抓拍图片？删除后无法恢复。");
          if (!ok || !ctx.current()) return;
          delBtn.disabled = true;
          try {
            await send(`/api/lock/media/${encodeURIComponent(targetId)}`, null, "DELETE");
            if (!ctx.current()) return;
            state.mediaItems = state.mediaItems.filter((m) => m.mediaId !== targetId);
            close();
            toast("已删除抓拍图片");
            render();
          } catch (err) {
            if (ctx.current()) {
              delBtn.disabled = false;
              toast(err?.message || "删除抓拍失败", true);
            }
          }
        }
      });
    }

    function renderMembersTab() {
      const dev = currentDevice();
      if (!state.status?.authorized && !dev) return renderUnboundPrompt();
      if (!dev) {
        return `<section class="pc-box"><div class="pc-empty">当前暂无可用门锁设备</div></section>`;
      }

      const mData = state.membersData || {};
      const federalUsers = Array.isArray(mData.federal_users) ? mData.federal_users : [];
      const groupMemberships = Array.isArray(mData.group_memberships) ? mData.group_memberships : [];

      const addMemberBar = canManage
        ? `<div class="lock-inline-edit" style="max-width:420px;">
            <input type="text" maxlength="16" placeholder="输入新家庭成员名称（如：爷爷、阿姨）" data-lock-new-member-input aria-label="新增家庭成员名称">
            <button type="button" class="pc-btn primary" data-lock-create-member${state.creatingMember ? " disabled" : ""}>${state.creatingMember ? "新增中…" : "新增家庭成员"}</button>
          </div>`
        : "";

      const federalHtml = `<div class="pc-stack">
        ${addMemberBar}
        ${federalUsers.length
          ? `<div class="lock-member-cards">
              ${federalUsers.map((fu) => {
                const fid = String(fu.federal_user_id || "");
                const creds = Array.isArray(fu.credentials) ? fu.credentials : [];
                const displayAlias = String(fu.alias || "").trim() || fid || "家庭成员";
                const isEditing = state.editingMemberId === fid;
                const isBusy = state.busyMemberId === fid;
                return `<article class="lock-member-card">
                  <div class="lock-member-card-head">
                    <strong>${esc(displayAlias)}</strong>
                    ${badge(`${creds.length} 项凭证`, "blue")}
                  </div>
                  ${isEditing && canManage
                    ? `<div class="lock-inline-edit">
                        <input type="text" maxlength="16" value="${esc(displayAlias)}" data-lock-rename-member-input="${esc(fid)}" aria-label="修改成员名称">
                        <button type="button" class="pc-btn primary" data-lock-save-member-name="${esc(fid)}"${isBusy ? " disabled" : ""}>${isBusy ? "保存中…" : "确定"}</button>
                        <button type="button" class="pc-btn" data-lock-cancel-member-name>取消</button>
                      </div>`
                    : canManage
                      ? `<div class="pc-toolbar" style="gap:6px;padding:0;">
                          <button type="button" class="pc-btn" data-lock-edit-member="${esc(fid)}"${isBusy ? " disabled" : ""}>改名</button>
                          <button type="button" class="pc-btn danger" data-lock-delete-member="${esc(fid)}" data-member-alias="${esc(displayAlias)}"${isBusy ? " disabled" : ""}>删除</button>
                        </div>`
                      : ""}
                  <div class="lock-cred-chips">
                    ${creds.length
                      ? creds.map((c) => badge(`${authMethodLabel(c.auth_method)} #${c.user_slot_id}`, "gray")).join("")
                      : `<span class="pc-muted">暂无关联凭证</span>`}
                  </div>
                </article>`;
              }).join("")}
            </div>`
          : `<div class="pc-empty">暂无云端家庭成员分组</div>`}
      </div>`;

      const slotsBody = state.usersLoading
        ? `<div class="pc-empty">正在读取门锁凭证槽位…</div>`
        : state.usersError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.usersError)}</span></div>`
          : state.users.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>开锁方式</th>
                      <th>槽位</th>
                      <th>云端别名</th>
                      <th>归属家庭成员</th>
                      <th>本地家庭成员备注</th>
                      <th>更新时间</th>
                      ${canManage ? "<th>同步</th>" : ""}
                    </tr>
                  </thead>
                  <tbody>
                    ${state.users.map((u) => {
                      const key = `${u.auth_method}:${u.user_slot_id}`;
                      const saving = state.savingUserKey === key;
                      const syncingAlias = state.syncingAliasKey === key;
                      const linking = state.linkingUserKey === key;
                      const curFid = String(u.federal_user_id || "").trim();
                      const memberCell = canManage
                        ? `<select class="pc-input" data-lock-link-member="1" data-auth-method="${esc(u.auth_method)}" data-slot-id="${esc(u.user_slot_id)}"${linking ? " disabled" : ""} aria-label="归属家庭成员">
                            <option value=""${!curFid ? " selected" : ""}>未归属</option>
                            ${federalUsers.map((fu) => {
                              const fid = String(fu.federal_user_id || "");
                              const fname = String(fu.alias || "").trim() || fid;
                              return `<option value="${esc(fid)}"${curFid === fid ? " selected" : ""}>${esc(fname)}</option>`;
                            }).join("")}
                          </select>`
                        : esc((federalUsers.find((fu) => String(fu.federal_user_id) === curFid)?.alias) || "未归属");
                      const editCell = canManage
                        ? `<div class="lock-inline-edit">
                            <input type="text" maxlength="40" value="${esc(u.local_nickname || "")}" placeholder="如：爸爸、妈妈、阿姨" data-lock-nick-input="${esc(key)}" aria-label="本地家庭成员备注">
                            <button type="button" class="pc-btn primary" data-lock-save-user="${esc(key)}" data-auth-method="${esc(u.auth_method)}" data-slot-id="${esc(u.user_slot_id)}"${saving ? " disabled" : ""}>${saving ? "保存中…" : "保存"}</button>
                          </div>`
                        : esc(u.local_nickname || "未设置");
                      const syncCell = canManage
                        ? `<td><button type="button" class="pc-btn" data-lock-sync-alias="${esc(key)}" data-auth-method="${esc(u.auth_method)}" data-slot-id="${esc(u.user_slot_id)}"${syncingAlias ? " disabled" : ""}>${syncingAlias ? "同步中…" : "同步别名到云端"}</button></td>`
                        : "";
                      return `<tr>
                        <td>${esc(authMethodLabel(u.auth_method))}</td>
                        <td class="lock-mono">#${esc(u.user_slot_id)}</td>
                        <td class="lock-wrap-cell">${esc(u.vendor_alias || "—")}</td>
                        <td>${memberCell}</td>
                        <td>${editCell}</td>
                        <td>${esc(fmtTime(u.updated_at))}</td>
                        ${syncCell}
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂未同步到门锁凭证槽位，请先点击顶部「手动同步」。</div>`;

      const groupHtml = groupMemberships.length
        ? `<div class="pc-stack">
            <div class="pc-toolbar">
              <h3>云端共享成员</h3>
              ${badge(`${groupMemberships.length} 人`, "blue")}
            </div>
            <div class="pc-scroll lock-table-wrap">
              <table class="pc-table">
                <thead>
                  <tr>
                    <th>成员名称</th>
                    <th>家庭角色</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  ${groupMemberships.map((gm) => {
                    const roleRaw = String(gm.role || gm.member_role || gm.identity || "member").toLowerCase();
                    const [rLabel, rTone] = GROUP_ROLE_LABELS[roleRaw] || [gm.role || "家庭成员", "gray"];
                    const name = gm.nickname || gm.alias || gm.name || gm.username || gm.masked_phone || "家庭共享账号";
                    const extra = gm.status || gm.permission || (gm.is_owner ? "家庭创建者" : "—");
                    return `<tr>
                      <td><strong>${esc(name)}</strong></td>
                      <td>${badge(rLabel, rTone)}</td>
                      <td class="lock-wrap-cell">${esc(String(extra))}</td>
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </div>`
        : "";

      const passcodeBody = state.tempPasswordsLoading
        ? `<div class="pc-empty">正在读取临时密码…</div>`
        : state.tempPasswordsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.tempPasswordsError)}</span></div>`
          : !state.tempPasswordsSupported
            ? `<div class="lock-notice lock-notice-info">
                <span>${esc(state.tempPasswordsReason || "当前门锁固件未上报临时密码能力位，请在优智云家 App 中管理临时密码。")}</span>
              </div>`
            : state.tempPasswords.length
              ? `<div class="pc-scroll lock-table-wrap">
                  <table class="pc-table">
                    <thead>
                      <tr>
                        <th>备注</th>
                        <th>类型</th>
                        <th>脱敏密码</th>
                        <th>有效期</th>
                        <th>创建人</th>
                        <th>状态</th>
                        ${canManage ? "<th>操作</th>" : ""}
                      </tr>
                    </thead>
                    <tbody>
                      ${state.tempPasswords.map((p) => {
                        const pid = String(p.passcode_id || "");
                        const [stLabel, stTone] = PASSCODE_STATUS_MAP[p.status] || [p.status || "未知", "gray"];
                        const canRevoke = canManage && (p.status === "active" || p.status === "pending_sync");
                        const revoking = state.revokingPasscodeId === pid;
                        return `<tr>
                          <td><strong>${esc(p.label || "未命名")}</strong></td>
                          <td>${badge(PASSCODE_TYPE_LABELS[p.passcode_type] || p.passcode_type || "临时", "blue")}</td>
                          <td class="lock-mono">${esc(p.masked_pin || "****")}</td>
                          <td>${esc(`${fmtTime(p.valid_from)} ~ ${fmtTime(p.valid_until)}`)}</td>
                          <td>${esc(p.created_by || "—")}</td>
                          <td>${badge(stLabel, stTone)}</td>
                          ${canManage
                            ? `<td>${canRevoke ? `<button type="button" class="pc-btn danger" data-lock-revoke-passcode="${esc(pid)}" data-passcode-label="${esc(p.label || p.masked_pin || pid)}"${revoking ? " disabled" : ""}>${revoking ? "撤销中…" : "撤销"}</button>` : `<span class="pc-muted">—</span>`}</td>`
                            : ""}
                        </tr>`;
                      }).join("")}
                    </tbody>
                  </table>
                </div>`
              : `<div class="pc-empty">暂无临时密码。需要给快递、保洁或访客临时开门时，点击右上角「创建临时密码」。</div>`;

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>家庭成员</h2>
            ${badge(`${state.users.length} 个凭证槽位`, "gray")}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-members">刷新</button>
          </div>
          ${federalHtml}
          ${slotsBody}
          ${groupHtml}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>临时密码</h2>
            ${state.tempPasswordsSupported ? badge(`${state.tempPasswords.length} 条`, "blue") : badge("暂不支持", "gray")}
            <span class="pc-push"></span>
            ${canManage && state.tempPasswordsSupported ? `<button type="button" class="pc-btn primary" data-lock-act="create-temp-password">创建临时密码</button>` : ""}
          </div>
          ${passcodeBody}
        </section>
      `;
    }

    function renderSettingsTab() {
      const dev = currentDevice();
      const status = state.status || {};
      const authorized = Boolean(status.authorized);
      const pol = state.policyDraft || defaultPolicy();
      const savedPol = state.policy || defaultPolicy();
      const polDisabled = !canPolicyEdit || state.policySaving ? " disabled" : "";

      // Card 1: Simple Doorbell Remote Unlock Settings
      const nonAdminGrants = canManage
        ? state.grants.filter((g) => !g.auto_granted && g.role !== "super" && g.role !== "manager")
        : [];
      const nonAdminGrantsHtml = nonAdminGrants.length
        ? `<details class="lock-collapsible">
            <summary>普通成员远程开锁权限（${esc(String(nonAdminGrants.filter((g) => g.granted).length))}/${esc(String(nonAdminGrants.length))} 人允许）</summary>
            <div class="pc-scroll lock-table-wrap">
              <table class="pc-table">
                <thead>
                  <tr>
                    <th>成员</th>
                    <th>角色</th>
                    <th>远程开锁权限</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  ${nonAdminGrants.map((g) => {
                    const busy = state.togglingGrantId === g.principal_id;
                    return `<tr>
                      <td><strong>${esc(g.display_name)}</strong> <span class="pc-muted lock-mono">(${esc(g.username)})</span></td>
                      <td>${esc(roleLabel(g.role))}</td>
                      <td>${g.granted ? badge("允许开锁", "green") : badge("未开启", "gray")}</td>
                      <td><button type="button" class="${g.granted ? "pc-btn danger" : "pc-btn primary"}" data-lock-toggle-grant="${esc(g.principal_id)}" data-grant-next="${g.granted ? "0" : "1"}" data-grant-label="${esc(g.display_name || g.username)}"${busy ? " disabled" : ""}>${busy ? "处理中…" : (g.granted ? "取消权限" : "允许开锁")}</button></td>
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </details>`
        : "";

      const unlockCardBody = state.policyLoading
        ? `<div class="pc-empty">正在读取门铃开锁设置…</div>`
        : state.policyError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.policyError)}</span></div>`
          : `<div class="lock-gate-list">
              <div class="lock-gate-row${pol.remote_unlock_enabled ? " is-armed" : ""}">
                <div class="lock-gate-copy">
                  <div class="lock-gate-title">
                    <span>允许门铃呼叫时远程开锁</span>
                    ${pol.remote_unlock_enabled ? badge("已开启", "green") : badge("已关闭", "gray")}
                  </div>
                  <span class="lock-gate-desc">开启后，有人按门铃时可直接在呼叫浮窗中远程授权开门；自动化与定时任务仍不会自动开锁。</span>
                </div>
                <label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-policy-field="remote_unlock_enabled"${pol.remote_unlock_enabled ? " checked" : ""}${polDisabled}>
                  <span>${pol.remote_unlock_enabled ? "已开启" : "已关闭"}</span>
                </label>
              </div>
              <div class="lock-gate-row">
                <div class="lock-gate-copy">
                  <div class="lock-gate-title">
                    <span>开锁时使用原厂 6 位安全密码确认</span>
                    ${pol.require_vendor_pin ? badge("推荐开启", "green") : badge("已关闭", "amber")}
                  </div>
                  <span class="lock-gate-desc">复用优智云家门锁自带的 6 位安全密码核验，安全顺手，无需在 SmartHome 中额外设置第二套密码或通行密钥。</span>
                </div>
                <label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-policy-field="require_vendor_pin"${pol.require_vendor_pin ? " checked" : ""}${polDisabled}>
                  <span>${pol.require_vendor_pin ? "已开启" : "已关闭"}</span>
                </label>
              </div>
            </div>
            <div class="lock-policy-nums">
              <label class="pc-field">
                <span>呼叫有效时间（30–90 秒）</span>
                <input type="number" min="30" max="90" step="1" value="${esc(String(pol.call_ttl_seconds))}" data-lock-policy-field="call_ttl_seconds"${polDisabled}>
              </label>
              <label class="pc-field">
                <span>冷却间隔（0–300 秒，默认 10 秒）</span>
                <input type="number" min="0" max="300" step="1" value="${esc(String(pol.cooldown_seconds))}" data-lock-policy-field="cooldown_seconds"${polDisabled}>
              </label>
            </div>
            <div class="pc-toolbar">
              <span class="pc-muted">${savedPol.updated_at ? `最近保存：${esc(fmtTime(savedPol.updated_at))}` : "默认家庭设置"}</span>
              <span class="pc-push"></span>
              ${canPolicyEdit
                ? `<button type="button" class="pc-btn primary" data-lock-act="save-policy"${state.policySaving ? " disabled" : ""}>${state.policySaving ? "保存中…" : "保存"}</button>`
                : `<span class="pc-muted">仅家庭管理员可修改开锁设置</span>`}
            </div>
            ${nonAdminGrantsHtml}`;

      // Card 2: Hardware Parameters
      let hwBody = "";
      if (!authorized && !dev) {
        hwBody = `<div class="pc-empty">请先在下方绑定优智云家账号后再查看或修改门锁硬件参数。</div>`;
      } else if (!dev) {
        hwBody = `<div class="pc-empty">当前暂无可用门锁设备</div>`;
      } else if (state.settingsLoading) {
        hwBody = `<div class="pc-empty">正在读取门锁硬件参数…</div>`;
      } else if (state.settingsError) {
        hwBody = `<div class="lock-notice lock-notice-warn"><span>${esc(state.settingsError)}</span></div>`;
      } else if (!state.deviceSettings.length) {
        hwBody = `<div class="pc-empty">暂未获取到门锁硬件参数</div>`;
      } else {
        const rowsHtml = state.deviceSettings
          .map((item) => {
            const key = String(item.key || "");
            const supported = Boolean(item.supported);
            const saving = state.savingSettingKey === key;
            const catLabel = SETTING_CATEGORY_LABELS[item.category] || item.category || "通用";
            const editable = supported && canManage && !saving;
            const disabledAttr = editable ? "" : " disabled";
            let ctrlHtml = "";

            if (item.value_type === "bool") {
              const checked = Boolean(item.current_value);
              ctrlHtml = `<label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-setting-input="${esc(key)}" data-setting-type="bool"${checked ? " checked" : ""}${disabledAttr}>
                  <span>${checked ? "开启" : "关闭"}</span>
                </label>`;
            } else if (item.value_type === "smart_mute") {
              const cur = item.current_value && typeof item.current_value === "object" ? item.current_value : {};
              const en = Boolean(cur.enabled);
              const startStr = minutesToHHMM(cur.start_minute ?? 1380);
              const endStr = minutesToHHMM(cur.end_minute ?? 420);
              ctrlHtml = `<div class="lock-mute-inputs">
                  <label class="lock-check"><input type="checkbox" data-lock-setting-mute-enabled="${esc(key)}"${en ? " checked" : ""}${disabledAttr}><span>启用</span></label>
                  <input type="time" value="${esc(startStr)}" data-lock-setting-mute-start="${esc(key)}" aria-label="静音开始时间"${disabledAttr}>
                  <span class="pc-muted">至</span>
                  <input type="time" value="${esc(endStr)}" data-lock-setting-mute-end="${esc(key)}" aria-label="静音结束时间"${disabledAttr}>
                </div>`;
            } else {
              const opts = Array.isArray(item.options) ? item.options : [];
              const curStr = item.current_value != null ? String(item.current_value) : "";
              ctrlHtml = `<select data-lock-setting-input="${esc(key)}" data-setting-type="enum" aria-label="${esc(item.label || key)}"${disabledAttr}>
                  ${!opts.some((o) => String(o) === curStr) ? `<option value="" selected>未上报</option>` : ""}
                  ${opts.map((opt) =>
                    `<option value="${esc(String(opt))}"${String(opt) === curStr ? " selected" : ""}>${esc(settingOptionLabel(key, opt))}</option>`
                  ).join("")}
                </select>`;
            }

            const applyBtn = supported && canManage
              ? `<button type="button" class="pc-btn primary" data-lock-apply-setting="${esc(key)}"${saving ? " disabled" : ""}>${saving ? "下发中…" : "应用"}</button>`
              : "";

            return `<div class="lock-setting-row${supported ? "" : " is-unsupported"}">
              <div class="lock-setting-copy">
                <div class="lock-setting-title">
                  <span>${esc(item.label || key)}</span>
                  ${badge(catLabel, "gray")}
                  ${supported ? "" : badge("不支持", "gray")}
                </div>
                <span class="lock-setting-sub">${supported
                  ? (item.security_sensitive ? "涉及门锁安全防护，关闭时会弹出确认提示。" : "休眠门锁将在下次唤醒时同步生效。")
                  : esc(item.unsupported_reason || "当前门锁固件不支持该参数")}</span>
              </div>
              <div class="lock-setting-ctrl">
                ${ctrlHtml}
                ${applyBtn}
              </div>
            </div>`;
          })
          .join("");

        const ringtoneNames = state.ringtones
          .map((r) => String(r.name || r.title || r.label || r.ringtone_name || r.id || "").trim())
          .filter(Boolean)
          .slice(0, 6);
        const ringtoneSummary = state.ringtonesCount > 0
          ? `<div class="lock-notice lock-notice-info">
              <span>门铃铃声：已同步 ${esc(String(state.ringtonesCount))} 个${ringtoneNames.length ? `（${esc(ringtoneNames.join("、"))}）` : ""}</span>
            </div>`
          : "";

        hwBody = `<div class="lock-setting-list">${rowsHtml}</div>${ringtoneSummary}`;
      }

      // Card 3: 10-category Lock Notifications & Feishu Photo Mode 2
      let alertsBody = "";
      if (!canSystem) {
        alertsBody = `<div class="lock-notice lock-notice-info">
          <span>门锁通知与飞书推送设置需要「系统运维」权限。</span>
        </div>`;
      } else if (state.alertsLoading) {
        alertsBody = `<div class="pc-empty">正在读取通知与飞书配置…</div>`;
      } else if (state.alertsError) {
        alertsBody = `<div class="lock-notice lock-notice-warn"><span>${esc(state.alertsError)}</span></div>`;
      } else {
        const cfg = state.alertsConfig || {};
        const draft = state.alertsConfigDraft || {
          upload_visitor_photo_to_feishu: Boolean(cfg.upload_visitor_photo_to_feishu),
          lock_notify_categories: { ...(cfg.lock_notify_categories || {}) },
        };
        const feishuConfigured = Boolean(cfg.feishu_app_configured);
        const feishuMasked = String(cfg.feishu_app_id_masked || "");
        const disabledAttr = state.alertsSaving ? " disabled" : "";

        alertsBody = `<form class="pc-stack" data-lock-alerts-form autocomplete="off">
          <div class="lock-notify-grid">
            ${LOCK_NOTIFY_CATEGORIES.map(([catKey, catLabel]) => {
              const checked = Boolean(draft.lock_notify_categories?.[catKey]);
              return `<label class="lock-notify-item">
                <input type="checkbox" data-lock-notify-cat="${esc(catKey)}"${checked ? " checked" : ""}${disabledAttr}>
                <span>${esc(catLabel)}</span>
              </label>`;
            }).join("")}
          </div>
          <div class="lock-gate-row${draft.upload_visitor_photo_to_feishu ? " is-armed" : ""}">
            <div class="lock-gate-copy">
              <div class="lock-gate-title">
                <span>飞书图文通知（模式二：附带访客抓拍图片）</span>
                ${draft.upload_visitor_photo_to_feishu ? badge("已开启", "amber") : badge("默认关闭", "gray")}
              </div>
              <span class="lock-gate-desc">开启后将使用下方自建飞书应用上传门铃/徘徊抓拍图；飞书通知卡片永远不包含直接开锁链接。</span>
            </div>
            <label class="lock-gate-toggle">
              <input type="checkbox" data-lock-alerts-photo${draft.upload_visitor_photo_to_feishu ? " checked" : ""}${disabledAttr}>
              <span>${draft.upload_visitor_photo_to_feishu ? "已开启" : "已关闭"}</span>
            </label>
          </div>
          <div class="pc-toolbar">
            <span>飞书自建应用凭据：${feishuConfigured
              ? badge(`已配置 (${feishuMasked || "***"})`, "green")
              : badge("未配置", "gray")}</span>
            <span class="pc-push"></span>
            ${feishuConfigured ? `<button type="button" class="pc-btn danger" data-lock-act="clear-feishu-creds"${state.alertsSaving ? " disabled" : ""}>清除凭据</button>` : ""}
          </div>
          <div class="lock-feishu-form">
            <label class="pc-field">
              <span>飞书 App ID</span>
              <input type="text" name="feishu_app_id" maxlength="128" autocomplete="off" placeholder="留空表示保持不变"${disabledAttr}>
            </label>
            <label class="pc-field">
              <span>飞书 App Secret（只写不回显，加密存储）</span>
              <input type="password" name="feishu_app_secret" maxlength="256" autocomplete="new-password" placeholder="留空表示保持不变"${disabledAttr}>
            </label>
            <div class="lock-auth-actions">
              <button type="submit" class="pc-btn primary"${state.alertsSaving ? " disabled" : ""}>${state.alertsSaving ? "保存中…" : "保存通知设置"}</button>
            </div>
          </div>
        </form>`;
      }

      // Card 4: Compact KiwiOT Account Connection
      const maskedPhone = status.masked_phone || "—";
      const wsStat = state.wsHealth?.status || status.ws || {};
      const wsHistory = state.wsHealth?.history || [];
      const [wsLabel, wsTone, wsSub] = wsDisplay(wsStat, authorized);

      const authFormHtml = canAuth
        ? `<form class="lock-auth-form" data-lock-login-form autocomplete="off">
            <label class="pc-field">
              <span>优智云家手机号（推荐使用家庭共享子账号）</span>
              <input type="tel" name="phone" maxlength="20" required autocomplete="off" placeholder="11 位手机号或 +86...">
            </label>
            <label class="pc-field">
              <span>登录密码</span>
              <input type="password" name="password" maxlength="128" required autocomplete="new-password" placeholder="提交后自动清空，服务端 0600 加密保存">
            </label>
            <div class="lock-auth-actions">
              <button type="submit" class="pc-btn primary"${state.authBusy ? " disabled" : ""}>${state.authBusy ? "绑定中…" : (authorized ? "重新绑定并同步" : "绑定并同步")}</button>
              ${authorized ? `<button type="button" class="pc-btn danger" data-lock-act="logout"${state.authBusy ? " disabled" : ""}>解绑账号</button>` : ""}
            </div>
          </form>`
        : `<p class="pc-muted">仅管理员可修改优智云家绑定账号。</p>`;

      const wsDetailsHtml = wsHistory.length
        ? `<details class="lock-collapsible">
            <summary>查看 WebSocket 连接日志（最近 ${esc(String(wsHistory.length))} 条 · ${esc(wsSub)}）</summary>
            <div class="pc-scroll lock-table-wrap">
              <table class="pc-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>事件</th>
                    <th>关闭码</th>
                    <th>详情</th>
                  </tr>
                </thead>
                <tbody>
                  ${wsHistory.map((row) => {
                    const [evLabel, evTone] = WS_HEALTH_EVENT_MAP[row.event] || [row.event || "状态变更", "gray"];
                    return `<tr>
                      <td>${esc(fmtTime(row.occurred_at))}</td>
                      <td>${badge(evLabel, evTone)}</td>
                      <td class="lock-mono">${esc(row.close_code || "—")}</td>
                      <td class="lock-wrap-cell">${esc(row.detail || "—")}</td>
                    </tr>`;
                  }).join("")}
                </tbody>
              </table>
            </div>
          </details>`
        : "";

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>门铃远程开锁设置</h2>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-settings">刷新</button>
          </div>
          ${unlockCardBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>门锁硬件参数</h2>
            <span class="pc-muted">仅显示当前门锁支持或已识别的参数项</span>
          </div>
          ${hwBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>门锁通知与飞书图文推送</h2>
          </div>
          ${alertsBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>优智云家账号连接</h2>
            ${authorized ? badge(`已绑定 ${maskedPhone}`, "green") : badge("未绑定", "gray")}
            ${badge(`实时推送：${wsLabel}`, wsTone)}
          </div>
          ${authFormHtml}
          ${wsDetailsHtml}
        </section>
      `;
    }

    function renderAuditTab() {
      const pageNum = Math.floor(state.auditOffset / AUDIT_PAGE_SIZE) + 1;

      const tableBody = state.auditLoading
        ? `<div class="pc-empty">正在读取操作记录…</div>`
        : state.auditError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.auditError)}</span></div>`
          : state.auditItems.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>操作人</th>
                      <th>操作类型</th>
                      <th>结果</th>
                      <th>备注</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.auditItems.map((row) => {
                      const [outLabel, outTone] = auditOutcomeMeta(row.outcome || row.status);
                      const actor = row.actor_display_name || row.actor_name || row.actor_username || row.actor || row.actor_id || "系统";
                      return `<tr>
                        <td>${esc(fmtTime(row.ts || row.occurred_at || row.created_at || row.timestamp))}</td>
                        <td>${esc(actor)}</td>
                        <td>${esc(auditActionLabel(row.action || row.action_type))}</td>
                        <td>${badge(outLabel, outTone)}</td>
                        <td class="lock-wrap-cell">${esc(buildAuditNote(row))}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>
              <div class="pc-pages">
                <span class="pc-muted">共 ${esc(String(state.auditTotal))} 条 · 第 ${esc(String(pageNum))} 页</span>
                <button type="button" class="pc-btn" data-lock-audit-page="prev"${state.auditOffset <= 0 ? " disabled" : ""}>上一页</button>
                <button type="button" class="pc-btn" data-lock-audit-page="next"${!state.auditHasMore ? " disabled" : ""}>下一页</button>
              </div>`
            : `<div class="pc-empty">暂无门锁操作记录</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>操作记录</h2>
          <span class="pc-muted">记录远程开锁、参数修改、临时密码与账号绑定等操作</span>
        </div>
        <div class="pc-toolbar">
          <label class="pc-field">
            <span>结果筛选</span>
            <select data-lock-audit-filter="outcome" aria-label="按结果筛选操作记录">
              ${AUDIT_OUTCOME_FILTERS.map(([val, label]) =>
                `<option value="${esc(val)}"${state.auditOutcomeFilter === val ? " selected" : ""}>${esc(label)}</option>`
              ).join("")}
            </select>
          </label>
          <span class="pc-push"></span>
          <button type="button" class="pc-btn" data-lock-act="export-audit"${state.auditItems.length ? "" : " disabled"}>导出 CSV</button>
          <button type="button" class="pc-btn" data-lock-act="reload-audit">刷新</button>
        </div>
        ${tableBody}
      </section>`;
    }

    function render() {
      if (!ctx.current()) return;
      if (state.loadError && !state.status) {
        stopCallTimer();
        root.innerHTML = `<div class="pc-stack lock-view">
          <section class="pc-box pc-stack" role="alert">
            <p>${esc(state.loadError)}</p>
            <div><button type="button" class="pc-btn primary" data-lock-act="reload">重新加载</button></div>
          </section>
        </div>`;
        return;
      }

      let tabContent = "";
      if (state.tab === "overview") tabContent = renderOverviewTab();
      else if (state.tab === "visitors") tabContent = renderVisitorsTab();
      else if (state.tab === "members") tabContent = renderMembersTab();
      else if (state.tab === "settings") tabContent = renderSettingsTab();
      else tabContent = renderAuditTab();

      root.innerHTML = `<div class="pc-stack lock-view">
        ${renderTopBar()}
        ${renderActiveCallBanner()}
        ${tabContent}
      </div>`;

      syncCallTimer();
    }

    async function handleSync() {
      if (!canManage || state.syncing) return;
      state.syncing = true;
      render();
      try {
        const res = await send("/api/lock/sync", {}, "POST");
        if (!ctx.current()) return;
        const added = res?.backfill_inserted ?? 0;
        toast(added > 0 ? `同步完成，新增 ${added} 条记录` : "门锁数据同步完成");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "同步失败，请稍后重试", true);
      } finally {
        if (ctx.current()) {
          state.syncing = false;
          render();
        }
      }
    }

    async function handleActiveSnapshot() {
      const dev = currentDevice();
      if (!canManage || !dev || state.snapshotting) return;
      state.snapshotting = true;
      render();
      try {
        const res = await send(`/api/lock/devices/${encodeURIComponent(dev.device_id)}/snapshot`, {}, "POST");
        if (!ctx.current()) return;
        const st = String(res?.status || "").toLowerCase();
        const msg = String(res?.message || "").trim();
        if (st === "ready") {
          toast(msg || "主动猫眼抓拍成功");
          if (state.tab === "visitors") await loadVisitorsData(false);
          else await reloadAll(false);
        } else if (st === "pending") {
          toast(msg || "门锁可能处于休眠中，唤醒后将回传画面");
        } else if (st === "timeout") {
          toast(msg || "已下发抓拍指令，请稍后刷新访客相册");
        } else {
          toast(msg || "主动抓拍请求已提交");
        }
      } catch (err) {
        if (ctx.current()) {
          const isRateLimit = err?.status === 429;
          toast(err?.message || (isRateLimit ? "抓拍冷却中，请稍后再试" : "主动猫眼抓拍失败"), true);
        }
      } finally {
        if (ctx.current()) {
          state.snapshotting = false;
          render();
        }
      }
    }

    async function handleDismissCall() {
      const call = getActiveCall();
      if (!call || state.callDismissing) return;
      const callId = String(call.call_id || call.id || "").trim();
      if (!callId) return;
      state.callDismissing = true;
      render();
      try {
        await send(`/api/lock/calls/${encodeURIComponent(callId)}/dismiss`, {}, "POST");
        if (!ctx.current()) return;
        state.activeCall = null;
        if (state.status) {
          state.status.active_call = null;
          if (state.status.overview) state.status.overview.active_call = null;
        }
        if (state.deviceDetail) state.deviceDetail.active_call = null;
        stopCallTimer();
        toast("已忽略当前门铃呼叫");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "忽略呼叫失败", true);
      } finally {
        if (ctx.current()) {
          state.callDismissing = false;
          render();
        }
      }
    }

    async function handleSaveMediaSettings() {
      if (!canManage || state.mediaSettingsSaving) return;
      const rotSel = root.querySelector('[data-lock-media-setting="rotation"]');
      const retSel = root.querySelector('[data-lock-media-setting="retention"]');
      const rotation = Number(rotSel ? rotSel.value : state.mediaSettings.rotation);
      const retention = Number(retSel ? retSel.value : state.mediaSettings.retention);
      const validRetention = RETENTION_OPTIONS.includes(retention) || retention === 14 ? retention : 7;
      if (validRetention === 0 && state.mediaSettings.retention !== 0) {
        const ok = await confirm("确认切换为「关闭本地保存（仅按需）」？开启后将清理当前已缓存的本地抓拍图片。");
        if (!ok || !ctx.current()) return;
      }
      const payload = {
        [state.mediaSettingsKeys.rotationKey]: ROTATION_OPTIONS.includes(rotation) ? rotation : 0,
        [state.mediaSettingsKeys.retentionKey]: validRetention,
      };
      state.mediaSettingsSaving = true;
      render();
      try {
        const res = await send("/api/lock/media/settings", payload, "PUT");
        if (!ctx.current()) return;
        const parsed = parseMediaSettings(res?.settings || res || payload);
        state.mediaSettings = { rotation: parsed.rotation, retention: parsed.retention };
        state.mediaSettingsKeys = { rotationKey: parsed.rotationKey, retentionKey: parsed.retentionKey };
        toast("抓拍设置已保存");
        await loadVisitorsData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存抓拍设置失败", true);
      } finally {
        if (ctx.current()) {
          state.mediaSettingsSaving = false;
          render();
        }
      }
    }

    async function handleSavePolicy() {
      if (!canPolicyEdit || state.policySaving) return;
      const ttlInput = root.querySelector('[data-lock-policy-field="call_ttl_seconds"]');
      const cdInput = root.querySelector('[data-lock-policy-field="cooldown_seconds"]');
      const next = {
        remote_unlock_enabled: Boolean(state.policyDraft.remote_unlock_enabled),
        require_vendor_pin: Boolean(state.policyDraft.require_vendor_pin),
        call_ttl_seconds: Number(ttlInput ? ttlInput.value : state.policyDraft.call_ttl_seconds),
        cooldown_seconds: Number(cdInput ? cdInput.value : state.policyDraft.cooldown_seconds),
      };
      if (!Number.isFinite(next.call_ttl_seconds) || next.call_ttl_seconds < 30 || next.call_ttl_seconds > 90) {
        toast("呼叫有效时间必须在 30–90 秒之间", true);
        return;
      }
      if (!Number.isFinite(next.cooldown_seconds) || next.cooldown_seconds < 0 || next.cooldown_seconds > 300) {
        toast("冷却间隔必须在 0–300 秒之间", true);
        return;
      }
      next.call_ttl_seconds = Math.round(next.call_ttl_seconds);
      next.cooldown_seconds = Math.round(next.cooldown_seconds);

      if (!state.policy.remote_unlock_enabled && next.remote_unlock_enabled) {
        const ok = await confirm("确认开启门铃远程开锁？开启后，家人可在有人按门铃时远程授权开门。");
        if (!ok || !ctx.current()) return;
      }

      state.policySaving = true;
      render();
      try {
        const res = await send("/api/lock/policy", next, "PUT");
        if (!ctx.current()) return;
        const saved = normalizePolicy(res || next);
        state.policy = saved;
        state.policyDraft = { ...saved };
        if (state.status) {
          state.status.unlock_policy = { ...(state.status.unlock_policy || {}), ...saved };
        }
        toast("门铃远程开锁设置已保存");
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存开锁设置失败", true);
      } finally {
        if (ctx.current()) {
          state.policySaving = false;
          render();
        }
      }
    }

    async function handleToggleGrant(btn) {
      if (!canManage || state.togglingGrantId) return;
      const principalId = btn.dataset.lockToggleGrant || "";
      const nextGranted = btn.dataset.grantNext === "1";
      const label = btn.dataset.grantLabel || principalId;
      if (!principalId) return;
      const ok = await confirm(nextGranted ? `确认允许「${label}」在门铃呼叫时远程开锁？` : `确认取消「${label}」的远程开锁权限？`);
      if (!ok || !ctx.current()) return;

      state.togglingGrantId = principalId;
      render();
      try {
        await send(`/api/lock/grants/${encodeURIComponent(principalId)}`, { granted: nextGranted }, "PUT");
        if (!ctx.current()) return;
        toast(nextGranted ? `已允许 ${label} 远程开锁` : `已取消 ${label} 的远程开锁权限`);
        await loadSettingsTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "更新成员权限失败", true);
      } finally {
        if (ctx.current()) {
          state.togglingGrantId = "";
          render();
        }
      }
    }

    async function handleApplySetting(btn) {
      const dev = currentDevice();
      if (!canManage || !dev || state.savingSettingKey) return;
      const key = btn.dataset.lockApplySetting || "";
      const item = state.deviceSettings.find((s) => s.key === key);
      if (!item || !item.supported) return;
      const rowEl = btn.closest(".lock-setting-row");
      let value;
      if (item.value_type === "bool") {
        const input = rowEl?.querySelector("[data-lock-setting-input]");
        value = Boolean(input?.checked);
      } else if (item.value_type === "smart_mute") {
        const en = Boolean(rowEl?.querySelector("[data-lock-setting-mute-enabled]")?.checked);
        const startStr = rowEl?.querySelector("[data-lock-setting-mute-start]")?.value || "23:00";
        const endStr = rowEl?.querySelector("[data-lock-setting-mute-end]")?.value || "07:00";
        value = {
          enabled: en,
          start_minute: hhmmToMinutes(startStr, 1380),
          end_minute: hhmmToMinutes(endStr, 420),
        };
      } else {
        const sel = rowEl?.querySelector("[data-lock-setting-input]");
        const raw = sel ? sel.value : "";
        if (raw === "") {
          toast("请先选择有效的参数值", true);
          return;
        }
        const num = Number(raw);
        value = Number.isNaN(num) ? raw : num;
      }

      const payload = { key, value };
      if (isSettingSecurityDowngrade(item, value)) {
        const ok = await confirm(`关闭或降低「${item.label || key}」会减弱门锁安全防护，确认继续修改？`);
        if (!ok || !ctx.current()) return;
        payload.confirm_security_downgrade = true;
      }

      state.savingSettingKey = key;
      render();
      try {
        const res = await send(`/api/lock/devices/${encodeURIComponent(dev.device_id)}/settings`, payload, "PUT");
        if (!ctx.current()) return;
        if (Array.isArray(res?.items)) state.deviceSettings = res.items;
        toast("门锁硬件参数已更新");
      } catch (err) {
        if (ctx.current()) toast(err?.message || "更新门锁硬件参数失败", true);
      } finally {
        if (ctx.current()) {
          state.savingSettingKey = "";
          render();
        }
      }
    }

    async function handleSaveUser(btn) {
      if (!canManage) return;
      const dev = currentDevice();
      if (!dev) return;
      const key = btn.dataset.lockSaveUser || "";
      const authMethod = btn.dataset.authMethod || "";
      const slotId = btn.dataset.slotId || "";
      const input = btn.closest(".lock-inline-edit")?.querySelector("input");
      const local_nickname = (input?.value || "").trim();
      state.savingUserKey = key;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/users/${encodeURIComponent(authMethod)}/${encodeURIComponent(slotId)}`;
        await send(path, { local_nickname }, "PUT");
        if (!ctx.current()) return;
        toast("本地家庭成员备注已保存");
        await loadMembersTabData(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存成员备注失败", true);
      } finally {
        if (ctx.current()) {
          state.savingUserKey = "";
          render();
        }
      }
    }

    async function handleSyncAlias(btn) {
      if (!canManage || state.syncingAliasKey) return;
      const dev = currentDevice();
      if (!dev) return;
      const key = btn.dataset.lockSyncAlias || "";
      const authMethod = btn.dataset.authMethod || "";
      const slotId = btn.dataset.slotId || "";
      const rowEl = btn.closest("tr");
      const inputEl = rowEl ? rowEl.querySelector("[data-lock-nick-input]") : null;
      const alias = (inputEl?.value || "").trim();
      const targetUser = state.users.find((u) => `${u.auth_method}:${u.user_slot_id}` === key);
      const effectiveAlias = alias || String(targetUser?.local_nickname || "").trim();
      if (!effectiveAlias) {
        toast("请先填写本地成员备注后再同步到云端", true);
        return;
      }
      const ok = await confirm(`确认将备注「${effectiveAlias}」同步到优智云家云端（${authMethodLabel(authMethod)} #${slotId}）？`);
      if (!ok || !ctx.current()) return;

      state.syncingAliasKey = key;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/users/${encodeURIComponent(authMethod)}/${encodeURIComponent(slotId)}/sync-alias`;
        await send(path, { alias: effectiveAlias }, "POST");
        if (!ctx.current()) return;
        toast(`已同步别名「${effectiveAlias}」到云端`);
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "同步别名到云端失败", true);
      } finally {
        if (ctx.current()) {
          state.syncingAliasKey = "";
          render();
        }
      }
    }

    async function handleCreateMember() {
      const dev = currentDevice();
      if (!dev) return;
      const inp = root.querySelector("[data-lock-new-member-input]");
      const alias = String(inp?.value || "").trim();
      if (!alias) {
        toast("请输入家庭成员名称", true);
        return;
      }
      state.creatingMember = true;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/members`;
        const res = await send(path, { alias }, "POST");
        if (!ctx.current()) return;
        if (res?.members) state.membersData = res.members;
        toast(`已新增家庭成员「${alias}」`);
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "新增家庭成员失败", true);
      } finally {
        if (ctx.current()) {
          state.creatingMember = false;
          render();
        }
      }
    }

    async function handleSaveMemberName(fid) {
      const dev = currentDevice();
      if (!dev || !fid) return;
      const inp = root.querySelector(`[data-lock-rename-member-input="${CSS.escape(fid)}"]`);
      const alias = String(inp?.value || "").trim();
      if (!alias) {
        toast("请输入家庭成员名称", true);
        return;
      }
      state.busyMemberId = fid;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/members/${encodeURIComponent(fid)}`;
        const res = await send(path, { alias }, "PUT");
        if (!ctx.current()) return;
        if (res?.members) state.membersData = res.members;
        state.editingMemberId = "";
        toast(`已将成员名称更新为「${alias}」`);
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "修改成员名称失败", true);
      } finally {
        if (ctx.current()) {
          state.busyMemberId = "";
          render();
        }
      }
    }

    async function handleDeleteMember(fid, alias) {
      const dev = currentDevice();
      if (!dev || !fid) return;
      const ok = await confirm(`确认删除家庭成员「${alias || fid}」？（仅删除云端成员分组，不会删除门锁硬件里已录入的人脸/密码/门卡）`);
      if (!ok || !ctx.current()) return;
      state.busyMemberId = fid;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/members/${encodeURIComponent(fid)}`;
        const res = await send(path, {}, "DELETE");
        if (!ctx.current()) return;
        if (res?.members) state.membersData = res.members;
        if (state.editingMemberId === fid) state.editingMemberId = "";
        toast(`已删除家庭成员「${alias || fid}」`);
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "删除家庭成员失败", true);
      } finally {
        if (ctx.current()) {
          state.busyMemberId = "";
          render();
        }
      }
    }

    async function handleLinkUserMember(sel) {
      const dev = currentDevice();
      if (!dev) return;
      const authMethod = sel.dataset.authMethod || "";
      const slotId = sel.dataset.slotId || "";
      const fid = String(sel.value || "").trim();
      const key = `${authMethod}:${slotId}`;
      state.linkingUserKey = key;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/users/${encodeURIComponent(authMethod)}/${encodeURIComponent(slotId)}/member`;
        const res = await send(path, { federal_user_id: fid }, "PUT");
        if (!ctx.current()) return;
        if (res?.members) state.membersData = res.members;
        toast(fid ? "已更新凭证归属成员" : "已取消该凭证的成员归属");
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "修改凭证归属失败", true);
        await loadMembersTabData(false);
      } finally {
        if (ctx.current()) {
          state.linkingUserKey = "";
          render();
        }
      }
    }

    function openOneTimePinPanel(pinPreview, item) {
      const box = panel(
        "临时密码已生成（仅展示一次）",
        `<div class="pc-stack">
          <div class="lock-pin-preview">
            <span class="pc-muted">明文密码关闭后将无法再次查看，请立即复制发送给访客：</span>
            <div class="lock-pin-code">${esc(pinPreview)}</div>
            <div class="pc-toolbar">
              <button type="button" class="pc-btn primary" data-lock-copy-pin>复制密码</button>
              <span class="pc-muted">${esc(item?.label || "")} · ${esc(PASSCODE_TYPE_LABELS[item?.passcode_type] || "")}</span>
            </div>
          </div>
          <dl class="lock-meta-grid">
            <div><dt>脱敏编号</dt><dd class="lock-mono">${esc(item?.masked_pin || "****")}</dd></div>
            <div><dt>生效时间</dt><dd>${esc(fmtTime(item?.valid_from))}</dd></div>
            <div><dt>失效时间</dt><dd>${esc(fmtTime(item?.valid_until))}</dd></div>
          </dl>
          <div class="lock-drawer-actions">
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-pin-done>我已复制，关闭</button>
          </div>
        </div>`
      );

      on(box, "click", async (ev) => {
        if (ev.target.closest("[data-lock-copy-pin]")) {
          try {
            if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
              await navigator.clipboard.writeText(pinPreview);
              toast("临时密码已复制到剪贴板");
            } else {
              toast("当前浏览器不支持自动复制，请手动选中复制", true);
            }
          } catch {
            toast("复制失败，请手动选中复制", true);
          }
          return;
        }
        if (ev.target.closest("[data-lock-pin-done]")) close();
      });
    }

    function openCreateTempPasswordPanel() {
      const dev = currentDevice();
      if (!canManage || !dev || !state.tempPasswordsSupported) return;
      const box = panel(
        "创建临时密码",
        `<form class="lock-passcode-form" data-lock-passcode-form autocomplete="off">
          <div class="lock-notice lock-notice-info">
            <span>临时密码明文仅在创建成功当次显示一次，系统不会在本地或数据库保存明文 PIN。</span>
          </div>
          <label class="pc-field">
            <span>密码类型</span>
            <select name="passcode_type" data-lock-passcode-type>
              <option value="one_time" selected>一次性密码</option>
              <option value="timed">限时密码</option>
              <option value="periodic">周期密码</option>
            </select>
          </label>
          <label class="pc-field">
            <span>备注名称</span>
            <input type="text" name="label" maxlength="64" required placeholder="例如：快递员、保洁阿姨、亲友来访">
          </label>
          <label class="pc-field">
            <span>自定义密码（可选，6–10 位数字，留空自动随机生成）</span>
            <input type="text" name="pin" inputmode="numeric" maxlength="10" autocomplete="off" placeholder="留空自动生成 6 位随机密码">
          </label>
          <div class="pc-split" data-lock-passcode-range hidden>
            <label class="pc-field">
              <span>生效时间</span>
              <input type="datetime-local" name="valid_from">
            </label>
            <label class="pc-field">
              <span>失效时间</span>
              <input type="datetime-local" name="valid_until">
            </label>
          </div>
          <div class="pc-stack" data-lock-passcode-periodic hidden>
            <div class="pc-field">
              <span>生效星期</span>
              <div class="lock-weekdays">
                ${WEEKDAY_LABELS.map(([bit, lbl]) =>
                  `<label class="lock-weekday-chip"><input type="checkbox" name="weekday_bit" value="${esc(String(bit))}" checked><span>${esc(lbl)}</span></label>`
                ).join("")}
              </div>
            </div>
            <div class="pc-split">
              <label class="pc-field">
                <span>每日开始小时（0–23）</span>
                <input type="number" name="start_hour" min="0" max="23" value="8">
              </label>
              <label class="pc-field">
                <span>每日结束小时（0–23）</span>
                <input type="number" name="end_hour" min="0" max="23" value="20">
              </label>
            </div>
          </div>
          <div class="pc-field">
            <label>原厂 6 位门锁安全密码</label>
            <input name="vendor_pin" type="password" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="门锁开启安全校验时必填">
          </div>
          <div class="lock-drawer-actions">
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-passcode-cancel>取消</button>
            <button type="submit" class="pc-btn primary">生成并下发</button>
          </div>
        </form>`,
        { drawer: true }
      );

      const syncTypeFields = () => {
        const typeVal = box.querySelector("[data-lock-passcode-type]")?.value || "one_time";
        const rangeBox = box.querySelector("[data-lock-passcode-range]");
        const perBox = box.querySelector("[data-lock-passcode-periodic]");
        if (rangeBox) rangeBox.hidden = typeVal === "one_time";
        if (perBox) perBox.hidden = typeVal !== "periodic";
      };

      on(box, "change", (ev) => {
        if (ev.target.matches("[data-lock-passcode-type]")) syncTypeFields();
      });

      on(box, "click", (ev) => {
        if (ev.target.closest("[data-lock-passcode-cancel]")) close();
      });

      on(box, "submit", async (ev) => {
        const form = ev.target.closest("[data-lock-passcode-form]");
        if (!form) return;
        ev.preventDefault();
        const passcode_type = form.querySelector('[name="passcode_type"]')?.value || "one_time";
        const label = (form.querySelector('[name="label"]')?.value || "").trim();
        const pinInput = form.querySelector('[name="pin"]');
        const vpinInput = form.querySelector('[name="vendor_pin"]');
        const pin = (pinInput?.value || "").trim();
        const vendor_pin = (vpinInput?.value || "").trim();
        if (!label) {
          toast("请填写备注名称", true);
          return;
        }
        if (pin && !/^\d{6,10}$/.test(pin)) {
          toast("自定义临时密码必须为 6–10 位纯数字", true);
          return;
        }
        if (vpinInput) vpinInput.value = "";

        const payload = { passcode_type, label };
        if (pin) payload.pin = pin;
        if (vendor_pin) payload.vendor_pin = vendor_pin;
        if (passcode_type !== "one_time") {
          const vf = localDatetimeToIso(form.querySelector('[name="valid_from"]')?.value);
          const vu = localDatetimeToIso(form.querySelector('[name="valid_until"]')?.value);
          if (vf) payload.valid_from = vf;
          if (vu) payload.valid_until = vu;
        }
        if (passcode_type === "periodic") {
          let mask = 0;
          form.querySelectorAll('input[name="weekday_bit"]:checked').forEach((cb) => {
            mask |= Number(cb.value) || 0;
          });
          payload.weekdays_mask = mask > 0 ? mask : 127;
          payload.start_hour = Math.max(0, Math.min(23, Number(form.querySelector('[name="start_hour"]')?.value ?? 8)));
          payload.end_hour = Math.max(0, Math.min(23, Number(form.querySelector('[name="end_hour"]')?.value ?? 20)));
        }

        if (pinInput) pinInput.value = "";
        const submitBtn = form.querySelector('[type="submit"]');
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = "下发中…";
        }
        try {
          const res = await send(`/api/lock/devices/${encodeURIComponent(dev.device_id)}/temp-passwords`, payload, "POST");
          if (!ctx.current()) return;
          close();
          await loadMembersTabData(false);
          render();
          if (res?.one_time_pin_preview) {
            openOneTimePinPanel(String(res.one_time_pin_preview), res.item || {});
          } else {
            toast("临时密码已创建");
          }
        } catch (err) {
          if (!ctx.current()) return;
          toast(err?.message || "创建临时密码失败", true);
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = "生成并下发";
          }
        }
      });
    }

    async function handleRevokeTempPassword(btn) {
      const dev = currentDevice();
      const pid = btn.dataset.lockRevokePasscode || "";
      const lbl = btn.dataset.passcodeLabel || pid;
      if (!canManage || !dev || !pid || state.revokingPasscodeId) return;
      const ok = await confirm(`确认撤销临时密码「${lbl}」？`);
      if (!ok || !ctx.current()) return;
      state.revokingPasscodeId = pid;
      render();
      try {
        await send(`/api/lock/devices/${encodeURIComponent(dev.device_id)}/temp-passwords/${encodeURIComponent(pid)}`, null, "DELETE");
        if (!ctx.current()) return;
        toast("临时密码已撤销");
        await loadMembersTabData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "撤销临时密码失败", true);
      } finally {
        if (ctx.current()) {
          state.revokingPasscodeId = "";
          render();
        }
      }
    }

    async function handleSaveAlertsConfig(formEl) {
      if (!canSystem || state.alertsSaving) return;
      const appIdInput = formEl.querySelector('input[name="feishu_app_id"]');
      const appSecretInput = formEl.querySelector('input[name="feishu_app_secret"]');
      const feishu_app_id = (appIdInput?.value || "").trim();
      const feishu_app_secret = (appSecretInput?.value || "").trim();
      if ((feishu_app_id && !feishu_app_secret) || (!feishu_app_id && feishu_app_secret)) {
        toast("更新飞书凭据时，App ID 与 App Secret 需同时填写", true);
        return;
      }
      const draft = state.alertsConfigDraft || {
        upload_visitor_photo_to_feishu: Boolean(state.alertsConfig?.upload_visitor_photo_to_feishu),
        lock_notify_categories: { ...(state.alertsConfig?.lock_notify_categories || {}) },
      };
      const payload = {
        upload_visitor_photo_to_feishu: Boolean(draft.upload_visitor_photo_to_feishu),
        lock_notify_categories: { ...(draft.lock_notify_categories || {}) },
      };
      if (feishu_app_id && feishu_app_secret) {
        payload.feishu_app_id = feishu_app_id;
        payload.feishu_app_secret = feishu_app_secret;
      }
      if (appIdInput) appIdInput.value = "";
      if (appSecretInput) appSecretInput.value = "";

      state.alertsSaving = true;
      render();
      try {
        const res = await send("/api/alerts/config", payload, "PUT");
        if (!ctx.current()) return;
        if (res && typeof res === "object") {
          state.alertsConfig = res;
          state.alertsConfigDraft = {
            upload_visitor_photo_to_feishu: Boolean(res.upload_visitor_photo_to_feishu),
            lock_notify_categories: { ...(res.lock_notify_categories || {}) },
          };
        }
        toast("门锁通知与飞书推送设置已保存");
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存通知配置失败", true);
      } finally {
        if (ctx.current()) {
          state.alertsSaving = false;
          render();
        }
      }
    }

    async function handleClearFeishuCredentials() {
      if (!canSystem || state.alertsSaving) return;
      const ok = await confirm("确认清除已保存的飞书应用凭据？清除后将仅发送文字通知。");
      if (!ok || !ctx.current()) return;
      state.alertsSaving = true;
      render();
      try {
        const res = await send("/api/alerts/config", { clear_feishu_app_credentials: true }, "PUT");
        if (!ctx.current()) return;
        if (res && typeof res === "object") {
          state.alertsConfig = res;
          state.alertsConfigDraft = {
            upload_visitor_photo_to_feishu: Boolean(res.upload_visitor_photo_to_feishu),
            lock_notify_categories: { ...(res.lock_notify_categories || {}) },
          };
        }
        toast("已清除飞书应用凭据");
      } catch (err) {
        if (ctx.current()) toast(err?.message || "清除飞书凭据失败", true);
      } finally {
        if (ctx.current()) {
          state.alertsSaving = false;
          render();
        }
      }
    }

    async function handleLoginSubmit(formEl) {
      if (!canAuth || state.authBusy) return;
      const phoneInput = formEl.querySelector('input[name="phone"]');
      const pwdInput = formEl.querySelector('input[name="password"]');
      const phone = (phoneInput?.value || "").trim();
      const password = pwdInput?.value || "";
      if (!/^(?:\+?86)?1[3-9]\d{9}$/.test(phone)) {
        toast("请输入有效的 11 位或带 +86 前缀的中国大陆手机号", true);
        return;
      }
      if (!password) {
        toast("请输入登录密码", true);
        return;
      }
      if (phoneInput) phoneInput.value = "";
      if (pwdInput) pwdInput.value = "";
      state.authBusy = true;
      render();
      try {
        await send("/api/lock/auth/login", { phone, password }, "POST");
        if (!ctx.current()) return;
        toast("优智云家账号绑定成功，已完成首次同步");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "账号绑定失败，请核对手机号与密码", true);
      } finally {
        if (ctx.current()) {
          state.authBusy = false;
          render();
          const curForm = root.querySelector("[data-lock-login-form]");
          if (curForm) curForm.reset();
        }
      }
    }

    async function handleLogout() {
      if (!canAuth || state.authBusy) return;
      const ok = await confirm("确认解绑当前优智云家账号？解绑将停止实时推送并清除本地加密凭据（历史记录仍会保留）。");
      if (!ok || !ctx.current()) return;
      state.authBusy = true;
      render();
      try {
        await send("/api/lock/auth/logout", {}, "POST");
        if (!ctx.current()) return;
        toast("已解绑优智云家账号");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "解绑失败", true);
      } finally {
        if (ctx.current()) {
          state.authBusy = false;
          render();
        }
      }
    }

    function handleExportAuditCsv() {
      if (!state.auditItems.length) return;
      const headers = ["时间", "操作人", "操作类型", "结果", "备注"];
      const lines = [headers.map(csvCell).join(",")];
      for (const row of state.auditItems) {
        const [outLabel] = auditOutcomeMeta(row.outcome || row.status);
        const actor = row.actor_display_name || row.actor_name || row.actor_username || row.actor || row.actor_id || "系统";
        lines.push([
          fmtTime(row.ts || row.occurred_at || row.created_at || row.timestamp),
          actor,
          auditActionLabel(row.action || row.action_type),
          outLabel,
          buildAuditNote(row),
        ].map(csvCell).join(","));
      }
      const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const today = fmtTime(Date.now()).slice(0, 10);
      a.href = url;
      a.download = `lock-ops-${today}.csv`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      ctx.logExport?.("lock_audit")?.catch?.(() => {});
      toast("已导出操作记录 CSV");
    }

    function switchTab(nextTab) {
      const resolved = resolveTab(nextTab);
      if (state.tab === resolved) return;
      state.tab = resolved;
      syncTabUrl(resolved);
      render();
      loadActiveTab(false);
    }

    on(root, "click", async (ev) => {
      const tabBtn = ev.target.closest("[data-lock-tab]");
      if (tabBtn) {
        switchTab(tabBtn.dataset.lockTab);
        return;
      }

      const mediaViewBtn = ev.target.closest("[data-lock-media-view]");
      if (mediaViewBtn) {
        const nextMode = mediaViewBtn.dataset.lockMediaView === "list" ? "list" : "grid";
        if (state.mediaViewMode !== nextMode) {
          state.mediaViewMode = nextMode;
          render();
        }
        return;
      }

      const mediaBtn = ev.target.closest("[data-lock-media-id]");
      if (mediaBtn) {
        openMediaDrawer(mediaBtn.dataset.lockMediaId);
        return;
      }

      const actBtn = ev.target.closest("[data-lock-act]");
      if (actBtn && !actBtn.disabled) {
        const act = actBtn.dataset.lockAct;
        if (act === "reload") {
          await reloadAll(false);
        } else if (act === "sync") {
          await handleSync();
        } else if (act === "open-live") {
          const liveDev = currentDevice();
          if (liveDev && window.LockLivePlayer && typeof window.LockLivePlayer.open === "function") {
            const activeCall = getActiveCall();
            window.LockLivePlayer.open({
              deviceId: liveDev.device_id,
              deviceName: liveDev.name || "智能门锁",
              streamId: activeCall?.stream_id || undefined,
              canUnlock: Boolean(activeCall?.remote_unlock_allowed),
              activeCall: activeCall || null,
              showToast: (m) => toast(m),
              onUnlockClick: activeCall?.remote_unlock_allowed
                ? () => {
                    if (window.LockCallOverlay && typeof window.LockCallOverlay.openUnlockConfirm === "function") {
                      window.LockCallOverlay.showCall(activeCall, { forceShow: true });
                      window.LockCallOverlay.openUnlockConfirm(activeCall);
                    }
                  }
                : undefined,
            });
          } else {
            toast("实时猫眼组件尚未就绪，请刷新重试", true);
          }
        } else if (act === "active-snapshot") {
          await handleActiveSnapshot();
        } else if (act === "show-call") {
          const activeCall = getActiveCall();
          if (activeCall && window.LockCallOverlay && typeof window.LockCallOverlay.showCall === "function") {
            window.LockCallOverlay.showCall(activeCall);
          } else {
            toast("呼叫浮窗组件尚未就绪，请稍后重试", true);
          }
        } else if (act === "dismiss-call") {
          await handleDismissCall();
        } else if (act === "reset-events") {
          state.eventsFilterType = "";
          state.eventsIncludeBackfill = true;
          state.eventsOffset = 0;
          await loadEventsPage(false);
          render();
        } else if (act === "reload-events") {
          await loadEventsPage(false);
          render();
        } else if (act === "apply-media-filters") {
          const typeEl = root.querySelector('[data-lock-media-filter="event_type"]');
          const fromEl = root.querySelector('[data-lock-media-filter="date_from"]');
          const toEl = root.querySelector('[data-lock-media-filter="date_to"]');
          const nextFrom = (fromEl ? fromEl.value : state.mediaDateFrom).trim();
          const nextTo = (toEl ? toEl.value : state.mediaDateTo).trim();
          if (nextFrom && nextTo && nextFrom > nextTo) {
            toast("结束日期不能早于开始日期", true);
            return;
          }
          state.mediaFilterType = typeEl ? typeEl.value : state.mediaFilterType;
          state.mediaDateFrom = nextFrom;
          state.mediaDateTo = nextTo;
          await loadVisitorsData(false);
          render();
        } else if (act === "reset-media-filters") {
          state.mediaFilterType = "";
          state.mediaDateFrom = "";
          state.mediaDateTo = "";
          await loadVisitorsData(false);
          render();
        } else if (act === "save-media-settings") {
          await handleSaveMediaSettings();
        } else if (act === "reload-visitors") {
          await loadVisitorsData(false);
          render();
        } else if (act === "reload-members") {
          await loadMembersTabData(false);
          render();
        } else if (act === "create-temp-password") {
          openCreateTempPasswordPanel();
        } else if (act === "save-policy") {
          await handleSavePolicy();
        } else if (act === "reload-settings") {
          await loadSettingsTabData(false);
          render();
        } else if (act === "clear-feishu-creds") {
          await handleClearFeishuCredentials();
        } else if (act === "logout") {
          await handleLogout();
        } else if (act === "reload-audit") {
          await loadAuditData(false);
          render();
        } else if (act === "export-audit") {
          handleExportAuditCsv();
        }
        return;
      }

      const pageBtn = ev.target.closest("[data-lock-page]");
      if (pageBtn && !pageBtn.disabled) {
        const dir = pageBtn.dataset.lockPage;
        if (dir === "prev") state.eventsOffset = Math.max(0, state.eventsOffset - PAGE_SIZE);
        else if (dir === "next" && state.eventsHasMore) state.eventsOffset += PAGE_SIZE;
        await loadEventsPage(false);
        render();
        return;
      }

      const auditPageBtn = ev.target.closest("[data-lock-audit-page]");
      if (auditPageBtn && !auditPageBtn.disabled) {
        const dir = auditPageBtn.dataset.lockAuditPage;
        if (dir === "prev") state.auditOffset = Math.max(0, state.auditOffset - AUDIT_PAGE_SIZE);
        else if (dir === "next" && state.auditHasMore) state.auditOffset += AUDIT_PAGE_SIZE;
        await loadAuditData(false);
        render();
        return;
      }

      const grantBtn = ev.target.closest("[data-lock-toggle-grant]");
      if (grantBtn && !grantBtn.disabled) {
        await handleToggleGrant(grantBtn);
        return;
      }

      const saveUserBtn = ev.target.closest("[data-lock-save-user]");
      if (saveUserBtn && !saveUserBtn.disabled) {
        await handleSaveUser(saveUserBtn);
        return;
      }

      const createMemBtn = ev.target.closest("[data-lock-create-member]");
      if (createMemBtn && !createMemBtn.disabled) {
        await handleCreateMember();
        return;
      }

      const editMemBtn = ev.target.closest("[data-lock-edit-member]");
      if (editMemBtn && !editMemBtn.disabled) {
        state.editingMemberId = editMemBtn.dataset.lockEditMember || "";
        render();
        return;
      }

      const cancelMemBtn = ev.target.closest("[data-lock-cancel-member-name]");
      if (cancelMemBtn) {
        state.editingMemberId = "";
        render();
        return;
      }

      const saveMemBtn = ev.target.closest("[data-lock-save-member-name]");
      if (saveMemBtn && !saveMemBtn.disabled) {
        await handleSaveMemberName(saveMemBtn.dataset.lockSaveMemberName || "");
        return;
      }

      const delMemBtn = ev.target.closest("[data-lock-delete-member]");
      if (delMemBtn && !delMemBtn.disabled) {
        await handleDeleteMember(delMemBtn.dataset.lockDeleteMember || "", delMemBtn.dataset.memberAlias || "");
        return;
      }

      const syncAliasBtn = ev.target.closest("[data-lock-sync-alias]");
      if (syncAliasBtn && !syncAliasBtn.disabled) {
        await handleSyncAlias(syncAliasBtn);
        return;
      }

      const applySettingBtn = ev.target.closest("[data-lock-apply-setting]");
      if (applySettingBtn && !applySettingBtn.disabled) {
        await handleApplySetting(applySettingBtn);
        return;
      }

      const revokeBtn = ev.target.closest("[data-lock-revoke-passcode]");
      if (revokeBtn && !revokeBtn.disabled) {
        await handleRevokeTempPassword(revokeBtn);
      }
    });

    on(root, "change", async (ev) => {
      const target = ev.target;
      if (target.matches("[data-lock-link-member]")) {
        await handleLinkUserMember(target);
        return;
      }
      if (target.matches("[data-lock-device]")) {
        state.selectedDeviceId = target.value;
        state.eventsOffset = 0;
        await loadActiveTab(false);
        return;
      }
      if (target.matches('[data-lock-filter="type"]')) {
        state.eventsFilterType = target.value;
        state.eventsOffset = 0;
        await loadEventsPage(false);
        render();
        return;
      }
      if (target.matches('[data-lock-filter="backfill"]')) {
        state.eventsIncludeBackfill = Boolean(target.checked);
        state.eventsOffset = 0;
        await loadEventsPage(false);
        render();
        return;
      }
      if (target.matches('[data-lock-media-filter="event_type"]')) {
        state.mediaFilterType = target.value;
        return;
      }
      if (target.matches('[data-lock-media-filter="date_from"]')) {
        state.mediaDateFrom = target.value.trim();
        return;
      }
      if (target.matches('[data-lock-media-filter="date_to"]')) {
        state.mediaDateTo = target.value.trim();
        return;
      }
      if (target.matches('[data-lock-media-setting="rotation"]')) {
        const deg = Number(target.value);
        if (ROTATION_OPTIONS.includes(deg)) state.mediaSettings.rotation = deg;
        return;
      }
      if (target.matches('[data-lock-media-setting="retention"]')) {
        const days = Number(target.value);
        if (RETENTION_OPTIONS.includes(days) || days === 14) state.mediaSettings.retention = days;
        return;
      }
      if (target.matches("[data-lock-policy-field]")) {
        const field = target.dataset.lockPolicyField;
        if (field === "remote_unlock_enabled" || field === "require_vendor_pin") {
          state.policyDraft[field] = Boolean(target.checked);
          render();
        } else if (field === "call_ttl_seconds" || field === "cooldown_seconds") {
          state.policyDraft[field] = Number(target.value);
        }
        return;
      }
      if (target.matches("[data-lock-notify-cat]")) {
        const catKey = target.dataset.lockNotifyCat;
        if (!state.alertsConfigDraft) {
          state.alertsConfigDraft = {
            upload_visitor_photo_to_feishu: Boolean(state.alertsConfig?.upload_visitor_photo_to_feishu),
            lock_notify_categories: { ...(state.alertsConfig?.lock_notify_categories || {}) },
          };
        }
        state.alertsConfigDraft.lock_notify_categories[catKey] = Boolean(target.checked);
        return;
      }
      if (target.matches("[data-lock-alerts-photo]")) {
        if (!state.alertsConfigDraft) {
          state.alertsConfigDraft = {
            upload_visitor_photo_to_feishu: false,
            lock_notify_categories: { ...(state.alertsConfig?.lock_notify_categories || {}) },
          };
        }
        state.alertsConfigDraft.upload_visitor_photo_to_feishu = Boolean(target.checked);
        render();
        return;
      }
      if (target.matches('[data-lock-audit-filter="outcome"]')) {
        state.auditOutcomeFilter = target.value;
        state.auditOffset = 0;
        await loadAuditData(false);
        render();
      }
    });

    on(root, "submit", async (ev) => {
      const loginForm = ev.target.closest("[data-lock-login-form]");
      if (loginForm) {
        ev.preventDefault();
        await handleLoginSubmit(loginForm);
        return;
      }
      const alertsForm = ev.target.closest("[data-lock-alerts-form]");
      if (alertsForm) {
        ev.preventDefault();
        await handleSaveAlertsConfig(alertsForm);
      }
    });

    on(root, "keydown", async (ev) => {
      if (ev.key !== "Enter") return;
      const input = ev.target.closest("[data-lock-nick-input]");
      if (!input) return;
      ev.preventDefault();
      const btn = input.closest(".lock-inline-edit")?.querySelector("[data-lock-save-user]");
      if (btn && !btn.disabled) await handleSaveUser(btn);
    });

    on(window, "popstate", () => {
      const urlTab = readTabFromUrl();
      if (urlTab !== state.tab) {
        state.tab = urlTab;
        render();
        loadActiveTab(false);
      }
    });

    const rawInitialTab = new URLSearchParams(location.search).get("tab");
    if (rawInitialTab && rawInitialTab.trim().toLowerCase() !== state.tab) {
      syncTabUrl(state.tab);
    }

    await reloadAll(false);

    ctx.live?.watch({
      events: ["lock.*"],
      seconds: 60,
      run: async ({ initial, events, manual, signal }) => {
        if (initial && !events.length && !manual) return;
        if (isEditingInput() || state.syncing || state.authBusy || state.savingUserKey || state.mediaSettingsSaving || state.policySaving || state.savingSettingKey || state.alertsSaving || state.snapshotting) return;
        if (state.tab === "members" || state.tab === "settings") return;
        await reloadAll(true, signal);
      },
    });
  };
})();

