/* PC Admin Smart Lock Center (LOCK-P2/P3/P4/P5 native console: monitor, visitor snapshots, security gates, explicit grants, passkeys & tamper-evident audit) */
(() => {
  "use strict";

  const pages = (window.AdminPages = window.AdminPages || {});
  const esc = (...args) => SmartHomeUI.escHtml(...args);

  const TABS = [
    ["overview", "门锁总览"],
    ["events", "开锁与事件记录"],
    ["visitors", "访客记录与抓拍"],
    ["members", "家庭成员映射"],
    ["security", "安全策略与授权"],
    ["audit", "门锁审计日志"],
    ["auth", "账号授权与连接"],
  ];
  const VALID_TABS = new Set(TABS.map(([k]) => k));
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
    ["failed", "拒绝或失败"],
  ];

  const AUDIT_ACTION_LABELS = {
    remote_unlock: "远程授权开锁",
    remote_unlock_begin: "发起远程开锁挑战",
    remote_unlock_complete: "确认远程开锁",
    remote_unlock_attempt: "远程开锁尝试",
    remote_unlock_execute: "执行远程开锁",
    unlock: "远程开锁",
    policy_update: "更新门锁安全策略",
    update_policy: "更新门锁安全策略",
    grant_update: "变更远程开锁显式授权",
    grant_granted: "授予远程开锁权限",
    grant_revoked: "撤销远程开锁权限",
    grant_set: "变更远程开锁显式授权",
    webauthn_register: "注册通行密钥",
    webauthn_register_begin: "发起通行密钥注册",
    webauthn_register_complete: "完成通行密钥注册",
    webauthn_delete: "移除通行密钥",
    webauthn_verify: "生物识别强验证",
    call_dismiss: "忽略访客门铃呼叫",
    call_ring: "访客门铃呼叫触发",
    call_expired: "访客门铃呼叫超时",
    media_delete: "删除本地抓拍",
    media_settings_update: "更新抓拍与画面设置",
    auth_login: "优智云家账号授权登录",
    auth_logout: "优智云家账号登出解绑",
    sync: "手动同步门锁台账",
    user_nickname_update: "更新本地家庭成员备注",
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

  const VISITOR_EVENT_TYPES = new Set(["doorbell_ring", "human_wandering", "active_monitor"]);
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
  const LKSET_FEATURE_LABELS = {
    fingerprint: "指纹识别",
    face: "3D 人脸",
    palm_vein: "掌静脉",
    password: "密码开锁",
    temp_password: "临时密码",
    card: "门禁卡 / NFC",
    nfc: "NFC",
    peephole: "电子猫眼",
    cat_eye: "电子猫眼",
    video: "猫眼视频",
    intercom: "语音对讲",
    doorbell: "门铃呼叫",
    remote_unlock: "门铃远程开锁",
    wandering: "门口徘徊检测",
    human_detect: "人形侦测",
    pir: "人体红外",
    anti_lock: "电子反锁",
    deadbolt: "电子反锁",
    door_sensor: "门磁检测",
    indoor_screen: "室内彩屏",
    wifi: "Wi-Fi 联网",
    ble: "蓝牙连接",
    bluetooth: "蓝牙连接",
    tamper_alarm: "防撬告警",
    duress_alarm: "防挟持告警",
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
    online: ["在线", "green", "设备在线，可正常上报"],
    sleeping: ["休眠", "blue", "低功耗门锁正常休眠，非离线"],
    offline: ["离线", "red", "设备上报离线，请检查网络或电量"],
    unknown: ["未知", "gray", "等待首次同步或事件上报"],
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

  function isVisitorEvent(ev) {
    if (!ev) return false;
    return VISITOR_EVENT_TYPES.has(String(ev.normalized_type || "")) || Boolean(ev.has_image || ev.has_media);
  }

  function batteryDisplay(dev) {
    if (!dev) return { text: "设备未上报", tone: "gray", sub: "暂无锁体电量信息" };
    if (dev.battery_pct !== null && dev.battery_pct !== undefined && !Number.isNaN(Number(dev.battery_pct))) {
      const pct = Number(dev.battery_pct);
      const tone = pct <= 10 ? "red" : (pct <= 20 || dev.low_battery ? "amber" : "green");
      const sub = pct <= 20 || dev.low_battery ? "电量偏低，请及时更换或充电" : "锁体电量正常";
      return { text: `${pct}%`, tone, sub };
    }
    if (dev.low_battery === true) {
      return { text: "电量偏低", tone: "amber", sub: "设备触发低电量提醒（未上报精确百分比）" };
    }
    return { text: "设备未上报", tone: "gray", sub: "云端接口未返回电量百分比，不臆测数值" };
  }

  function peepholeBatteryDisplay(dev) {
    const val = dev?.battery_peephole_pct;
    if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) return null;
    const pct = Number(val);
    const tone = pct <= 10 ? "red" : (pct <= 20 ? "amber" : "green");
    const sub = pct <= 20 ? "猫眼电量偏低，建议尽快充电" : "猫眼电池状态正常";
    return { text: `${pct}%`, tone, sub };
  }

  function wifiRssiDisplay(dev) {
    const val = dev?.wifi_rssi;
    if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) return null;
    const rssi = Math.round(Number(val));
    if (rssi >= -60) return { text: `${rssi} dBm`, label: "信号强", tone: "green" };
    if (rssi >= -75) return { text: `${rssi} dBm`, label: "信号良", tone: "blue" };
    return { text: `${rssi} dBm`, label: "信号偏弱", tone: "amber" };
  }

  function extractFeatureLabels(rawFeatures) {
    const out = [];
    const seen = new Set();
    const pushItem = (rawKey, customLabel = "") => {
      const k = String(rawKey || "").trim();
      const lower = k.toLowerCase();
      const label = String(customLabel || "").trim() || (Object.hasOwn(LKSET_FEATURE_LABELS, lower) ? LKSET_FEATURE_LABELS[lower] : k);
      if (!label || seen.has(label)) return;
      seen.add(label);
      out.push(label);
    };
    if (Array.isArray(rawFeatures)) {
      for (const item of rawFeatures) {
        if (typeof item === "string") pushItem(item);
        else if (item && typeof item === "object") {
          if (item.enabled === false || item.supported === false) continue;
          pushItem(item.key || item.code || item.name || item.id, item.label || item.title || "");
        }
      }
    } else if (rawFeatures && typeof rawFeatures === "object") {
      if (Array.isArray(rawFeatures.features)) return extractFeatureLabels(rawFeatures.features);
      if (Array.isArray(rawFeatures.flags)) return extractFeatureLabels(rawFeatures.flags);
      for (const [k, v] of Object.entries(rawFeatures)) {
        if (k === "raw" || k === "hex" || k === "bitmap" || k === "updated_at") continue;
        if (v === true || v === 1) pushItem(k);
        else if (v && typeof v === "object" && v.enabled !== false && v.supported !== false) {
          pushItem(k, v.label || v.title || "");
        }
      }
    }
    return out;
  }

  function fetchStatusMeta(rawStatus) {
    const k = String(rawStatus || "ready").trim().toLowerCase();
    return Object.hasOwn(FETCH_STATUS_MAP, k) ? FETCH_STATUS_MAP[k] : [rawStatus || "未知", "gray"];
  }

  function controlModeMeta(status, policy, grantedCount) {
    const explicit = String(status?.control_mode || "").trim().toLowerCase();
    if (explicit === "remote_unlock_ready" || explicit === "doorbell_unlock_ready") return ["门铃授权开锁就绪", "green"];
    if (explicit === "gates_pending") return ["门控待开启", "amber"];
    if (explicit) return ["状态监控中", "blue"];

    const pol = status?.unlock_policy || status?.policy || policy || null;
    if (pol) {
      const enabled = Boolean(pol.remote_unlock_enabled);
      const verified = Boolean(pol.hardware_verified);
      if (enabled && verified) {
        if (grantedCount === 0) return ["门控待开启", "amber"];
        return ["门铃授权开锁就绪", "green"];
      }
      if (enabled || verified) return ["门控待开启", "amber"];
    }
    return ["状态监控中", "blue"];
  }

  function wsDisplay(ws, authorized) {
    if (!authorized) return ["未绑定", "gray", "绑定账号后自动建立实时推送长连"];
    if (ws?.connected) {
      const sub = `心跳 ${ws.pong_received ?? 0}/${ws.ping_sent ?? 0} · 推送 ${ws.event_notify_count ?? 0} 条`;
      return ["长连正常", "green", sub];
    }
    if (ws?.running) {
      const sub = ws.last_error ? `最近异常：${ws.last_error}` : `已重连 ${ws.reconnect_count ?? 0} 次`;
      return ["重连中", "amber", sub];
    }
    return ["未连接", "red", ws?.last_error || "WebSocket 监听未运行"];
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
      direction: String(raw.direction || ""),
      actorName: String(raw.actor_name || raw.user_display_name || "").trim(),
      fetchStatus,
      fetchStatusLabel,
      fetchStatusTone,
      userDisplayName: String(raw.user_display_name || raw.actor_name || ""),
      mimeType: String(raw.mime_type || raw.content_type || ""),
    };
  }

  function parseMediaSettings(raw) {
    const obj = raw && typeof raw === "object" ? raw : {};
    let rotationKey = "rotation";
    for (const k of ["rotation", "rotation_deg", "rotate_deg", "orientation_deg", "orientation", "camera_rotation", "peephole_rotation"]) {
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
      hardware_verified: false,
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
      hardware_verified: Boolean(obj.hardware_verified),
      require_vendor_pin: obj.require_vendor_pin === undefined ? true : Boolean(obj.require_vendor_pin),
      call_ttl_seconds: Number.isFinite(ttl) && ttl >= 30 && ttl <= 90 ? Math.round(ttl) : 60,
      cooldown_seconds: Number.isFinite(cd) && cd >= 5 && cd <= 60 ? Math.round(cd) : 10,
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
      role: String(raw.role || ""),
      granted: Boolean(raw.granted),
      granted_by: String(raw.granted_by || ""),
      granted_at: raw.granted_at || null,
    };
  }

  function normalizeCredentialRow(raw) {
    if (!raw || typeof raw !== "object") return null;
    const id = String(raw.id ?? raw.credential_id ?? "").trim();
    if (!id) return null;
    return {
      id,
      label: String(raw.label || raw.name || "通行密钥"),
      created_at: raw.created_at || null,
      last_used_at: raw.last_used_at || null,
      sign_count: Number.isFinite(Number(raw.sign_count)) ? Number(raw.sign_count) : 0,
    };
  }

  function roleLabel(role) {
    const k = String(role || "").toLowerCase();
    return Object.hasOwn(ROLE_LABELS, k) ? ROLE_LABELS[k] : (role || "—");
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

  function b64uToBytes(input) {
    if (input instanceof Uint8Array) return input;
    if (input instanceof ArrayBuffer) return new Uint8Array(input);
    const helper = window.LockWebAuthnHelper;
    if (helper && typeof helper.base64urlToBuffer === "function") {
      return new Uint8Array(helper.base64urlToBuffer(input));
    }
    if (helper && typeof helper.decodeBase64Url === "function") {
      return new Uint8Array(helper.decodeBase64Url(input));
    }
    const s = String(input || "").replace(/-/g, "+").replace(/_/g, "/");
    const pad = s.length % 4 ? "=".repeat(4 - (s.length % 4)) : "";
    const bin = atob(s + pad);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function bytesToB64u(buf) {
    const helper = window.LockWebAuthnHelper;
    if (helper && typeof helper.bufferToBase64url === "function") {
      return helper.bufferToBase64url(buf);
    }
    if (helper && typeof helper.encodeBase64Url === "function") {
      return helper.encodeBase64Url(buf);
    }
    const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf || 0);
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function prepareWebAuthnCreationOptions(beginRes) {
    const helper = window.LockWebAuthnHelper;
    const rawPk = beginRes?.publicKey || beginRes?.options?.publicKey || beginRes?.options || beginRes;
    if (helper && typeof helper.prepareCreationOptions === "function") {
      return helper.prepareCreationOptions(rawPk);
    }
    const pk = { ...rawPk };
    if (pk.challenge) pk.challenge = b64uToBytes(pk.challenge);
    if (pk.user && pk.user.id) {
      pk.user = { ...pk.user, id: b64uToBytes(pk.user.id) };
    }
    if (Array.isArray(pk.excludeCredentials)) {
      pk.excludeCredentials = pk.excludeCredentials.map((c) => ({
        ...c,
        id: b64uToBytes(c.id),
      }));
    }
    return pk;
  }

  function serializeWebAuthnAttestation(cred) {
    const helper = window.LockWebAuthnHelper;
    if (helper && typeof helper.serializeAttestation === "function") {
      return helper.serializeAttestation(cred);
    }
    if (helper && typeof helper.serializeCreationCredential === "function") {
      return helper.serializeCreationCredential(cred);
    }
    const resp = cred.response || {};
    const transports = typeof resp.getTransports === "function" ? resp.getTransports() : [];
    return {
      id: cred.id,
      rawId: bytesToB64u(cred.rawId),
      type: cred.type || "public-key",
      response: {
        attestationObject: bytesToB64u(resp.attestationObject),
        clientDataJSON: bytesToB64u(resp.clientDataJSON),
        transports,
      },
      clientExtensionResults: typeof cred.getClientExtensionResults === "function" ? cred.getClientExtensionResults() : {},
    };
  }

  function csvCell(v) {
    const s = String(v ?? "");
    return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  }

  function readTabFromUrl() {
    const tab = new URLSearchParams(location.search).get("tab");
    return tab && VALID_TABS.has(tab) ? tab : "overview";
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
    const canAuth = can("system.manage") && canManage;
    const canPolicyEdit = can("system.manage") && canManage;
    const canRemote = can("lock.remote_unlock");

    const state = {
      tab: readTabFromUrl(),
      status: null,
      activeCall: null,
      activeCallFetchedAt: 0,
      callDismissing: false,
      selectedDeviceId: "",
      deviceDetail: null,
      totalStoredEventsLabel: "—",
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
      visitorEvents: [],
      visitorsLoading: false,
      visitorsError: "",
      mediaSettings: { rotation: 0, retention: 7 },
      mediaSettingsKeys: { rotationKey: "rotation", retentionKey: "retention_days" },
      mediaSettingsSaving: false,
      users: [],
      usersLoading: false,
      usersError: "",
      policy: defaultPolicy(),
      policyDraft: defaultPolicy(),
      policyLoading: false,
      policyError: "",
      policySaving: false,
      grants: [],
      grantsLoaded: false,
      grantsLoading: false,
      grantsError: "",
      togglingGrantId: "",
      credentials: [],
      credentialsLoading: false,
      credentialsError: "",
      deletingCredId: "",
      registeringPasskey: false,
      auditItems: [],
      auditTotal: 0,
      auditHasMore: false,
      auditOffset: 0,
      auditOutcomeFilter: "",
      auditChainValid: null,
      auditChainChecked: 0,
      auditChainError: "",
      auditLoading: false,
      auditError: "",
      wsHealth: null,
      wsLoading: false,
      wsError: "",
      syncing: false,
      authBusy: false,
      savingUserKey: "",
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
          if (state.status?.overview?.active_call) state.status.overview.active_call = null;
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
          state.totalStoredEventsLabel = "0 条";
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

    async function loadOverviewData(background = false, signal = null) {
      const dev = currentDevice();
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      if (!dev) {
        state.deviceDetail = null;
        state.totalStoredEventsLabel = "0 条";
        return;
      }
      const did = encodeURIComponent(dev.device_id);
      const needPolicy = !(state.status?.unlock_policy || state.status?.policy);
      const [detailRes, countRes, policyRes, grantsRes] = await Promise.all([
        readFn(`/api/lock/devices/${did}`).catch(() => null),
        readFn(`/api/lock/devices/${did}/events?limit=200&offset=0&include_backfill=true`).catch(() => null),
        needPolicy ? readFn("/api/lock/policy").catch(() => null) : Promise.resolve(null),
        canManage ? readFn("/api/lock/grants").catch(() => null) : Promise.resolve(null),
      ]);
      if (!ctx.current()) return;
      if (detailRes?.device) state.deviceDetail = detailRes.device;
      if (detailRes?.active_call) {
        state.activeCall = detailRes.active_call;
        state.activeCallFetchedAt = Date.now();
      }
      if (policyRes) {
        const pol = normalizePolicy(policyRes);
        state.policy = pol;
        if (!state.policySaving) state.policyDraft = { ...pol };
      }
      if (grantsRes) {
        const rawGrants = Array.isArray(grantsRes.items)
          ? grantsRes.items
          : (Array.isArray(grantsRes.grants) ? grantsRes.grants : (Array.isArray(grantsRes.users) ? grantsRes.users : []));
        state.grants = rawGrants.map(normalizeGrantRow).filter(Boolean);
        state.grantsLoaded = true;
      }
      if (countRes && Array.isArray(countRes.items)) {
        const n = countRes.items.length;
        state.totalStoredEventsLabel = n >= 200 ? "200+ 条" : `${n} 条`;
      } else if (state.deviceDetail?.recent_events) {
        state.totalStoredEventsLabel = `${state.deviceDetail.recent_events.length} 条`;
      }
    }

    async function loadEventsData(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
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

        const eventsReq = dev
          ? readFn(`/api/lock/devices/${encodeURIComponent(dev.device_id)}/events?limit=60&offset=0&include_backfill=true`).catch(() => ({ items: [] }))
          : Promise.resolve({ items: [] });

        const [mediaRes, eventsRes] = await Promise.all([
          readFn(`/api/lock/media?${mediaQs}`),
          eventsReq,
        ]);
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

        state.visitorEvents = (eventsRes?.items || []).filter(isVisitorEvent);
        state.visitorsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.visitorsError = err?.message || "加载访客抓拍与记录失败";
      } finally {
        if (ctx.current()) state.visitorsLoading = false;
      }
    }

    async function loadUsersData(background = false) {
      const dev = currentDevice();
      if (!dev) {
        state.users = [];
        return;
      }
      if (!background) {
        state.usersLoading = true;
        state.usersError = "";
        render();
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p) : get(p));
      try {
        const res = await readFn(`/api/lock/devices/${did}/users`);
        if (!ctx.current()) return;
        state.users = res?.items || [];
        state.usersError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.usersError = err?.message || "加载家庭成员槽位失败";
      } finally {
        if (ctx.current()) state.usersLoading = false;
      }
    }

    async function loadWsHealthData(background = false) {
      if (!background) {
        state.wsLoading = true;
        state.wsError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p) : get(p));
      try {
        const res = await readFn("/api/lock/health/ws?limit=50");
        if (!ctx.current()) return;
        state.wsHealth = res;
        state.wsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.wsError = err?.message || "加载 WebSocket 健康日志失败";
      } finally {
        if (ctx.current()) state.wsLoading = false;
      }
    }

    async function loadSecurityData(background = false, signal = null) {
      if (!background) {
        state.policyLoading = true;
        state.grantsLoading = canManage;
        state.credentialsLoading = true;
        state.policyError = "";
        state.grantsError = "";
        state.credentialsError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      const [policyOutcome, grantsOutcome, credsOutcome] = await Promise.allSettled([
        readFn("/api/lock/policy"),
        canManage ? readFn("/api/lock/grants") : Promise.resolve(null),
        readFn("/api/lock/webauthn/credentials"),
      ]);
      if (!ctx.current()) return;

      if (policyOutcome.status === "fulfilled" && policyOutcome.value) {
        const pol = normalizePolicy(policyOutcome.value);
        state.policy = pol;
        if (!state.policySaving) state.policyDraft = { ...pol };
        state.policyError = "";
      } else if (policyOutcome.status === "rejected" && !background) {
        state.policyError = policyOutcome.reason?.message || "加载门锁安全策略失败";
      }

      if (canManage) {
        if (grantsOutcome.status === "fulfilled" && grantsOutcome.value) {
          const gRes = grantsOutcome.value;
          const rawGrants = Array.isArray(gRes.items)
            ? gRes.items
            : (Array.isArray(gRes.grants) ? gRes.grants : (Array.isArray(gRes.users) ? gRes.users : []));
          state.grants = rawGrants.map(normalizeGrantRow).filter(Boolean);
          state.grantsLoaded = true;
          state.grantsError = "";
        } else if (grantsOutcome.status === "rejected" && !background) {
          state.grantsError = grantsOutcome.reason?.message || "加载显式授权列表失败";
        }
      } else {
        state.grants = [];
        state.grantsError = "";
      }

      if (credsOutcome.status === "fulfilled" && credsOutcome.value) {
        const cRes = credsOutcome.value;
        const rawCreds = Array.isArray(cRes.credentials)
          ? cRes.credentials
          : (Array.isArray(cRes.items) ? cRes.items : []);
        state.credentials = rawCreds.map(normalizeCredentialRow).filter(Boolean);
        state.credentialsError = "";
      } else if (credsOutcome.status === "rejected" && !background) {
        state.credentialsError = credsOutcome.reason?.message || "加载通行密钥列表失败";
      }

      state.policyLoading = false;
      state.grantsLoading = false;
      state.credentialsLoading = false;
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

        const chainObj = res?.hash_chain || res?.chain || res?.integrity || null;
        const validRaw =
          res?.chain_valid ??
          res?.hash_chain_valid ??
          chainObj?.valid ??
          chainObj?.ok ??
          res?.verified ??
          null;
        state.auditChainValid = typeof validRaw === "boolean" ? validRaw : null;
        const checkedNum = Number(
          res?.chain_checked ??
          res?.verified_count ??
          chainObj?.checked ??
          chainObj?.verified_count ??
          chainObj?.count ??
          res?.total ??
          state.auditItems.length
        );
        state.auditChainChecked = Number.isFinite(checkedNum) ? checkedNum : state.auditItems.length;
        state.auditChainError = String(res?.chain_error || chainObj?.error || chainObj?.detail || "");
        state.auditError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.auditError = err?.message || "加载门锁审计日志失败";
      } finally {
        if (ctx.current()) state.auditLoading = false;
      }
    }

    async function loadActiveTab(background = false, signal = null) {
      const seq = ++renderSeq;
      if (state.tab === "overview") {
        await loadOverviewData(background, signal);
      } else if (state.tab === "events") {
        await loadEventsData(background, signal);
      } else if (state.tab === "visitors") {
        await loadVisitorsData(background, signal);
      } else if (state.tab === "members") {
        await loadUsersData(background);
      } else if (state.tab === "security") {
        await loadSecurityData(background, signal);
      } else if (state.tab === "audit") {
        await loadAuditData(background, signal);
      } else if (state.tab === "auth") {
        await loadWsHealthData(background);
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

    function renderEventRows(items) {
      return items
        .map((ev) => {
          const [typeLabel, typeTone] = eventTypeMeta(ev.normalized_type);
          const memberText = ev.user_display_name || (ev.user_slot_id ? `槽位 #${ev.user_slot_id}` : "—");
          const sourceHtml = ev.is_backfill
            ? badge("历史补发", "gray")
            : badge("实时", "green") + (ev.is_out_of_order ? ` ${badge("乱序", "amber")}` : "");
          const mediaHtml = ev.has_image
            ? badge("含图", "blue")
            : (ev.has_media ? badge("含媒体", "gray") : `<span class="pc-muted">—</span>`);
          return `<tr>
            <td>${esc(fmtTime(ev.event_created_at || ev.platform_received_at))}</td>
            <td>${badge(typeLabel, typeTone)}</td>
            <td>${esc(authMethodLabel(ev.auth_method))}</td>
            <td>${esc(directionLabel(ev.direction))}</td>
            <td class="lock-wrap-cell">${esc(memberText)}</td>
            <td>${sourceHtml}</td>
            <td>${mediaHtml}</td>
          </tr>`;
        })
        .join("");
    }

    function resolvedGrantedCount() {
      const explicit = state.status?.granted_count ?? state.status?.explicit_grants_count ?? state.status?.unlock_grants_count;
      if (explicit !== null && explicit !== undefined && Number.isFinite(Number(explicit))) {
        return Number(explicit);
      }
      if (state.grantsLoaded) {
        return state.grants.filter((g) => g.granted).length;
      }
      return null;
    }

    function renderTopBar() {
      const status = state.status;
      const devices = status?.devices || [];
      const dev = currentDevice();
      const [modeLabel, modeTone] = controlModeMeta(status, state.policy, resolvedGrantedCount());
      const statusBadge = badge(modeLabel, modeTone);
      const deviceControl =
        devices.length > 1
          ? `<label class="lock-device-pill"><span>当前门锁</span><select data-lock-device aria-label="选择智能门锁">
              ${devices.map((d) => `<option value="${esc(d.device_id)}"${d.device_id === dev?.device_id ? " selected" : ""}>${esc(d.name || d.device_id)}</option>`).join("")}
            </select>${statusBadge}</label>`
          : dev
            ? `<span class="lock-device-pill"><strong>${esc(dev.name || "智能门锁")}</strong>${statusBadge}</span>`
            : `<span class="lock-device-pill">${statusBadge}</span>`;

      return `<section class="pc-box">
        <div class="lock-head-bar">
          <div class="pc-tabs lock-tabs" role="tablist" aria-label="智能门锁功能视图">
            ${TABS.map(([k, label]) =>
              `<button type="button" role="tab" aria-pressed="${state.tab === k ? "true" : "false"}" data-lock-tab="${esc(k)}">${esc(label)}</button>`
            ).join("")}
          </div>
          <span class="pc-push"></span>
          ${deviceControl}
          ${canManage && status?.authorized ? `<button type="button" class="pc-btn primary" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "手动同步"}</button>` : ""}
          <button type="button" class="pc-btn" data-lock-act="reload">刷新</button>
        </div>
      </section>`;
    }

    function renderUnboundPrompt() {
      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>尚未绑定智能门锁账号</h2>
          ${badge("未授权", "gray")}
        </div>
        <p class="pc-muted">请先前往「账号授权与连接」绑定优智云家（KiwiOT）家庭共享子账号。绑定成功后将自动同步门锁台账、历史开锁记录、访客抓拍与实时 WebSocket 事件推送。</p>
        <div>
          <button type="button" class="pc-btn primary" data-lock-tab="auth">前往账号授权</button>
        </div>
      </section>`;
    }

    function renderOverviewTab() {
      const status = state.status;
      const dev = state.deviceDetail || currentDevice();
      if (!status?.authorized && !dev) {
        return renderUnboundPrompt();
      }
      if (!dev) {
        return `<section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>未发现门锁设备</h2>
            ${canManage ? `<button type="button" class="pc-btn primary" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "立即同步"}</button>` : ""}
          </div>
          <p class="pc-muted">当前已授权账号下暂未同步到门锁设备，请确认该账号在「优智云家」App 中已具备门锁家庭共享权限，然后点击「立即同步」。</p>
        </section>`;
      }

      const [lockLabel, lockTone] = LOCK_STATE_MAP[dev.lock_state] || LOCK_STATE_MAP.unknown;
      const lockSourceText = dev.lock_state_source === "event_inferred" ? "事件推断" : (dev.lock_state_source || "事件推断");
      const [connLabel, connTone, connHint] = CONNECTION_MAP[dev.connection_state] || CONNECTION_MAP.unknown;
      const [doorLabel, doorTone] = DOOR_STATE_MAP[dev.door_state] || DOOR_STATE_MAP.unknown;
      const batt = batteryDisplay(dev);
      const peepBatt = peepholeBatteryDisplay(dev);
      const wifiInfo = wifiRssiDisplay(dev);
      const featureLabels = extractFeatureLabels(dev.lkset_features);
      const [wsLabel, wsTone, wsSub] = wsDisplay(status?.ws, status?.authorized);
      const recentEvents = state.deviceDetail?.recent_events || [];
      const userCount = state.deviceDetail?.user_count ?? (state.deviceDetail?.users?.length ?? 0);
      const alerts = status?.alerts || [];

      const pol = status?.unlock_policy || status?.policy || state.policy || defaultPolicy();
      const grantedCount = resolvedGrantedCount();
      const [modeLabel, modeTone] = controlModeMeta(status, pol, grantedCount);
      const grantBadgeHtml =
        grantedCount === null
          ? badge("需管理员核验", "gray")
          : grantedCount > 0
            ? badge(`${grantedCount} 人已授权`, "green")
            : badge("0 人已授权", "amber");
      const grantSubText =
        grantedCount === null
          ? "查看显式授权列表需具备全局「管理智能门锁」权限"
          : grantedCount > 0
            ? "已配置显式授权家庭成员，呼叫窗口内经强验证可开锁"
            : "尚未向任何成员显式授权（含超级管理员亦需显式授予）";

      const alertBox = alerts.length
        ? `<section class="pc-box pc-stack">
            <div class="pc-toolbar">
              <h2>当前门锁提醒</h2>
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
        ? `<div class="lock-notice lock-notice-warn">
            <span>最近一次同步异常：${esc(status.last_sync_error)}</span>
          </div>`
        : "";

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>实时状态总览</h2>
            <span class="pc-muted">以下状态基于云端台账同步与实时 WebSocket 推送聚合</span>
          </div>
          <div class="pc-facts">
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">锁状态（${esc(lockSourceText)}）</span>
              <div class="lock-kpi-value">${badge(lockLabel, lockTone)}</div>
              <span class="lock-kpi-sub">来源：${esc(lockSourceText)} · 门状态：${esc(doorLabel)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">连接状态</span>
              <div class="lock-kpi-value">${badge(connLabel, connTone)}</div>
              <span class="lock-kpi-sub">${esc(connHint)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">锁体电量</span>
              <div class="lock-kpi-value">${badge(batt.text, batt.tone)}</div>
              <span class="lock-kpi-sub">${esc(batt.sub)}</span>
            </div>
            ${peepBatt ? `<div class="lock-kpi-card">
              <span class="lock-kpi-label">猫眼电量</span>
              <div class="lock-kpi-value">${badge(peepBatt.text, peepBatt.tone)}</div>
              <span class="lock-kpi-sub">${esc(peepBatt.sub)}</span>
            </div>` : ""}
            ${wifiInfo ? `<div class="lock-kpi-card">
              <span class="lock-kpi-label">Wi-Fi 信号</span>
              <div class="lock-kpi-value">${badge(wifiInfo.text, wifiInfo.tone)}</div>
              <span class="lock-kpi-sub">无线链路：${esc(wifiInfo.label)}</span>
            </div>` : ""}
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">WebSocket 长连状态</span>
              <div class="lock-kpi-value">${badge(wsLabel, wsTone)}</div>
              <span class="lock-kpi-sub">${esc(wsSub)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">历史事件数</span>
              <div class="lock-kpi-value">${esc(state.totalStoredEventsLabel)}</div>
              <span class="lock-kpi-sub">已识别凭证槽位 ${esc(String(userCount))} 个</span>
            </div>
          </div>
          ${syncErrBox}
        </section>
        ${alertBox}
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>远程开锁就绪检查清单</h2>
            ${badge(modeLabel, modeTone)}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-tab="security">前往安全策略与授权</button>
          </div>
          <div class="lock-checklist">
            <div class="lock-checklist-item">
              <div class="lock-checklist-head">
                <span>1. 全局总开关</span>
                ${pol.remote_unlock_enabled ? badge("已开启", "green") : badge("未开启", "amber")}
              </div>
              <span class="lock-checklist-sub">${pol.remote_unlock_enabled ? "已允许经授权成员在真实门铃呼叫窗口内发起开锁" : "默认关闭，仅用于状态监控与访客抓拍"}</span>
            </div>
            <div class="lock-checklist-item">
              <div class="lock-checklist-head">
                <span>2. 实机核验状态</span>
                ${pol.hardware_verified ? badge("已实机核验", "green") : badge("未核验", "amber")}
              </div>
              <span class="lock-checklist-sub">${pol.hardware_verified ? "已完成真实门铃呼叫与协议链路实机核验" : "未完成实机核验前服务端一律拦截开锁指令"}</span>
            </div>
            <div class="lock-checklist-item">
              <div class="lock-checklist-head">
                <span>3. 显式成员授权人数</span>
                ${grantBadgeHtml}
              </div>
              <span class="lock-checklist-sub">${esc(grantSubText)}</span>
            </div>
          </div>
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>设备台账详情</h2>
            <span class="pc-push"></span>
            ${canManage && status?.authorized ? `<button type="button" class="pc-btn" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "手动同步台账"}</button>` : ""}
          </div>
          <dl class="lock-meta-grid">
            <div><dt>设备名称</dt><dd>${esc(dev.name || "—")}</dd></div>
            <div><dt>设备型号 / 产品 ID</dt><dd>${esc(dev.model || dev.product_id || "—")}</dd></div>
            <div><dt>产品标识（pk）</dt><dd class="lock-mono">${esc(dev.product_key || "—")}</dd></div>
            <div><dt>固件版本</dt><dd>${esc(dev.firmware_version || "未上报")}</dd></div>
            <div><dt>锁体电量</dt><dd>${badge(batt.text, batt.tone)}</dd></div>
            ${peepBatt ? `<div><dt>猫眼电量</dt><dd>${badge(peepBatt.text, peepBatt.tone)}</dd></div>` : ""}
            ${wifiInfo ? `<div><dt>Wi-Fi 信号</dt><dd>${badge(`${wifiInfo.text} · ${wifiInfo.label}`, wifiInfo.tone)}</dd></div>` : ""}
            <div><dt>所属家庭分组</dt><dd>${esc(dev.group_name || "—")}</dd></div>
            <div><dt>门磁状态</dt><dd>${badge(doorLabel, doorTone)}</dd></div>
            <div><dt>最近同步时间</dt><dd>${esc(fmtTime(status?.last_sync_at || dev.updated_at))}</dd></div>
            <div><dt>最近事件时间</dt><dd>${esc(fmtTime(dev.last_event_at))}</dd></div>
          </dl>
          <div class="pc-toolbar">
            <span class="pc-muted">硬件能力位图摘要</span>
            <div class="lock-feature-chips">
              ${featureLabels.length
                ? featureLabels.map((lbl) => badge(lbl, "blue")).join("")
                : badge("待 WS 能力回读", "gray")}
            </div>
          </div>
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>最近 10 条事件速览</h2>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-tab="visitors">查看访客抓拍</button>
            <button type="button" class="pc-btn" data-lock-tab="events">查看全部记录</button>
          </div>
          ${recentEvents.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>发生时间</th>
                      <th>事件类型</th>
                      <th>开锁方式</th>
                      <th>方向</th>
                      <th>家庭成员备注</th>
                      <th>来源</th>
                      <th>含图标记</th>
                    </tr>
                  </thead>
                  <tbody>${renderEventRows(recentEvents)}</tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂无门锁事件记录，可点击「手动同步」拉取历史日志。</div>`}
        </section>
      `;
    }

    function renderEventsTab() {
      const dev = currentDevice();
      if (!state.status?.authorized && !dev) return renderUnboundPrompt();
      if (!dev) {
        return `<section class="pc-box"><div class="pc-empty">当前暂无可用门锁设备</div></section>`;
      }
      const pageNum = Math.floor(state.eventsOffset / PAGE_SIZE) + 1;
      const body = state.eventsLoading
        ? `<div class="pc-empty">正在读取开锁与事件记录…</div>`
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
                      <th>家庭成员备注</th>
                      <th>来源</th>
                      <th>含图标记</th>
                    </tr>
                  </thead>
                  <tbody>${renderEventRows(state.events)}</tbody>
                </table>
              </div>
              <div class="pc-pages">
                <span class="pc-muted">第 ${esc(String(pageNum))} 页 · 当前显示 ${esc(String(state.events.length))} 条</span>
                <button type="button" class="pc-btn" data-lock-page="prev"${state.eventsOffset <= 0 ? " disabled" : ""}>上一页</button>
                <button type="button" class="pc-btn" data-lock-page="next"${!state.eventsHasMore ? " disabled" : ""}>下一页</button>
              </div>`
            : `<div class="pc-empty">当前筛选条件下暂无记录</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>开锁与事件记录</h2>
          <span class="pc-muted">北京时间 · 实时推送与历史补发分明标识</span>
        </div>
        <div class="pc-toolbar">
          <label class="pc-field">
            <span>事件类型</span>
            <select data-lock-filter="type">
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
          <button type="button" class="pc-btn" data-lock-act="reload-events">刷新列表</button>
        </div>
        ${body}
      </section>`;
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
            <span class="pc-push"></span>
            <span class="pc-muted">仅作用于 SmartHome 本地抓拍落盘与展示</span>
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
                    <span>${item.actorName ? `成员 / 访客：${esc(item.actorName)}` : ""}</span>
                    ${badge(item.fetchStatusLabel, item.fetchStatusTone)}
                  </div>`
                : ""}
              <div class="lock-media-meta">
                <span>${esc(specText)}</span>
                <span>点击查看原图</span>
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
              <th>获取状态</th>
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
        ? `<div class="pc-empty">正在读取本地访客抓拍…</div>`
        : state.visitorsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.visitorsError)}</span></div>`
          : state.mediaItems.length
            ? (state.mediaViewMode === "list" ? renderMediaList() : renderMediaGrid())
            : `<div class="pc-empty">当前筛选条件下暂无本地访客抓拍。当门锁触发按门铃、门口徘徊或猫眼关键帧事件时，系统会自动脱敏拉取并保存静态抓拍。</div>`;

      const mediaByEventId = new Map();
      for (const m of state.mediaItems) {
        if (m.eventId && !mediaByEventId.has(m.eventId)) mediaByEventId.set(m.eventId, m);
      }

      const visitorEventsBody = state.visitorEvents.length
        ? `<div class="pc-scroll lock-table-wrap">
            <table class="pc-table">
              <thead>
                <tr>
                  <th>发生时间</th>
                  <th>访客事件</th>
                  <th>方向</th>
                  <th>说明 / 成员备注</th>
                  <th>来源</th>
                  <th>抓拍</th>
                </tr>
              </thead>
              <tbody>
                ${state.visitorEvents.map((ev) => {
                  const [typeLabel, typeTone] = eventTypeMeta(ev.normalized_type);
                  const noteText = ev.user_display_name || (ev.auth_method && ev.auth_method !== "UNKNOWN" ? authMethodLabel(ev.auth_method) : "—");
                  const sourceHtml = ev.is_backfill ? badge("历史补发", "gray") : badge("实时", "green");
                  const linked = ev.id != null ? mediaByEventId.get(String(ev.id)) : null;
                  const mediaCell = linked
                    ? `<button type="button" class="pc-btn" data-lock-media-id="${esc(linked.mediaId)}">查看抓拍</button>`
                    : (ev.has_image ? badge("含图", "blue") : (ev.has_media ? badge("含媒体", "gray") : `<span class="pc-muted">—</span>`));
                  return `<tr>
                    <td>${esc(fmtTime(ev.event_created_at || ev.platform_received_at))}</td>
                    <td>${badge(typeLabel, typeTone)}</td>
                    <td>${esc(directionLabel(ev.direction))}</td>
                    <td class="lock-wrap-cell">${esc(noteText)}</td>
                    <td>${sourceHtml}</td>
                    <td>${mediaCell}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>`
        : `<div class="pc-empty">暂无门铃、门口徘徊或猫眼访客记录</div>`;

      const countBadgeText = state.mediaTotal > state.mediaItems.length
        ? `${state.mediaItems.length} / ${state.mediaTotal} 张`
        : `${state.mediaItems.length} 张`;

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>访客抓拍相册</h2>
            ${badge(countBadgeText, state.mediaItems.length ? "blue" : "gray")}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-visitors">刷新抓拍</button>
          </div>
          <div class="lock-notice lock-notice-info">
            <span><strong>诚实媒体说明：</strong>此处仅展示事件触发时本地缓存的静态图片（${badge("事件抓拍", "blue")} / ${badge("猫眼关键帧", "purple")}），不提供也不伪造实时直播视频或双向语音对讲；如需实时查看猫眼画面或对讲，请前往原厂「优智云家」App。</span>
          </div>
          ${filterBar}
          ${settingsBar}
          ${mediaBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>访客与猫眼事件记录</h2>
            <span class="pc-muted">按门铃、门口徘徊、查看猫眼及含抓拍事件</span>
          </div>
          ${visitorEventsBody}
        </section>
      `;
    }

    function openMediaDrawer(mediaId) {
      const idx = state.mediaItems.findIndex((m) => m.mediaId === mediaId);
      if (idx < 0) return;
      const item = state.mediaItems[idx];
      const total = state.mediaItems.length;
      const prevItem = idx > 0 ? state.mediaItems[idx - 1] : null;
      const nextItem = idx < total - 1 ? state.mediaItems[idx + 1] : null;
      const safeStamp = fmtTime(item.capturedAt).replace(/[^\d]/g, "").slice(0, 14) || item.mediaId;
      const downloadName = `lock-snapshot-${safeStamp}.jpg`;

      const html = `<div class="lock-drawer">
        <div class="lock-notice lock-notice-info">
          <span>${badge(item.sourceLabel, item.sourceTone)} <strong>${esc(item.eventTitle)}</strong> · 静态抓拍（非实时视频）</span>
          <span class="pc-muted">抓拍时间：${esc(fmtTime(item.capturedAt))}</span>
        </div>
        <div class="lock-drawer-frame">
          ${item.url ? `<img src="${esc(item.url)}" alt="${esc(item.eventTitle)}">` : `<span class="pc-muted">原图暂不可用</span>`}
        </div>
        <dl class="lock-meta-grid">
          <div><dt>精确抓拍时间（北京时间）</dt><dd>${esc(fmtTime(item.capturedAt))}</dd></div>
          <div><dt>抓拍来源</dt><dd>${badge(item.sourceLabel, item.sourceTone)}</dd></div>
          <div><dt>关联事件</dt><dd>${esc(item.eventTitle)}${item.eventType ? ` <span class="pc-muted lock-mono">(${esc(item.eventType)})</span>` : ""}</dd></div>
          <div><dt>成员 / 访客</dt><dd>${esc(item.actorName || "—")}</dd></div>
          <div><dt>获取状态</dt><dd>${badge(item.fetchStatusLabel, item.fetchStatusTone)}</dd></div>
          <div><dt>设备名称</dt><dd>${esc(item.deviceName || "智能门锁")}</dd></div>
          <div><dt>画面尺寸</dt><dd>${esc(formatDimensions(item.width, item.height, item.dimensions))}</dd></div>
          <div><dt>文件大小</dt><dd>${esc(formatBytes(item.sizeBytes))}</dd></div>
          <div><dt>落盘画面方向</dt><dd>${esc(String(item.rotation))}°</dd></div>
          ${item.eventId ? `<div><dt>关联事件 ID</dt><dd class="lock-mono">${esc(item.eventId)}</dd></div>` : ""}
          <div><dt>本地抓拍 ID</dt><dd class="lock-mono">${esc(item.mediaId)}</dd></div>
        </dl>
        <div class="lock-drawer-actions">
          ${total > 1 ? `<button type="button" class="pc-btn" data-lock-drawer-nav="${esc(prevItem ? prevItem.mediaId : "")}"${prevItem ? "" : " disabled"}>上一张</button>` : ""}
          ${total > 1 ? `<button type="button" class="pc-btn" data-lock-drawer-nav="${esc(nextItem ? nextItem.mediaId : "")}"${nextItem ? "" : " disabled"}>下一张</button>` : ""}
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
          const ok = await confirm("确认永久删除这张本地门锁抓拍图片？删除后无法恢复。");
          if (!ok || !ctx.current()) return;
          delBtn.disabled = true;
          try {
            await send(`/api/lock/media/${encodeURIComponent(targetId)}`, null, "DELETE");
            if (!ctx.current()) return;
            state.mediaItems = state.mediaItems.filter((m) => m.mediaId !== targetId);
            close();
            toast("已删除本地抓拍图片");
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

      const body = state.usersLoading
        ? `<div class="pc-empty">正在读取门锁凭证槽位…</div>`
        : state.usersError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.usersError)}</span></div>`
          : state.users.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>开锁方式</th>
                      <th>槽位编号</th>
                      <th>云端原别名</th>
                      <th>本地家庭成员备注</th>
                      <th>更新时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.users.map((u) => {
                      const key = `${u.auth_method}:${u.user_slot_id}`;
                      const saving = state.savingUserKey === key;
                      const editCell = canManage
                        ? `<div class="lock-inline-edit">
                            <input type="text" maxlength="40" value="${esc(u.local_nickname || "")}" placeholder="如：爸爸、妈妈、阿姨" data-lock-nick-input="${esc(key)}" aria-label="本地家庭成员备注">
                            <button type="button" class="pc-btn primary" data-lock-save-user="${esc(key)}" data-auth-method="${esc(u.auth_method)}" data-slot-id="${esc(u.user_slot_id)}"${saving ? " disabled" : ""}>${saving ? "保存中…" : "保存"}</button>
                          </div>`
                        : esc(u.local_nickname || "未设置");
                      return `<tr>
                        <td>${esc(authMethodLabel(u.auth_method))}</td>
                        <td class="lock-mono">#${esc(u.user_slot_id)}</td>
                        <td class="lock-wrap-cell">${esc(u.vendor_alias || "—")}</td>
                        <td>${editCell}</td>
                        <td>${esc(fmtTime(u.updated_at))}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂未同步到门锁凭证槽位，请在「门锁总览」执行一次手动同步。</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>家庭成员映射</h2>
          <span class="pc-push"></span>
          <button type="button" class="pc-btn" data-lock-act="reload-users">刷新列表</button>
        </div>
        <div class="lock-notice">
          <span><strong>本地映射说明：</strong>成员备注仅保存于 SmartHome 本地数据库，不修改门锁云端配置。设置后，后续开锁记录与提醒将优先展示此本地备注名。</span>
          ${canManage ? badge("可编辑", "green") : badge("只读", "gray")}
        </div>
        ${body}
      </section>`;
    }

    function renderAuthTab() {
      const status = state.status || {};
      const authorized = Boolean(status.authorized);
      const maskedPhone = status.masked_phone || "—";
      const wsStat = state.wsHealth?.status || status.ws || {};
      const wsHistory = state.wsHealth?.history || [];
      const [wsLabel, wsTone] = wsDisplay(wsStat, authorized);

      const authFormHtml = canAuth
        ? `<form class="lock-auth-form" data-lock-login-form autocomplete="off">
            <label class="pc-field">
              <span>优智云家手机号（11位或带 +86）</span>
              <input type="tel" name="phone" maxlength="20" required autocomplete="off" placeholder="例如 13800138000 或 +8613800138000">
            </label>
            <label class="pc-field">
              <span>登录密码</span>
              <input type="password" name="password" maxlength="128" required autocomplete="new-password" placeholder="请输入子账号登录密码">
            </label>
            <div class="lock-auth-actions">
              <button type="submit" class="pc-btn primary"${state.authBusy ? " disabled" : ""}>${state.authBusy ? "绑定同步中…" : (authorized ? "重新绑定并同步" : "绑定并同步")}</button>
              ${authorized ? `<button type="button" class="pc-btn danger" data-lock-act="logout"${state.authBusy ? " disabled" : ""}>登出解绑</button>` : ""}
            </div>
          </form>`
        : `<div class="lock-notice lock-notice-info">
            <span>当前账号无权变更云端绑定凭据（需要系统运维与门锁管理权限）。</span>
          </div>`;

      const wsTableHtml = state.wsLoading
        ? `<div class="pc-empty">正在读取 WebSocket 健康日志…</div>`
        : state.wsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.wsError)}</span></div>`
          : wsHistory.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>记录时间</th>
                      <th>连接事件</th>
                      <th>关闭码</th>
                      <th>退避等待</th>
                      <th>详情</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${wsHistory.map((row) => {
                      const [evLabel, evTone] = WS_HEALTH_EVENT_MAP[row.event] || [row.event || "状态变更", "gray"];
                      const backoffText = row.backoff_sec && Number(row.backoff_sec) > 0 ? `${Number(row.backoff_sec).toFixed(1)} s` : "—";
                      return `<tr>
                        <td>${esc(fmtTime(row.occurred_at))}</td>
                        <td>${badge(evLabel, evTone)}</td>
                        <td class="lock-mono">${esc(row.close_code || "—")}</td>
                        <td>${esc(backoffText)}</td>
                        <td class="lock-wrap-cell">${esc(row.detail || "—")}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂无 WebSocket 重连与心跳健康日志</div>`;

      const [modeLabel, modeTone] = controlModeMeta(status, state.policy, resolvedGrantedCount());

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>优智云家账号授权</h2>
            ${authorized ? badge("已授权云端同步与门铃受控联动", "green") : badge("未绑定", "gray")}
            ${badge(modeLabel, modeTone)}
          </div>
          <dl class="lock-meta-grid">
            <div><dt>当前绑定手机号</dt><dd class="lock-mono">${esc(maskedPhone)}</dd></div>
            <div><dt>接入权限范围</dt><dd>已授权云端台账/事件同步、访客抓拍拉取与门铃受控联动（远程开锁受三重安全门控与强身份核验约束）</dd></div>
            <div><dt>凭据保护方式</dt><dd>服务端本地 0600 权限 Fernet 加密存储，不入库、不打印</dd></div>
            <div><dt>最近同步时间</dt><dd>${esc(fmtTime(status.last_sync_at))}</dd></div>
          </dl>
          <div class="lock-notice">
            <span><strong>安全建议：</strong>推荐使用独立的「优智云家」家庭共享子账号进行接入，避免与主账号在手机 App 端发生会话互踢，同时便于随时在原厂 App 中单独撤销共享权限。提交后页面将立即清空输入框内容。</span>
          </div>
          ${authFormHtml}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>WebSocket 长连健康与重连日志</h2>
            ${badge(wsLabel, wsTone)}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-ws">刷新健康日志</button>
          </div>
          <div class="pc-facts">
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">连接状态</span>
              <div class="lock-kpi-value">${badge(wsLabel, wsTone)}</div>
              <span class="lock-kpi-sub">监听任务：${wsStat.running ? "运行中" : "未启动"}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">建连 / 重连次数</span>
              <div class="lock-kpi-value">${esc(String(wsStat.connect_successes ?? 0))} / ${esc(String(wsStat.reconnect_count ?? 0))}</div>
              <span class="lock-kpi-sub">累计尝试 ${esc(String(wsStat.connect_attempts ?? 0))} 次</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">心跳保活（Pong / Ping）</span>
              <div class="lock-kpi-value">${esc(String(wsStat.pong_received ?? 0))} / ${esc(String(wsStat.ping_sent ?? 0))}</div>
              <span class="lock-kpi-sub">最近心跳：${esc(fmtTime(wsStat.last_pong_at))}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">实时事件推送</span>
              <div class="lock-kpi-value">${esc(String(wsStat.event_notify_count ?? 0))} 条</div>
              <span class="lock-kpi-sub">最近推送：${esc(fmtTime(wsStat.last_event_at))}</span>
            </div>
          </div>
          ${wsStat.last_error || wsStat.last_close_code
            ? `<div class="lock-notice lock-notice-info">
                <span>最近断开码：<strong>${esc(wsStat.last_close_code || "—")}</strong> · 最近异常说明：${esc(wsStat.last_error || "无")}</span>
              </div>`
            : ""}
          ${wsTableHtml}
        </section>
      `;
    }

    function renderSecurityTab() {
      const pol = state.policyDraft || defaultPolicy();
      const savedPol = state.policy || defaultPolicy();
      const secureWebAuthn = Boolean(window.isSecureContext && window.PublicKeyCredential);
      const disabledAttr = !canPolicyEdit || state.policySaving ? " disabled" : "";

      const policySectionBody = state.policyLoading
        ? `<div class="pc-empty">正在读取门锁安全策略…</div>`
        : state.policyError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.policyError)}</span></div>`
          : `<div class="lock-gate-list">
              <div class="lock-gate-row${pol.remote_unlock_enabled ? " is-armed" : ""}">
                <div class="lock-gate-copy">
                  <div class="lock-gate-title">
                    <span>门控 1：全局远程开锁总开关</span>
                    ${pol.remote_unlock_enabled ? badge("已开启", "amber") : badge("默认关闭", "green")}
                  </div>
                  <span class="lock-gate-desc">默认关闭。仅在开启后，经显式授权且完成强身份核验的家庭成员方可在真实访客门铃呼叫窗口期内发起物理开锁。通用设备执行器、自动化规则与定时任务永久硬禁止开锁。</span>
                </div>
                <label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-policy-field="remote_unlock_enabled"${pol.remote_unlock_enabled ? " checked" : ""}${disabledAttr}>
                  <span>${pol.remote_unlock_enabled ? "已开启" : "已关闭"}</span>
                </label>
              </div>
              <div class="lock-gate-row${pol.hardware_verified ? " is-armed" : ""}">
                <div class="lock-gate-copy">
                  <div class="lock-gate-title">
                    <span>门控 2：门锁协议实机核验状态</span>
                    ${pol.hardware_verified ? badge("已实机核验", "green") : badge("未核验（拦截）", "amber")}
                  </div>
                  <span class="lock-gate-desc">必须完成真实门铃呼叫与物理门锁协议链路实机核验后方可启用；未核验前服务端一律拦截任何远程开锁指令。</span>
                </div>
                <label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-policy-field="hardware_verified"${pol.hardware_verified ? " checked" : ""}${disabledAttr}>
                  <span>${pol.hardware_verified ? "已核验" : "未核验"}</span>
                </label>
              </div>
              <div class="lock-gate-row">
                <div class="lock-gate-copy">
                  <div class="lock-gate-title">
                    <span>门控 3：原厂 6 位安全密码校验</span>
                    ${pol.require_vendor_pin ? badge("强制校验", "green") : badge("已跳过", "amber")}
                  </div>
                  <span class="lock-gate-desc">推荐保持开启。执行远程开锁时，除生物识别/登录密码强验证外，需一并核验原厂 6 位安全开锁密码。</span>
                </div>
                <label class="lock-gate-toggle">
                  <input type="checkbox" data-lock-policy-field="require_vendor_pin"${pol.require_vendor_pin ? " checked" : ""}${disabledAttr}>
                  <span>${pol.require_vendor_pin ? "强制要求" : "未强制"}</span>
                </label>
              </div>
            </div>
            <div class="lock-policy-nums">
              <label class="pc-field">
                <span>访客呼叫有效窗口（30–90 秒）</span>
                <input type="number" min="30" max="90" step="1" value="${esc(String(pol.call_ttl_seconds))}" data-lock-policy-field="call_ttl_seconds"${disabledAttr}>
              </label>
              <label class="pc-field">
                <span>跨次开锁冷却间隔（5–60 秒）</span>
                <input type="number" min="5" max="60" step="1" value="${esc(String(pol.cooldown_seconds))}" data-lock-policy-field="cooldown_seconds"${disabledAttr}>
              </label>
            </div>
            <div class="pc-toolbar">
              <span class="pc-muted">${savedPol.updated_at ? `最近更新：${esc(fmtTime(savedPol.updated_at))}${savedPol.updated_by ? ` · ${esc(savedPol.updated_by)}` : ""}` : "默认安全基线（未修改）"}</span>
              <span class="pc-push"></span>
              ${canPolicyEdit
                ? `<button type="button" class="pc-btn primary" data-lock-act="save-policy"${state.policySaving ? " disabled" : ""}>${state.policySaving ? "保存中…" : "保存策略"}</button>`
                : `<span class="pc-muted">仅同时具备「系统运维」与全局「管理智能门锁」权限可修改策略</span>`}
            </div>`;

      const grantsBody = !canManage
        ? `<div class="lock-notice lock-notice-info">
            <span>仅具备全局「管理智能门锁（lock.manage）」权限的管理员可查看与管理家庭成员远程开锁显式授权列表。</span>
          </div>`
        : state.grantsLoading
          ? `<div class="pc-empty">正在读取家庭成员显式授权列表…</div>`
          : state.grantsError
            ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.grantsError)}</span></div>`
            : state.grants.length
              ? `<div class="pc-scroll lock-table-wrap">
                  <table class="pc-table">
                    <thead>
                      <tr>
                        <th>用户名</th>
                        <th>显示名称</th>
                        <th>角色</th>
                        <th>远程开锁显式授权</th>
                        <th>授权人</th>
                        <th>授权时间</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${state.grants.map((g) => {
                        const busy = state.togglingGrantId === g.principal_id;
                        const btnClass = g.granted ? "pc-btn danger" : "pc-btn primary";
                        const btnLabel = busy ? "处理中…" : (g.granted ? "撤销权限" : "授予权限");
                        return `<tr>
                          <td class="lock-mono">${esc(g.username)}</td>
                          <td>${esc(g.display_name)}</td>
                          <td>${esc(roleLabel(g.role))} <span class="pc-muted lock-mono">(${esc(g.role || "—")})</span></td>
                          <td>${g.granted ? badge("已显式授权", "green") : badge("未授权", "gray")}</td>
                          <td>${esc(g.granted_by || "—")}</td>
                          <td>${esc(fmtTime(g.granted_at))}</td>
                          <td><button type="button" class="${btnClass}" data-lock-toggle-grant="${esc(g.principal_id)}" data-grant-next="${g.granted ? "0" : "1"}" data-grant-label="${esc(g.display_name || g.username)}"${busy ? " disabled" : ""}>${btnLabel}</button></td>
                        </tr>`;
                      }).join("")}
                    </tbody>
                  </table>
                </div>`
              : `<div class="pc-empty">暂无可授权的平台用户记录</div>`;

      const credsBody = state.credentialsLoading
        ? `<div class="pc-empty">正在读取通行密钥列表…</div>`
        : state.credentialsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.credentialsError)}</span></div>`
          : state.credentials.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>密钥名称</th>
                      <th>注册时间</th>
                      <th>最近使用</th>
                      <th>签名计数</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.credentials.map((c) => {
                      const deleting = state.deletingCredId === c.id;
                      return `<tr>
                        <td><strong>${esc(c.label)}</strong></td>
                        <td>${esc(fmtTime(c.created_at))}</td>
                        <td>${esc(fmtTime(c.last_used_at))}</td>
                        <td class="lock-mono">${esc(String(c.sign_count))}</td>
                        <td><button type="button" class="pc-btn danger" data-lock-delete-cred="${esc(c.id)}" data-cred-label="${esc(c.label)}"${deleting ? " disabled" : ""}>${deleting ? "移除中…" : "移除"}</button></td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">尚未注册通行密钥。注册后可在访客呼叫弹窗中直接使用 Face ID / Touch ID 完成强身份核验。</div>`;

      const currentRights = [
        ["lock.view", "查看智能门锁", can("lock.view")],
        ["lock.manage", "管理智能门锁", canManage],
        ["lock.remote_unlock", "远程授权开锁", canRemote],
      ];

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>三重安全门控策略</h2>
            ${savedPol.remote_unlock_enabled && savedPol.hardware_verified ? badge("门控已就绪", "amber") : badge("远程开锁受限/关闭", "green")}
            ${badge("自动化开锁永久硬禁止", "green")}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-security">刷新</button>
          </div>
          ${policySectionBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>家庭成员显式远程开锁授权</h2>
            ${badge(`${state.grants.filter((g) => g.granted).length} 人已授权`, state.grants.some((g) => g.granted) ? "amber" : "gray")}
          </div>
          <div class="lock-notice lock-notice-warn">
            <span><strong>显式授权红线：</strong>遵循最小权限与防误触红线，即使超级管理员（super）也不会自动获得远程开锁权限，必须在此显式授权。</span>
          </div>
          ${grantsBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>我的通行密钥（WebAuthn / Face ID / Touch ID）</h2>
            ${badge(`${state.credentials.length} 个`, state.credentials.length ? "green" : "gray")}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn primary" data-lock-act="register-passkey"${!secureWebAuthn || state.registeringPasskey ? " disabled" : ""}>${state.registeringPasskey ? "注册中…" : "注册通行密钥"}</button>
          </div>
          ${!secureWebAuthn
            ? `<div class="lock-notice lock-notice-warn">
                <span><strong>需要安全上下文（HTTPS）：</strong>当前页面未运行在 HTTPS / 安全上下文或浏览器不支持 WebAuthn（PublicKeyCredential），无法注册或使用 Face ID / Touch ID 通行密钥。请通过 HTTPS 域名访问 SmartHome 后再进行注册。</span>
              </div>`
            : `<div class="lock-notice lock-notice-info">
                <span>通行密钥绑定至当前登录账户，仅在浏览器端调用本机生物识别器（Face ID / Touch ID / Windows Hello）生成硬件签名，SmartHome 不存储任何生物特征。</span>
              </div>`}
          ${credsBody}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>当前账户门锁权限核验</h2>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-tab="audit">查看门锁审计日志</button>
          </div>
          <div class="pc-toolbar">
            ${currentRights.map(([code, label, ok]) =>
              badge(`${label}（${code}）：${ok ? "已授权" : "未授权"}`, ok ? "green" : "gray")
            ).join("")}
          </div>
        </section>
      `;
    }

    function renderAuditTab() {
      const pageNum = Math.floor(state.auditOffset / AUDIT_PAGE_SIZE) + 1;

      let chainBannerHtml = "";
      if (state.auditChainValid === true) {
        chainBannerHtml = `<div class="lock-chain-banner is-valid">
          <span>${badge("哈希链校验通过", "green")} <strong>哈希链校验通过 · 已核验 ${esc(String(state.auditChainChecked))} 条不可篡改记录</strong></span>
          <span class="pc-muted">SHA-256 顺序链接防篡改审计账本</span>
        </div>`;
      } else if (state.auditChainValid === false) {
        chainBannerHtml = `<div class="lock-chain-banner is-broken" role="alert">
          <span>${badge("哈希链校验异常", "red")} <strong>哈希链校验异常</strong>${state.auditChainError ? ` · ${esc(state.auditChainError)}` : " · 检测到审计链路不连续或摘要不匹配，请立即核查数据库完整性！"}</span>
        </div>`;
      } else if (!state.auditLoading && !state.auditError) {
        chainBannerHtml = `<div class="lock-chain-banner">
          <span>${badge("审计链就绪", "gray")} <span>当前已记录 ${esc(String(state.auditTotal))} 条门锁审计日志</span></span>
        </div>`;
      }

      const tableBody = state.auditLoading
        ? `<div class="pc-empty">正在读取门锁安全审计日志…</div>`
        : state.auditError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.auditError)}</span></div>`
          : state.auditItems.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>操作人</th>
                      <th>动作类型</th>
                      <th>呼叫 ID</th>
                      <th>结果状态</th>
                      <th>失败原因码</th>
                      <th>来源端 / IP</th>
                      <th>哈希摘要</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.auditItems.map((row) => {
                      const [outLabel, outTone] = auditOutcomeMeta(row.outcome || row.status);
                      const actor = row.actor_display_name || row.actor_name || row.actor_username || row.actor || row.actor_id || "系统";
                      const callId = row.call_id || "";
                      const reasonCode = row.failure_code || row.reason_code || row.error_code || row.reason || "";
                      const surf = surfaceLabel(row.surface || row.source || "");
                      const ip = row.client_ip || row.ip || "";
                      const originText = [surf, ip].filter(Boolean).join(" · ") || "—";
                      const fullHash = String(row.entry_hash || row.record_hash || row.hash || row.chain_hash || "");
                      const shortHash = fullHash ? fullHash.slice(0, 12) : "—";
                      return `<tr>
                        <td>${esc(fmtTime(row.ts || row.occurred_at || row.created_at || row.timestamp))}</td>
                        <td>${esc(actor)}</td>
                        <td>${esc(auditActionLabel(row.action || row.action_type))}</td>
                        <td class="lock-mono">${esc(callId || "—")}</td>
                        <td>${badge(outLabel, outTone)}</td>
                        <td class="lock-mono">${esc(reasonCode || "—")}</td>
                        <td>${esc(originText)}</td>
                        <td class="lock-mono" title="${esc(fullHash)}">${esc(shortHash)}</td>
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
            : `<div class="pc-empty">当前筛选条件下暂无门锁审计记录</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>门锁安全审计日志</h2>
          <span class="pc-muted">北京时间 · 远程开锁、策略变更、显式授权与通行密钥全链路留痕</span>
        </div>
        ${chainBannerHtml}
        <div class="pc-toolbar">
          <label class="pc-field">
            <span>结果筛选</span>
            <select data-lock-audit-filter="outcome" aria-label="按结果筛选审计日志">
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
      else if (state.tab === "events") tabContent = renderEventsTab();
      else if (state.tab === "visitors") tabContent = renderVisitorsTab();
      else if (state.tab === "members") tabContent = renderMembersTab();
      else if (state.tab === "security") tabContent = renderSecurityTab();
      else if (state.tab === "audit") tabContent = renderAuditTab();
      else tabContent = renderAuthTab();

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
        toast(added > 0 ? `同步完成，新增 ${added} 条历史记录` : "门锁台账与事件同步完成");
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
        const ok = await confirm("确认切换为「关闭本地保存（仅按需）」？开启后将清理当前已缓存的本地访客抓拍文件，后续仅在需要时临时预览。");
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
        toast("抓拍方向与保留周期设置已保存");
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
        hardware_verified: Boolean(state.policyDraft.hardware_verified),
        require_vendor_pin: Boolean(state.policyDraft.require_vendor_pin),
        call_ttl_seconds: Number(ttlInput ? ttlInput.value : state.policyDraft.call_ttl_seconds),
        cooldown_seconds: Number(cdInput ? cdInput.value : state.policyDraft.cooldown_seconds),
      };
      if (!Number.isFinite(next.call_ttl_seconds) || next.call_ttl_seconds < 30 || next.call_ttl_seconds > 90) {
        toast("访客呼叫有效窗口必须在 30–90 秒之间", true);
        return;
      }
      if (!Number.isFinite(next.cooldown_seconds) || next.cooldown_seconds < 5 || next.cooldown_seconds > 60) {
        toast("跨次开锁冷却间隔必须在 5–60 秒之间", true);
        return;
      }
      next.call_ttl_seconds = Math.round(next.call_ttl_seconds);
      next.cooldown_seconds = Math.round(next.cooldown_seconds);

      if (!state.policy.remote_unlock_enabled && next.remote_unlock_enabled) {
        const ok1 = await confirm(
          "安全警示：确认开启「全局远程开锁总开关」？\n开启后将涉及物理入户安全——仅经显式授权且完成强身份核验的家庭成员方可在真实门铃呼叫窗口内远程开锁。请确认家庭风控条件已满足。"
        );
        if (!ok1 || !ctx.current()) return;
      }
      if (!state.policy.hardware_verified && next.hardware_verified) {
        const ok2 = await confirm(
          "实机核验确认：确认将「门锁协议实机核验状态」设为已核验？\n此开关严禁在未经真实门铃硬件验证的情况下提前开启，请确认已完成真实设备开锁链路验证。"
        );
        if (!ok2 || !ctx.current()) return;
      }

      state.policySaving = true;
      render();
      try {
        const res = await send("/api/lock/policy", next, "PUT");
        if (!ctx.current()) return;
        const saved = normalizePolicy(res || next);
        state.policy = saved;
        state.policyDraft = { ...saved };
        toast("门锁安全策略已保存");
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存门锁安全策略失败", true);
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
      const msg = nextGranted
        ? `确认向「${label}」显式授予门锁远程开锁权限？该成员需在三重门控满足、真实呼叫窗口内且通过强验证后方可执行开锁。`
        : `确认立即撤销「${label}」的门锁远程开锁权限？撤销后立即生效。`;
      const ok = await confirm(msg);
      if (!ok || !ctx.current()) return;

      state.togglingGrantId = principalId;
      render();
      try {
        await send(`/api/lock/grants/${encodeURIComponent(principalId)}`, { granted: nextGranted }, "PUT");
        if (!ctx.current()) return;
        toast(nextGranted ? `已向 ${label} 授予远程开锁权限` : `已撤销 ${label} 的远程开锁权限`);
        await loadSecurityData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "更新显式授权失败", true);
      } finally {
        if (ctx.current()) {
          state.togglingGrantId = "";
          render();
        }
      }
    }

    function openRegisterPasskeyPanel() {
      if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials?.create) {
        toast("当前页面非 HTTPS 安全上下文或浏览器不支持 WebAuthn，无法注册通行密钥", true);
        return;
      }
      const box = panel(
        "注册通行密钥",
        `<form class="lock-passkey-form" data-lock-passkey-form autocomplete="off">
          <p class="pc-muted">请为此设备的通行密钥填写易识别的名称，随后浏览器将唤起本机 Face ID / Touch ID / Windows Hello 完成安全密钥生成。</p>
          <label class="pc-field">
            <span>密钥名称</span>
            <input type="text" name="label" maxlength="48" required placeholder="例如：MacBook Touch ID 或 iPhone Face ID">
          </label>
          <div class="lock-drawer-actions">
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-passkey-cancel>取消</button>
            <button type="submit" class="pc-btn primary">开始注册</button>
          </div>
        </form>`
      );

      on(box, "click", (ev) => {
        if (ev.target.closest("[data-lock-passkey-cancel]")) close();
      });

      on(box, "submit", async (ev) => {
        const form = ev.target.closest("[data-lock-passkey-form]");
        if (!form || state.registeringPasskey) return;
        ev.preventDefault();
        const label = (form.querySelector('input[name="label"]')?.value || "").trim() || "我的通行密钥";
        const submitBtn = form.querySelector('[type="submit"]');
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = "等待生物识别…";
        }
        state.registeringPasskey = true;
        try {
          const beginRes = await send("/api/lock/webauthn/register/begin", { label }, "POST");
          if (!ctx.current()) return;
          const publicKey = prepareWebAuthnCreationOptions(beginRes);
          const cred = await navigator.credentials.create({ publicKey });
          if (!cred) throw new Error("未获取到通行密钥凭据");
          const serialized = serializeWebAuthnAttestation(cred);
          const completeBody = {
            label,
            credential: serialized,
            ...serialized,
            ...(beginRes?.challenge_id ? { challenge_id: beginRes.challenge_id } : {}),
            ...(beginRes?.state ? { state: beginRes.state } : {}),
          };
          await send("/api/lock/webauthn/register/complete", completeBody, "POST");
          if (!ctx.current()) return;
          close();
          toast("通行密钥注册成功");
          await loadSecurityData(false);
          render();
        } catch (err) {
          if (!ctx.current()) return;
          const msg = err?.name === "NotAllowedError"
            ? "已取消通行密钥注册或验证超时"
            : (err?.message || "通行密钥注册失败");
          toast(msg, true);
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = "开始注册";
          }
        } finally {
          state.registeringPasskey = false;
        }
      });
    }

    async function handleDeleteCredential(btn) {
      const credId = btn.dataset.lockDeleteCred || "";
      const label = btn.dataset.credLabel || "该通行密钥";
      if (!credId || state.deletingCredId) return;
      const ok = await confirm(`确认移除通行密钥「${label}」？移除后该设备将无法用于生物识别开锁核验。`);
      if (!ok || !ctx.current()) return;
      state.deletingCredId = credId;
      render();
      try {
        await send(`/api/lock/webauthn/credentials/${encodeURIComponent(credId)}`, null, "DELETE");
        if (!ctx.current()) return;
        toast("通行密钥已移除");
        await loadSecurityData(false);
        render();
      } catch (err) {
        if (ctx.current()) toast(err?.message || "移除通行密钥失败", true);
      } finally {
        if (ctx.current()) {
          state.deletingCredId = "";
          render();
        }
      }
    }

    function handleExportAuditCsv() {
      if (!state.auditItems.length) return;
      const headers = ["时间", "操作人", "动作类型", "呼叫ID", "结果状态", "失败原因码", "来源端", "IP", "哈希摘要"];
      const lines = [headers.map(csvCell).join(",")];
      for (const row of state.auditItems) {
        const [outLabel] = auditOutcomeMeta(row.outcome || row.status);
        const actor = row.actor_display_name || row.actor_name || row.actor_username || row.actor || row.actor_id || "系统";
        const fullHash = String(row.entry_hash || row.record_hash || row.hash || row.chain_hash || "");
        lines.push([
          fmtTime(row.ts || row.occurred_at || row.created_at || row.timestamp),
          actor,
          auditActionLabel(row.action || row.action_type),
          row.call_id || "",
          outLabel,
          row.failure_code || row.reason_code || row.error_code || row.reason || "",
          surfaceLabel(row.surface || row.source || ""),
          row.client_ip || row.ip || "",
          fullHash,
        ].map(csvCell).join(","));
      }
      const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const today = fmtTime(Date.now()).slice(0, 10);
      a.href = url;
      a.download = `lock-audit-${today}.csv`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      ctx.logExport?.("lock_audit")?.catch?.(() => {});
      toast("已导出当前页门锁审计 CSV");
    }

    async function handleLogout() {
      if (!canAuth || state.authBusy) return;
      const ok = await confirm("确认登出并解绑当前优智云家账号？解绑将停止 WebSocket 实时推送并清除本地加密凭据（已采集的历史记录仍会保留在本地数据库）。");
      if (!ok || !ctx.current()) return;
      state.authBusy = true;
      render();
      try {
        await send("/api/lock/auth/logout", {}, "POST");
        if (!ctx.current()) return;
        toast("已解绑优智云家账号并停止长连监听");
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
        await loadUsersData(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存成员备注失败", true);
      } finally {
        if (ctx.current()) {
          state.savingUserKey = "";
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
        if (ctx.current()) toast(err?.message || "授权登录失败，请核对手机号与密码", true);
      } finally {
        if (ctx.current()) {
          state.authBusy = false;
          render();
          const curForm = root.querySelector("[data-lock-login-form]");
          if (curForm) curForm.reset();
        }
      }
    }

    function switchTab(nextTab) {
      if (!VALID_TABS.has(nextTab) || state.tab === nextTab) return;
      state.tab = nextTab;
      syncTabUrl(nextTab);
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
        } else if (act === "show-call") {
          const activeCall = getActiveCall();
          if (activeCall && window.LockCallOverlay && typeof window.LockCallOverlay.showCall === "function") {
            window.LockCallOverlay.showCall(activeCall);
          } else {
            toast("呼叫浮窗组件尚未就绪，请稍后重试", true);
          }
        } else if (act === "dismiss-call") {
          await handleDismissCall();
        } else if (act === "save-media-settings") {
          await handleSaveMediaSettings();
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
        } else if (act === "reload-visitors") {
          await loadVisitorsData(false);
          render();
        } else if (act === "save-policy") {
          await handleSavePolicy();
        } else if (act === "reload-security") {
          await loadSecurityData(false);
          render();
        } else if (act === "register-passkey") {
          openRegisterPasskeyPanel();
        } else if (act === "reload-audit") {
          await loadAuditData(false);
          render();
        } else if (act === "export-audit") {
          handleExportAuditCsv();
        } else if (act === "logout") {
          await handleLogout();
        } else if (act === "reset-events") {
          state.eventsFilterType = "";
          state.eventsIncludeBackfill = true;
          state.eventsOffset = 0;
          await loadEventsData(false);
          render();
        } else if (act === "reload-events") {
          await loadEventsData(false);
          render();
        } else if (act === "reload-users") {
          await loadUsersData(false);
          render();
        } else if (act === "reload-ws") {
          await loadWsHealthData(false);
          render();
        }
        return;
      }

      const pageBtn = ev.target.closest("[data-lock-page]");
      if (pageBtn && !pageBtn.disabled) {
        const dir = pageBtn.dataset.lockPage;
        if (dir === "prev") state.eventsOffset = Math.max(0, state.eventsOffset - PAGE_SIZE);
        else if (dir === "next" && state.eventsHasMore) state.eventsOffset += PAGE_SIZE;
        await loadEventsData(false);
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

      const delCredBtn = ev.target.closest("[data-lock-delete-cred]");
      if (delCredBtn && !delCredBtn.disabled) {
        await handleDeleteCredential(delCredBtn);
        return;
      }

      const saveUserBtn = ev.target.closest("[data-lock-save-user]");
      if (saveUserBtn && !saveUserBtn.disabled) {
        await handleSaveUser(saveUserBtn);
      }
    });

    on(root, "change", async (ev) => {
      const target = ev.target;
      if (target.matches("[data-lock-device]")) {
        state.selectedDeviceId = target.value;
        state.eventsOffset = 0;
        await loadActiveTab(false);
        return;
      }
      if (target.matches('[data-lock-filter="type"]')) {
        state.eventsFilterType = target.value;
        state.eventsOffset = 0;
        await loadEventsData(false);
        render();
        return;
      }
      if (target.matches('[data-lock-filter="backfill"]')) {
        state.eventsIncludeBackfill = Boolean(target.checked);
        state.eventsOffset = 0;
        await loadEventsData(false);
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
        if (field === "remote_unlock_enabled" || field === "hardware_verified" || field === "require_vendor_pin") {
          state.policyDraft[field] = Boolean(target.checked);
          render();
        } else if (field === "call_ttl_seconds" || field === "cooldown_seconds") {
          state.policyDraft[field] = Number(target.value);
        }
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
      const formEl = ev.target.closest("[data-lock-login-form]");
      if (!formEl) return;
      ev.preventDefault();
      await handleLoginSubmit(formEl);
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

    await reloadAll(false);

    ctx.live?.watch({
      events: ["lock.*"],
      seconds: 60,
      run: async ({ initial, events, manual, signal }) => {
        if (initial && !events.length && !manual) return;
        if (isEditingInput() || state.syncing || state.authBusy || state.savingUserKey || state.mediaSettingsSaving || state.policySaving || state.registeringPasskey) return;
        if (state.tab === "auth" || state.tab === "members" || state.tab === "security") return;
        await reloadAll(true, signal);
      },
    });
  };
})();


