/* ==========================================================================
   SmartHome Platform — H5 Smart Lock Center (Home-First Simplified UX)
   4-Section Detail View + Visitor Snapshot Gallery + Top-Layer Lightbox
   (#lkLightboxPortal) + Simplified Phone Settings Sheet.
   Zero inline event handlers (strict CSP), XSS-escaped via SmartHomeUI.escHtml.
   ========================================================================== */
(function (global) {
  "use strict";

  function esc(val) {
    if (global.SmartHomeUI && typeof global.SmartHomeUI.escHtml === "function") {
      return global.SmartHomeUI.escHtml(val);
    }
    return String(val == null ? "" : val).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function errText(err, fallback) {
    if (global.SmartHomeUI && typeof global.SmartHomeUI.formatError === "function") {
      return global.SmartHomeUI.formatError(err, fallback);
    }
    if (err && typeof err.message === "string" && err.message.trim()) return err.message;
    return fallback || "操作失败，请稍后重试";
  }

  var ICONS = {
    lock: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1"/>',
    lockOpen: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 7.6-1.6"/><circle cx="12" cy="15.5" r="1"/>',
    shield: '<path d="M12 3l7 3v5c0 4.8-3 8.2-7 10-4-1.8-7-5.2-7-10V6l7-3Z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.8"/>',
    peephole: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><circle cx="13.2" cy="10.8" r="0.8" fill="currentColor"/>',
    bell: '<path d="M6.5 15.5h11l-1.3-2.2V10a4.2 4.2 0 1 0-8.4 0v3.3l-1.3 2.2Z"/><path d="M10 18.5a2 2 0 0 0 4 0"/>',
    records: '<rect x="4.5" y="4" width="15" height="16" rx="2.2"/><path d="M8.5 9h7"/><path d="M8.5 13h7"/><path d="M8.5 17h4.5"/>',
    camera: '<rect x="3.5" y="6.5" width="17" height="12" rx="2.2"/><circle cx="12" cy="12.5" r="3"/><path d="M8.5 6.5l1.2-2h4.6l1.2 2"/>',
    users: '<circle cx="9.5" cy="8.5" r="3"/><path d="M4 19a5.5 5.5 0 0 1 11 0"/><circle cx="16.8" cy="9.5" r="2.2"/><path d="M16.5 14a4.2 4.2 0 0 1 3.8 4.8"/>',
    scenes: '<path d="M12 3l2.2 5.2L19.5 10l-4.1 3.5 1.3 5.5L12 16.2 7.3 19l1.3-5.5L4.5 10l5.3-1.8L12 3Z"/>',
    alert: '<path d="M12 4L3.5 19h17L12 4Z"/><path d="M12 10v4"/><circle cx="12" cy="16.5" r="0.7" fill="currentColor"/>',
    more: '<circle cx="6" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="18" cy="12" r="1.4" fill="currentColor"/>',
    sync: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
    signal: '<path d="M4 10a12 12 0 0 1 16 0"/><path d="M7.5 13.5a7 7 0 0 1 9 0"/><circle cx="12" cy="17.5" r="1" fill="currentColor"/>',
    key: '<circle cx="8.5" cy="12" r="3.5"/><path d="M12 12h8"/><path d="M17 12v3"/><path d="M20 12v2"/>',
    logout: '<path d="M10 4.5H6a1.5 1.5 0 0 0-1.5 1.5v12A1.5 1.5 0 0 0 6 19.5h4"/><path d="M15 16l4-4-4-4"/><path d="M19 12H9.5"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="8" r="0.8" fill="currentColor"/>',
    back: '<path d="M15 18l-6-6 6-6"/>',
    prev: '<path d="M15 18l-6-6 6-6"/>',
    next: '<path d="M9 6l6 6-6 6"/>',
    download: '<path d="M12 4v11"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M5 19h14"/>',
    trash: '<path d="M4.5 7h15"/><path d="M9.5 7V5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2"/><path d="M7 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h5a1.5 1.5 0 0 0 1.5-1.5L17 7"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M11 18.5h2"/>',
    faceId: '<path d="M7 4H5a1 1 0 0 0-1 1v2"/><path d="M17 4h2a1 1 0 0 1 1 1v2"/><path d="M7 20H5a1 1 0 0 1-1-1v-2"/><path d="M17 20h2a1 1 0 0 0 1-1v-2"/><path d="M9 9.5v1.5"/><path d="M15 9.5v1.5"/><path d="M12 9.5v3.5h-1"/><path d="M9.5 15.5a3.5 3.5 0 0 0 5 0"/>',
    keypad: '<rect x="4.5" y="3.5" width="15" height="17" rx="2.5"/><circle cx="9" cy="8.5" r="0.9" fill="currentColor"/><circle cx="12" cy="8.5" r="0.9" fill="currentColor"/><circle cx="15" cy="8.5" r="0.9" fill="currentColor"/><circle cx="9" cy="12" r="0.9" fill="currentColor"/><circle cx="12" cy="12" r="0.9" fill="currentColor"/><circle cx="15" cy="12" r="0.9" fill="currentColor"/><circle cx="12" cy="15.5" r="0.9" fill="currentColor"/>',
    sliders: '<path d="M4 7h16"/><path d="M4 12h16"/><path d="M4 17h16"/><circle cx="9" cy="7" r="2" fill="currentColor"/><circle cx="15" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="17" r="2" fill="currentColor"/>',
    shutter: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.2"/><path d="M12 3.5v4"/><path d="M12 16.5v4"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3v-4Z"/>',
    copy: '<rect x="9" y="9" width="10" height="10" rx="2"/><path d="M6 15H5.5A1.5 1.5 0 0 1 4 13.5v-8A1.5 1.5 0 0 1 5.5 4h8A1.5 1.5 0 0 1 15 5.5V6"/>',
  };

  function svg(name, size) {
    var sz = size || 20;
    return (
      '<svg class="ln-icon" width="' + sz + '" height="' + sz +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (ICONS[name] || ICONS.lock) +
      "</svg>"
    );
  }

  var AUTH_METHOD_CN = {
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
    DEFAULT: "默认",
    UNKNOWN: "未知方式",
  };

  var DIRECTION_CN = {
    outside: "门外",
    inside: "门内",
    remote: "远程",
    unknown: "",
  };

  var CONNECTION_META = {
    online: { label: "在线", cls: "is-online" },
    sleeping: { label: "休眠中", cls: "is-sleeping" },
    offline: { label: "离线", cls: "is-offline" },
    unknown: { label: "状态未知", cls: "" },
  };

  var WS_EVENT_CN = {
    connected: "实时通道已连接",
    disconnected: "实时通道已断开",
    reconnecting: "实时通道重连中",
    auth_refreshed: "会话令牌已续期",
    pong_timeout: "心跳超时重连",
    connect_error: "连接重试中",
    error: "连接异常",
  };

  function formatMethod(method) {
    var key = String(method || "").trim().toUpperCase();
    return AUTH_METHOD_CN[key] || "未知方式";
  }

  function formatDirection(dir) {
    var key = String(dir || "").trim().toLowerCase();
    return DIRECTION_CN[key] || "";
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    var pad = function (n) { return String(n).padStart(2, "0"); };
    var now = new Date();
    var sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    var hm = pad(d.getHours()) + ":" + pad(d.getMinutes());
    if (sameDay) return "今天 " + hm;
    return pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " + hm;
  }

  function formatShortClock(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    var pad = function (n) { return String(n).padStart(2, "0"); };
    var now = new Date();
    var sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    var hm = pad(d.getHours()) + ":" + pad(d.getMinutes());
    return sameDay ? hm : (pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " + hm);
  }

  function formatCaptureStamp(iso) {
    if (!iso) return "时间未知";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "时间未知";
    var pad = function (n) { return String(n).padStart(2, "0"); };
    var now = new Date();
    var sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    var hms = pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
    if (sameDay) return "今天 " + hms;
    return pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " + hms;
  }

  function formatFullDateTime(iso) {
    if (!iso) return "时间未知";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "时间未知";
    var pad = function (n) { return String(n).padStart(2, "0"); };
    return (
      d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " +
      pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds())
    );
  }

  function normalizeRotation(raw) {
    var n = Number(raw);
    if (n === 90 || n === 180 || n === 270) return n;
    return 0;
  }

  function normalizeMediaItem(raw) {
    if (!raw || typeof raw !== "object") return null;
    var mediaId = String(raw.media_id || raw.id || "").trim();
    var url = String(raw.url || raw.image_url || raw.thumb_url || (mediaId ? ("/api/lock/media/" + encodeURIComponent(mediaId)) : "")).trim();
    if (!url) return null;

    var srcRaw = String(raw.source_type || raw.media_source || raw.source || raw.kind || "").toLowerCase();
    var isKeyframe = srcRaw.indexOf("keyframe") >= 0 || srcRaw.indexOf("video") >= 0 || srcRaw.indexOf("cat_eye") >= 0;
    var sourceBadge = (typeof raw.source_label === "string" && raw.source_label.trim())
      ? raw.source_label.trim()
      : (isKeyframe ? "猫眼关键帧" : "事件抓拍");

    var eventTitle = "";
    if (typeof raw.event_title === "string" && raw.event_title.trim()) {
      eventTitle = raw.event_title.trim();
    } else if (typeof raw.title === "string" && raw.title.trim()) {
      eventTitle = raw.title.trim();
    } else if (raw.normalized_type || raw.event_type) {
      eventTitle = describeEvent({
        normalized_type: raw.normalized_type || raw.event_type,
        auth_method: raw.auth_method,
        direction: raw.direction,
      }).title;
    } else {
      eventTitle = isKeyframe ? "猫眼关键帧" : "门前访客抓拍";
    }

    var actorRaw = String(raw.actor_name || raw.user_display_name || "").trim();
    var actorName = (actorRaw && actorRaw.toLowerCase() !== "doorbell" && actorRaw.toLowerCase() !== "system")
      ? sanitizeDisplayName(actorRaw, raw.auth_method, raw.user_slot_id)
      : "";

    return {
      media_id: mediaId,
      device_id: String(raw.device_id || "").trim(),
      url: url,
      thumb_url: String(raw.thumb_url || url).trim(),
      captured_at: raw.captured_at || raw.event_created_at || raw.created_at || null,
      event_title: eventTitle,
      actor_name: actorName,
      source_badge: sourceBadge,
      is_keyframe: isKeyframe,
      rotation: raw.rotation != null ? normalizeRotation(raw.rotation) : (raw.rotation_deg != null ? normalizeRotation(raw.rotation_deg) : null),
    };
  }

  function formatLocalYmd(dateObj) {
    var pad = function (n) { return String(n).padStart(2, "0"); };
    return dateObj.getFullYear() + "-" + pad(dateObj.getMonth() + 1) + "-" + pad(dateObj.getDate());
  }

  function computeDateRange(preset) {
    if (!preset || preset === "all") return { date_from: "", date_to: "" };
    var now = new Date();
    var toStr = formatLocalYmd(now);
    if (preset === "today") return { date_from: toStr, date_to: toStr };
    var from = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    if (preset === "7d") from.setDate(from.getDate() - 6);
    else if (preset === "30d") from.setDate(from.getDate() - 29);
    else return { date_from: "", date_to: "" };
    return { date_from: formatLocalYmd(from), date_to: toStr };
  }

  function renderMediaCardHtml(item, idx, globalRotation, scopeAttr) {
    var rotCls = "";
    var badgeCls = "lk-media-src-badge" + (item.is_keyframe ? " is-keyframe" : "");
    var attr = scopeAttr || "data-lk-media-idx";
    return (
      '<button type="button" class="lk-media-card" ' + attr + '="' + idx + '" aria-label="查看抓拍：' + esc(item.event_title) + '">' +
        '<div class="lk-media-thumb">' +
          '<img class="' + rotCls.trim() + '" src="' + esc(item.thumb_url || item.url) + '" loading="lazy" alt="' + esc(item.event_title) + '">' +
          '<span class="' + badgeCls + '">' + esc(item.source_badge) + "</span>" +
        "</div>" +
        '<div class="lk-media-meta">' +
          '<span class="lk-media-title">' + esc(item.event_title) + "</span>" +
          (item.actor_name ? '<span class="lk-media-actor">' + esc(item.actor_name) + "</span>" : "") +
          '<span class="lk-media-time">' + esc(formatCaptureStamp(item.captured_at)) + "</span>" +
        "</div>" +
      "</button>"
    );
  }

  function describeControlMode(statusObj, policyObj) {
    var mode = statusObj && typeof statusObj.control_mode === "string"
      ? statusObj.control_mode.trim().toLowerCase()
      : "";
    var pol = policyObj || (statusObj && statusObj.unlock_policy ? normalizePolicySummary(statusObj.unlock_policy) : null);
    var ready = Boolean(
      mode === "doorbell_unlock_ready" ||
      mode === "remote_unlock_ready" ||
      (pol && pol.masterEnabled && pol.hwVerified) ||
      (statusObj && statusObj.read_only === false)
    );
    return {
      ready: ready,
      summary: ready
        ? "门铃授权开锁已就绪（需二次验证）"
        : "当前为状态监控模式（可在 PC 后台开启门铃远程开锁）",
      shortLabel: ready ? "门铃授权开锁 · 抓拍代理" : "状态监控 · 抓拍代理",
    };
  }

  function supportsPeepholeSnapshot(dev) {
    if (!dev || typeof dev !== "object") return false;
    if (dev.supports_peephole_snapshot === true) return true;
    if (typeof dev.cmrfunc_mask === "number" && dev.cmrfunc_mask > 0 && (dev.cmrfunc_mask & 1)) return true;
    var ab = dev.abilities && typeof dev.abilities === "object" ? dev.abilities : {};
    var cmr = Number(ab["4364"]);
    if (Number.isFinite(cmr) && cmr > 0 && (cmr & 1)) return true;
    var caps = dev.capabilities && typeof dev.capabilities === "object" ? dev.capabilities : {};
    return Boolean(caps.support_video || caps.support_cat_eye);
  }

  var SETTING_CAT_CN = {
    audio: "音频设置",
    security: "安全防护",
    alert: "异常告警",
    peephole: "猫眼与侦测",
  };

  function formatSettingOptionLabel(key, opt) {
    var n = Number(opt);
    if (key === "volume") {
      return ({ 0: "静音", 1: "低音量", 2: "中音量", 3: "高音量" })[n] || String(opt);
    }
    if (key === "video_resolution") {
      return ({ 1: "标清", 2: "高清", 3: "超清" })[n] || String(opt);
    }
    if (key === "human_detect_distance") {
      return n === 0 ? "关闭" : ((n / 10).toFixed(1) + " 米");
    }
    if (key === "delay_auto_lock" || key === "door_unclosed_alert" || key === "wandering_alert" || key === "human_detect_time" || key === "human_detect_interval") {
      return n === 0 ? "关闭" : (n + " 秒");
    }
    return String(opt);
  }

  function isSecurityDowngradeChange(item, nextValue) {
    if (!item || !item.security_sensitive) return false;
    if (item.value_type === "bool") {
      return nextValue === false;
    }
    var n = Number(nextValue);
    var cur = item.current_value != null ? Number(item.current_value) : null;
    if (item.key === "delay_auto_lock" || item.key === "door_unclosed_alert") {
      if (n === 0) return true;
      if (cur !== null && Number.isFinite(cur) && cur > 0 && n > cur) return true;
    }
    return false;
  }

  function minutesToHHMM(min) {
    var m = Math.max(0, Math.min(1439, Number(min) || 0));
    var hh = String(Math.floor(m / 60)).padStart(2, "0");
    var mm = String(m % 60).padStart(2, "0");
    return hh + ":" + mm;
  }

  function hhmmToMinutes(str) {
    var parts = String(str || "00:00").split(":");
    var h = Math.max(0, Math.min(23, Number(parts[0]) || 0));
    var m = Math.max(0, Math.min(59, Number(parts[1]) || 0));
    return h * 60 + m;
  }

  function passcodeTypeLabel(t) {
    var key = String(t || "").toLowerCase();
    return ({ one_time: "一次性", timed: "限时", periodic: "周期" })[key] || "临时";
  }

  function passcodeStatusMeta(st) {
    var key = String(st || "").toLowerCase();
    if (key === "active") return { label: "生效中", cls: "is-online" };
    if (key === "used") return { label: "已使用", cls: "" };
    if (key === "revoked") return { label: "已撤销", cls: "is-offline" };
    if (key === "expired") return { label: "已过期", cls: "is-sleeping" };
    return { label: "待同步", cls: "is-warning" };
  }

  function copyPlainText(text) {
    if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return false; });
    }
    return Promise.resolve(false);
  }

  function isActiveCallUsable(call) {
    if (!call || typeof call !== "object") return false;
    var callId = String(call.call_id || call.id || "").trim();
    if (!callId) return false;
    var st = String(call.state || call.status || "ringing").toLowerCase();
    if (st !== "ringing") return false;
    if (call.expires_at) {
      var ts = Date.parse(call.expires_at);
      if (Number.isFinite(ts) && ts <= Date.now()) return false;
    }
    return true;
  }

  function normalizePolicySummary(raw) {
    if (!raw || typeof raw !== "object") return null;
    var p = raw.policy && typeof raw.policy === "object" ? raw.policy : raw;
    var masterEnabled = Boolean(p.remote_unlock_enabled === true || p.enabled === true);
    var hwVerified = Boolean(p.hardware_verified === true || p.real_device_verified === true || p.verified === true);
    var userAllowed = Boolean(
      p.user_can_remote_unlock === true ||
      p.current_user_allowed === true ||
      p.account_allowed === true ||
      raw.user_can_remote_unlock === true
    );
    var effectiveAllowed = Boolean(
      p.effective_allowed === true ||
      raw.effective_allowed === true ||
      (masterEnabled && hwVerified && userAllowed)
    );
    var requireVendorPin = p.require_vendor_pin !== undefined
      ? Boolean(p.require_vendor_pin)
      : (raw.require_vendor_pin !== undefined ? Boolean(raw.require_vendor_pin) : true);
    var reason = String(p.reason || raw.reason || "").trim();
    return {
      masterEnabled: masterEnabled,
      hwVerified: hwVerified,
      userAllowed: userAllowed,
      effectiveAllowed: effectiveAllowed,
      requireVendorPin: requireVendorPin,
      reason: reason,
    };
  }

  function sanitizeDisplayName(name, authMethod, slotId) {
    var raw = String(name || "").trim();
    if (raw && !/^[A-Z_]+#\w+$/.test(raw) && !/^(DEFAULT|UNKNOWN)$/i.test(raw)) {
      return raw;
    }
    var m = String(authMethod || "").trim().toUpperCase();
    var cn = AUTH_METHOD_CN[m] || "";
    var slot = String(slotId || "").trim();
    if (cn && cn !== "未知方式" && cn !== "默认" && slot) {
      return cn + " " + slot + "号";
    }
    if (slot) return "成员 " + slot + "号";
    return "";
  }

  function describeEvent(ev) {
    var ntype = String((ev && ev.normalized_type) || "").toLowerCase();
    var method = String((ev && ev.auth_method) || "").toUpperCase();
    var dir = String((ev && ev.direction) || "").toLowerCase();
    var dirCn = formatDirection(dir);

    if (ntype === "lock_unlocked") {
      if (method === "INDOOR_BUTTON") return { title: "门内按键开锁", tone: "brand" };
      if (method === "INDOOR_LEVER") return { title: "门内把手开锁", tone: "brand" };
      if (method === "INDOOR") return { title: "门内开锁", tone: "brand" };
      if (method === "MECHANICAL_KEY" || method === "KEY") return { title: "机械钥匙开锁", tone: "brand" };
      var mCn = AUTH_METHOD_CN[method];
      if (mCn && mCn !== "未知方式" && mCn !== "默认") {
        return {
          title: mCn + "开锁" + (dirCn ? " · " + dirCn : ""),
          tone: "brand",
        };
      }
      return { title: dirCn ? dirCn + "开锁" : "门锁已开锁", tone: "brand" };
    }
    if (ntype === "lock_locked") return { title: "已上锁", tone: "secure" };
    if (ntype === "lock_deadbolted") return { title: "已反锁", tone: "secure" };
    if (ntype === "doorbell_ring") return { title: "访客按门铃", tone: "security" };
    if (ntype === "active_monitor") return { title: "主动查看猫眼", tone: "security" };
    if (ntype === "human_wandering") return { title: "门口有人徘徊", tone: "warn" };
    if (ntype === "door_open") return { title: "门已打开", tone: "brand" };
    if (ntype === "door_closed") return { title: "门已关闭", tone: "secure" };
    if (ntype === "door_ajar") return { title: "门未关严提醒", tone: "warn" };
    if (ntype === "alarm_low_battery") return { title: "门锁低电量提醒", tone: "warn" };
    if (ntype === "alarm_tamper_alarm" || ntype === "alarm_lock_tamper" || ntype === "alarm_pry_alarm") {
      return { title: "防撬告警", tone: "danger" };
    }
    if (ntype === "alarm_try_and_error_alarm" || ntype === "alarm_wrong_password_alarm") {
      return { title: "多次验证失败告警", tone: "danger" };
    }
    if (ntype === "alarm_hijack_alarm" || ntype === "alarm_duress_unlock") {
      return { title: "防挟持告警", tone: "danger" };
    }
    if (ntype.indexOf("alarm_") === 0) return { title: "门锁安全告警", tone: "danger" };
    if (ntype === "device_offline") return { title: "门锁已离线", tone: "danger" };
    if (ntype === "device_sleeping") return { title: "门锁进入休眠", tone: "neutral" };
    if (ntype === "device_online") return { title: "门锁已上线", tone: "secure" };
    return { title: "门锁状态动态", tone: "neutral" };
  }

  function isRecentDoorbell(dev, events, alerts) {
    if (Array.isArray(alerts)) {
      for (var i = 0; i < alerts.length; i++) {
        if (String((alerts[i] && alerts[i].id) || "").indexOf("lock_doorbell:") === 0) {
          return { active: true, at: null };
        }
      }
    }
    var now = Date.now();
    if (Array.isArray(events)) {
      for (var j = 0; j < events.length; j++) {
        var ev = events[j];
        if (!ev || ev.normalized_type !== "doorbell_ring" || ev.is_backfill) continue;
        var ts = Date.parse(ev.platform_received_at || ev.event_created_at || "");
        if (Number.isFinite(ts) && now - ts <= 180 * 1000) {
          return { active: true, at: ev.event_created_at || ev.platform_received_at };
        }
      }
    }
    if (dev && dev.last_event_type === "doorbell_ring") {
      var lastTs = Date.parse(dev.last_live_event_at || dev.last_event_at || "");
      if (Number.isFinite(lastTs) && now - lastTs <= 180 * 1000) {
        return { active: true, at: dev.last_event_at || dev.last_live_event_at };
      }
    }
    return { active: false, at: null };
  }

  function findLatestPeepholeEvent(events) {
    if (!Array.isArray(events)) return null;
    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      if (!ev) continue;
      var t = ev.normalized_type;
      if (t === "doorbell_ring" || t === "active_monitor" || t === "human_wandering" || ev.has_image || ev.has_media) {
        return ev;
      }
    }
    return null;
  }

  function findLatestUnlockEvent(events) {
    if (!Array.isArray(events)) return null;
    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      if (ev && ev.normalized_type === "lock_unlocked") return ev;
    }
    return null;
  }

  function renderEventRowHtml(ev, idx, rotation) {
    var info = describeEvent(ev);
    var dotClass = "lk-event-dot";
    if (info.tone === "secure") dotClass += " is-secure";
    else if (info.tone === "security") dotClass += " is-security";
    else if (info.tone === "warn") dotClass += " is-warn";
    else if (info.tone === "danger") dotClass += " is-danger";
    else if (info.tone === "neutral") dotClass += " is-neutral";

    var actor = sanitizeDisplayName(ev.user_display_name, ev.auth_method, ev.user_slot_id);
    var stamp = formatDateTime(ev.event_created_at || ev.platform_received_at);
    var thumbUrl = String(
      ev.thumb_url ||
      ev.snapshot_url ||
      (ev.media_id ? ("/api/lock/media/" + encodeURIComponent(ev.media_id) + "?thumb=1") : "")
    ).trim();

    var tags = [];
    if (actor && ev.normalized_type === "lock_unlocked") {
      tags.push("<span>" + esc(actor) + "</span>");
    }
    if (!thumbUrl && (ev.has_image || ev.has_media)) {
      tags.push('<span class="lk-mini-tag is-media">含抓拍记录</span>');
    }
    if (ev.is_backfill) {
      tags.push('<span class="lk-mini-tag">历史回补</span>');
    }

    var rot = normalizeRotation(rotation);
    var rotCls = "";
    var thumbBtnHtml = thumbUrl
      ? '<button type="button" class="lk-event-thumb-btn" data-lk-ev-media-idx="' + (typeof idx === "number" ? idx : 0) + '"' +
          (ev.media_id ? (' data-lk-ev-media-id="' + esc(ev.media_id) + '"') : "") +
          ' aria-label="查看抓拍大图">' +
          '<img class="' + rotCls.trim() + '" src="' + esc(thumbUrl) + '" loading="lazy" alt="抓拍缩略图">' +
        "</button>"
      : "";

    return (
      '<div class="lk-event-row">' +
        '<span class="' + dotClass + '" aria-hidden="true"></span>' +
        '<div class="lk-event-main">' +
          '<div class="lk-event-top">' +
            '<span class="lk-event-title">' + esc(info.title) + "</span>" +
            '<span class="lk-event-time">' + esc(stamp) + "</span>" +
          "</div>" +
          (tags.length ? '<div class="lk-event-sub">' + tags.join("") + "</div>" : "") +
        "</div>" +
        thumbBtnHtml +
      "</div>"
    );
  }

  function createLockCenterPanel(opts) {
    var o = opts || {};
    var container = o.container || (typeof document !== "undefined" ? document.querySelector("#lockView") : null);
    var api = o.api;
    var headers = typeof o.headers === "function" ? o.headers : function () { return {}; };
    var showToast = typeof o.showToast === "function" ? o.showToast : function () {};
    var onNavigate = typeof o.onNavigate === "function" ? o.onNavigate : function () {};
    var onStatusChange = typeof o.onStatusChange === "function" ? o.onStatusChange : function () {};

    var state = {
      loading: true,
      syncing: false,
      status: null,
      selectedDeviceId: null,
      detail: null,
      events: [],
      users: [],
      media: [],
      mediaSettings: {
        rotation: 0,
        retention_days: 7,
        rotationKey: "rotation",
      },
      policy: null,
      webauthnCreds: [],
      activeCall: null,
      canManage: typeof o.canManage === "boolean" ? o.canManage : false,
      canRemoteUnlock: typeof o.canRemoteUnlock === "boolean" ? o.canRemoteUnlock : false,
      meLoaded: typeof o.canManage === "boolean",
      snapshotBusy: false,
      snapshotFeedback: null, // { status: "ready"|"pending"|"timeout", text, mediaId }
      loadSeq: 0,
      snapshotsSheetHandle: null,
      snapshotsSheetReload: null,
      lbList: null,
      lbIndex: -1,
      lbScale: 1,
      lbTx: 0,
      lbTy: 0,
      lbPortalEl: null,
      lbKeyHandler: null,
      confirmEl: null,
    };

    function hasDom() {
      return typeof document !== "undefined" && document && document.body && typeof document.createElement === "function";
    }

    function backStack() {
      return global.SmartHomeUI && global.SmartHomeUI.backStack ? global.SmartHomeUI.backStack : null;
    }

    function applyMediaSettingsFromObj(obj) {
      if (!obj || typeof obj !== "object") return;
      var src = obj.media_settings && typeof obj.media_settings === "object"
        ? obj.media_settings
        : (obj.settings && typeof obj.settings === "object" ? obj.settings : obj);
      if (src.rotation_deg != null) {
        state.mediaSettings.rotation = normalizeRotation(src.rotation_deg);
        state.mediaSettings.rotationKey = "rotation_deg";
      } else if (src.rotation != null) {
        state.mediaSettings.rotation = normalizeRotation(src.rotation);
        state.mediaSettings.rotationKey = "rotation";
      }
      if (src.retention_days != null && Number.isFinite(Number(src.retention_days))) {
        state.mediaSettings.retention_days = Number(src.retention_days);
      }
    }

    function extractActiveCallFromRes(res) {
      if (!res || typeof res !== "object") return null;
      if (res.active === false) return null;
      var cand = null;
      if (res.active_call && typeof res.active_call === "object") cand = res.active_call;
      else if (res.call && typeof res.call === "object") cand = res.call;
      else if (Array.isArray(res.calls) && res.calls.length) cand = res.calls[0];
      else if (res.call_id || res.id) cand = res;
      return isActiveCallUsable(cand) ? cand : null;
    }

    function syncManageFlagFromStatus(st) {
      if (typeof o.can === "function") {
        state.canManage = Boolean(o.can("lock.manage"));
        state.meLoaded = true;
        return;
      }
      if (st && typeof st.can_manage === "boolean") {
        state.canManage = st.can_manage;
        state.meLoaded = true;
        return;
      }
      if (st && Array.isArray(st.permissions)) {
        state.canManage = st.permissions.indexOf("lock.manage") >= 0;
        state.meLoaded = true;
      }
    }

    async function ensurePermissionsLoaded() {
      if (state.meLoaded || typeof api !== "function") return;
      state.meLoaded = true;
      try {
        var me = await api("/api/admin/me", { headers: headers() });
        if (me && Array.isArray(me.permissions)) {
          state.canManage = me.permissions.indexOf("lock.manage") >= 0 && (me.all_devices !== false);
          state.canRemoteUnlock = me.permissions.indexOf("lock.remote_unlock") >= 0;
        }
      } catch (_) {}
    }

    async function loadPolicyAndPasskeys() {
      if (typeof api !== "function") return;
      var results = await Promise.all([
        api("/api/lock/policy", { headers: headers() }).catch(function () { return null; }),
        api("/api/lock/webauthn/credentials", { headers: headers() }).catch(function () { return null; }),
      ]);
      var polRes = results[0];
      var credRes = results[1];
      if (polRes && typeof polRes === "object") {
        state.policy = normalizePolicySummary(polRes);
      }
      if (credRes && typeof credRes === "object") {
        var list = Array.isArray(credRes.items)
          ? credRes.items
          : (Array.isArray(credRes.credentials) ? credRes.credentials : []);
        state.webauthnCreds = list;
      }
    }

    async function loadMediaAndCall(deviceId, seq) {
      if (typeof api !== "function") return;
      var mediaUrl = "/api/lock/media?limit=24" + (deviceId ? ("&device_id=" + encodeURIComponent(deviceId)) : "");
      var results = await Promise.all([
        api(mediaUrl, { headers: headers() }).catch(function () { return null; }),
        api("/api/lock/calls/active", { headers: headers() }).catch(function () { return null; }),
        api("/api/lock/media/settings", { headers: headers() }).catch(function () { return null; }),
        loadPolicyAndPasskeys(),
      ]);
      if (seq !== state.loadSeq) return;
      var mediaRes = results[0];
      var callRes = results[1];
      var settingsRes = results[2];

      if (mediaRes && typeof mediaRes === "object") {
        var rawItems = Array.isArray(mediaRes.items) ? mediaRes.items : (Array.isArray(mediaRes.media) ? mediaRes.media : []);
        state.media = rawItems.map(normalizeMediaItem).filter(Boolean);
        applyMediaSettingsFromObj(mediaRes);
      }
      if (settingsRes && typeof settingsRes === "object") {
        applyMediaSettingsFromObj(settingsRes);
      }
      var activeCall = extractActiveCallFromRes(callRes) || extractActiveCallFromRes(state.status);
      state.activeCall = activeCall;
    }

    function openSheet(cfg) {
      if (global.SmartHomeUI && typeof global.SmartHomeUI.openBottomSheet === "function") {
        return global.SmartHomeUI.openBottomSheet(cfg);
      }
      showToast("当前环境不支持弹窗组件");
      return null;
    }

    function currentDevice() {
      var devices = (state.status && Array.isArray(state.status.devices)) ? state.status.devices : [];
      if (!devices.length) return null;
      if (state.selectedDeviceId) {
        for (var i = 0; i < devices.length; i++) {
          if (devices[i].device_id === state.selectedDeviceId) {
            return state.detail && state.detail.device_id === devices[i].device_id
              ? Object.assign({}, devices[i], state.detail)
              : devices[i];
          }
        }
      }
      state.selectedDeviceId = devices[0].device_id;
      return state.detail && state.detail.device_id === devices[0].device_id
        ? Object.assign({}, devices[0], state.detail)
        : devices[0];
    }

    function notifyStatus() {
      try {
        onStatusChange(state.status);
      } catch (_) {}
    }

    async function loadDeviceDetail(deviceId, seq) {
      if (!deviceId || typeof api !== "function") return;
      var results = await Promise.all([
        api("/api/lock/devices/" + encodeURIComponent(deviceId), { headers: headers() }).catch(function () { return null; }),
        api("/api/lock/devices/" + encodeURIComponent(deviceId) + "/events?limit=60&offset=0&include_backfill=true", { headers: headers() }).catch(function () { return null; }),
        api("/api/lock/devices/" + encodeURIComponent(deviceId) + "/users", { headers: headers() }).catch(function () { return null; }),
      ]);
      if (seq !== state.loadSeq) return;
      var detailRes = results[0];
      var eventsRes = results[1];
      var usersRes = results[2];

      if (detailRes && detailRes.device) {
        state.detail = detailRes.device;
      }
      if (eventsRes && Array.isArray(eventsRes.items)) {
        state.events = eventsRes.items;
      } else if (detailRes && detailRes.device && Array.isArray(detailRes.device.recent_events)) {
        state.events = detailRes.device.recent_events;
      } else if (detailRes && Array.isArray(detailRes.recent_events)) {
        state.events = detailRes.recent_events;
      }
      if (usersRes && Array.isArray(usersRes.items)) {
        state.users = usersRes.items;
      } else if (detailRes && detailRes.device && Array.isArray(detailRes.device.users)) {
        state.users = detailRes.device.users;
      } else if (detailRes && Array.isArray(detailRes.users)) {
        state.users = detailRes.users;
      }
    }

    async function load(force) {
      if (typeof api !== "function") return null;
      var seq = ++state.loadSeq;
      if (!state.status) {
        state.loading = true;
        render();
      }
      try {
        var st = await api("/api/lock/status", { headers: headers() });
        if (seq !== state.loadSeq) return state.status;
        state.status = st;
        state.loading = false;
        syncManageFlagFromStatus(st);
        applyMediaSettingsFromObj(st);
        if (st && st.unlock_policy && !state.policy) {
          state.policy = normalizePolicySummary(st.unlock_policy);
        }
        state.activeCall = extractActiveCallFromRes(st);
        notifyStatus();

        await ensurePermissionsLoaded();

        var devices = (st && Array.isArray(st.devices)) ? st.devices : [];
        if (st && st.authorized && devices.length > 0) {
          var targetId = state.selectedDeviceId;
          var exists = devices.some(function (d) { return d.device_id === targetId; });
          if (!exists) targetId = devices[0].device_id;
          state.selectedDeviceId = targetId;
          await Promise.all([
            loadDeviceDetail(targetId, seq),
            loadMediaAndCall(targetId, seq),
          ]);
        } else {
          state.detail = null;
          state.events = [];
          state.users = [];
          state.media = [];
          state.activeCall = null;
        }
        if (seq === state.loadSeq) render();
        return state.status;
      } catch (err) {
        if (seq === state.loadSeq) {
          state.loading = false;
          render();
          if (force) showToast(errText(err, "门锁状态读取失败"));
        }
        return null;
      }
    }

    async function syncNow() {
      if (typeof api !== "function" || state.syncing) return null;
      state.syncing = true;
      render();
      try {
        var res = await api("/api/lock/sync", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({}),
        });
        showToast("门锁状态已同步");
        await load(false);
        return res;
      } catch (err) {
        showToast(errText(err, "同步失败，请稍后再试"));
        return null;
      } finally {
        state.syncing = false;
        render();
      }
    }

    // --- Bottom Sheet: Account Authorization ---
    function openAuthSheet() {
      var busy = false;
      var bodyHtml =
        '<form class="lk-sheet-form" data-lk-auth-form="1">' +
          '<p class="lk-sheet-hint">' +
            "建议使用原厂「优智云家」App 分享的<strong>家庭共享子账号</strong>登录，避免影响主手机使用。账号凭据仅加密保存在本机。" +
          "</p>" +
          '<label class="lk-field">' +
            "<span>优智云家手机号</span>" +
            '<input id="lkPhoneInput" name="phone" type="tel" inputmode="tel" maxlength="20" placeholder="请输入 11 位手机号（可省略 +86）" autocomplete="tel" required>' +
          "</label>" +
          '<label class="lk-field">' +
            "<span>登录密码</span>" +
            '<input id="lkPwdInput" name="password" type="password" maxlength="128" placeholder="请输入共享子账号密码" autocomplete="current-password" required>' +
          "</label>" +
          '<button type="submit" class="lk-btn-primary" data-lk-auth-submit="1">确认绑定并同步</button>' +
        "</form>";

      openSheet({
        id: "lock-auth",
        title: "绑定优智云家账号",
        subtitle: "使用家庭共享子账号接入",
        content: bodyHtml,
        onMount: function (sheetEl, sh) {
          var form = sheetEl.querySelector("[data-lk-auth-form]");
          var submitBtn = sheetEl.querySelector("[data-lk-auth-submit]");
          if (!form) return;
          form.addEventListener("submit", async function (ev) {
            ev.preventDefault();
            if (busy) return;
            var phoneInp = sheetEl.querySelector("#lkPhoneInput");
            var pwdInp = sheetEl.querySelector("#lkPwdInput");
            var phone = String((phoneInp && phoneInp.value) || "").trim();
            var password = String((pwdInp && pwdInp.value) || "");
            if (phone.length < 11 || !password) {
              showToast("请输入完整的 11 位手机号与密码");
              return;
            }
            if (pwdInp) pwdInp.value = "";
            busy = true;
            if (submitBtn) {
              submitBtn.disabled = true;
              submitBtn.textContent = "正在验证并同步门锁…";
            }
            try {
              await api("/api/lock/auth/login", {
                method: "POST",
                headers: headers(true),
                body: JSON.stringify({ phone: phone, password: password }),
              });
              password = "";
              sh.close("done");
              showToast("门锁账号绑定成功");
              await load(false);
            } catch (err) {
              showToast(errText(err, "绑定失败，请核对手机号与密码"));
            } finally {
              password = "";
              busy = false;
              if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.textContent = "确认绑定并同步";
              }
            }
          });
        },
      });
    }

    // --- Bottom Sheet: Unlock Records (with Filter Chips) ---
    function openUnlockRecordsSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var activeFilter = "all";
      var records = state.events.slice();
      var loadingList = true;
      var filters = [
        { id: "all", label: "全部" },
        { id: "outside", label: "门外" },
        { id: "inside", label: "门内" },
        { id: "FACE", label: "人脸" },
        { id: "PASSWORD", label: "密码" },
        { id: "CARD", label: "门卡" },
      ];

      function filterEvents(list) {
        var unlocks = list.filter(function (ev) {
          return ev && (ev.normalized_type === "lock_unlocked" || ev.normalized_type === "lock_locked" || ev.normalized_type === "lock_deadbolted");
        });
        if (activeFilter === "all") return unlocks;
        if (activeFilter === "outside") {
          return unlocks.filter(function (ev) { return ev.normalized_type === "lock_unlocked" && ev.direction === "outside"; });
        }
        if (activeFilter === "inside") {
          return unlocks.filter(function (ev) { return ev.normalized_type === "lock_unlocked" && ev.direction === "inside"; });
        }
        if (activeFilter === "PASSWORD") {
          return unlocks.filter(function (ev) {
            return ev.normalized_type === "lock_unlocked" && (ev.auth_method === "PASSWORD" || ev.auth_method === "TEMP_PASSWORD");
          });
        }
        return unlocks.filter(function (ev) {
          return ev.normalized_type === "lock_unlocked" && ev.auth_method === activeFilter;
        });
      }

      function renderBody() {
        var chips = filters.map(function (f) {
          return (
            '<button type="button" class="lk-chip' + (activeFilter === f.id ? " is-active" : "") +
            '" data-lk-filter="' + esc(f.id) + '">' + esc(f.label) + "</button>"
          );
        }).join("");
        var shown = filterEvents(records);
        var listHtml = shown.length
          ? '<div class="lk-timeline">' + shown.map(function (ev, idx) {
              return renderEventRowHtml(ev, idx, state.mediaSettings.rotation);
            }).join("") + "</div>"
          : '<div class="lk-empty">' + (loadingList ? "正在加载开锁记录…" : "当前筛选条件下暂无开锁记录") + "</div>";
        return '<div class="lk-filter-bar" role="tablist" aria-label="筛选开锁记录">' + chips + "</div>" + listHtml;
      }

      var sh = openSheet({
        id: "lock-unlock-records",
        title: "开锁记录",
        subtitle: "按时间倒序展示门外、门内及各类开锁记录",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", function (ev) {
            var thumbBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ev-media-idx]") : null;
            if (thumbBtn) {
              var shown = filterEvents(records);
              var targetEv = shown[Number(thumbBtn.dataset.lkEvMediaIdx)];
              if (targetEv) openEventMediaLightbox(targetEv);
              return;
            }
            var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-filter]") : null;
            if (!btn) return;
            activeFilter = btn.dataset.lkFilter || "all";
            sh.setContent(renderBody());
          });
        },
      });
      if (!sh) return;

      api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/events?limit=100&offset=0&include_backfill=true", {
        headers: headers(),
      }).then(function (res) {
        if (res && Array.isArray(res.items)) {
          records = res.items;
          state.events = res.items;
        }
        loadingList = false;
        sh.setContent(renderBody());
      }).catch(function () {
        loadingList = false;
        sh.setContent(renderBody());
      });
    }

    // --- Bottom Sheet: Doorbell & Wandering / Monitor Records ---
    function openDoorbellRecordsSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var items = state.events.slice();
      var loadingList = true;

      function renderBody() {
        var matched = items.filter(function (ev) {
          return ev && (
            ev.normalized_type === "doorbell_ring" ||
            ev.normalized_type === "human_wandering" ||
            ev.normalized_type === "active_monitor"
          );
        });
        if (!matched.length) {
          return '<div class="lk-empty">' + (loadingList ? "正在加载门铃与门前动态…" : "近期暂无门铃、徘徊或猫眼查看记录") + "</div>";
        }
        return '<div class="lk-timeline">' + matched.map(function (ev, idx) {
          return renderEventRowHtml(ev, idx, state.mediaSettings.rotation);
        }).join("") + "</div>";
      }

      var sh = openSheet({
        id: "lock-doorbell-records",
        title: "门铃记录",
        subtitle: "包含访客按门铃、门口徘徊与猫眼查看动态",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", function (ev) {
            var thumbBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ev-media-idx]") : null;
            if (!thumbBtn) return;
            var matched = items.filter(function (it) {
              return it && (it.normalized_type === "doorbell_ring" || it.normalized_type === "human_wandering" || it.normalized_type === "active_monitor");
            });
            var targetEv = matched[Number(thumbBtn.dataset.lkEvMediaIdx)];
            if (targetEv) openEventMediaLightbox(targetEv);
          });
        },
      });
      if (!sh) return;

      api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/events?limit=100&offset=0&include_backfill=true", {
        headers: headers(),
      }).then(function (res) {
        if (res && Array.isArray(res.items)) items = res.items;
        loadingList = false;
        sh.setContent(renderBody());
      }).catch(function () {
        loadingList = false;
        sh.setContent(renderBody());
      });
    }

    // --- Top-Layer Two-Step Confirm Modal (#lkConfirmModal above Lightbox) ---
    function closeConfirmModal() {
      var bs = backStack();
      if (bs) bs.remove("lk:confirm");
      if (state.confirmEl && state.confirmEl.parentNode) {
        state.confirmEl.parentNode.removeChild(state.confirmEl);
      }
      state.confirmEl = null;
    }

    function openConfirmModal(cfg) {
      if (!hasDom()) return;
      closeConfirmModal();
      var bs = backStack();
      if (bs) bs.push("lk:confirm", function () { closeConfirmModal(); });

      var backdrop = document.createElement("div");
      backdrop.id = "lkConfirmModal";
      backdrop.className = "lk-confirm-backdrop";

      var card = document.createElement("div");
      card.className = "lk-confirm-card";
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-modal", "true");
      card.innerHTML =
        "<strong>" + esc(cfg.title || "确认操作") + "</strong>" +
        "<p>" + esc(cfg.message || "") + "</p>" +
        '<div class="lk-confirm-actions">' +
          '<button type="button" class="lk-btn-secondary" data-lk-cfm="cancel">取消</button>' +
          '<button type="button" class="lk-btn-danger" data-lk-cfm="ok">' + esc(cfg.confirmText || "确认删除") + "</button>" +
        "</div>";

      backdrop.addEventListener("click", async function (ev) {
        if (ev.target === backdrop) {
          closeConfirmModal();
          return;
        }
        var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-cfm]") : null;
        if (!btn) return;
        if (btn.dataset.lkCfm === "cancel") {
          closeConfirmModal();
          return;
        }
        if (btn.dataset.lkCfm === "ok") {
          closeConfirmModal();
          if (typeof cfg.onConfirm === "function") await cfg.onConfirm();
        }
      });

      backdrop.appendChild(card);
      document.body.appendChild(backdrop);
      state.confirmEl = backdrop;
    }

    // --- Active Peephole Snapshot (LOCK-V2-P6, single-shot, zero auto-loop) ---
    async function triggerActiveSnapshot() {
      var dev = currentDevice();
      if (!dev || !state.canManage || state.snapshotBusy) return;
      state.snapshotBusy = true;
      state.snapshotFeedback = { status: "pending", text: "正在唤醒猫眼抓拍...", mediaId: "" };
      render();
      try {
        var res = await api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/snapshot", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({}),
        });
        var st = String((res && res.status) || "").toLowerCase();
        if (st === "ready") {
          var mySeq = state.loadSeq;
          await loadMediaAndCall(dev.device_id, mySeq);
          state.snapshotFeedback = {
            status: "ready",
            text: (res && res.message) || "猫眼抓拍完成，已更新至相册",
            mediaId: String((res && res.media_id) || ""),
          };
          showToast("猫眼抓拍完成");
        } else {
          state.snapshotFeedback = {
            status: st || "pending",
            text: (res && res.message) || (st === "timeout" ? "门锁猫眼响应超时，请稍后再试" : "已下发抓拍指令，等待门锁上传画面"),
            mediaId: "",
          };
          showToast(state.snapshotFeedback.text);
        }
      } catch (err) {
        var msg = errText(err, "主动抓拍失败，请稍后重试");
        state.snapshotFeedback = null;
        showToast(msg);
      } finally {
        state.snapshotBusy = false;
        render();
      }
    }

    // --- Top-Layer Immersive Snapshot Lightbox (#lkLightboxPortal on document.body) ---
    function activeLightboxList() {
      return Array.isArray(state.lbList) ? state.lbList : state.media;
    }

    function closeLightbox() {
      closeConfirmModal();
      var bs = backStack();
      if (bs) bs.remove("lk:lightbox");
      state.lbIndex = -1;
      state.lbList = null;
      state.lbScale = 1;
      state.lbTx = 0;
      state.lbTy = 0;
      if (state.lbKeyHandler && hasDom()) {
        document.removeEventListener("keydown", state.lbKeyHandler);
        state.lbKeyHandler = null;
      }
      if (state.lbPortalEl && state.lbPortalEl.parentNode) {
        state.lbPortalEl.parentNode.removeChild(state.lbPortalEl);
      }
      state.lbPortalEl = null;
      if (hasDom()) {
        document.body.classList.remove("lk-lb-open");
      }
    }

    function applyLightboxTransform() {
      if (!state.lbPortalEl) return;
      var img = state.lbPortalEl.querySelector(".lk-lb-img");
      if (!img) return;
      var list = activeLightboxList();
      var item = list[state.lbIndex];
      var rot = item && item.rotation != null ? item.rotation : state.mediaSettings.rotation;
      img.style.transform =
        "translate3d(" + state.lbTx.toFixed(1) + "px, " + state.lbTy.toFixed(1) + "px, 0) " +
        "scale(" + state.lbScale.toFixed(3) + ")" +
        "";
    }

    async function saveMediaSnapshot(item) {
      if (!item || !item.url || !hasDom()) return;
      var stamp = (item.captured_at || "").replace(/[^0-9]/g, "").slice(0, 14) || String(Date.now());
      var filename = "lock_snapshot_" + stamp + ".jpg";
      try {
        var resp = await fetch(item.url, { credentials: "same-origin", cache: "no-store" });
        if (!resp.ok) throw new Error("download failed");
        var blob = await resp.blob();
        var blobUrl = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = blobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(blobUrl); }, 4000);
        showToast("已开始保存图片");
      } catch (_) {
        var link = document.createElement("a");
        link.href = item.url;
        link.download = filename;
        link.target = "_blank";
        link.rel = "noopener";
        document.body.appendChild(link);
        link.click();
        link.remove();
      }
    }

    function renderLightbox() {
      if (!hasDom()) return;
      var list = activeLightboxList();
      if (!list.length || state.lbIndex < 0 || state.lbIndex >= list.length) {
        closeLightbox();
        return;
      }
      var item = list[state.lbIndex];
      var total = list.length;
      var canPrev = state.lbIndex > 0;
      var canNext = state.lbIndex < total - 1;

      if (!state.lbPortalEl) {
        var existing = document.getElementById("lkLightboxPortal");
        if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
        var portal = document.createElement("div");
        portal.id = "lkLightboxPortal";
        portal.className = "lk-lb-portal";
        portal.setAttribute("role", "dialog");
        portal.setAttribute("aria-modal", "true");
        portal.setAttribute("aria-label", "访客抓拍预览");
        portal.addEventListener("click", handleLightboxClick);
        document.body.appendChild(portal);
        state.lbPortalEl = portal;
      }

      state.lbScale = 1;
      state.lbTx = 0;
      state.lbTy = 0;

      var subLine = item.actor_name
        ? (item.actor_name + " · " + formatFullDateTime(item.captured_at))
        : formatFullDateTime(item.captured_at);

      state.lbPortalEl.innerHTML =
        '<header class="lk-lb-topbar">' +
          '<button type="button" class="lk-lb-back" data-lk-lb-act="close" aria-label="返回">' +
            svg("back", 22) +
          "</button>" +
          '<div class="lk-lb-meta">' +
            "<strong>" + esc(item.event_title) + "</strong>" +
            "<small>" + esc(subLine) + "</small>" +
          "</div>" +
          '<span class="lk-lb-badge">' + esc(item.source_badge) + "</span>" +
        "</header>" +

        '<div class="lk-lb-stage" data-lk-lb-stage="1">' +
          '<img class="lk-lb-img" src="' + esc(item.url) + '" alt="' + esc(item.event_title) + '">' +
          (total > 1
            ? '<button type="button" class="lk-lb-nav is-prev" data-lk-lb-act="prev" aria-label="上一张"' + (canPrev ? "" : " disabled") + ">" + svg("prev", 22) + "</button>" +
              '<button type="button" class="lk-lb-nav is-next" data-lk-lb-act="next" aria-label="下一张"' + (canNext ? "" : " disabled") + ">" + svg("next", 22) + "</button>"
            : "") +
        "</div>" +

        '<footer class="lk-lb-footer">' +
          '<span class="lk-lb-counter">' + (state.lbIndex + 1) + " / " + total + "</span>" +
          '<div class="lk-lb-actions">' +
            '<button type="button" class="lk-lb-btn" data-lk-lb-act="save">' + svg("download", 16) + "<span>保存图片</span></button>" +
            (state.canManage && item.media_id
              ? '<button type="button" class="lk-lb-btn is-danger" data-lk-lb-act="delete">' + svg("trash", 16) + "<span>删除抓拍</span></button>"
              : "") +
          "</div>" +
        "</footer>";

      applyLightboxTransform();
      bindLightboxInteractions(state.lbPortalEl);
    }

    async function handleLightboxClick(ev) {
      var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-lb-act]") : null;
      if (!btn || btn.disabled) return;
      var act = btn.dataset.lkLbAct;
      var list = activeLightboxList();
      var item = list[state.lbIndex];
      if (act === "close") {
        closeLightbox();
      } else if (act === "prev" && state.lbIndex > 0) {
        state.lbIndex -= 1;
        renderLightbox();
      } else if (act === "next" && state.lbIndex < list.length - 1) {
        state.lbIndex += 1;
        renderLightbox();
      } else if (act === "save" && item) {
        await saveMediaSnapshot(item);
      } else if (act === "delete" && item && item.media_id && state.canManage) {
        openConfirmModal({
          title: "删除这条抓拍？",
          message: "删除后将从本机抓拍缓存中永久移除（不会影响厂商云端记录），确认继续？",
          confirmText: "确认删除",
          onConfirm: async function () {
            try {
              await api("/api/lock/media/" + encodeURIComponent(item.media_id), {
                method: "DELETE",
                headers: headers(true),
              });
              state.media = state.media.filter(function (m) { return m.media_id !== item.media_id; });
              if (Array.isArray(state.lbList)) {
                state.lbList = state.lbList.filter(function (m) { return m.media_id !== item.media_id; });
              }
              showToast("已删除抓拍");
              var nextList = activeLightboxList();
              if (!nextList.length) {
                closeLightbox();
              } else {
                state.lbIndex = Math.min(state.lbIndex, nextList.length - 1);
                renderLightbox();
              }
              render();
              refreshSnapshotsSheetBody();
            } catch (err) {
              showToast(errText(err, "删除抓拍失败"));
            }
          },
        });
      }
    }

    function bindLightboxInteractions(portal) {
      var stage = portal.querySelector("[data-lk-lb-stage]");
      var img = portal.querySelector(".lk-lb-img");
      var lastTapAt = 0;
      var pinchStartDist = 0;
      var pinchStartScale = 1;
      var dragStartX = 0;
      var dragStartY = 0;
      var startTx = 0;
      var startTy = 0;
      var swipeStartX = 0;
      var isPinching = false;
      var isDragging = false;

      function touchDist(t1, t2) {
        var dx = t2.clientX - t1.clientX;
        var dy = t2.clientY - t1.clientY;
        return Math.sqrt(dx * dx + dy * dy);
      }

      if (stage) {
        stage.addEventListener("dblclick", function (ev) {
          ev.preventDefault();
          if (state.lbScale > 1.05) {
            state.lbScale = 1;
            state.lbTx = 0;
            state.lbTy = 0;
          } else {
            state.lbScale = 2.2;
          }
          applyLightboxTransform();
        });

        stage.addEventListener("touchstart", function (ev) {
          if (ev.target && typeof ev.target.closest === "function" && ev.target.closest("button")) return;
          if (ev.touches.length === 2) {
            isPinching = true;
            isDragging = false;
            pinchStartDist = touchDist(ev.touches[0], ev.touches[1]);
            pinchStartScale = state.lbScale;
            if (img) img.classList.add("is-gesturing");
            return;
          }
          if (ev.touches.length === 1) {
            var now = Date.now();
            if (now - lastTapAt < 280) {
              lastTapAt = 0;
              if (state.lbScale > 1.05) {
                state.lbScale = 1;
                state.lbTx = 0;
                state.lbTy = 0;
              } else {
                state.lbScale = 2.2;
              }
              applyLightboxTransform();
              return;
            }
            lastTapAt = now;
            isPinching = false;
            isDragging = true;
            dragStartX = ev.touches[0].clientX;
            dragStartY = ev.touches[0].clientY;
            swipeStartX = dragStartX;
            startTx = state.lbTx;
            startTy = state.lbTy;
            if (img) img.classList.add("is-gesturing");
          }
        }, { passive: true });

        stage.addEventListener("touchmove", function (ev) {
          if (isPinching && ev.touches.length === 2) {
            ev.preventDefault();
            var d = touchDist(ev.touches[0], ev.touches[1]);
            if (pinchStartDist > 0) {
              state.lbScale = Math.max(1, Math.min(3.5, pinchStartScale * (d / pinchStartDist)));
              if (state.lbScale <= 1.02) {
                state.lbTx = 0;
                state.lbTy = 0;
              }
              applyLightboxTransform();
            }
            return;
          }
          if (isDragging && ev.touches.length === 1 && state.lbScale > 1.05) {
            ev.preventDefault();
            var dx = ev.touches[0].clientX - dragStartX;
            var dy = ev.touches[0].clientY - dragStartY;
            var maxPan = 220 * state.lbScale;
            state.lbTx = Math.max(-maxPan, Math.min(maxPan, startTx + dx));
            state.lbTy = Math.max(-maxPan, Math.min(maxPan, startTy + dy));
            applyLightboxTransform();
          }
        }, { passive: false });

        stage.addEventListener("touchend", function (ev) {
          if (img) img.classList.remove("is-gesturing");
          if (isPinching) {
            isPinching = false;
            if (state.lbScale <= 1.04) {
              state.lbScale = 1;
              state.lbTx = 0;
              state.lbTy = 0;
              applyLightboxTransform();
            }
            return;
          }
          if (isDragging) {
            isDragging = false;
            if (state.lbScale <= 1.05 && ev.changedTouches && ev.changedTouches.length === 1) {
              var list = activeLightboxList();
              var deltaX = ev.changedTouches[0].clientX - swipeStartX;
              if (deltaX <= -54 && state.lbIndex < list.length - 1) {
                state.lbIndex += 1;
                renderLightbox();
              } else if (deltaX >= 54 && state.lbIndex > 0) {
                state.lbIndex -= 1;
                renderLightbox();
              }
            }
          }
        }, { passive: true });
      }
    }

    function openLightbox(index, customList) {
      var list = Array.isArray(customList) ? customList : state.media;
      if (!hasDom() || !list.length) return;
      state.lbList = Array.isArray(customList) ? customList : null;
      state.lbIndex = Math.max(0, Math.min(Number(index) || 0, list.length - 1));
      var bs = backStack();
      if (bs) bs.push("lk:lightbox", function () { closeLightbox(); });
      document.body.classList.add("lk-lb-open");
      if (!state.lbKeyHandler) {
        state.lbKeyHandler = function (ev) {
          if (state.confirmEl) return;
          var curList = activeLightboxList();
          if (ev.key === "Escape") {
            ev.preventDefault();
            closeLightbox();
          } else if (ev.key === "ArrowLeft" && state.lbIndex > 0) {
            state.lbIndex -= 1;
            renderLightbox();
          } else if (ev.key === "ArrowRight" && state.lbIndex < curList.length - 1) {
            state.lbIndex += 1;
            renderLightbox();
          }
        };
        document.addEventListener("keydown", state.lbKeyHandler);
      }
      renderLightbox();
    }

    function openEventMediaLightbox(ev) {
      if (!ev) return;
      var mid = String(ev.media_id || "").trim();
      if (mid && state.media.length) {
        for (var i = 0; i < state.media.length; i++) {
          if (state.media[i] && state.media[i].media_id === mid) {
            openLightbox(i);
            return;
          }
        }
      }
      var fullUrl = String(
        ev.snapshot_url ||
        (mid ? ("/api/lock/media/" + encodeURIComponent(mid)) : "") ||
        ev.thumb_url ||
        ""
      ).trim();
      if (!fullUrl) return;
      var item = normalizeMediaItem({
        media_id: mid,
        device_id: ev.device_id || "",
        url: fullUrl,
        thumb_url: ev.thumb_url || fullUrl,
        captured_at: ev.event_created_at || ev.platform_received_at || null,
        event_title: describeEvent(ev).title,
        actor_name: sanitizeDisplayName(ev.user_display_name, ev.auth_method, ev.user_slot_id),
        source_label: "事件抓拍",
      });
      if (item) openLightbox(0, [item]);
    }

    // --- Bottom Sheet: Visitor Snapshots Gallery (LOCK-V2 Filterable Media) ---
    function refreshSnapshotsSheetBody() {
      if (typeof state.snapshotsSheetReload === "function") {
        state.snapshotsSheetReload();
      }
    }

    function openSnapshotsSheet() {
      var dev = currentDevice();
      if (!dev) return;

      var eventType = "";
      var datePreset = "all";
      var sheetItems = state.media.slice();
      var loadingList = true;
      var reqSeq = 0;

      var eventFilters = [
        { id: "", label: "全部" },
        { id: "doorbell_ring", label: "门铃呼叫" },
        { id: "active_monitor", label: "主动猫眼" },
        { id: "human_wandering", label: "门口徘徊" },
        { id: "alarm", label: "异常告警" },
      ];
      var dateFilters = [
        { id: "all", label: "全部" },
        { id: "today", label: "今天" },
        { id: "7d", label: "近7天" },
        { id: "30d", label: "近30天" },
      ];

      function renderBody() {
        var note =
          '<div class="lk-native-tip">' +
            svg("phone", 15) +
            "<span>每张抓拍均标注实际拍摄时间与来源；如需实时视频或双向语音对讲，请在「优智云家」App 中查看。</span>" +
          "</div>";

        var evChips = eventFilters.map(function (f) {
          return (
            '<button type="button" class="lk-chip' + (eventType === f.id ? " is-active" : "") +
            '" data-lk-snap-ev="' + esc(f.id) + '">' + esc(f.label) + "</button>"
          );
        }).join("");

        var dtChips = dateFilters.map(function (d) {
          return (
            '<button type="button" class="lk-chip' + (datePreset === d.id ? " is-active" : "") +
            '" data-lk-snap-dt="' + esc(d.id) + '">' + esc(d.label) + "</button>"
          );
        }).join("");

        var filterControls =
          '<div class="lk-snap-filters">' +
            '<div class="lk-filter-bar" role="tablist" aria-label="按事件类型筛选抓拍">' + evChips + "</div>" +
            '<div class="lk-filter-bar" role="tablist" aria-label="按日期范围筛选抓拍">' + dtChips + "</div>" +
          "</div>";

        if (!sheetItems.length) {
          return (
            note +
            filterControls +
            '<div class="lk-empty">' + (loadingList ? "正在加载访客抓拍…" : "当前筛选条件下暂无访客抓拍") + "</div>"
          );
        }
        var cards = sheetItems.map(function (item, idx) {
          return renderMediaCardHtml(item, idx, state.mediaSettings.rotation, "data-lk-sheet-media-idx");
        }).join("");
        return note + filterControls + '<div class="lk-media-grid">' + cards + "</div>";
      }

      function fetchFiltered() {
        var mySeq = ++reqSeq;
        loadingList = true;
        if (state.snapshotsSheetHandle === sh) sh.setContent(renderBody());

        var params = ["limit=48", "device_id=" + encodeURIComponent(dev.device_id)];
        if (eventType) params.push("event_type=" + encodeURIComponent(eventType));
        var range = computeDateRange(datePreset);
        if (range.date_from) params.push("date_from=" + encodeURIComponent(range.date_from));
        if (range.date_to) params.push("date_to=" + encodeURIComponent(range.date_to));

        api("/api/lock/media?" + params.join("&"), { headers: headers() })
          .then(function (res) {
            if (mySeq !== reqSeq) return;
            if (res && typeof res === "object") {
              var rawItems = Array.isArray(res.items) ? res.items : (Array.isArray(res.media) ? res.media : []);
              sheetItems = rawItems.map(normalizeMediaItem).filter(Boolean);
              applyMediaSettingsFromObj(res);
              if (!eventType && datePreset === "all") {
                state.media = sheetItems.slice();
                render();
              }
            }
            loadingList = false;
            if (state.snapshotsSheetHandle === sh) sh.setContent(renderBody());
          })
          .catch(function () {
            if (mySeq !== reqSeq) return;
            loadingList = false;
            if (state.snapshotsSheetHandle === sh) sh.setContent(renderBody());
          });
      }

      var sh = openSheet({
        id: "lock-snapshots",
        title: "访客抓拍",
        subtitle: "点击图片可全屏缩放查看、保存或管理",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", function (ev) {
            var evBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-snap-ev]") : null;
            if (evBtn) {
              eventType = evBtn.dataset.lkSnapEv || "";
              fetchFiltered();
              return;
            }
            var dtBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-snap-dt]") : null;
            if (dtBtn) {
              datePreset = dtBtn.dataset.lkSnapDt || "all";
              fetchFiltered();
              return;
            }
            var card = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-sheet-media-idx]") : null;
            if (!card) return;
            openLightbox(Number(card.dataset.lkSheetMediaIdx), sheetItems);
          });
        },
        onClose: function () {
          state.snapshotsSheetHandle = null;
          state.snapshotsSheetReload = null;
        },
      });
      if (!sh) return;
      state.snapshotsSheetHandle = sh;
      state.snapshotsSheetReload = fetchFiltered;
      fetchFiltered();
    }

    // --- Bottom Sheet: Federal Family Members Grouping & Cloud Alias Sync (LOCK-V2-P7) ---
    function openMembersSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var federalUsers = [];
      var ungroupedUsers = state.users.slice();
      var groupMemberships = [];
      var loadingMembers = true;
      var savingKey = "";
      var syncingKey = "";
      var linkingKey = "";
      var creatingMember = false;
      var editingFedId = "";
      var busyFedId = "";

      function renderCredCard(u) {
        var method = String(u.auth_method || "UNKNOWN").toUpperCase();
        var slot = String(u.user_slot_id || "");
        var key = method + ":" + slot;
        var display = sanitizeDisplayName(u.display_name || u.local_nickname || u.vendor_alias, method, slot);
        var methodCn = formatMethod(method);
        var roleCn = String(u.role || "").toLowerCase() === "admin" ? "管理员" : "普通成员";
        var aliasNote = u.vendor_alias ? (" · 云端名：" + u.vendor_alias) : "";
        var isSaving = savingKey === key;
        var isSyncing = syncingKey === key;
        var isLinking = linkingKey === key;
        var curFid = String(u.federal_user_id || "").trim();
        var memberSelectHtml = state.canManage
          ? '<div class="lk-member-edit">' +
              '<select class="lk-member-select" data-lk-cred-member="1" ' +
                'data-lk-method="' + esc(method) + '" data-lk-slot="' + esc(slot) + '"' +
                (isLinking ? " disabled" : "") + ' aria-label="归属家庭成员">' +
                '<option value=""' + (!curFid ? " selected" : "") + ">未归属成员</option>" +
                federalUsers.map(function (fu) {
                  var fid = String(fu.federal_user_id || "");
                  var fname = String(fu.alias || "").trim() || ("成员 " + fid);
                  return '<option value="' + esc(fid) + '"' + (curFid === fid ? " selected" : "") + ">" + esc("归属：" + fname) + "</option>";
                }).join("") +
              "</select>" +
            "</div>"
          : "";

        return (
          '<div class="lk-member-card" data-lk-user-card="' + esc(key) + '">' +
            '<div class="lk-member-top">' +
              '<div class="lk-member-info">' +
                "<strong>" + esc(display || (methodCn + " " + slot + "号")) + "</strong>" +
                "<small>" + esc(methodCn + " · 槽位 #" + slot + " · " + roleCn + aliasNote) + "</small>" +
              "</div>" +
              '<span class="lk-pill">' + esc(methodCn) + "</span>" +
            "</div>" +
            memberSelectHtml +
            '<div class="lk-member-edit">' +
              '<input type="text" maxlength="40" placeholder="输入本地备注名（留空清除）" value="' +
                esc(u.local_nickname || "") +
                '" data-lk-nick-input="' + esc(key) + '" aria-label="成员本地备注名">' +
              '<button type="button" class="lk-member-save" data-lk-nick-save="1" ' +
                'data-lk-method="' + esc(method) + '" data-lk-slot="' + esc(slot) + '"' +
                (isSaving || isSyncing ? " disabled" : "") + ">" + (isSaving ? "保存中" : "保存") + "</button>" +
              (state.canManage
                ? '<button type="button" class="lk-member-sync" data-lk-nick-sync="1" ' +
                    'data-lk-method="' + esc(method) + '" data-lk-slot="' + esc(slot) + '"' +
                    (isSaving || isSyncing ? " disabled" : "") + ">" + (isSyncing ? "同步中" : "同步到云端") + "</button>"
                : "") +
            "</div>" +
          "</div>"
        );
      }

      function renderBody() {
        var hint =
          '<p class="lk-sheet-hint">' +
            "按家庭成员聚合展示人脸、指纹、密码与门卡凭证；支持修改本地备注名" +
            (state.canManage ? "，也可按需将备注名同步到门锁云端。" : "。") +
          "</p>";
        if (loadingMembers && !federalUsers.length && !ungroupedUsers.length) {
          return hint + '<div class="lk-empty">正在读取家庭成员与门锁凭证…</div>';
        }
        if (!federalUsers.length && !ungroupedUsers.length) {
          return hint + '<div class="lk-empty">暂无已同步的门锁成员槽位</div>';
        }

        var parts = [hint];
        if (state.canManage) {
          parts.push(
            '<div class="lk-member-card">' +
              '<div class="lk-member-edit">' +
                '<input type="text" maxlength="16" placeholder="新增家庭成员名称（如：爷爷、阿姨）" ' +
                  'data-lk-new-member-input="1" aria-label="新增家庭成员名称">' +
                '<button type="button" class="lk-member-save" data-lk-new-member-add="1"' +
                  (creatingMember ? " disabled" : "") + ">" + (creatingMember ? "新增中" : "新增成员") + "</button>" +
              "</div>" +
            "</div>"
          );
        }
        if (federalUsers.length) {
          parts.push('<div class="sh-sheet-list">' + federalUsers.map(function (fed) {
            var fid = String(fed.federal_user_id || "");
            var creds = Array.isArray(fed.credentials) ? fed.credentials : [];
            var fedTitle = String(fed.alias || "").trim() || ("家庭成员 " + fid.slice(0, 6));
            var isEditing = editingFedId === fid;
            var isBusy = busyFedId === fid;
            var headRight = state.canManage
              ? '<div class="lk-fed-actions">' +
                  '<span class="lk-pill is-brand">' + creds.length + " 个凭证</span>" +
                  '<button type="button" class="lk-text-btn" data-lk-fed-edit="1" data-lk-fed-id="' + esc(fid) + '"' + (isBusy ? " disabled" : "") + ">改名</button>" +
                  '<button type="button" class="lk-text-btn is-danger" data-lk-fed-del="1" data-lk-fed-id="' + esc(fid) + '" data-lk-fed-alias="' + esc(fedTitle) + '"' + (isBusy ? " disabled" : "") + ">删除</button>" +
                "</div>"
              : '<span class="lk-pill is-brand">' + creds.length + " 个凭证</span>";
            var renameRow = isEditing
              ? '<div class="lk-member-edit" style="margin-bottom:8px;">' +
                  '<input type="text" maxlength="16" value="' + esc(fedTitle) + '" data-lk-fed-rename-input="' + esc(fid) + '" aria-label="修改成员名称">' +
                  '<button type="button" class="lk-member-save" data-lk-fed-rename-save="1" data-lk-fed-id="' + esc(fid) + '"' + (isBusy ? " disabled" : "") + ">" + (isBusy ? "保存中" : "确定") + "</button>" +
                  '<button type="button" class="lk-member-sync" data-lk-fed-rename-cancel="1">取消</button>' +
                "</div>"
              : "";
            return (
              '<div class="lk-fed-group">' +
                '<div class="lk-fed-head">' +
                  "<strong>" + esc(fedTitle) + "</strong>" +
                  headRight +
                "</div>" +
                renameRow +
                (creds.length
                  ? '<div class="sh-sheet-list">' + creds.map(renderCredCard).join("") + "</div>"
                  : '<p class="lk-readonly-tip">暂无关联开锁凭证（可在下方凭证中选择归属）</p>') +
              "</div>"
            );
          }).join("") + "</div>");
        }

        if (ungroupedUsers.length) {
          if (federalUsers.length) {
            parts.push('<div class="lk-cat-heading">未分组成员凭证</div>');
          }
          parts.push('<div class="sh-sheet-list">' + ungroupedUsers.map(renderCredCard).join("") + "</div>");
        }

        if (groupMemberships.length) {
          parts.push('<div class="lk-cat-heading">家庭共享账号</div>');
          parts.push('<div class="lk-kv-list">' + groupMemberships.map(function (m) {
            var name = m.alias || m.name || m.nickname || "共享成员";
            var role = m.role || m.permission || "成员";
            return '<div class="lk-kv-row"><span>' + esc(name) + "</span><strong>" + esc(role) + "</strong></div>";
          }).join("") + "</div>");
        }

        return parts.join("");
      }

      function fetchMembers(sh) {
        api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/members", { headers: headers() })
          .then(function (res) {
            if (res && typeof res === "object") {
              federalUsers = Array.isArray(res.federal_users) ? res.federal_users : [];
              ungroupedUsers = Array.isArray(res.ungrouped_users) ? res.ungrouped_users : [];
              groupMemberships = Array.isArray(res.group_memberships) ? res.group_memberships : [];
            }
            loadingMembers = false;
            sh.setContent(renderBody());
          })
          .catch(function () {
            api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/users", { headers: headers() })
              .then(function (uRes) {
                if (uRes && Array.isArray(uRes.items)) {
                  ungroupedUsers = uRes.items;
                  state.users = uRes.items;
                }
                loadingMembers = false;
                sh.setContent(renderBody());
              })
              .catch(function () {
                loadingMembers = false;
                sh.setContent(renderBody());
              });
          });
      }

      var sh = openSheet({
        id: "lock-members",
        title: "家庭成员",
        subtitle: "成员聚合凭证与云端备注同步",
        content: renderBody(),
        onMount: function (sheetEl) {
          function applyMembersPayload(m) {
            if (m && typeof m === "object") {
              federalUsers = Array.isArray(m.federal_users) ? m.federal_users : federalUsers;
              ungroupedUsers = Array.isArray(m.ungrouped_users) ? m.ungrouped_users : ungroupedUsers;
              groupMemberships = Array.isArray(m.group_memberships) ? m.group_memberships : groupMemberships;
            }
          }

          sheetEl.addEventListener("change", async function (ev) {
            var sel = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-cred-member]") : null;
            if (!sel || sel.disabled || !state.canManage) return;
            var method = sel.dataset.lkMethod || "";
            var slot = sel.dataset.lkSlot || "";
            var fid = String(sel.value || "").trim();
            var key = method + ":" + slot;
            linkingKey = key;
            sh.setContent(renderBody());
            try {
              var res = await api(
                "/api/lock/devices/" + encodeURIComponent(dev.device_id) +
                  "/users/" + encodeURIComponent(method) +
                  "/" + encodeURIComponent(slot) + "/member",
                {
                  method: "PUT",
                  headers: headers(true),
                  body: JSON.stringify({ federal_user_id: fid }),
                }
              );
              applyMembersPayload(res && res.members);
              showToast(fid ? "已绑定凭证到所选家庭成员" : "已取消该凭证的成员归属");
              load(false);
            } catch (err) {
              showToast(errText(err, "修改凭证归属失败"));
              fetchMembers(sh);
            } finally {
              linkingKey = "";
              sh.setContent(renderBody());
            }
          });

          sheetEl.addEventListener("click", async function (ev) {
            var addBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-new-member-add]") : null;
            if (addBtn && !addBtn.disabled && state.canManage) {
              var addInp = sheetEl.querySelector("[data-lk-new-member-input]");
              var newAlias = String((addInp && addInp.value) || "").trim();
              if (!newAlias) {
                showToast("请输入家庭成员名称");
                return;
              }
              creatingMember = true;
              sh.setContent(renderBody());
              try {
                var cRes = await api(
                  "/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/members",
                  {
                    method: "POST",
                    headers: headers(true),
                    body: JSON.stringify({ alias: newAlias }),
                  }
                );
                applyMembersPayload(cRes && cRes.members);
                showToast("已新增家庭成员「" + newAlias + "」");
                load(false);
              } catch (err) {
                showToast(errText(err, "新增家庭成员失败"));
              } finally {
                creatingMember = false;
                sh.setContent(renderBody());
              }
              return;
            }

            var editFedBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-fed-edit]") : null;
            if (editFedBtn && !editFedBtn.disabled && state.canManage) {
              editingFedId = editFedBtn.dataset.lkFedId || "";
              sh.setContent(renderBody());
              return;
            }

            var cancelFedBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-fed-rename-cancel]") : null;
            if (cancelFedBtn) {
              editingFedId = "";
              sh.setContent(renderBody());
              return;
            }

            var saveFedBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-fed-rename-save]") : null;
            if (saveFedBtn && !saveFedBtn.disabled && state.canManage) {
              var rfid = saveFedBtn.dataset.lkFedId || "";
              var rinp = sheetEl.querySelector('[data-lk-fed-rename-input="' + rfid.replace(/"/g, '\"') + '"]');
              var rAlias = String((rinp && rinp.value) || "").trim();
              if (!rAlias) {
                showToast("请输入成员名称");
                return;
              }
              busyFedId = rfid;
              sh.setContent(renderBody());
              try {
                var rRes = await api(
                  "/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/members/" + encodeURIComponent(rfid),
                  {
                    method: "PUT",
                    headers: headers(true),
                    body: JSON.stringify({ alias: rAlias }),
                  }
                );
                applyMembersPayload(rRes && rRes.members);
                editingFedId = "";
                showToast("已将成员名称更新为「" + rAlias + "」");
                load(false);
              } catch (err) {
                showToast(errText(err, "修改成员名称失败"));
              } finally {
                busyFedId = "";
                sh.setContent(renderBody());
              }
              return;
            }

            var delFedBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-fed-del]") : null;
            if (delFedBtn && !delFedBtn.disabled && state.canManage) {
              var dfid = delFedBtn.dataset.lkFedId || "";
              var dAlias = delFedBtn.dataset.lkFedAlias || dfid;
              if (!window.confirm("确认删除家庭成员「" + dAlias + "」？（仅删除云端成员分组，不会删除门锁硬件中已录入的人脸/密码/门卡）")) {
                return;
              }
              busyFedId = dfid;
              sh.setContent(renderBody());
              try {
                var dRes = await api(
                  "/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/members/" + encodeURIComponent(dfid),
                  {
                    method: "DELETE",
                    headers: headers(true),
                  }
                );
                applyMembersPayload(dRes && dRes.members);
                if (editingFedId === dfid) editingFedId = "";
                showToast("已删除家庭成员「" + dAlias + "」");
                load(false);
              } catch (err) {
                showToast(errText(err, "删除家庭成员失败"));
              } finally {
                busyFedId = "";
                sh.setContent(renderBody());
              }
              return;
            }

            var saveBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-nick-save]") : null;
            if (saveBtn && !saveBtn.disabled) {
              var method = saveBtn.dataset.lkMethod || "";
              var slot = saveBtn.dataset.lkSlot || "";
              var key = method + ":" + slot;
              var card = sheetEl.querySelector('[data-lk-user-card="' + key.replace(/"/g, '\\"') + '"]');
              var inp = card ? card.querySelector("[data-lk-nick-input]") : null;
              var nick = String((inp && inp.value) || "").trim();

              savingKey = key;
              sh.setContent(renderBody());
              try {
                await api(
                  "/api/lock/devices/" + encodeURIComponent(dev.device_id) +
                    "/users/" + encodeURIComponent(method) +
                    "/" + encodeURIComponent(slot),
                  {
                    method: "PUT",
                    headers: headers(true),
                    body: JSON.stringify({ local_nickname: nick }),
                  }
                );
                showToast(nick ? "已更新成员备注为「" + nick + "」" : "已清除本地备注名");
                fetchMembers(sh);
                load(false);
              } catch (err) {
                showToast(errText(err, "保存备注失败"));
              } finally {
                savingKey = "";
                sh.setContent(renderBody());
              }
              return;
            }

            var syncBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-nick-sync]") : null;
            if (syncBtn && !syncBtn.disabled && state.canManage) {
              var sm = syncBtn.dataset.lkMethod || "";
              var ss = syncBtn.dataset.lkSlot || "";
              var skey = sm + ":" + ss;
              var scard = sheetEl.querySelector('[data-lk-user-card="' + skey.replace(/"/g, '\\"') + '"]');
              var sinp = scard ? scard.querySelector("[data-lk-nick-input]") : null;
              var aliasVal = String((sinp && sinp.value) || "").trim();

              syncingKey = skey;
              sh.setContent(renderBody());
              try {
                var bodyObj = aliasVal ? { alias: aliasVal } : {};
                var sRes = await api(
                  "/api/lock/devices/" + encodeURIComponent(dev.device_id) +
                    "/users/" + encodeURIComponent(sm) +
                    "/" + encodeURIComponent(ss) + "/sync-alias",
                  {
                    method: "POST",
                    headers: headers(true),
                    body: JSON.stringify(bodyObj),
                  }
                );
                var syncedName = (sRes && sRes.synced_alias) || aliasVal || "";
                showToast(syncedName ? ("已同步备注「" + syncedName + "」到门锁云端") : "已同步备注到门锁云端");
                fetchMembers(sh);
                load(false);
              } catch (err) {
                showToast(errText(err, "同步到云端失败"));
              } finally {
                syncingKey = "";
                sh.setContent(renderBody());
              }
            }
          });
        },
      });
      if (!sh) return;
      fetchMembers(sh);
    }

    // --- Bottom Sheet: Temporary Passwords (LOCK-V2-P5) ---
    function openTempPasswordsSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var loadingList = true;
      var supported = true;
      var unsupportedReason = "";
      var items = [];
      var passcodeType = "one_time";
      var busyCreate = false;
      var revokingId = "";
      // Ephemeral only — NEVER persisted to storage/DOM dataset; cleared on sheet close!
      var oneTimePinPreview = "";

      function defaultFutureLocalInput(hoursAhead) {
        var d = new Date(Date.now() + hoursAhead * 3600 * 1000);
        var pad = function (n) { return String(n).padStart(2, "0"); };
        return (
          d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" +
          pad(d.getHours()) + ":" + pad(d.getMinutes())
        );
      }

      function renderBody() {
        if (loadingList) {
          return '<div class="lk-empty">正在读取临时密码状态…</div>';
        }
        if (!supported) {
          return (
            '<div class="lk-sheet-form">' +
              '<p class="lk-sheet-hint">' + esc(unsupportedReason || "当前门锁型号或固件暂不支持远程下发临时密码。") + "</p>" +
              '<div class="lk-empty">当前门锁不支持临时密码功能</div>' +
            "</div>"
          );
        }

        var parts = [];
        if (oneTimePinPreview) {
          parts.push(
            '<div class="lk-pin-banner" role="status">' +
              '<div class="lk-pin-banner-top">' +
                '<span class="lk-pin-code">' + esc(oneTimePinPreview) + "</span>" +
                '<button type="button" class="lk-snap-open-btn" data-lk-tp-act="copy-pin">' + svg("copy", 14) + " 复制密码</button>" +
              "</div>" +
              '<p class="lk-pin-note">仅本次展示，关闭后不再显示明文。请妥善转告可信访客。</p>' +
            "</div>"
          );
        }

        if (state.canManage) {
          var types = [
            { id: "one_time", label: "一次性" },
            { id: "timed", label: "限时" },
            { id: "periodic", label: "周期" },
          ];
          var extraFields = "";
          if (passcodeType === "timed") {
            extraFields =
              '<div class="lk-inline-grid-2">' +
                '<label class="lk-field"><span>生效时间</span><input id="lkTpFrom" type="datetime-local" value="' + esc(defaultFutureLocalInput(0)) + '"></label>' +
                '<label class="lk-field"><span>失效时间</span><input id="lkTpUntil" type="datetime-local" value="' + esc(defaultFutureLocalInput(2)) + '"></label>' +
              "</div>";
          } else if (passcodeType === "periodic") {
            extraFields =
              '<div class="lk-inline-grid-2">' +
                '<label class="lk-field"><span>开始时段 (0-23时)</span><input id="lkTpStartH" type="number" min="0" max="23" value="9"></label>' +
                '<label class="lk-field"><span>结束时段 (0-23时)</span><input id="lkTpEndH" type="number" min="0" max="23" value="18"></label>' +
              "</div>";
          }

          parts.push(
            '<form class="lk-settings-block" data-lk-tp-form="1">' +
              '<div class="lk-settings-block-head"><strong>创建临时密码</strong><small>安全下发</small></div>' +
              '<div class="lk-seg-row is-3" role="tablist" aria-label="临时密码类型">' +
                types.map(function (t) {
                  return (
                    '<button type="button" class="lk-seg-btn' + (passcodeType === t.id ? " is-active" : "") +
                    '" data-lk-tp-type="' + esc(t.id) + '">' + esc(t.label) + "</button>"
                  );
                }).join("") +
              "</div>" +
              '<label class="lk-field">' +
                "<span>用途备注（可选）</span>" +
                '<input id="lkTpLabel" type="text" maxlength="40" placeholder="如：快递、保洁、亲友">' +
              "</label>" +
              '<label class="lk-field">' +
                "<span>自定义 6-8 位数字密码（留空自动生成）</span>" +
                '<input id="lkTpPin" type="password" inputmode="numeric" maxlength="8" autocomplete="one-time-code" placeholder="留空自动生成 6 位安全密码">' +
              "</label>" +
              '<label class="lk-field">' +
                "<span>原厂 6 位门锁安全密码（安全校验）</span>" +
                '<input id="lkTpVendorPin" type="password" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="请输入优智云家 6 位安全密码">' +
              "</label>" +
              extraFields +
              '<button type="submit" class="lk-btn-primary"' + (busyCreate ? " disabled" : "") + ">" +
                (busyCreate ? "正在下发临时密码…" : "生成并下发临时密码") +
              "</button>" +
            "</form>"
          );
        } else {
          parts.push('<p class="lk-sheet-hint">当前账号仅支持查看临时密码记录，需「门锁管理」权限才可创建或撤销临时密码。</p>');
        }

        if (!items.length) {
          parts.push('<div class="lk-empty">暂无临时密码记录</div>');
        } else {
          parts.push('<div class="sh-sheet-list">' + items.map(function (it) {
            var stMeta = passcodeStatusMeta(it.status);
            var isRevokable = state.canManage && String(it.status || "").toLowerCase() === "active";
            var isRevoking = revokingId === it.passcode_id;
            var validity = it.valid_until
              ? ((it.valid_from ? formatDateTime(it.valid_from) + " 至 " : "有效期至 ") + formatDateTime(it.valid_until))
              : "单次有效";
            return (
              '<div class="lk-pwd-card">' +
                '<div class="lk-pwd-top">' +
                  '<div class="lk-pwd-title">' +
                    '<span class="lk-pill is-brand">' + esc(passcodeTypeLabel(it.passcode_type)) + "</span>" +
                    "<strong>" + esc(it.label || "临时密码") + "</strong>" +
                  "</div>" +
                  '<span class="lk-pill ' + stMeta.cls + '">' + esc(stMeta.label) + "</span>" +
                "</div>" +
                '<div class="lk-pwd-meta">' +
                  "<span>密码：" + esc(it.masked_pin || "******") + " · " + esc(validity) + "</span>" +
                  (isRevokable
                    ? '<button type="button" class="lk-cred-del" data-lk-tp-revoke="' + esc(it.passcode_id) + '" data-lk-tp-label="' + esc(it.label || "该临时密码") + '"' + (isRevoking ? " disabled" : "") + ">" +
                        (isRevoking ? "撤销中" : "撤销") +
                      "</button>"
                    : "") +
                "</div>" +
              "</div>"
            );
          }).join("") + "</div>");
        }

        return parts.join("");
      }

      function fetchList(sh) {
        api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/temp-passwords", { headers: headers() })
          .then(function (res) {
            if (res && typeof res === "object") {
              supported = res.supported !== false;
              unsupportedReason = String(res.unsupported_reason || "");
              items = Array.isArray(res.items) ? res.items : [];
            }
            loadingList = false;
            sh.setContent(renderBody());
          })
          .catch(function (err) {
            loadingList = false;
            showToast(errText(err, "读取临时密码失败"));
            sh.setContent(renderBody());
          });
      }

      var sh = openSheet({
        id: "lock-temp-passwords",
        title: "临时密码",
        subtitle: "一次性 / 限时 / 周期密码下发与撤销",
        content: renderBody(),
        onClose: function () {
          oneTimePinPreview = "";
        },
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", function (ev) {
            var typeBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-tp-type]") : null;
            if (typeBtn) {
              passcodeType = typeBtn.dataset.lkTpType || "one_time";
              sh.setContent(renderBody());
              return;
            }
            var actBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-tp-act]") : null;
            if (actBtn && actBtn.dataset.lkTpAct === "copy-pin" && oneTimePinPreview) {
              copyPlainText(oneTimePinPreview).then(function (ok) {
                showToast(ok ? "临时密码已复制" : "请手动长按上方数字复制");
              });
              return;
            }
            var revBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-tp-revoke]") : null;
            if (revBtn && !revBtn.disabled && state.canManage) {
              var pid = revBtn.dataset.lkTpRevoke || "";
              var plabel = revBtn.dataset.lkTpLabel || "该临时密码";
              if (!pid) return;
              openConfirmModal({
                title: "撤销临时密码？",
                message: "确认立即撤销「" + plabel + "」？撤销后访客将无法使用该密码开锁。",
                confirmText: "确认撤销",
                onConfirm: async function () {
                  revokingId = pid;
                  sh.setContent(renderBody());
                  try {
                    await api(
                      "/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/temp-passwords/" + encodeURIComponent(pid),
                      { method: "DELETE", headers: headers(true) }
                    );
                    showToast("临时密码已撤销");
                    fetchList(sh);
                  } catch (err) {
                    showToast(errText(err, "撤销临时密码失败"));
                  } finally {
                    revokingId = "";
                    sh.setContent(renderBody());
                  }
                },
              });
            }
          });

          sheetEl.addEventListener("submit", async function (ev) {
            var form = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-tp-form]") : null;
            if (!form || busyCreate || !state.canManage) return;
            ev.preventDefault();

            var labelInp = form.querySelector("#lkTpLabel");
            var pinInp = form.querySelector("#lkTpPin");
            var vpinInp = form.querySelector("#lkTpVendorPin");
            var labelVal = String((labelInp && labelInp.value) || "").trim();
            var pinVal = String((pinInp && pinInp.value) || "").trim();
            var vpinVal = String((vpinInp && vpinInp.value) || "").trim();
            if (pinVal && !/^\d{6,8}$/.test(pinVal)) {
              showToast("自定义密码须为 6-8 位纯数字");
              return;
            }
            if (vpinVal && !/^\d{4,10}$/.test(vpinVal)) {
              showToast("原厂安全密码须为数字");
              return;
            }
            // Clear sensitive PIN inputs immediately
            if (pinInp) pinInp.value = "";
            if (vpinInp) vpinInp.value = "";

            var payload = {
              passcode_type: passcodeType,
              label: labelVal,
            };
            if (pinVal) payload.pin = pinVal;
            if (vpinVal) payload.vendor_pin = vpinVal;

            if (passcodeType === "timed") {
              var fromInp = form.querySelector("#lkTpFrom");
              var untilInp = form.querySelector("#lkTpUntil");
              if (fromInp && fromInp.value) payload.valid_from = new Date(fromInp.value).toISOString();
              if (untilInp && untilInp.value) payload.valid_until = new Date(untilInp.value).toISOString();
            } else if (passcodeType === "periodic") {
              var shInp = form.querySelector("#lkTpStartH");
              var ehInp = form.querySelector("#lkTpEndH");
              payload.start_hour = Math.max(0, Math.min(23, Number(shInp && shInp.value) || 0));
              payload.end_hour = Math.max(0, Math.min(23, Number(ehInp && ehInp.value) || 23));
            }

            busyCreate = true;
            oneTimePinPreview = "";
            sh.setContent(renderBody());
            try {
              var res = await api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/temp-passwords", {
                method: "POST",
                headers: headers(true),
                body: JSON.stringify(payload),
              });
              pinVal = "";
              if ("pin" in payload) payload.pin = "";
              oneTimePinPreview = String((res && res.one_time_pin_preview) || "");
              showToast("临时密码已下发");
              fetchList(sh);
            } catch (err) {
              showToast(errText(err, "创建临时密码失败"));
            } finally {
              pinVal = "";
              busyCreate = false;
              sh.setContent(renderBody());
            }
          });
        },
      });
      if (!sh) return;
      fetchList(sh);
    }

    // --- Bottom Sheet: Ability-Gated Device Settings (LOCK-V2-P4) ---
    function openDeviceSettingsSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var loadingSettings = true;
      var items = [];
      var busyKey = "";

      function findItem(key) {
        for (var i = 0; i < items.length; i++) {
          if (items[i] && items[i].key === key) return items[i];
        }
        return null;
      }

      async function submitSettingUpdate(key, nextValue, isDowngrade, sh) {
        if (!state.canManage || busyKey) return;
        busyKey = key;
        sh.setContent(renderBody());
        var payload = { key: key, value: nextValue };
        if (isDowngrade) {
          payload.confirm_security_downgrade = true;
        }
        try {
          var res = await api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/settings", {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          if (res && Array.isArray(res.items)) {
            items = res.items;
          }
          showToast("门锁参数已保存");
        } catch (err) {
          showToast(errText(err, "保存门锁参数失败"));
        } finally {
          busyKey = "";
          sh.setContent(renderBody());
        }
      }

      function requestSettingUpdate(item, nextValue, sh) {
        if (!item || !item.supported || !state.canManage) return;
        if (isSecurityDowngradeChange(item, nextValue)) {
          openConfirmModal({
            title: "确认调整安全设置？",
            message: "即将修改「" + item.label + "」，可能会降低门锁防护等级，确认继续？",
            confirmText: "确认修改",
            onConfirm: async function () {
              await submitSettingUpdate(item.key, nextValue, true, sh);
            },
          });
          return;
        }
        submitSettingUpdate(item.key, nextValue, false, sh);
      }

      function renderSettingCard(it) {
        var sup = Boolean(it.supported);
        var disabled = !sup || !state.canManage || busyKey === it.key;
        var cardCls = "lk-setting-card" + (sup ? "" : " is-unsupported");
        var subText = !sup
          ? (it.unsupported_reason || "当前门锁不支持此设置项")
          : (it.security_sensitive ? "安全相关设置 · 降低防护时会二次确认" : "修改后自动同步至门锁");

        var ctrlHtml = "";
        var extraRowHtml = "";
        if (!sup) {
          ctrlHtml = '<span class="lk-pill">不支持</span>';
        } else if (it.value_type === "bool") {
          var isOn = it.current_value === true;
          ctrlHtml =
            '<button type="button" class="lk-toggle-btn' + (isOn ? " is-on" : "") + '" ' +
              'data-lk-ds-bool="' + esc(it.key) + '" data-lk-ds-next="' + (isOn ? "0" : "1") + '"' +
              (disabled ? " disabled" : "") + ">" +
              (busyKey === it.key ? "同步中" : (isOn ? "已开启" : "已关闭")) +
            "</button>";
        } else if (it.value_type === "enum" && Array.isArray(it.options) && it.options.length) {
          var curStr = it.current_value != null ? String(it.current_value) : "";
          ctrlHtml =
            '<select class="lk-setting-select" data-lk-ds-enum="' + esc(it.key) + '" aria-label="' + esc(it.label) + '"' + (disabled ? " disabled" : "") + ">" +
              (curStr === "" ? '<option value="">未上报</option>' : "") +
              it.options.map(function (opt) {
                var valStr = String(opt);
                var selected = curStr === valStr ? " selected" : "";
                return '<option value="' + esc(valStr) + '"' + selected + ">" + esc(formatSettingOptionLabel(it.key, opt)) + "</option>";
              }).join("") +
            "</select>";
        } else if (it.value_type === "smart_mute") {
          var sm = it.current_value && typeof it.current_value === "object"
            ? it.current_value
            : { enabled: false, start_minute: 1320, end_minute: 420 };
          var smOn = Boolean(sm.enabled);
          ctrlHtml =
            '<button type="button" class="lk-toggle-btn' + (smOn ? " is-on" : "") + '" ' +
              'data-lk-ds-sm-toggle="' + esc(it.key) + '"' + (disabled ? " disabled" : "") + ">" +
              (busyKey === it.key ? "同步中" : (smOn ? "已开启" : "已关闭")) +
            "</button>";
          if (smOn) {
            extraRowHtml =
              '<div class="lk-smart-mute-row" data-lk-ds-sm-box="' + esc(it.key) + '">' +
                '<input type="time" data-lk-ds-sm-start="1" value="' + esc(minutesToHHMM(sm.start_minute)) + '"' + (disabled ? " disabled" : "") + ' aria-label="静音开始时间">' +
                '<input type="time" data-lk-ds-sm-end="1" value="' + esc(minutesToHHMM(sm.end_minute)) + '"' + (disabled ? " disabled" : "") + ' aria-label="静音结束时间">' +
                '<button type="button" class="lk-member-save" data-lk-ds-sm-save="' + esc(it.key) + '"' + (disabled ? " disabled" : "") + ">保存</button>" +
              "</div>";
          }
        } else {
          ctrlHtml = '<span class="lk-pill">' + esc(it.current_value != null ? String(it.current_value) : "未上报") + "</span>";
        }

        return (
          '<div class="' + cardCls + '">' +
            '<div class="lk-setting-row">' +
              '<div class="lk-setting-copy">' +
                "<strong>" + esc(it.label || it.key) + "</strong>" +
                "<small>" + esc(subText) + "</small>" +
              "</div>" +
              '<div class="lk-setting-ctrl">' + ctrlHtml + "</div>" +
            "</div>" +
            extraRowHtml +
          "</div>"
        );
      }

      function renderBody() {
        var hint =
          '<p class="lk-sheet-hint">' +
            "所有参数均按门锁真实上报能力位启用；休眠门锁将在下次唤醒或通信时自动应用已下发参数。" +
            (!state.canManage ? "（当前账号仅支持查看）" : "") +
          "</p>";
        if (loadingSettings) {
          return hint + '<div class="lk-empty">正在读取门锁参数与能力位…</div>';
        }
        if (!items.length) {
          return hint + '<div class="lk-empty">暂未获取到门锁参数列表</div>';
        }
        var order = ["security", "audio", "alert", "peephole"];
        var htmlParts = [hint];
        order.forEach(function (cat) {
          var group = items.filter(function (it) { return it && it.category === cat; });
          if (!group.length) return;
          htmlParts.push('<div class="lk-cat-heading">' + esc(SETTING_CAT_CN[cat] || cat) + "</div>");
          htmlParts.push('<div class="sh-sheet-list">' + group.map(renderSettingCard).join("") + "</div>");
        });
        var others = items.filter(function (it) { return it && order.indexOf(it.category) < 0; });
        if (others.length) {
          htmlParts.push('<div class="lk-cat-heading">其他参数</div>');
          htmlParts.push('<div class="sh-sheet-list">' + others.map(renderSettingCard).join("") + "</div>");
        }
        return htmlParts.join("");
      }

      var sh = openSheet({
        id: "lock-device-settings",
        title: "门锁参数",
        subtitle: "按实机能力位展示与配置",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", function (ev) {
            var boolBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ds-bool]") : null;
            if (boolBtn && !boolBtn.disabled) {
              var it = findItem(boolBtn.dataset.lkDsBool);
              requestSettingUpdate(it, boolBtn.dataset.lkDsNext === "1", sh);
              return;
            }
            var smTog = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ds-sm-toggle]") : null;
            if (smTog && !smTog.disabled) {
              var smIt = findItem(smTog.dataset.lkDsSmToggle);
              var cur = smIt && smIt.current_value && typeof smIt.current_value === "object"
                ? smIt.current_value
                : { enabled: false, start_minute: 1320, end_minute: 420 };
              requestSettingUpdate(smIt, {
                enabled: !cur.enabled,
                start_minute: cur.start_minute || 1320,
                end_minute: cur.end_minute || 420,
              }, sh);
              return;
            }
            var smSave = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ds-sm-save]") : null;
            if (smSave && !smSave.disabled) {
              var key = smSave.dataset.lkDsSmSave;
              var box = sheetEl.querySelector('[data-lk-ds-sm-box="' + key.replace(/"/g, '\\"') + '"]');
              var sInp = box ? box.querySelector("[data-lk-ds-sm-start]") : null;
              var eInp = box ? box.querySelector("[data-lk-ds-sm-end]") : null;
              requestSettingUpdate(findItem(key), {
                enabled: true,
                start_minute: hhmmToMinutes(sInp && sInp.value),
                end_minute: hhmmToMinutes(eInp && eInp.value),
              }, sh);
            }
          });

          sheetEl.addEventListener("change", function (ev) {
            var sel = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-ds-enum]") : null;
            if (!sel || sel.disabled || sel.value === "") return;
            var it = findItem(sel.dataset.lkDsEnum);
            var numVal = Number(sel.value);
            requestSettingUpdate(it, Number.isFinite(numVal) ? numVal : sel.value, sh);
          });
        },
      });
      if (!sh) return;

      api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/settings", { headers: headers() })
        .then(function (res) {
          if (res && Array.isArray(res.items)) items = res.items;
          loadingSettings = false;
          sh.setContent(renderBody());
        })
        .catch(function (err) {
          loadingSettings = false;
          showToast(errText(err, "读取门锁参数失败"));
          sh.setContent(renderBody());
        });
    }

    // --- Bottom Sheet: Alert Settings Info ---
    function openAlertSettingsSheet() {
      var content =
        '<div class="lk-sheet-form">' +
          '<p class="lk-sheet-hint">' +
            "智能门锁的低电量提醒、设备离线、防撬/多次试错安全告警及访客门铃提醒，已统一接入平台<strong>消息中心</strong>与飞书告警通道。" +
          "</p>" +
          '<div class="lk-kv-list">' +
            '<div class="lk-kv-row"><span>低电量提醒</span><strong>≤ 20% 预警 · ≤ 10% 紧急</strong></div>' +
            '<div class="lk-kv-row"><span>离线检测策略</span><strong>仅明确离线告警（休眠不误报）</strong></div>' +
            '<div class="lk-kv-row"><span>防撬 / 徘徊 / 门铃</span><strong>实时推送至消息中心</strong></div>' +
          "</div>" +
          '<button type="button" class="lk-btn-primary" data-lk-goto-scenes="1">前往场景与推送设置</button>' +
        "</div>";

      openSheet({
        id: "lock-alert-settings",
        title: "门锁告警设置",
        subtitle: "统一接入平台消息中心",
        content: content,
        onMount: function (sheetEl, sh) {
          var btn = sheetEl.querySelector("[data-lk-goto-scenes]");
          if (btn) {
            btn.addEventListener("click", function () {
              sh.close("navigate");
              onNavigate("scenes");
            });
          }
        },
      });
    }

    // --- Bottom Sheet: WS Health Diagnostics ---
    function openWsHealthSheet() {
      var sh = openSheet({
        id: "lock-ws-health",
        title: "实时通道诊断",
        subtitle: "门锁事件实时监听连接状态",
        content: '<div class="lk-empty">正在读取通道健康状态…</div>',
      });
      if (!sh) return;

      api("/api/lock/health/ws?limit=25", { headers: headers() }).then(function (res) {
        var ws = (res && (res.status || res.ws)) || {};
        var logs = (res && (res.history || res.logs)) || [];
        var kv =
          '<div class="lk-kv-list">' +
            '<div class="lk-kv-row"><span>通道状态</span><strong>' + (ws.connected ? "已连接" : "等待重连") + "</strong></div>" +
            '<div class="lk-kv-row"><span>累计成功连接</span><strong>' + esc(ws.connect_successes != null ? ws.connect_successes : (ws.total_connects || 0)) + " 次</strong></div>" +
            '<div class="lk-kv-row"><span>重连次数</span><strong>' + esc(ws.reconnect_count || 0) + " 次</strong></div>" +
            '<div class="lk-kv-row"><span>最近事件</span><strong>' + esc(formatDateTime(ws.last_event_at)) + "</strong></div>" +
            '<div class="lk-kv-row"><span>最近心跳回应</span><strong>' + esc(formatDateTime(ws.last_pong_at)) + "</strong></div>" +
            (ws.last_error ? '<div class="lk-kv-row"><span>最近提示</span><strong>' + esc(ws.last_error) + "</strong></div>" : "") +
          "</div>";

        var logRows = logs.length
          ? '<div class="lk-timeline">' + logs.slice(0, 12).map(function (item) {
              var evName = WS_EVENT_CN[item.event] || "状态变更";
              var stamp = formatDateTime(item.recorded_at || item.created_at);
              var sub = [];
              if (item.close_code) sub.push("状态码 " + item.close_code);
              if (item.backoff_sec) sub.push("退避 " + item.backoff_sec + "s");
              return (
                '<div class="lk-event-row">' +
                  '<span class="lk-event-dot ' + (item.event === "connected" ? "is-secure" : "is-neutral") + '"></span>' +
                  '<div class="lk-event-main">' +
                    '<div class="lk-event-top">' +
                      '<span class="lk-event-title">' + esc(evName) + "</span>" +
                      '<span class="lk-event-time">' + esc(stamp) + "</span>" +
                    "</div>" +
                    (sub.length ? '<div class="lk-event-sub"><span>' + esc(sub.join(" · ")) + "</span></div>" : "") +
                  "</div>" +
                "</div>"
              );
            }).join("") + "</div>"
          : '<div class="lk-empty">暂无历史连接日志</div>';

        sh.setContent(kv + logRows);
      }).catch(function (err) {
        sh.setContent('<div class="lk-empty">' + esc(errText(err, "通道诊断读取失败")) + "</div>");
      });
    }

    // --- Bottom Sheet: Media Orientation & Retention Preferences ---
    function openMediaSettingsSheet() {
      var busyMediaSetting = false;
      var rotations = [
        { val: 0, label: "0° 正常" },
        { val: 90, label: "90°" },
        { val: 180, label: "180°" },
        { val: 270, label: "270°" },
      ];
      function buildRetentionOptions() {
        var optsList = [
          { val: 0, label: "关闭本地保存" },
          { val: 7, label: "7 天（默认）" },
          { val: 15, label: "15 天" },
          { val: 30, label: "30 天" },
        ];
        if (state.mediaSettings.retention_days === 14) {
          optsList.splice(2, 0, { val: 14, label: "14 天" });
        }
        return optsList;
      }

      function renderBody() {
        var canEditMedia = Boolean(state.canManage);
        var disabledAttr = (!canEditMedia || busyMediaSetting) ? " disabled" : "";
        return (
          '<div class="lk-settings-block" aria-label="猫眼画面与保留设置">' +
            '<div class="lk-seg-group">' +
              '<span class="lk-seg-label">猫眼画面方向</span>' +
              '<div class="lk-seg-row" role="group" aria-label="猫眼画面方向">' +
                rotations.map(function (r) {
                  var active = state.mediaSettings.rotation === r.val;
                  return (
                    '<button type="button" class="lk-seg-btn' + (active ? " is-active" : "") +
                    '" data-lk-set-rot="' + r.val + '"' + disabledAttr + ">" +
                    esc(r.label) + "</button>"
                  );
                }).join("") +
              "</div>" +
            "</div>" +
            '<div class="lk-seg-group">' +
              '<span class="lk-seg-label">本地抓拍保留天数</span>' +
              '<div class="lk-seg-row is-2" role="group" aria-label="抓拍保留天数">' +
                buildRetentionOptions().map(function (rt) {
                  var active = state.mediaSettings.retention_days === rt.val;
                  return (
                    '<button type="button" class="lk-seg-btn' + (active ? " is-active" : "") +
                    '" data-lk-set-ret="' + rt.val + '"' + disabledAttr + ">" +
                    esc(rt.label) + "</button>"
                  );
                }).join("") +
              "</div>" +
            "</div>" +
            (!canEditMedia
              ? '<p class="lk-readonly-tip">当前账号需门锁管理权限方可调整猫眼设置。</p>'
              : '<p class="lk-readonly-tip">修改后自动保存；选择「关闭本地保存」后仅在查看抓拍时按需拉取。</p>') +
          "</div>"
        );
      }

      async function updateMediaSettings(patch, sh) {
        if (!state.canManage || busyMediaSetting) return;
        busyMediaSetting = true;
        sh.setContent(renderBody());
        var nextRot = patch.rotation != null ? normalizeRotation(patch.rotation) : state.mediaSettings.rotation;
        var nextRet = patch.retention_days != null ? Number(patch.retention_days) : state.mediaSettings.retention_days;
        var payload = { retention_days: nextRet };
        payload[state.mediaSettings.rotationKey || "rotation"] = nextRot;
        try {
          var res = await api("/api/lock/media/settings", {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          state.mediaSettings.rotation = nextRot;
          state.mediaSettings.retention_days = nextRet;
          applyMediaSettingsFromObj(res);
          showToast("猫眼与抓拍设置已保存");
          render();
          refreshSnapshotsSheetBody();
        } catch (err) {
          showToast(errText(err, "保存猫眼设置失败"));
        } finally {
          busyMediaSetting = false;
          sh.setContent(renderBody());
        }
      }

      var sh = openSheet({
        id: "lock-media-settings",
        title: "猫眼画面与保留天数",
        subtitle: "旋转方向及本地抓拍缓存周期",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", async function (ev) {
            var rotBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-set-rot]") : null;
            if (rotBtn && !rotBtn.disabled) {
              await updateMediaSettings({ rotation: Number(rotBtn.dataset.lkSetRot) }, sh);
              return;
            }
            var retBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-set-ret]") : null;
            if (retBtn && !retBtn.disabled) {
              await updateMediaSettings({ retention_days: Number(retBtn.dataset.lkSetRet) }, sh);
            }
          });
        },
      });
    }

    // --- Bottom Sheet: Account & Connection Management ---
    function openAccountSheet() {
      var st = state.status || {};
      var ws = st.ws || {};
      var confirmLogout = false;
      var busyLogout = false;

      function renderBody() {
        return (
          '<div class="lk-kv-list">' +
            '<div class="lk-kv-row"><span>绑定账号</span><strong>' + esc(st.masked_phone || "已绑定") + "</strong></div>" +
            '<div class="lk-kv-row"><span>消息推送连接</span><strong>' + (ws.connected ? "已连接" : "重连中") + "</strong></div>" +
          "</div>" +
          '<div class="sh-sheet-list">' +
            '<button type="button" class="sh-sheet-row" data-lk-acct-act="sync">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("sync", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>立即同步门锁状态</strong>" +
                  "<small>拉取最新门锁信息与历史动态</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-acct-act="ws">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("signal", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>连接诊断</strong>" +
                  "<small>查看实时事件通道心跳与重连记录</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-acct-act="reauth">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("key", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>更换 / 重新绑定账号</strong>" +
                  "<small>更新优智云家共享子账号凭据</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            (!confirmLogout
              ? '<button type="button" class="sh-sheet-row" data-lk-acct-act="ask-logout">' +
                  '<span class="sh-sheet-row-main">' +
                    '<span class="sh-sheet-row-icon">' + svg("logout", 18) + "</span>" +
                    '<span class="sh-sheet-row-copy">' +
                      "<strong>退出门锁授权</strong>" +
                      "<small>清除本机加密凭据（保留历史记录）</small>" +
                    "</span>" +
                  "</span>" +
                "</button>"
              : '<div class="lk-confirm-box">' +
                  "<p>确认清除本机保存的门锁加密凭据并停止监听？历史记录与成员备注将保留。</p>" +
                  '<div class="lk-confirm-actions">' +
                    '<button type="button" class="lk-btn-secondary" data-lk-acct-act="cancel-logout">取消</button>' +
                    '<button type="button" class="lk-btn-danger" data-lk-acct-act="confirm-logout"' + (busyLogout ? " disabled" : "") + ">" + (busyLogout ? "退出中…" : "确认退出") + "</button>" +
                  "</div>" +
                "</div>") +
          "</div>"
        );
      }

      var sh = openSheet({
        id: "lock-account",
        title: "账号连接管理",
        subtitle: st.masked_phone || "优智云家账号",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", async function (ev) {
            var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-acct-act]") : null;
            if (!btn || btn.disabled) return;
            var act = btn.dataset.lkAcctAct;
            if (act === "sync") {
              sh.close("action");
              await syncNow();
            } else if (act === "ws") {
              sh.close("action");
              openWsHealthSheet();
            } else if (act === "reauth") {
              sh.close("action");
              openAuthSheet();
            } else if (act === "ask-logout") {
              confirmLogout = true;
              sh.setContent(renderBody());
            } else if (act === "cancel-logout") {
              confirmLogout = false;
              sh.setContent(renderBody());
            } else if (act === "confirm-logout" && !busyLogout) {
              busyLogout = true;
              sh.setContent(renderBody());
              try {
                await api("/api/lock/auth/logout", {
                  method: "POST",
                  headers: headers(true),
                  body: JSON.stringify({}),
                });
                sh.close("done");
                showToast("已退出门锁授权");
                await load(false);
              } catch (err) {
                busyLogout = false;
                showToast(errText(err, "退出失败，请重试"));
                sh.setContent(renderBody());
              }
            }
          });
        },
      });
    }

    // --- Bottom Sheet: Device Technical Info (Firmware, Wi-Fi Signal, Battery, PK) ---
    function openDeviceInfoSheet() {
      var dev = currentDevice();
      var st = state.status || {};
      if (!dev) return;
      var hasBatt = typeof dev.battery_pct === "number" && Number.isFinite(dev.battery_pct);
      var hasPeepBatt = typeof dev.battery_peephole_pct === "number" && Number.isFinite(dev.battery_peephole_pct);
      var hasWifi = typeof dev.wifi_rssi === "number" && Number.isFinite(dev.wifi_rssi);
      var doorKey = String(dev.door_state || "unknown").toLowerCase();
      var doorLabel = doorKey === "closed" ? "已关闭" : (doorKey === "open" ? "未关闭" : "不支持 / 未上报");

      var content =
        '<div class="lk-kv-list">' +
          '<div class="lk-kv-row"><span>设备名称</span><strong>' + esc(dev.name || "入户门智能门锁") + "</strong></div>" +
          '<div class="lk-kv-row"><span>设备型号</span><strong>' + esc(dev.model || "星月神智能门锁") + "</strong></div>" +
          '<div class="lk-kv-row"><span>固件版本</span><strong>' + esc(dev.firmware_version || "未上报") + "</strong></div>" +
          '<div class="lk-kv-row"><span>Wi-Fi 信号</span><strong>' + (hasWifi ? esc(Math.round(dev.wifi_rssi) + " dBm") : "未上报") + "</strong></div>" +
          '<div class="lk-kv-row"><span>锁体电量</span><strong>' + (hasBatt ? esc(Math.round(dev.battery_pct) + "%") : "未上报") + "</strong></div>" +
          (hasPeepBatt ? '<div class="lk-kv-row"><span>猫眼电量</span><strong>' + esc(Math.round(dev.battery_peephole_pct) + "%") + "</strong></div>" : "") +
          '<div class="lk-kv-row"><span>门磁状态</span><strong>' + esc(doorLabel) + "</strong></div>" +
          '<div class="lk-kv-row"><span>上次同步</span><strong>' + esc(formatDateTime(st.last_sync_at || dev.updated_at)) + "</strong></div>" +
          '<div class="lk-kv-row"><span>产品标识 (PK)</span><strong>' + esc(dev.product_key || dev.pk || "—") + "</strong></div>" +
        "</div>";

      openSheet({
        id: "lock-device-info",
        title: "设备信息",
        subtitle: dev.name || "入户门智能门锁",
        content: content,
      });
    }

    // --- Bottom Sheet: Secondary Face ID / Passkey Management (only when needed) ---
    function openPasskeysSheet() {
      var busyPasskeyReg = false;
      var deletingCredId = "";

      function canRegisterPasskey() {
        if (global.LockWebAuthnHelper && typeof global.LockWebAuthnHelper.isSupported === "function") {
          return global.LockWebAuthnHelper.isSupported();
        }
        return Boolean(typeof global !== "undefined" && global.PublicKeyCredential && global.isSecureContext);
      }

      function renderBody() {
        var creds = Array.isArray(state.webauthnCreds) ? state.webauthnCreds : [];
        var credRowsHtml = creds.length
          ? '<div class="lk-cred-list">' +
              creds.map(function (c) {
                var cid = String(c.credential_id || c.id || "");
                var label = String(c.label || c.name || "本机通行密钥");
                var created = formatDateTime(c.created_at);
                var lastUsed = c.last_used_at ? (" · 最近使用 " + formatDateTime(c.last_used_at)) : " · 尚未使用";
                var isDel = deletingCredId === cid;
                return (
                  '<div class="lk-cred-row">' +
                    '<div class="lk-cred-info">' +
                      "<strong>" + esc(label) + "</strong>" +
                      "<small>注册于 " + esc(created) + esc(lastUsed) + "</small>" +
                    "</div>" +
                    '<button type="button" class="lk-cred-del" data-lk-del-cred="' + esc(cid) + '" data-lk-del-label="' + esc(label) + '"' + (isDel ? " disabled" : "") + ">" +
                      (isDel ? "删除中" : "删除") +
                    "</button>" +
                  "</div>"
                );
              }).join("") +
            "</div>"
          : '<div class="lk-empty">当前账号尚未注册通行密钥 / Face ID</div>';

        var actionHtml = canRegisterPasskey()
          ? '<div class="lk-passkey-row">' +
              '<input id="lkPasskeyLabelInput" type="text" maxlength="32" placeholder="设备备注名（可选，如：我的 iPhone）" aria-label="通行密钥备注名">' +
              '<button type="button" class="lk-btn-primary" data-lk-pk-act="register"' + (busyPasskeyReg ? " disabled" : "") + ">" +
                svg("faceId", 18) + "<span>" + (busyPasskeyReg ? "正在呼起 Face ID / 通行密钥…" : "注册本机 Face ID / 通行密钥") + "</span>" +
              "</button>" +
            "</div>"
          : '<p class="lk-sheet-hint">Face ID 通行密钥需在 HTTPS 域名访问时注册，局域网 HTTP 环境下可使用账号密码验证。</p>';

        return (
          '<div class="lk-sheet-form">' +
            '<p class="lk-sheet-hint">当关闭「原厂 6 位安全密码」时，可使用已注册的 Face ID / 通行密钥一步确认远程开锁。</p>' +
            credRowsHtml +
            actionHtml +
          "</div>"
        );
      }

      var sh = openSheet({
        id: "lock-passkeys",
        title: "通行密钥 / Face ID",
        subtitle: "无原厂密码时的快捷身份确认",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", async function (ev) {
            var delBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-del-cred]") : null;
            if (delBtn && !delBtn.disabled) {
              var credId = delBtn.dataset.lkDelCred || "";
              var credLabel = delBtn.dataset.lkDelLabel || "该通行密钥";
              if (!credId) return;
              openConfirmModal({
                title: "删除通行密钥？",
                message: "确认删除「" + credLabel + "」？",
                confirmText: "确认删除",
                onConfirm: async function () {
                  deletingCredId = credId;
                  sh.setContent(renderBody());
                  try {
                    await api("/api/lock/webauthn/credentials/" + encodeURIComponent(credId), {
                      method: "DELETE",
                      headers: headers(true),
                    });
                    showToast("已删除通行密钥");
                    await loadPolicyAndPasskeys();
                  } catch (err) {
                    showToast(errText(err, "删除通行密钥失败"));
                  } finally {
                    deletingCredId = "";
                    sh.setContent(renderBody());
                  }
                },
              });
              return;
            }
            var regBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest('[data-lk-pk-act="register"]') : null;
            if (regBtn && !regBtn.disabled && !busyPasskeyReg) {
              var helper = global.LockWebAuthnHelper;
              if (!helper || !helper.isSupported()) {
                showToast("Face ID 通行密钥需在 HTTPS 域名环境下注册");
                return;
              }
              var labelInp = sheetEl.querySelector("#lkPasskeyLabelInput");
              var labelVal = String((labelInp && labelInp.value) || "").trim() || "本机通行密钥";
              busyPasskeyReg = true;
              sh.setContent(renderBody());
              try {
                await helper.createPasskey(labelVal, { api: api, headers: headers, surface: "h5" });
                showToast("Face ID / 通行密钥注册成功");
                await loadPolicyAndPasskeys();
              } catch (err) {
                showToast(errText(err, "通行密钥注册未完成"));
              } finally {
                busyPasskeyReg = false;
                sh.setContent(renderBody());
              }
            }
          });
        },
      });
    }

    // --- Bottom Sheet: Simplified Home-First Lock Settings ---
    function openMoreSheet() {
      var dev = currentDevice();
      var st = state.status || {};
      var ws = st.ws || {};
      var busyPolicyKey = "";

      function retentionSummaryText() {
        var d = state.mediaSettings.retention_days;
        return d === 0 ? "关闭本地保存" : ("保留 " + d + " 天");
      }

      function rotationSummaryText() {
        var r = state.mediaSettings.rotation;
        return r === 0 ? "0° 正常" : (r + "°");
      }

      function deviceInfoSummary() {
        var bits = [];
        if (dev && dev.firmware_version) bits.push("固件 " + dev.firmware_version);
        if (dev && typeof dev.wifi_rssi === "number" && Number.isFinite(dev.wifi_rssi)) {
          bits.push("Wi-Fi " + Math.round(dev.wifi_rssi) + " dBm");
        }
        return bits.length ? bits.join(" · ") : "查看型号、固件与信号信息";
      }

      function renderBody() {
        var pol = state.policy || {
          masterEnabled: false,
          requireVendorPin: true,
        };
        var canEdit = Boolean(state.canManage);
        var remoteOn = Boolean(pol.masterEnabled);
        var pinOn = pol.requireVendorPin !== false;
        var showPasskeyRow = !pinOn || (Array.isArray(state.webauthnCreds) && state.webauthnCreds.length > 0);

        var remoteBlockHtml =
          '<div class="lk-settings-block" aria-label="远程开锁开关">' +
            '<div class="lk-setting-row">' +
              '<div class="lk-setting-copy">' +
                "<strong>门铃呼叫时允许远程开锁</strong>" +
                "<small>访客按门铃时，可在手机呼叫弹窗中一键授权开锁</small>" +
              "</div>" +
              '<div class="lk-setting-ctrl">' +
                '<button type="button" class="lk-toggle-btn' + (remoteOn ? " is-on" : "") + '" ' +
                  'data-lk-pol-toggle="remote_unlock_enabled" data-lk-pol-next="' + (remoteOn ? "0" : "1") + '"' +
                  (!canEdit || busyPolicyKey === "remote_unlock_enabled" ? " disabled" : "") + ">" +
                  (busyPolicyKey === "remote_unlock_enabled" ? "保存中" : (remoteOn ? "已开启" : "已关闭")) +
                "</button>" +
              "</div>" +
            "</div>" +
            '<div class="lk-policy-divider"></div>' +
            '<div class="lk-setting-row">' +
              '<div class="lk-setting-copy">' +
                "<strong>使用原厂 6 位安全密码确认</strong>" +
                "<small>开锁前仅输入原厂 6 位门锁安全密码，无需重复验证</small>" +
              "</div>" +
              '<div class="lk-setting-ctrl">' +
                '<button type="button" class="lk-toggle-btn' + (pinOn ? " is-on" : "") + '" ' +
                  'data-lk-pol-toggle="require_vendor_pin" data-lk-pol-next="' + (pinOn ? "0" : "1") + '"' +
                  (!canEdit || busyPolicyKey === "require_vendor_pin" ? " disabled" : "") + ">" +
                  (busyPolicyKey === "require_vendor_pin" ? "保存中" : (pinOn ? "已开启" : "已关闭")) +
                "</button>" +
              "</div>" +
            "</div>" +
            (!canEdit ? '<p class="lk-readonly-tip">当前账号仅支持查看，需门锁管理权限方可开启或调整远程开锁。</p>' : "") +
          "</div>";

        var navRowsHtml =
          '<div class="sh-sheet-list">' +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="device-settings">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("sliders", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>门锁硬件参数</strong>" +
                  "<small>音量、静音时段、防撬告警及猫眼侦测</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="temp-passwords">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("keypad", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>临时密码管理</strong>" +
                  "<small>一次性、限时与周期访客密码</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="media-settings">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("camera", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>猫眼画面方向 & 保留天数</strong>" +
                  "<small>" + esc(rotationSummaryText() + " · " + retentionSummaryText()) + "</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="account">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("key", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>账号连接管理</strong>" +
                  "<small>" + esc((st.masked_phone || "已绑定") + " · " + (ws.connected ? "连接正常" : "重连中")) + "</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="device-info">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("info", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>设备信息</strong>" +
                  "<small>" + esc(deviceInfoSummary()) + "</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            (showPasskeyRow
              ? '<button type="button" class="sh-sheet-row" data-lk-more-act="passkeys">' +
                  '<span class="sh-sheet-row-main">' +
                    '<span class="sh-sheet-row-icon">' + svg("faceId", 18) + "</span>" +
                    '<span class="sh-sheet-row-copy">' +
                      "<strong>通行密钥 / Face ID 验证</strong>" +
                      "<small>已注册 " + (Array.isArray(state.webauthnCreds) ? state.webauthnCreds.length : 0) + " 个设备</small>" +
                    "</span>" +
                  "</span>" +
                "</button>"
              : "") +
          "</div>";

        return remoteBlockHtml + navRowsHtml;
      }

      async function updatePolicyField(field, nextBool, sh) {
        if (!state.canManage || busyPolicyKey) return;
        busyPolicyKey = field;
        sh.setContent(renderBody());
        var bodyObj = {};
        bodyObj[field] = nextBool;
        try {
          var res = await api("/api/lock/policy", {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify(bodyObj),
          });
          if (res && typeof res === "object") {
            state.policy = normalizePolicySummary(res);
          } else {
            await loadPolicyAndPasskeys();
          }
          showToast(
            field === "remote_unlock_enabled"
              ? (nextBool ? "已开启门铃远程开锁" : "已关闭门铃远程开锁")
              : (nextBool ? "已开启原厂 6 位安全密码确认" : "已关闭原厂 6 位安全密码确认")
          );
          render();
        } catch (err) {
          showToast(errText(err, "更新远程开锁设置失败"));
        } finally {
          busyPolicyKey = "";
          sh.setContent(renderBody());
        }
      }

      var sh = openSheet({
        id: "lock-more-settings",
        title: "门锁设置",
        subtitle: dev ? (dev.name || "入户门智能门锁") : "智能门锁",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", async function (ev) {
            var polBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-pol-toggle]") : null;
            if (polBtn && !polBtn.disabled) {
              var field = polBtn.dataset.lkPolToggle;
              var nextVal = polBtn.dataset.lkPolNext === "1";
              await updatePolicyField(field, nextVal, sh);
              return;
            }
            var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-more-act]") : null;
            if (!btn) return;
            var act = btn.dataset.lkMoreAct;
            if (act === "device-settings") {
              sh.close("action");
              openDeviceSettingsSheet();
            } else if (act === "temp-passwords") {
              sh.close("action");
              openTempPasswordsSheet();
            } else if (act === "media-settings") {
              sh.close("action");
              openMediaSettingsSheet();
            } else if (act === "account") {
              sh.close("action");
              openAccountSheet();
            } else if (act === "device-info") {
              sh.close("action");
              openDeviceInfoSheet();
            } else if (act === "passkeys") {
              sh.close("action");
              openPasskeysSheet();
            }
          });
        },
      });

      if (sh) {
        loadPolicyAndPasskeys().then(function () {
          sh.setContent(renderBody());
        });
      }
    }

    // --- Main View Render ---
    function renderOnboarding() {
      return (
        '<div class="lk-root">' +
          '<section class="lk-card lk-onboard-card" aria-label="绑定智能门锁">' +
            '<div class="lk-onboard-emblem">' + svg("shield", 30) + "</div>" +
            '<h3 class="lk-onboard-title">接入入户门智能门锁</h3>' +
            '<p class="lk-onboard-desc">实时查看开关锁动态、家庭成员归家记录、访客抓拍与门铃呼叫提醒。</p>' +
            '<div class="lk-onboard-points">' +
              '<div class="lk-onboard-point"><span class="lk-onboard-bullet"></span><span><strong>推荐使用共享子账号：</strong>在「优智云家」App 分享家庭成员账号登录，不影响主手机使用。</span></div>' +
              '<div class="lk-onboard-point"><span class="lk-onboard-bullet"></span><span><strong>本地加密保管：</strong>账号凭据加密保存在本机受限目录，随时可一键解绑。</span></div>' +
            "</div>" +
            '<button type="button" class="lk-btn-primary" data-lk-act="open-auth">绑定优智云家账号</button>' +
          "</section>" +
        "</div>"
      );
    }

    function renderAuthorized() {
      var st = state.status || {};
      var devices = Array.isArray(st.devices) ? st.devices : [];
      var dev = currentDevice();

      if (!dev) {
        return (
          '<div class="lk-root">' +
            '<section class="lk-card lk-onboard-card">' +
              '<div class="lk-onboard-emblem">' + svg("lock", 28) + "</div>" +
              '<h3 class="lk-onboard-title">暂未同步到门锁设备</h3>' +
              '<p class="lk-onboard-desc">当前账号（' + esc(st.masked_phone || "已绑定") + "）尚未发现门锁，请确认共享子账号权限后同步。</p>" +
              '<button type="button" class="lk-btn-primary" data-lk-act="sync"' + (state.syncing ? " disabled" : "") + ">" + (state.syncing ? "同步中…" : "立即同步门锁") + "</button>" +
              '<button type="button" class="lk-btn-secondary" data-lk-act="open-more">门锁设置</button>' +
            "</section>" +
          "</div>"
        );
      }

      var connKey = String(dev.connection_state || "unknown").toLowerCase();
      var connMeta = CONNECTION_META[connKey] || CONNECTION_META.unknown;

      var latestUnlock = findLatestUnlockEvent(state.events);
      var lastUnlockSummary = "暂无记录";
      if (latestUnlock) {
        var uTime = formatDateTime(latestUnlock.event_created_at || latestUnlock.platform_received_at);
        var uActor = sanitizeDisplayName(latestUnlock.user_display_name, latestUnlock.auth_method, latestUnlock.user_slot_id);
        var uMethod = formatMethod(latestUnlock.auth_method);
        var uWho = uActor || (uMethod && uMethod !== "未知方式" && uMethod !== "默认" ? uMethod : "");
        lastUnlockSummary = uWho ? (uTime + " · " + uWho) : uTime;
      }

      var lockStateKey = String(dev.lock_state || "unknown").toLowerCase();
      var lockTitle = "状态未知";
      var lockSub = "等待门锁更新状态";
      var heroEmblemCls = "lk-hero-emblem";
      var heroIcon = "lock";

      if (lockStateKey === "locked") {
        lockTitle = "已上锁";
        lockSub = "入户门当前已安全上锁";
        heroEmblemCls += " is-secure";
        heroIcon = "lock";
      } else if (lockStateKey === "deadbolted") {
        lockTitle = "已反锁";
        lockSub = "已开启反锁保护";
        heroEmblemCls += " is-secure";
        heroIcon = "lock";
      } else if (lockStateKey === "unlocked") {
        lockTitle = "最近开锁";
        lockSub = lastUnlockSummary !== "暂无记录" ? ("最近开锁：" + lastUnlockSummary) : "近期有开锁记录";
        heroEmblemCls += " is-active";
        heroIcon = "lockOpen";
      }
      if (connKey === "offline") {
        heroEmblemCls = "lk-hero-emblem is-offline";
        lockSub = "门锁当前已离线，请检查电池或网络";
      }

      // Honest battery telemetry (lock body + optional peephole battery, never fabricated)
      var hasBatt = typeof dev.battery_pct === "number" && Number.isFinite(dev.battery_pct);
      var battVal = hasBatt ? Math.round(dev.battery_pct) : null;
      var hasPeepBatt = typeof dev.battery_peephole_pct === "number" && Number.isFinite(dev.battery_peephole_pct);
      var peepBattVal = hasPeepBatt ? Math.round(dev.battery_peephole_pct) : null;
      var lowBatt = dev.low_battery === true || (battVal !== null && battVal <= 20) || (peepBattVal !== null && peepBattVal <= 20);
      var critBatt = (battVal !== null && battVal <= 10) || (peepBattVal !== null && peepBattVal <= 10);
      var battLabel = "未上报";
      if (battVal !== null && peepBattVal !== null) {
        battLabel = "锁体 " + battVal + "% · 猫眼 " + peepBattVal + "%";
      } else if (battVal !== null) {
        battLabel = "电量 " + battVal + "%";
      } else if (peepBattVal !== null) {
        battLabel = "猫眼 " + peepBattVal + "%";
      } else if (dev.low_battery === true) {
        battLabel = "电量偏低";
      }
      var battCellCls = "lk-meta-cell" + (critBatt ? " is-danger" : (lowBatt ? " is-warn" : ""));

      // Multi-lock switcher (only when >1 device)
      var switcherHtml = devices.length > 1
        ? '<div class="lk-device-tabs" role="tablist" aria-label="切换门锁">' +
            devices.map(function (d) {
              var active = d.device_id === dev.device_id;
              return (
                '<button type="button" role="tab" aria-selected="' + (active ? "true" : "false") +
                '" class="lk-device-tab' + (active ? " is-active" : "") +
                '" data-lk-select-dev="' + esc(d.device_id) + '">' + esc(d.name || "智能门锁") + "</button>"
              );
            }).join("") +
          "</div>"
        : "";

      // Active Doorbell Banner (ONLY shown when a visitor is actively ringing!)
      var activeCallBannerHtml = "";
      if (isActiveCallUsable(state.activeCall)) {
        var ac = state.activeCall;
        var acName = ac.device_name || dev.name || "入户门智能门锁";
        activeCallBannerHtml =
          '<button type="button" class="lk-active-call-banner" data-lk-act="open-active-call">' +
            '<span class="lk-active-call-banner-main">' +
              '<span class="lk-active-call-ico">' + svg("bell", 18) + "</span>" +
              '<span class="lk-active-call-copy">' +
                "<strong>门口有访客正在按门铃</strong>" +
                "<small>" + esc(acName) + " · 点击查看访客与授权开锁</small>" +
              "</span>" +
            "</span>" +
            '<span class="lk-active-call-cta">立即查看</span>' +
          "</button>";
      }

      // Section 2: Latest Visitor Snapshots & Peephole (2-col grid, no idle disabled unlock boxes!)
      var previewMedia = state.media.slice(0, 4);
      var latestMediaEv = findLatestPeepholeEvent(state.events);
      var mediaGalleryHtml = "";
      if (previewMedia.length > 0) {
        mediaGalleryHtml =
          '<div class="lk-media-grid">' +
            previewMedia.map(function (item, idx) {
              return renderMediaCardHtml(item, idx, state.mediaSettings.rotation);
            }).join("") +
          "</div>";
      } else {
        var peepholeHeadline = "暂无访客抓拍";
        var peepholeStamp = "访客按门铃、门口徘徊或主动抓拍后会显示在这里";
        if (latestMediaEv) {
          var evDesc = describeEvent(latestMediaEv);
          peepholeHeadline = evDesc.title;
          peepholeStamp = "最近动态：" + formatDateTime(latestMediaEv.event_created_at || latestMediaEv.platform_received_at);
        }
        mediaGalleryHtml =
          '<div class="lk-peephole-frame">' +
            '<span class="lk-peephole-icon">' + svg("peephole", 22) + "</span>" +
            '<strong class="lk-peephole-headline">' + esc(peepholeHeadline) + "</strong>" +
            '<span class="lk-peephole-stamp">' + esc(peepholeStamp) + "</span>" +
          "</div>";
      }

      var canLive = supportsPeepholeSnapshot(dev);
      var canTriggerSnap = state.canManage && canLive;
      var liveActionsHtml = canLive
        ? '<div class="lk-live-action-row' + (canTriggerSnap ? "" : " is-single") + '">' +
            '<button type="button" class="lk-live-entry-btn" data-lk-act="open-live">' +
              svg("video", 16) + "<span>实时猫眼 / 对讲</span>" +
            "</button>" +
            (canTriggerSnap
              ? '<button type="button" class="lk-snap-trigger-btn" data-lk-act="trigger-snapshot"' + (state.snapshotBusy ? " disabled" : "") + ">" +
                  svg("shutter", 15) + "<span>" + (state.snapshotBusy ? "抓拍中…" : "主动抓拍") + "</span>" +
                "</button>"
              : "") +
          "</div>"
        : "";
      var snapFeedbackHtml = "";
      if (state.snapshotFeedback) {
        var fb = state.snapshotFeedback;
        var fbCls = "lk-snap-feedback" + (fb.status === "ready" ? " is-ready" : (fb.status === "timeout" ? " is-warn" : ""));
        snapFeedbackHtml =
          '<div class="' + fbCls + '" role="status">' +
            "<span>" + esc(fb.text) + "</span>" +
            (fb.status === "ready" && state.media.length > 0
              ? '<button type="button" class="lk-snap-open-btn" data-lk-act="open-latest-snap">查看大图</button>'
              : "") +
          "</div>";
      }

      // Section 3: 4 Clean High-Frequency Entries
      var quickItems = [
        { id: "unlock-records", icon: "records", label: "开锁记录" },
        { id: "snapshots", icon: "camera", label: "访客相册" },
        { id: "members", icon: "users", label: "家庭成员" },
        { id: "settings", icon: "sliders", label: "门锁设置" },
      ];

      // Section 4: Recent 12 events with inline clickable snapshot thumbnails
      var recent12 = state.events.slice(0, 12);

      return (
        '<div class="lk-root">' +
          activeCallBannerHtml +
          switcherHtml +

          /* Section 1: Lock Status & Battery (Home-First, zero technical pills) */
          '<section class="lk-card lk-hero-card" aria-label="门锁状态与电量">' +
            '<div class="lk-card-head">' +
              '<span class="lk-pill ' + connMeta.cls + '"><i class="lk-pill-dot" aria-hidden="true"></i>' + esc(connMeta.label) + "</span>" +
              '<button type="button" class="lk-more-btn" data-lk-act="open-more" aria-label="门锁设置">' +
                svg("more", 16) + "<span>设置</span>" +
              "</button>" +
            "</div>" +

            '<div class="lk-hero-main">' +
              '<div class="' + heroEmblemCls + '">' + svg(heroIcon, 28) + "</div>" +
              '<div class="lk-hero-copy">' +
                '<strong class="lk-hero-state">' + esc(lockTitle) + "</strong>" +
                '<span class="lk-hero-sub">' + esc(lockSub) + "</span>" +
              "</div>" +
            "</div>" +

            '<div class="lk-meta-grid is-2">' +
              '<div class="' + battCellCls + '">' +
                '<span class="lk-meta-label">门锁电量</span>' +
                '<strong class="lk-meta-val">' + esc(battLabel) + "</strong>" +
              "</div>" +
              '<div class="lk-meta-cell">' +
                '<span class="lk-meta-label">最近开锁</span>' +
                '<strong class="lk-meta-val">' + esc(lastUnlockSummary) + "</strong>" +
              "</div>" +
            "</div>" +
          "</section>" +

          /* Section 2: Latest Visitor Snapshots & Peephole */
          '<section class="lk-card lk-peephole-card" aria-label="最新访客抓拍与猫眼">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">最新访客抓拍与猫眼</h3>' +
              '<div class="lk-card-head-actions">' +
                '<button type="button" class="lk-text-btn" data-lk-quick="snapshots">全部相册</button>' +
              "</div>" +
            "</div>" +
            liveActionsHtml +
            snapFeedbackHtml +
            mediaGalleryHtml +
            '<div class="lk-native-tip">' +
              svg("video", 15) +
              "<span>" + (canLive ? "点击「实时猫眼 / 对讲」可直接查看门口实时画面并语音通话。" : "如需实时视频或双向语音对讲，请前往「优智云家」App。") + "</span>" +
            "</div>" +
          "</section>" +

          /* Section 3: 4 Clean Quick Entries */
          '<section class="lk-card" aria-label="常用入口">' +
            '<div class="lk-quick-grid">' +
              quickItems.map(function (it) {
                return (
                  '<button type="button" class="lk-quick-item" data-lk-quick="' + esc(it.id) + '">' +
                    '<span class="lk-quick-icon">' + svg(it.icon, 18) + "</span>" +
                    '<span class="lk-quick-label">' + esc(it.label) + "</span>" +
                  "</button>"
                );
              }).join("") +
            "</div>" +
          "</section>" +

          /* Section 4: Recent Events Timeline with Snapshot Thumbnails */
          '<section class="lk-card" aria-label="最近事件">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">最近动态</h3>' +
              '<button type="button" class="lk-text-btn" data-lk-quick="unlock-records">全部记录</button>' +
            "</div>" +
            (recent12.length
              ? '<div class="lk-timeline">' + recent12.map(function (ev, idx) {
                  return renderEventRowHtml(ev, idx, state.mediaSettings.rotation);
                }).join("") + "</div>"
              : '<div class="lk-empty">暂无门锁动态记录</div>') +
          "</section>" +
        "</div>"
      );
    }

    function render() {
      if (!container) return;
      if (state.loading && !state.status) {
        container.innerHTML = '<div class="lk-root"><div class="lk-card"><div class="lk-empty">正在读取门锁状态…</div></div></div>';
        return;
      }
      if (!state.status || !state.status.authorized) {
        container.innerHTML = renderOnboarding();
        return;
      }
      container.innerHTML = renderAuthorized();
    }

    // Single delegated click handler on container (CSP strict, zero duplicate listeners)
    if (container && typeof container.addEventListener === "function") {
      container.addEventListener("click", function (ev) {
        var target = ev.target && typeof ev.target.closest === "function"
          ? ev.target.closest("[data-lk-act],[data-lk-quick],[data-lk-select-dev],[data-lk-media-idx],[data-lk-ev-media-idx]")
          : null;
        if (!target || !target.dataset) return;

        if (target.dataset.lkEvMediaIdx !== undefined) {
          var evIdx = Number(target.dataset.lkEvMediaIdx);
          var targetEv = state.events[evIdx];
          if (targetEv) openEventMediaLightbox(targetEv);
          return;
        }

        if (target.dataset.lkMediaIdx !== undefined) {
          openLightbox(Number(target.dataset.lkMediaIdx));
          return;
        }

        if (target.dataset.lkSelectDev) {
          var nextId = target.dataset.lkSelectDev;
          if (nextId !== state.selectedDeviceId) {
            state.selectedDeviceId = nextId;
            state.detail = null;
            state.events = [];
            state.users = [];
            state.media = [];
            render();
            load(false);
          }
          return;
        }

        if (target.dataset.lkAct) {
          var act = target.dataset.lkAct;
          if (act === "open-auth") openAuthSheet();
          else if (act === "open-more") openMoreSheet();
          else if (act === "sync") syncNow();
          else if (act === "open-live") {
            var liveDev = currentDevice();
            if (liveDev && global.LockLivePlayer && typeof global.LockLivePlayer.open === "function") {
              global.LockLivePlayer.open({
                deviceId: liveDev.device_id,
                deviceName: liveDev.name || "入户门智能门锁",
                api: api,
                headers: headers,
                showToast: showToast,
              });
            } else {
              showToast("实时猫眼组件尚未就绪，请刷新重试");
            }
          } else if (act === "trigger-snapshot") triggerActiveSnapshot();
          else if (act === "open-latest-snap") {
            var targetIdx = 0;
            var fbMid = state.snapshotFeedback && state.snapshotFeedback.mediaId;
            if (fbMid) {
              for (var k = 0; k < state.media.length; k++) {
                if (state.media[k] && state.media[k].media_id === fbMid) {
                  targetIdx = k;
                  break;
                }
              }
            }
            openLightbox(targetIdx);
          } else if (act === "open-active-call") {
            if (state.activeCall && global.LockCallOverlay && typeof global.LockCallOverlay.showCall === "function") {
              global.LockCallOverlay.showCall(state.activeCall, { forceShow: true });
            } else {
              showToast("访客呼叫浮窗未就绪，请刷新重试");
            }
          }
          return;
        }

        if (target.dataset.lkQuick) {
          var q = target.dataset.lkQuick;
          if (q === "unlock-records") openUnlockRecordsSheet();
          else if (q === "doorbell-records") openDoorbellRecordsSheet();
          else if (q === "snapshots") openSnapshotsSheet();
          else if (q === "members") openMembersSheet();
          else if (q === "settings") openMoreSheet();
          else if (q === "temp-passwords") openTempPasswordsSheet();
          else if (q === "device-settings") openDeviceSettingsSheet();
          else if (q === "automations") onNavigate("scenes");
          else if (q === "alerts") openAlertSettingsSheet();
        }
      });
    }

    return {
      load: load,
      syncNow: syncNow,
      render: render,
      onLeave: function () {
        closeLightbox();
        if (global.LockLivePlayer && typeof global.LockLivePlayer.close === "function") {
          global.LockLivePlayer.close("leave");
        }
      },
      openLightbox: openLightbox,
      getStatus: function () { return state.status; },
    };
  }

  global.createLockCenterPanel = createLockCenterPanel;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      createLockCenterPanel: createLockCenterPanel,
      describeEvent: describeEvent,
      sanitizeDisplayName: sanitizeDisplayName,
      normalizeMediaItem: normalizeMediaItem,
      describeControlMode: describeControlMode,
      computeDateRange: computeDateRange,
      supportsPeepholeSnapshot: supportsPeepholeSnapshot,
      isSecurityDowngradeChange: isSecurityDowngradeChange,
      formatSettingOptionLabel: formatSettingOptionLabel,
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
