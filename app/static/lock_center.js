/* ==========================================================================
   SmartHome Platform — H5 Smart Lock Center (LOCK-P3 + LOCK-P4)
   5-Section Detail View + Real Visitor Snapshot Gallery + Top-Layer Lightbox
   (#lkLightboxPortal) + Media Settings + Active Doorbell Call Banner.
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
    sleeping: { label: "休眠", cls: "is-sleeping" },
    offline: { label: "离线", cls: "is-offline" },
    unknown: { label: "未知", cls: "" },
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
    var rot = item.rotation != null ? item.rotation : normalizeRotation(globalRotation);
    var rotCls = rot ? (" is-rot-" + rot) : "";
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
    var reason = String(p.reason || raw.reason || "").trim();
    return {
      masterEnabled: masterEnabled,
      hwVerified: hwVerified,
      userAllowed: userAllowed,
      effectiveAllowed: effectiveAllowed,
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

  function renderEventRowHtml(ev) {
    var info = describeEvent(ev);
    var dotClass = "lk-event-dot";
    if (info.tone === "secure") dotClass += " is-secure";
    else if (info.tone === "security") dotClass += " is-security";
    else if (info.tone === "warn") dotClass += " is-warn";
    else if (info.tone === "danger") dotClass += " is-danger";
    else if (info.tone === "neutral") dotClass += " is-neutral";

    var actor = sanitizeDisplayName(ev.user_display_name, ev.auth_method, ev.user_slot_id);
    var stamp = formatDateTime(ev.event_created_at || ev.platform_received_at);
    var tags = [];
    if (actor && ev.normalized_type === "lock_unlocked") {
      tags.push("<span>" + esc(actor) + "</span>");
    }
    if (ev.has_image || ev.has_media) {
      tags.push('<span class="lk-mini-tag is-media">含抓拍记录</span>');
    }
    if (ev.is_backfill) {
      tags.push('<span class="lk-mini-tag">历史回补</span>');
    }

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

    // --- Bottom Sheet: Controlled Account Authorization ---
    function openAuthSheet() {
      var busy = false;
      var modeInfo = describeControlMode(state.status, state.policy);
      var bodyHtml =
        '<form class="lk-sheet-form" data-lk-auth-form="1">' +
          '<p class="lk-sheet-hint">' +
            "建议使用原厂「优智云家」App 分享出来的<strong>独立家庭共享子账号</strong>进行授权，" +
            "避免影响主手机登录态。" + esc(modeInfo.summary) + "，" +
            "凭据通过本机 0600 权限 Fernet 加密保存。" +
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
        subtitle: "状态监控与安全授权 · 本地 0600 加密",
        content: bodyHtml,
        onMount: function (sheetEl, sh) {
          var form = sheetEl.querySelector("[data-lk-auth-form]");
          var submitBtn = sheetEl.querySelector("[data-lk-auth-submit]");
          if (!form) return;
          form.addEventListener("submit", async function (ev) {
            ev.preventDefault();
            if (busy) return;
            var phone = String((sheetEl.querySelector("#lkPhoneInput") || {}).value || "").trim();
            var password = String((sheetEl.querySelector("#lkPwdInput") || {}).value || "");
            if (phone.length < 11 || !password) {
              showToast("请输入完整的 11 位手机号与密码");
              return;
            }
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
              sh.close("done");
              showToast("门锁账号绑定成功");
              await load(false);
            } catch (err) {
              showToast(errText(err, "绑定失败，请核对手机号与密码"));
            } finally {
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
          ? '<div class="lk-timeline">' + shown.map(renderEventRowHtml).join("") + "</div>"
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
        return '<div class="lk-timeline">' + matched.map(renderEventRowHtml).join("") + "</div>";
      }

      var sh = openSheet({
        id: "lock-doorbell-records",
        title: "门铃记录",
        subtitle: "包含访客按门铃、门口徘徊与猫眼查看动态",
        content: renderBody(),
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
        (rot ? (" rotate(" + rot + "deg)") : "");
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

    // --- Bottom Sheet: Household Members & Inline Local Nickname Editor ---
    function openMembersSheet() {
      var dev = currentDevice();
      if (!dev) return;
      var users = state.users.slice();
      var loadingUsers = true;
      var savingKey = "";

      function renderBody() {
        var hint =
          '<p class="lk-sheet-hint">' +
            "可为门锁中的每个验证槽位设置本地友好备注名（如“爸爸”“妈妈”），仅保存在本机数据库，不修改门锁云端配置。" +
          "</p>";
        if (!users.length) {
          return hint + '<div class="lk-empty">' + (loadingUsers ? "正在读取门锁成员列表…" : "暂无已同步的门锁成员槽位") + "</div>";
        }
        var cards = users.map(function (u) {
          var method = String(u.auth_method || "UNKNOWN").toUpperCase();
          var slot = String(u.user_slot_id || "");
          var key = method + ":" + slot;
          var display = sanitizeDisplayName(u.display_name || u.local_nickname || u.vendor_alias, method, slot);
          var methodCn = formatMethod(method);
          var roleCn = String(u.role || "").toLowerCase() === "admin" ? "管理员" : "普通成员";
          var aliasNote = u.vendor_alias ? (" · 门锁原名：" + u.vendor_alias) : "";
          var isSaving = savingKey === key;

          return (
            '<div class="lk-member-card" data-lk-user-card="' + esc(key) + '">' +
              '<div class="lk-member-top">' +
                '<div class="lk-member-info">' +
                  "<strong>" + esc(display || (methodCn + " " + slot + "号")) + "</strong>" +
                  "<small>" + esc(methodCn + " · 槽位 #" + slot + " · " + roleCn + aliasNote) + "</small>" +
                "</div>" +
                '<span class="lk-pill">' + esc(methodCn) + "</span>" +
              "</div>" +
              '<div class="lk-member-edit">' +
                '<input type="text" maxlength="40" placeholder="输入本地备注名（留空清除）" value="' +
                  esc(u.local_nickname || "") +
                  '" data-lk-nick-input="' + esc(key) + '" aria-label="成员本地备注名">' +
                '<button type="button" class="lk-member-save" data-lk-nick-save="1" ' +
                  'data-lk-method="' + esc(method) + '" data-lk-slot="' + esc(slot) + '"' +
                  (isSaving ? " disabled" : "") + ">" + (isSaving ? "保存中" : "保存") + "</button>" +
              "</div>" +
            "</div>"
          );
        }).join("");
        return hint + '<div class="sh-sheet-list">' + cards + "</div>";
      }

      var sh = openSheet({
        id: "lock-members",
        title: "家庭成员",
        subtitle: "门锁槽位与本地备注名映射",
        content: renderBody(),
        onMount: function (sheetEl) {
          sheetEl.addEventListener("click", async function (ev) {
            var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-nick-save]") : null;
            if (!btn || btn.disabled) return;
            var method = btn.dataset.lkMethod || "";
            var slot = btn.dataset.lkSlot || "";
            var key = method + ":" + slot;
            var card = sheetEl.querySelector('[data-lk-user-card="' + key.replace(/"/g, '\\"') + '"]');
            var inp = card ? card.querySelector("[data-lk-nick-input]") : null;
            var nick = String((inp && inp.value) || "").trim();

            savingKey = key;
            btn.disabled = true;
            btn.textContent = "保存中";
            try {
              var res = await api(
                "/api/lock/devices/" + encodeURIComponent(dev.device_id) +
                  "/users/" + encodeURIComponent(method) +
                  "/" + encodeURIComponent(slot),
                {
                  method: "PUT",
                  headers: headers(true),
                  body: JSON.stringify({ local_nickname: nick }),
                }
              );
              if (res && res.user) {
                users = users.map(function (u) {
                  return u.auth_method === method && String(u.user_slot_id) === slot ? res.user : u;
                });
                state.users = users.slice();
              }
              showToast(nick ? "已更新成员备注为「" + nick + "」" : "已清除本地备注名");
              load(false);
            } catch (err) {
              showToast(errText(err, "保存备注失败"));
            } finally {
              savingKey = "";
              sh.setContent(renderBody());
            }
          });
        },
      });
      if (!sh) return;

      api("/api/lock/devices/" + encodeURIComponent(dev.device_id) + "/users", { headers: headers() })
        .then(function (res) {
          if (res && Array.isArray(res.items)) {
            users = res.items;
            state.users = res.items;
          }
          loadingUsers = false;
          sh.setContent(renderBody());
        })
        .catch(function () {
          loadingUsers = false;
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

    // --- Bottom Sheet: More Settings, Policy Summary, Face ID Passkeys & Media Preferences ---
    function openMoreSheet() {
      var dev = currentDevice();
      var st = state.status || {};
      var ws = st.ws || {};
      var confirmLogout = false;
      var busyLogout = false;
      var busyMediaSetting = false;
      var busyPasskeyReg = false;
      var deletingCredId = "";
      var rotations = [
        { val: 0, label: "0° 正常" },
        { val: 90, label: "90°" },
        { val: 180, label: "180°" },
        { val: 270, label: "270°" },
      ];
      function buildRetentionOptions() {
        var optsList = [
          { val: 0, label: "关闭本地保存（仅按需）" },
          { val: 7, label: "7 天（默认）" },
          { val: 15, label: "15 天" },
          { val: 30, label: "30 天" },
        ];
        if (state.mediaSettings.retention_days === 14) {
          optsList.splice(2, 0, { val: 14, label: "14 天" });
        }
        return optsList;
      }

      function canRegisterPasskey() {
        if (global.LockWebAuthnHelper && typeof global.LockWebAuthnHelper.isSupported === "function") {
          return global.LockWebAuthnHelper.isSupported();
        }
        return Boolean(typeof global !== "undefined" && global.PublicKeyCredential && global.isSecureContext);
      }

      function renderBody() {
        var canEditMedia = Boolean(state.canManage);
        var disabledAttr = (!canEditMedia || busyMediaSetting) ? " disabled" : "";
        var disabledTitle = !canEditMedia ? ' title="当前账号为只读权限，需门锁管理权限方可调整"' : "";

        // 1. Remote Unlock Policy Summary (Read-Only on H5)
        var pol = state.policy;
        var userGranted = pol ? (pol.userAllowed || state.canRemoteUnlock) : state.canRemoteUnlock;
        var policySummaryHtml =
          '<div class="lk-settings-block" aria-label="远程开锁安全策略">' +
            '<div class="lk-settings-block-head">' +
              "<strong>远程开锁安全策略</strong>" +
              '<small>' + (pol && pol.effectiveAllowed ? "已就绪" : "仅查看") + "</small>" +
            "</div>" +
            '<div class="lk-kv-list">' +
              '<div class="lk-kv-row"><span>全局总开关</span><strong>' + (pol ? (pol.masterEnabled ? "已开启" : "已关闭（默认）") : "未读取") + "</strong></div>" +
              '<div class="lk-kv-row"><span>实机核验状态</span><strong>' + (pol ? (pol.hwVerified ? "已通过核验" : "未核验") : "未读取") + "</strong></div>" +
              '<div class="lk-kv-row"><span>本账号授权</span><strong>' + (userGranted ? "已授权" : "未授权") + "</strong></div>" +
            "</div>" +
            '<p class="lk-readonly-tip">高危安全策略请在 PC 管理后台配置；远程开锁仅在访客按门铃期间并完成二次身份验证后方可执行。</p>' +
          "</div>";

        // 2. WebAuthn / Face ID Passkey Credentials Management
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
          : '<p class="lk-readonly-tip">当前账号尚未注册通行密钥 / Face ID 凭证。</p>';

        var passkeyActionHtml = canRegisterPasskey()
          ? '<div class="lk-passkey-row">' +
              '<input id="lkPasskeyLabelInput" type="text" maxlength="32" placeholder="设备备注名（可选，如：我的 iPhone）" aria-label="通行密钥备注名">' +
              '<button type="button" class="lk-btn-primary" data-lk-more-act="register-passkey"' + (busyPasskeyReg ? " disabled" : "") + ">" +
                svg("faceId", 18) + "<span>" + (busyPasskeyReg ? "正在呼起 Face ID / 通行密钥…" : "注册本机 Face ID / 通行密钥") + "</span>" +
              "</button>" +
            "</div>"
          : '<p class="lk-readonly-tip">Face ID 通行密钥需在 HTTPS 域名访问时注册，局域网 HTTP 环境下可使用账号密码验证。</p>';

        var passkeyBlockHtml =
          '<div class="lk-settings-block" aria-label="通行密钥 / Face ID 快捷验证">' +
            '<div class="lk-settings-block-head">' +
              "<strong>通行密钥 / Face ID 快捷验证</strong>" +
              "<small>" + creds.length + " 个已注册</small>" +
            "</div>" +
            credRowsHtml +
            passkeyActionHtml +
          "</div>";

        // 3. Media Settings
        var mediaSettingsHtml =
          '<div class="lk-settings-block" aria-label="猫眼与抓拍设置">' +
            '<div class="lk-settings-block-head">' +
              "<strong>猫眼与抓拍设置</strong>" +
              "<small>" + (canEditMedia ? "自动保存" : "只读权限") + "</small>" +
            "</div>" +
            '<div class="lk-seg-group">' +
              '<span class="lk-seg-label">猫眼画面方向</span>' +
              '<div class="lk-seg-row" role="group" aria-label="猫眼画面方向">' +
                rotations.map(function (r) {
                  var active = state.mediaSettings.rotation === r.val;
                  return (
                    '<button type="button" class="lk-seg-btn' + (active ? " is-active" : "") +
                    '" data-lk-set-rot="' + r.val + '"' + disabledAttr + disabledTitle + ">" +
                    esc(r.label) + "</button>"
                  );
                }).join("") +
              "</div>" +
            "</div>" +
            '<div class="lk-seg-group">' +
              '<span class="lk-seg-label">抓拍保留时长</span>' +
              '<div class="lk-seg-row is-2" role="group" aria-label="抓拍保留时长">' +
                buildRetentionOptions().map(function (rt) {
                  var active = state.mediaSettings.retention_days === rt.val;
                  return (
                    '<button type="button" class="lk-seg-btn' + (active ? " is-active" : "") +
                    '" data-lk-set-ret="' + rt.val + '"' + disabledAttr + disabledTitle + ">" +
                    esc(rt.label) + "</button>"
                  );
                }).join("") +
              "</div>" +
            "</div>" +
            (!canEditMedia
              ? '<p class="lk-readonly-tip">当前账号为只读权限，需要「门锁管理」权限才可修改猫眼画面方向与抓拍保留时长。</p>'
              : "") +
          "</div>";

        var modeInfo = describeControlMode(st, pol);
        var hasWifi = dev && typeof dev.wifi_rssi === "number" && Number.isFinite(dev.wifi_rssi);
        var hasPeepBatt = dev && typeof dev.battery_peephole_pct === "number" && Number.isFinite(dev.battery_peephole_pct);
        var metaRows = dev
          ? '<div class="lk-kv-list">' +
              '<div class="lk-kv-row"><span>绑定账号</span><strong>' + esc(st.masked_phone || "已绑定") + "</strong></div>" +
              '<div class="lk-kv-row"><span>运行模式</span><strong>' + esc(modeInfo.shortLabel) + "</strong></div>" +
              '<div class="lk-kv-row"><span>设备型号</span><strong>' + esc(dev.model || "星月神智能门锁") + "</strong></div>" +
              '<div class="lk-kv-row"><span>产品标识 (PK)</span><strong>' + esc(dev.product_key || dev.pk || "—") + "</strong></div>" +
              '<div class="lk-kv-row"><span>固件版本</span><strong>' + esc(dev.firmware_version || "未上报") + "</strong></div>" +
              (hasWifi ? '<div class="lk-kv-row"><span>Wi-Fi 信号</span><strong>' + esc("Wi-Fi " + Math.round(dev.wifi_rssi) + " dBm") + "</strong></div>" : "") +
              (hasPeepBatt ? '<div class="lk-kv-row"><span>猫眼电量</span><strong>' + esc(Math.round(dev.battery_peephole_pct) + "%") + "</strong></div>" : "") +
            "</div>"
          : "";

        var actions =
          '<div class="sh-sheet-list">' +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="sync">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("sync", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>立即同步门锁状态</strong>" +
                  "<small>拉取最新门锁信息与历史事件（60 秒冷却保护）</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="ws">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("signal", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>实时通道诊断</strong>" +
                  "<small>当前：" + (ws.connected ? "已连接" : "等待重连") + " · 查看心跳与重连记录</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            '<button type="button" class="sh-sheet-row" data-lk-more-act="reauth">' +
              '<span class="sh-sheet-row-main">' +
                '<span class="sh-sheet-row-icon">' + svg("key", 18) + "</span>" +
                '<span class="sh-sheet-row-copy">' +
                  "<strong>更换 / 重新绑定账号</strong>" +
                  "<small>更新共享子账号凭据并重新建立加密会话</small>" +
                "</span>" +
              "</span>" +
            "</button>" +
            (!confirmLogout
              ? '<button type="button" class="sh-sheet-row" data-lk-more-act="ask-logout">' +
                  '<span class="sh-sheet-row-main">' +
                    '<span class="sh-sheet-row-icon">' + svg("logout", 18) + "</span>" +
                    '<span class="sh-sheet-row-copy">' +
                      "<strong>退出门锁授权</strong>" +
                      "<small>清除本机加密凭据并停止实时监听（保留历史记录）</small>" +
                    "</span>" +
                  "</span>" +
                "</button>"
              : '<div class="lk-confirm-box">' +
                  "<p>确认清除本机保存的门锁加密凭据并断开实时监听？本地历史事件与成员备注将保留。</p>" +
                  '<div class="lk-confirm-actions">' +
                    '<button type="button" class="lk-btn-secondary" data-lk-more-act="cancel-logout">取消</button>' +
                    '<button type="button" class="lk-btn-danger" data-lk-more-act="confirm-logout"' + (busyLogout ? " disabled" : "") + ">" + (busyLogout ? "退出中…" : "确认退出") + "</button>" +
                  "</div>" +
                "</div>") +
          "</div>";

        return policySummaryHtml + passkeyBlockHtml + mediaSettingsHtml + actions + metaRows;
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
          showToast("猫眼与抓拍设置已更新");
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
        id: "lock-more-settings",
        title: "门锁设置与设备信息",
        subtitle: dev ? (dev.name || "入户门智能门锁") : "智能门锁",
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
              return;
            }
            var delCredBtn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-del-cred]") : null;
            if (delCredBtn && !delCredBtn.disabled) {
              var credId = delCredBtn.dataset.lkDelCred || "";
              var credLabel = delCredBtn.dataset.lkDelLabel || "该通行密钥";
              if (!credId) return;
              openConfirmModal({
                title: "删除通行密钥？",
                message: "确认删除「" + credLabel + "」？删除后将无法使用该设备的 Face ID / 通行密钥快捷验证远程开锁。",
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
            var btn = ev.target && typeof ev.target.closest === "function" ? ev.target.closest("[data-lk-more-act]") : null;
            if (!btn) return;
            var act = btn.dataset.lkMoreAct;
            if (act === "register-passkey" && !busyPasskeyReg) {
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
            } else if (act === "sync") {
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

      if (sh) {
        loadPolicyAndPasskeys().then(function () {
          sh.setContent(renderBody());
        });
      }
    }

    // --- Main View Render ---
    function renderOnboarding() {
      var modeInfo = describeControlMode(state.status, state.policy);
      return (
        '<div class="lk-root">' +
          '<section class="lk-card lk-onboard-card" aria-label="绑定智能门锁">' +
            '<div class="lk-onboard-emblem">' + svg("shield", 30) + "</div>" +
            '<h3 class="lk-onboard-title">接入入户门智能门锁</h3>' +
            '<p class="lk-onboard-desc">实时查看开关锁动态、家庭成员归家记录、访客抓拍与门铃呼叫提醒。</p>' +
            '<div class="lk-onboard-points">' +
              '<div class="lk-onboard-point"><span class="lk-onboard-bullet"></span><span><strong>推荐使用独立共享子账号：</strong>在原厂「优智云家」App 共享家庭成员账号登录，互不挤占主手机会话。</span></div>' +
              '<div class="lk-onboard-point"><span class="lk-onboard-bullet"></span><span><strong>安全可控接入：</strong>' + esc(modeInfo.summary) + "。</span></div>" +
              '<div class="lk-onboard-point"><span class="lk-onboard-bullet"></span><span><strong>本机 0600 加密保管：</strong>账号凭据仅以 Fernet 加密存储于本机受限文件，随时可一键撤销。</span></div>' +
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
              '<p class="lk-onboard-desc">当前账号（' + esc(st.masked_phone || "已绑定") + "）尚未发现门锁，请确认共享子账号已具备门锁查看权限后尝试同步。</p>" +
              '<button type="button" class="lk-btn-primary" data-lk-act="sync"' + (state.syncing ? " disabled" : "") + ">" + (state.syncing ? "同步中…" : "立即同步门锁") + "</button>" +
              '<button type="button" class="lk-btn-secondary" data-lk-act="open-more">更多设置</button>' +
            "</section>" +
          "</div>"
        );
      }

      var connKey = String(dev.connection_state || "unknown").toLowerCase();
      var connMeta = CONNECTION_META[connKey] || CONNECTION_META.unknown;
      var wsConnected = Boolean(dev.ws_connected || (st.ws && st.ws.connected));

      var lockStateKey = String(dev.lock_state || "unknown").toLowerCase();
      var lockTitle = "状态未知";
      var lockSub = "等待门锁上报最新状态";
      var heroEmblemCls = "lk-hero-emblem";
      var heroIcon = "lock";

      if (lockStateKey === "locked") {
        lockTitle = "已上锁";
        lockSub = "门锁当前处于安全上锁状态";
        heroEmblemCls += " is-secure";
        heroIcon = "lock";
      } else if (lockStateKey === "deadbolted") {
        lockTitle = "已反锁";
        lockSub = "门锁已开启反锁保护";
        heroEmblemCls += " is-secure";
        heroIcon = "lock";
      } else if (lockStateKey === "unlocked") {
        var inferred = String(dev.lock_state_source || "") === "event_inferred";
        lockTitle = inferred ? "最近开锁（事件推断）" : "最近开锁";
        lockSub = dev.last_event_at ? ("最近开锁时间：" + formatDateTime(dev.last_event_at)) : "已收到近期开锁事件";
        heroEmblemCls += " is-active";
        heroIcon = "lockOpen";
      }
      if (connKey === "offline") {
        heroEmblemCls = "lk-hero-emblem is-offline";
      }

      // Honest door sensor state
      var doorKey = String(dev.door_state || "unknown").toLowerCase();
      var caps = dev.capabilities || {};
      var doorLabel = "不支持";
      if (doorKey === "closed") doorLabel = "已关闭";
      else if (doorKey === "open") doorLabel = "未关闭";
      else if (caps.support_door_sensor === true || caps.door_sensor === true) doorLabel = "未知";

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
        battLabel = battVal + "%";
      } else if (peepBattVal !== null) {
        battLabel = "猫眼 " + peepBattVal + "%";
      } else if (dev.low_battery === true) {
        battLabel = "电量偏低";
      }
      var battCellCls = "lk-meta-cell" + (critBatt ? " is-danger" : (lowBatt ? " is-warn" : ""));

      // Real Wi-Fi RSSI (only shown when non-null)
      var hasWifiRssi = typeof dev.wifi_rssi === "number" && Number.isFinite(dev.wifi_rssi);
      var wifiRssiPill = hasWifiRssi
        ? '<span class="lk-pill">Wi-Fi ' + esc(Math.round(dev.wifi_rssi)) + " dBm</span>"
        : "";

      var syncStamp = formatShortClock(st.last_sync_at || dev.updated_at);
      var modeInfo = describeControlMode(st, state.policy);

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

      // Active Doorbell Banner (top of #lockView when active_call is ringing)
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
                "<small>" + esc(acName) + " · 点击查看访客呼叫与抓拍</small>" +
              "</span>" +
            "</span>" +
            '<span class="lk-active-call-cta">点击查看</span>' +
          "</button>";
      }

      // Section 2: Peephole & Visitor Snapshots Gallery (LOCK-P4 real media, strictly honest)
      var previewMedia = state.media.slice(0, 6);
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
        var peepholeHeadline = "暂无访客抓拍图片";
        var peepholeStamp = "门锁产生门铃、徘徊或猫眼查看抓拍后将自动缓存至此";
        if (latestMediaEv) {
          var evDesc = describeEvent(latestMediaEv);
          peepholeHeadline = evDesc.title;
          peepholeStamp = "最近事件：" + formatDateTime(latestMediaEv.event_created_at || latestMediaEv.platform_received_at);
        }
        mediaGalleryHtml =
          '<div class="lk-peephole-frame">' +
            '<span class="lk-peephole-icon">' + svg("peephole", 22) + "</span>" +
            '<strong class="lk-peephole-headline">' + esc(peepholeHeadline) + "</strong>" +
            '<span class="lk-peephole-stamp">' + esc(peepholeStamp) + "</span>" +
          "</div>";
      }

      // Section 3: Doorbell & authorization status card
      var bellInfo = isRecentDoorbell(dev, state.events, st.alerts);
      var hasActiveCall = isActiveCallUsable(state.activeCall);

      // Section 4: 6-Entry Quick Grid
      var quickItems = [
        { id: "unlock-records", icon: "records", label: "开锁记录" },
        { id: "doorbell-records", icon: "bell", label: "门铃记录" },
        { id: "snapshots", icon: "camera", label: "访客抓拍" },
        { id: "members", icon: "users", label: "家庭成员" },
        { id: "automations", icon: "scenes", label: "智能联动" },
        { id: "alerts", icon: "alert", label: "告警设置" },
      ];

      // Section 5: Recent 12 events
      var recent12 = state.events.slice(0, 12);

      return (
        '<div class="lk-root">' +
          activeCallBannerHtml +
          switcherHtml +

          /* Section 1: Lock Status Hero (No duplicate big device title; AppBar already displays it) */
          '<section class="lk-card lk-hero-card" aria-label="门锁状态">' +
            '<div class="lk-card-head">' +
              '<div class="lk-head-pills">' +
                '<span class="lk-pill ' + connMeta.cls + '"><i class="lk-pill-dot" aria-hidden="true"></i>' + esc(connMeta.label) + "</span>" +
                '<span class="lk-pill ' + (wsConnected ? "is-brand" : "") + '">' + (wsConnected ? "实时监听中" : "通道重连中") + "</span>" +
                wifiRssiPill +
              "</div>" +
              '<button type="button" class="lk-more-btn" data-lk-act="open-more" aria-label="更多设置">' +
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

            '<div class="lk-meta-grid">' +
              '<div class="lk-meta-cell">' +
                '<span class="lk-meta-label">门磁状态</span>' +
                '<strong class="lk-meta-val">' + esc(doorLabel) + "</strong>" +
              "</div>" +
              '<div class="' + battCellCls + '">' +
                '<span class="lk-meta-label">门锁电量</span>' +
                '<strong class="lk-meta-val">' + esc(battLabel) + "</strong>" +
              "</div>" +
              '<div class="lk-meta-cell">' +
                '<span class="lk-meta-label">上次同步</span>' +
                '<strong class="lk-meta-val">' + esc(syncStamp) + "</strong>" +
              "</div>" +
            "</div>" +
          "</section>" +

          /* Section 2: Visual Peephole & Visitor Snapshots Gallery (LOCK-P4) */
          '<section class="lk-card lk-peephole-card" aria-label="访客抓拍与猫眼">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">访客抓拍与猫眼</h3>' +
              '<div class="lk-card-head-actions">' +
                (state.media.length > 0
                  ? '<button type="button" class="lk-text-btn" data-lk-quick="snapshots">全部 (' + state.media.length + ")</button>"
                  : '<span class="lk-pill">事件抓拍</span>') +
              "</div>" +
            "</div>" +
            mediaGalleryHtml +
            '<div class="lk-native-tip">' +
              svg("phone", 15) +
              "<span>仅展示事件抓拍与猫眼关键帧（标注真实拍摄时间）；在优智云家 App 中查看实时视频/语音对讲。</span>" +
            "</div>" +
          "</section>" +

          /* Section 3: Doorbell & Remote Unlock Authorization Status Card */
          '<section class="lk-card lk-call-card" aria-label="门铃与授权状态">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">门铃与远程授权</h3>' +
              '<span class="lk-pill ' + ((hasActiveCall || bellInfo.active) ? "is-security" : "") + '">' + (hasActiveCall ? "访客呼叫中" : (bellInfo.active ? "近期有呼叫" : "待机中")) + "</span>" +
            "</div>" +
            '<div class="lk-call-body' + ((hasActiveCall || bellInfo.active) ? " is-ringing" : "") + '">' +
              '<span class="lk-call-icon">' + svg("bell", 18) + "</span>" +
              '<div class="lk-call-copy">' +
                "<strong>" + (hasActiveCall
                  ? "门口有访客正在按门铃，可打开呼叫卡片查看抓拍"
                  : (bellInfo.active
                    ? ("近期收到访客门铃呼叫" + (bellInfo.at ? "（" + esc(formatShortClock(bellInfo.at)) + "）" : ""))
                    : "当前暂无访客呼叫 · 访客按门铃后可授权开锁")) + "</strong>" +
                "<small>为保障入户安全，首页不提供一键开锁，远程授权仅在访客按门铃且通过二次校验后开放。</small>" +
              "</div>" +
            "</div>" +
            (hasActiveCall
              ? '<button type="button" class="lk-btn-primary" data-lk-act="open-active-call">查看访客呼叫</button>'
              : '<span class="lk-readonly-banner">' + esc(
                  state.policy
                    ? (state.policy.effectiveAllowed
                        ? "门铃授权开锁已就绪（需二次验证）"
                        : (state.policy.masterEnabled && state.policy.hwVerified
                            ? "门铃授权开锁已就绪 · 当前账号未获授权"
                            : "当前为状态监控模式（可在 PC 后台开启门铃远程开锁）"))
                    : modeInfo.summary
                ) + "</span>") +
          "</section>" +

          /* Section 4: 6-Entry Quick Grid */
          '<section class="lk-card" aria-label="常用功能">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">常用功能</h3>' +
            "</div>" +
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

          /* Section 5: Recent Events Timeline (Latest 12) */
          '<section class="lk-card" aria-label="最近动态">' +
            '<div class="lk-card-head">' +
              '<h3 class="lk-card-title">最近动态</h3>' +
              '<button type="button" class="lk-text-btn" data-lk-quick="unlock-records">全部记录</button>' +
            "</div>" +
            (recent12.length
              ? '<div class="lk-timeline">' + recent12.map(renderEventRowHtml).join("") + "</div>"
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
          ? ev.target.closest("[data-lk-act],[data-lk-quick],[data-lk-select-dev],[data-lk-media-idx]")
          : null;
        if (!target || !target.dataset) return;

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
          else if (act === "open-active-call") {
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
          else if (q === "automations") onNavigate("scenes");
          else if (q === "alerts") openAlertSettingsSheet();
        }
      });
    }

    return {
      load: load,
      syncNow: syncNow,
      render: render,
      onLeave: closeLightbox,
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
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
