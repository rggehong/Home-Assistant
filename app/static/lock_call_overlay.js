/* ==========================================================================
   SmartHome Platform — Shared Global Visitor Doorbell Call Overlay (LOCK-P4)
   Usable on BOTH H5/PWA (useOwnSse: true) and PC Admin (useOwnSse: false).
   Mounted on document.body > #smarthomeCallPortal (--z-portal-call: 2147483150).
   Zero inline event handlers (strict CSP), XSS-escaped via SmartHomeUI.escHtml.
   ========================================================================== */
(function (global) {
  "use strict";

  var PORTAL_ID = "smarthomeCallPortal";
  var BACKSTACK_KEY = "lk:call-overlay";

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
    bell: '<path d="M6.5 15.5h11l-1.3-2.2V10a4.2 4.2 0 1 0-8.4 0v3.3l-1.3 2.2Z"/><path d="M10 18.5a2 2 0 0 0 4 0"/>',
    close: '<path d="M18 6L6 18"/><path d="M6 6l12 12"/>',
    peephole: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><circle cx="13.2" cy="10.8" r="0.8" fill="currentColor"/>',
    refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="8" r="0.8" fill="currentColor"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1"/>',
    lockOpen: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 7.6-1.6"/><circle cx="12" cy="15.5" r="1"/>',
    check: '<path d="M20 6L9 17l-5-5"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M11 18.5h2"/>',
  };

  function svg(name, size) {
    var sz = size || 18;
    return (
      '<svg class="ln-icon" width="' + sz + '" height="' + sz +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (ICONS[name] || ICONS.bell) +
      "</svg>"
    );
  }

  function formatHms(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    var pad = function (n) { return String(n).padStart(2, "0"); };
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  }

  function normalizeRotation(raw) {
    var n = Number(raw);
    if (n === 90 || n === 180 || n === 270) return n;
    return 0;
  }

  function snapshotSourceLabel(call) {
    if (!call) return "事件抓拍";
    if (typeof call.snapshot_source_label === "string" && call.snapshot_source_label.trim()) {
      return call.snapshot_source_label.trim();
    }
    var src = String(call.snapshot_source || call.media_source || call.source_type || "").toLowerCase();
    if (src.indexOf("keyframe") >= 0 || src.indexOf("video") >= 0 || src.indexOf("cat_eye") >= 0) {
      return "猫眼关键帧";
    }
    return "事件抓拍";
  }

  function resolutionText(status, handledBy) {
    var st = String(status || "").toLowerCase();
    var who = String(handledBy || "").trim();
    if (st === "unlocked_confirmed" || st === "unlocked") {
      return who ? ("已由 " + who + " 远程开锁") : "已完成远程开锁";
    }
    if (st === "dismissed") {
      return who ? ("已由 " + who + " 忽略此次呼叫") : "已忽略此次呼叫";
    }
    if (st === "handled_by_other") {
      return who ? ("已由 " + who + " 处理") : "已由其他家庭成员处理";
    }
    if (st === "expired" || st === "timeout") {
      return "呼叫已过期";
    }
    return who ? ("已由 " + who + " 处理") : "呼叫已结束";
  }

  function normalizeCall(raw) {
    if (!raw || typeof raw !== "object") return null;
    var obj = raw.call && typeof raw.call === "object" ? raw.call : raw;
    if (raw.active === false && !obj.call_id && !obj.id) return null;
    var callId = String(obj.call_id || obj.id || "").trim();
    if (!callId) return null;

    var expiresAtMs = null;
    if (obj.expires_at) {
      var parsed = Date.parse(obj.expires_at);
      if (Number.isFinite(parsed)) expiresAtMs = parsed;
    }
    if (expiresAtMs === null && Number.isFinite(Number(obj.remaining_seconds))) {
      expiresAtMs = Date.now() + Math.max(0, Number(obj.remaining_seconds)) * 1000;
    }
    if (expiresAtMs === null && Number.isFinite(Number(obj.ttl_seconds))) {
      var startMs = obj.started_at ? Date.parse(obj.started_at) : Date.now();
      expiresAtMs = (Number.isFinite(startMs) ? startMs : Date.now()) + Number(obj.ttl_seconds) * 1000;
    }
    if (expiresAtMs === null) {
      expiresAtMs = Date.now() + 60000;
    }

    var snapUrl = String(obj.snapshot_url || obj.image_url || "").trim();
    return {
      call_id: callId,
      device_id: String(obj.device_id || "").trim(),
      device_name: String(obj.device_name || obj.lock_name || "入户门智能门锁").trim() || "入户门智能门锁",
      status: String(obj.status || "ringing").toLowerCase(),
      started_at: obj.started_at || obj.created_at || null,
      expires_at: obj.expires_at || new Date(expiresAtMs).toISOString(),
      expires_at_ms: expiresAtMs,
      has_snapshot: Boolean(obj.has_snapshot || snapUrl),
      snapshot_url: snapUrl,
      snapshot_captured_at: obj.snapshot_captured_at || obj.captured_at || obj.started_at || null,
      snapshot_source: obj.snapshot_source || obj.media_source || obj.source_type || "",
      snapshot_source_label: obj.snapshot_source_label || "",
      rotation: normalizeRotation(obj.rotation != null ? obj.rotation : obj.rotation_deg),
      remote_unlock_allowed: obj.remote_unlock_allowed === true,
      remote_unlock_reason: String(obj.remote_unlock_reason || "请在优智云家 App 中接听并远程开锁").trim(),
      handled_by: String(obj.handled_by || obj.resolved_by || "").trim(),
      resolution: String(obj.resolution || "").toLowerCase(),
      _imgBust: obj._imgBust || 0,
    };
  }

  function remainingSeconds(call) {
    if (!call || !Number.isFinite(call.expires_at_ms)) return 0;
    return Math.max(0, Math.ceil((call.expires_at_ms - Date.now()) / 1000));
  }

  var state = {
    initialized: false,
    surface: "h5",
    useOwnSse: false,
    onOpenLockPage: null,
    onRequestUnlock: null,
    customApi: null,
    customHeaders: null,
    customToast: null,

    portalEl: null,
    activeCall: null,
    resolvedNotice: null, // { text, tone }
    dismissedCallIds: new Set(),
    minimizedCallIds: new Set(),
    busyDismiss: false,
    busyRefreshSnap: false,

    countdownTimer: null,
    autoCloseTimer: null,

    // Own SSE transport (when useOwnSse === true on H5)
    sseSource: null,
    sseStreamId: null,
    sseCursor: 0,
    sseAttempt: 0,
    sseReconnectTimer: null,

    boundVisHandler: null,
    boundOnlineHandler: null,
    boundKeyHandler: null,
  };

  function hasDom() {
    return typeof document !== "undefined" && document && document.body && typeof document.createElement === "function";
  }

  function notifyToast(msg) {
    if (typeof state.customToast === "function") {
      try {
        state.customToast(msg);
        return;
      } catch (_) {}
    }
    if (hasDom()) {
      var toastEl = document.getElementById("toast");
      if (toastEl) {
        toastEl.textContent = String(msg || "");
        toastEl.classList.add("show");
        setTimeout(function () { toastEl.classList.remove("show"); }, 2400);
      }
    }
  }

  async function requestJson(url, opts) {
    var o = opts || {};
    var method = (o.method || "GET").toUpperCase();
    var isWrite = method !== "GET" && method !== "HEAD";
    var hdrs = {};
    if (typeof state.customHeaders === "function") {
      try {
        Object.assign(hdrs, state.customHeaders(isWrite) || {});
      } catch (_) {}
    }
    hdrs["X-Requested-With"] = "XMLHttpRequest";
    hdrs["X-Control-Surface"] = state.surface === "admin" ? "desktop" : "mobile";
    if (isWrite && !hdrs["Content-Type"]) {
      hdrs["Content-Type"] = "application/json";
    }

    if (typeof state.customApi === "function") {
      return await state.customApi(url, {
        method: method,
        headers: hdrs,
        body: o.body != null ? JSON.stringify(o.body) : undefined,
      });
    }

    var fetchOpts = {
      method: method,
      credentials: "same-origin",
      cache: "no-store",
      headers: hdrs,
    };
    if (o.body != null) fetchOpts.body = JSON.stringify(o.body);

    var resp = await fetch(url, fetchOpts);
    var data = resp.status === 204 ? {} : await resp.json().catch(function () { return null; });
    if (!resp.ok) {
      var err = new Error(errText(data, "请求失败 (" + resp.status + ")"));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function clearTimers() {
    if (state.countdownTimer) {
      clearInterval(state.countdownTimer);
      state.countdownTimer = null;
    }
    if (state.autoCloseTimer) {
      clearTimeout(state.autoCloseTimer);
      state.autoCloseTimer = null;
    }
  }

  function setBodyLock(locked) {
    if (!hasDom()) return;
    if (locked && state.surface !== "admin") {
      document.body.classList.add("lk-call-open");
    } else {
      document.body.classList.remove("lk-call-open");
    }
  }

  function syncBackStack(open) {
    var bs = global.SmartHomeUI && global.SmartHomeUI.backStack;
    if (!bs) return;
    if (open && state.surface === "h5") {
      bs.push(BACKSTACK_KEY, function () {
        if (state.activeCall) state.minimizedCallIds.add(state.activeCall.call_id);
        hideCall("back");
      });
    } else {
      bs.remove(BACKSTACK_KEY);
    }
  }

  function buildImgUrl(call) {
    if (!call || !call.snapshot_url) return "";
    if (!call._imgBust) return call.snapshot_url;
    var sep = call.snapshot_url.indexOf("?") >= 0 ? "&" : "?";
    return call.snapshot_url + sep + "_t=" + call._imgBust;
  }

  function renderPortal() {
    if (!hasDom() || !state.portalEl || !state.activeCall) return;
    var call = state.activeCall;
    var resolved = Boolean(state.resolvedNotice);
    var rem = resolved ? 0 : remainingSeconds(call);
    var urgent = !resolved && rem > 0 && rem <= 15;

    var emblemCls = "lk-call-ring-emblem" + (resolved ? " is-resolved" : (urgent ? " is-urgent" : ""));
    var timerCls = "lk-call-timer" + (resolved ? " is-ended" : (urgent ? " is-urgent" : ""));
    var timerLabel = resolved ? "已结束" : ("剩余 " + rem + "s");

    var rotCls = call.rotation ? (" is-rot-" + call.rotation) : "";
    var snapTime = formatHms(call.snapshot_captured_at);
    var srcLabel = snapshotSourceLabel(call);
    var snapBadgeText = snapTime ? (srcLabel + " · 抓拍于 " + snapTime) : srcLabel;

    var stageHtml = "";
    if (call.has_snapshot && call.snapshot_url) {
      stageHtml =
        '<div class="lk-call-stage has-image">' +
          '<img class="' + rotCls.trim() + '" src="' + esc(buildImgUrl(call)) + '" alt="门锁访客抓拍">' +
          '<div class="lk-call-snap-badges">' +
            '<span class="lk-call-snap-tag">' + esc(snapBadgeText) + "</span>" +
          "</div>" +
          (!resolved
            ? '<button type="button" class="lk-call-refresh-fab" data-lk-call-act="refresh-snapshot"' +
                (state.busyRefreshSnap ? " disabled" : "") + ">" +
                svg("refresh", 14) + "<span>" + (state.busyRefreshSnap ? "刷新中…" : "刷新抓拍") + "</span>" +
              "</button>"
            : "") +
        "</div>";
    } else {
      stageHtml =
        '<div class="lk-call-stage">' +
          '<div class="lk-call-placeholder">' +
            '<span class="lk-call-placeholder-ico">' + svg("peephole", 24) + "</span>" +
            "<p>正在获取猫眼抓拍（如需实时视频/对讲请打开优智云家 App）</p>" +
            (!resolved
              ? '<button type="button" class="lk-call-refresh-btn" data-lk-call-act="refresh-snapshot"' +
                  (state.busyRefreshSnap ? " disabled" : "") + ">" +
                  svg("refresh", 14) + "<span>" + (state.busyRefreshSnap ? "正在获取…" : "刷新抓拍") + "</span>" +
                "</button>"
              : "") +
          "</div>" +
        "</div>";
    }

    var bannerHtml = resolved
      ? '<div class="lk-call-status-banner ' + esc(state.resolvedNotice.tone || "is-ended") + '" role="status">' +
          svg("check", 16) + "<span>" + esc(state.resolvedNotice.text) + "</span>" +
        "</div>"
      : "";

    var primarySlotHtml = "";
    if (call.remote_unlock_allowed && !resolved) {
      primarySlotHtml =
        '<button type="button" class="lk-call-btn-unlock" data-action="unlock" data-lk-call-act="unlock">' +
          svg("lockOpen", 18) + "<span>授权远程开锁</span>" +
        "</button>";
    } else {
      primarySlotHtml =
        '<div class="lk-call-unlock-info" role="note">' +
          svg("lock", 17) + "<span>" + esc(call.remote_unlock_reason || "请在优智云家 App 中接听并远程开锁") + "</span>" +
        "</div>";
    }

    state.portalEl.innerHTML =
      '<div class="lk-call-dialog" role="dialog" aria-modal="true" aria-label="门口访客呼叫">' +
        '<header class="lk-call-head">' +
          '<div class="lk-call-head-main">' +
            '<span class="' + emblemCls + '">' + svg("bell", 21) + "</span>" +
            '<div class="lk-call-head-copy">' +
              '<h2 class="lk-call-head-title">门口访客呼叫</h2>' +
              '<span class="lk-call-head-sub">' + esc(call.device_name) + "</span>" +
            "</div>" +
          "</div>" +
          '<div class="lk-call-head-right">' +
            '<span class="' + timerCls + '" data-lk-call-timer="1">' + esc(timerLabel) + "</span>" +
            '<button type="button" class="lk-call-close" data-lk-call-act="minimize" aria-label="暂时收起">' +
              svg("close", 18) +
            "</button>" +
          "</div>" +
        "</header>" +

        '<div class="lk-call-body">' +
          bannerHtml +
          stageHtml +
          '<div class="lk-call-handoff">' +
            svg("phone", 16) +
            "<span>本页仅展示抓拍静态画面；如需实时视频或双向语音对讲，请前往「优智云家」App 接听。</span>" +
          "</div>" +
        "</div>" +

        '<footer class="lk-call-footer">' +
          primarySlotHtml +
          '<div class="lk-call-secondary-row">' +
            '<button type="button" class="lk-call-btn-sec" data-lk-call-act="open-detail"' + (resolved ? " disabled" : "") + ">查看详情</button>" +
            '<button type="button" class="lk-call-btn-sec is-muted" data-lk-call-act="dismiss"' +
              (resolved || state.busyDismiss ? " disabled" : "") + ">" +
              (state.busyDismiss ? "处理中…" : "忽略此次呼叫") +
            "</button>" +
          "</div>" +
        "</footer>" +
      "</div>";
  }

  function updateCountdownTick() {
    if (!state.activeCall || state.resolvedNotice) return;
    var rem = remainingSeconds(state.activeCall);
    if (rem <= 0) {
      transitionToResolved("expired", "", true);
      return;
    }
    if (state.portalEl) {
      var timerEl = state.portalEl.querySelector("[data-lk-call-timer]");
      if (timerEl) {
        timerEl.textContent = "剩余 " + rem + "s";
        if (rem <= 15) timerEl.classList.add("is-urgent");
      }
      var emblemEl = state.portalEl.querySelector(".lk-call-ring-emblem");
      if (emblemEl && rem <= 15) {
        emblemEl.classList.add("is-urgent");
      }
    }
  }

  function transitionToResolved(status, handledBy, showExpiredToast) {
    if (!state.activeCall) return;
    clearTimers();
    var text = resolutionText(status, handledBy);
    var tone = (status === "unlocked_confirmed" || status === "unlocked") ? "is-success" : "is-ended";
    state.resolvedNotice = { text: text, tone: tone };
    state.dismissedCallIds.add(state.activeCall.call_id);
    renderPortal();
    if (showExpiredToast) {
      notifyToast("呼叫已过期");
    }
    state.autoCloseTimer = setTimeout(function () {
      hideCall(status || "resolved");
    }, 1500);
  }

  function ensurePortal() {
    if (!hasDom()) return null;
    if (state.portalEl && state.portalEl.parentNode === document.body) {
      return state.portalEl;
    }
    var existing = document.getElementById(PORTAL_ID);
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var portal = document.createElement("div");
    portal.id = PORTAL_ID;
    portal.className = "lk-call-portal" + (state.surface === "admin" ? " is-admin" : "");
    portal.addEventListener("click", handlePortalClick);
    document.body.appendChild(portal);
    state.portalEl = portal;
    return portal;
  }

  async function handlePortalClick(ev) {
    if (!state.portalEl) return;
    if (ev.target === state.portalEl) {
      if (state.activeCall) state.minimizedCallIds.add(state.activeCall.call_id);
      hideCall("backdrop");
      return;
    }
    var btn = ev.target && typeof ev.target.closest === "function"
      ? ev.target.closest("[data-lk-call-act]")
      : null;
    if (!btn || btn.disabled) return;
    var act = btn.dataset.lkCallAct;
    var call = state.activeCall;

    if (act === "minimize") {
      if (call) state.minimizedCallIds.add(call.call_id);
      hideCall("minimize");
      return;
    }

    if (act === "open-detail") {
      var cb = state.onOpenLockPage;
      if (call) state.minimizedCallIds.add(call.call_id);
      hideCall("open-detail");
      if (typeof cb === "function") {
        try {
          cb(call);
        } catch (_) {}
      }
      return;
    }

    if (act === "unlock") {
      if (call && call.remote_unlock_allowed && typeof state.onRequestUnlock === "function") {
        try {
          state.onRequestUnlock(call);
        } catch (_) {}
      }
      return;
    }

    if (act === "refresh-snapshot") {
      if (!call || state.busyRefreshSnap) return;
      state.busyRefreshSnap = true;
      renderPortal();
      try {
        await refreshActiveCall({ forceShow: true, bustImage: true });
      } finally {
        state.busyRefreshSnap = false;
        if (state.activeCall && state.portalEl) renderPortal();
      }
      return;
    }

    if (act === "dismiss") {
      if (!call || state.busyDismiss) return;
      state.busyDismiss = true;
      renderPortal();
      try {
        await requestJson("/api/lock/calls/" + encodeURIComponent(call.call_id) + "/dismiss", {
          method: "POST",
          body: {},
        });
        transitionToResolved("dismissed", "", false);
      } catch (err) {
        notifyToast(errText(err, "忽略呼叫失败，请稍后重试"));
        state.busyDismiss = false;
        if (state.activeCall && state.portalEl) renderPortal();
      }
    }
  }

  function showCall(callObj, opts) {
    var o = opts || {};
    var normalized = normalizeCall(callObj);
    if (!normalized) return false;
    if (normalized.status !== "ringing") {
      if (state.activeCall && state.activeCall.call_id === normalized.call_id) {
        transitionToResolved(normalized.resolution || normalized.status, normalized.handled_by, false);
      }
      return false;
    }
    if (remainingSeconds(normalized) <= 0) {
      if (state.activeCall && state.activeCall.call_id === normalized.call_id) {
        transitionToResolved("expired", "", true);
      }
      return false;
    }
    if (!o.forceShow && state.dismissedCallIds.has(normalized.call_id)) {
      return false;
    }
    if (!o.forceShow && state.minimizedCallIds.has(normalized.call_id)) {
      return false;
    }
    if (o.forceShow) {
      state.minimizedCallIds.delete(normalized.call_id);
    }
    if (o.bustImage) {
      normalized._imgBust = Date.now();
    } else if (state.activeCall && state.activeCall.call_id === normalized.call_id && state.activeCall._imgBust) {
      normalized._imgBust = state.activeCall._imgBust;
    }

    var isNewOpen = !state.portalEl;
    state.activeCall = normalized;
    state.resolvedNotice = null;
    state.busyDismiss = false;

    clearTimers();
    var portal = ensurePortal();
    if (!portal) return false;

    renderPortal();
    setBodyLock(true);
    if (isNewOpen) {
      syncBackStack(true);
      if (typeof global.requestAnimationFrame === "function") {
        global.requestAnimationFrame(function () {
          if (state.portalEl === portal) portal.classList.add("is-open");
        });
      } else {
        portal.classList.add("is-open");
      }
    } else {
      portal.classList.add("is-open");
    }

    state.countdownTimer = setInterval(updateCountdownTick, 1000);
    return true;
  }

  function hideCall() {
    clearTimers();
    setBodyLock(false);
    syncBackStack(false);
    var portal = state.portalEl;
    state.portalEl = null;
    state.activeCall = null;
    state.resolvedNotice = null;
    state.busyDismiss = false;
    state.busyRefreshSnap = false;
    if (portal) {
      portal.classList.remove("is-open");
      portal.removeEventListener("click", handlePortalClick);
      var removeNode = function () {
        if (portal.parentNode) portal.parentNode.removeChild(portal);
      };
      var reduced = typeof global.matchMedia === "function" && global.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (reduced) removeNode();
      else setTimeout(removeNode, 200);
    }
  }

  async function refreshActiveCall(opts) {
    var o = opts || {};
    try {
      var res = await requestJson("/api/lock/calls/active", { method: "GET" });
      if (!res || typeof res !== "object") return null;

      var candidate = null;
      if (res.active === false) {
        candidate = null;
      } else if (res.call && typeof res.call === "object") {
        candidate = res.call;
      } else if (Array.isArray(res.calls) && res.calls.length > 0) {
        candidate = res.calls[0];
      } else if (res.call_id || res.id) {
        candidate = res;
      }

      if (candidate) {
        var norm = normalizeCall(candidate);
        if (norm && norm.status === "ringing" && remainingSeconds(norm) > 0) {
          showCall(norm, o);
          return norm;
        }
        if (norm && state.activeCall && state.activeCall.call_id === norm.call_id) {
          transitionToResolved(norm.resolution || norm.status, norm.handled_by, false);
        }
        return norm;
      }

      if (state.activeCall && !state.resolvedNotice) {
        transitionToResolved("resolved", "", false);
      }
      return null;
    } catch (err) {
      // Silently ignore 401/403/404 (unauthenticated, no lock.view permission, or not configured)
      return null;
    }
  }

  function processSingleEvent(ev) {
    if (!ev || typeof ev !== "object") return;
    var etype = String(ev.event_type || ev.type || "").toLowerCase();
    var payload = ev.payload && typeof ev.payload === "object" ? ev.payload : {};

    if (etype === "lock.doorbell_ring") {
      if (payload.call_id) {
        state.minimizedCallIds.delete(String(payload.call_id));
      }
      refreshActiveCall({ forceShow: true });
      return;
    }

    if (etype === "lock.call_resolved" || etype === "lock.call_expired") {
      var callId = String(payload.call_id || ev.resource_id || "").trim();
      var resolution = String(payload.resolution || payload.status || (etype === "lock.call_expired" ? "expired" : "resolved")).toLowerCase();
      var handledBy = String(payload.handled_by || payload.resolved_by || "").trim();
      if (callId) state.dismissedCallIds.add(callId);
      if (state.activeCall && (!callId || state.activeCall.call_id === callId)) {
        transitionToResolved(resolution, handledBy, resolution === "expired");
      }
      return;
    }

    if (etype === "lock.media_ready" || etype === "lock.snapshot_ready") {
      if (state.activeCall && !state.resolvedNotice) {
        refreshActiveCall({ forceShow: false, bustImage: true });
      }
    }
  }

  function handleRealtimeEvent(evOrFrame) {
    if (!evOrFrame) return;
    if (Array.isArray(evOrFrame)) {
      for (var i = 0; i < evOrFrame.length; i++) processSingleEvent(evOrFrame[i]);
      return;
    }
    if (Array.isArray(evOrFrame.events)) {
      for (var j = 0; j < evOrFrame.events.length; j++) processSingleEvent(evOrFrame.events[j]);
      return;
    }
    processSingleEvent(evOrFrame);
  }

  // --- Lightweight Single SSE Connection for H5 (useOwnSse: true) ---
  function closeSse() {
    if (state.sseReconnectTimer) {
      clearTimeout(state.sseReconnectTimer);
      state.sseReconnectTimer = null;
    }
    if (state.sseSource) {
      try {
        state.sseSource.close();
      } catch (_) {}
      state.sseSource = null;
    }
  }

  function scheduleSseReconnect() {
    if (!state.initialized || !state.useOwnSse) return;
    if (hasDom() && document.hidden) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return;
    if (state.sseReconnectTimer) return;
    var delay = Math.min(30000, 1000 * Math.pow(2, Math.min(5, state.sseAttempt++))) + Math.round(Math.random() * 400);
    state.sseReconnectTimer = setTimeout(function () {
      state.sseReconnectTimer = null;
      connectSse();
    }, delay);
  }

  function connectSse() {
    if (!state.initialized || !state.useOwnSse || state.sseSource) return;
    if (typeof global.EventSource !== "function") return;
    if (hasDom() && document.hidden) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return;

    var url = "/api/realtime/events";
    if (state.sseStreamId && state.sseCursor > 0) {
      url += "?after=" + encodeURIComponent(state.sseStreamId + ":" + state.sseCursor);
    }

    var es;
    try {
      es = new global.EventSource(url);
    } catch (_) {
      scheduleSseReconnect();
      return;
    }
    state.sseSource = es;

    es.onopen = function () {
      if (state.sseSource !== es) return;
      state.sseAttempt = 0;
    };

    es.onerror = function () {
      if (state.sseSource !== es) return;
      closeSse();
      scheduleSseReconnect();
    };

    es.onmessage = function (e) {
      if (state.sseSource !== es) return;
      var data;
      try {
        data = JSON.parse(e.data);
      } catch (_) {
        return;
      }
      if (!data || typeof data !== "object") return;
      if (data.type === "auth.changed") {
        closeSse();
        hideCall("auth");
        return;
      }
      state.sseAttempt = 0;
      if (data.stream_id) state.sseStreamId = String(data.stream_id);
      if (Number.isSafeInteger(data.revision)) state.sseCursor = data.revision;
      if (Array.isArray(data.events) && data.events.length) {
        handleRealtimeEvent(data.events);
      }
    };
  }

  function init(opts) {
    var o = opts || {};
    if (state.initialized) {
      destroy();
    }
    state.initialized = true;
    state.surface = o.surface === "admin" ? "admin" : "h5";
    state.useOwnSse = Boolean(o.useOwnSse);
    state.onOpenLockPage = typeof o.onOpenLockPage === "function" ? o.onOpenLockPage : null;
    state.onRequestUnlock = typeof o.onRequestUnlock === "function" ? o.onRequestUnlock : null;
    state.customApi = typeof o.api === "function" ? o.api : null;
    state.customHeaders = typeof o.headers === "function" ? o.headers : null;
    state.customToast = typeof o.showToast === "function" ? o.showToast : null;

    if (hasDom()) {
      state.boundVisHandler = function () {
        if (document.hidden) {
          if (state.useOwnSse) closeSse();
        } else {
          if (state.useOwnSse) connectSse();
          refreshActiveCall();
        }
      };
      document.addEventListener("visibilitychange", state.boundVisHandler);

      state.boundOnlineHandler = function () {
        if (state.useOwnSse) connectSse();
        refreshActiveCall();
      };
      global.addEventListener("online", state.boundOnlineHandler);

      state.boundKeyHandler = function (ev) {
        if (ev.key === "Escape" && state.portalEl && state.activeCall) {
          ev.preventDefault();
          state.minimizedCallIds.add(state.activeCall.call_id);
          hideCall("escape");
        }
      };
      document.addEventListener("keydown", state.boundKeyHandler);
    }

    if (state.useOwnSse) {
      connectSse();
    }
    refreshActiveCall();
    return LockCallOverlay;
  }

  function destroy() {
    state.initialized = false;
    closeSse();
    hideCall("destroy");
    if (hasDom()) {
      if (state.boundVisHandler) {
        document.removeEventListener("visibilitychange", state.boundVisHandler);
        state.boundVisHandler = null;
      }
      if (state.boundKeyHandler) {
        document.removeEventListener("keydown", state.boundKeyHandler);
        state.boundKeyHandler = null;
      }
    }
    if (typeof global.removeEventListener === "function" && state.boundOnlineHandler) {
      global.removeEventListener("online", state.boundOnlineHandler);
      state.boundOnlineHandler = null;
    }
    state.dismissedCallIds.clear();
    state.minimizedCallIds.clear();
    state.sseStreamId = null;
    state.sseCursor = 0;
    state.sseAttempt = 0;
  }

  var LockCallOverlay = {
    init: init,
    showCall: showCall,
    hideCall: hideCall,
    refreshActiveCall: refreshActiveCall,
    handleRealtimeEvent: handleRealtimeEvent,
    getActiveCall: function () { return state.activeCall; },
    destroy: destroy,
  };

  global.LockCallOverlay = LockCallOverlay;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { LockCallOverlay: LockCallOverlay, normalizeCall: normalizeCall, resolutionText: resolutionText };
  }
})(typeof window !== "undefined" ? window : globalThis);
