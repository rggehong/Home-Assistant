/* ==========================================================================
   SmartHome Platform — Shared Global Visitor Doorbell Call Overlay +
   LOCK-P5 2-Second Hold-to-Unlock + Step-Up WebAuthn / Password Confirm Modal
   Usable on BOTH H5/PWA (useOwnSse: true) and PC Admin (useOwnSse: false).
   Exports: window.LockCallOverlay & window.LockWebAuthnHelper.
   Zero inline event handlers (strict CSP), XSS-escaped via SmartHomeUI.escHtml.
   ========================================================================== */
(function (global) {
  "use strict";

  var PORTAL_ID = "smarthomeCallPortal";
  var UNLOCK_MODAL_ID = "lkUnlockConfirmModal";
  var BACKSTACK_CALL_KEY = "lk:call-overlay";
  var BACKSTACK_UNLOCK_KEY = "lk:unlock-confirm";
  var HOLD_DURATION_MS = 2000;
  var ACCEPTED_POLL_MS = 2000;
  var ACCEPTED_MAX_MS = 16000;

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

  // ==========================================================================
  // Shared WebAuthn Base64URL & Credential Helper (window.LockWebAuthnHelper)
  // Reused by lock_call_overlay.js, lock_center.js, and admin/locks.js.
  // ==========================================================================
  function toBuf(b64u) {
    if (b64u instanceof ArrayBuffer) return new Uint8Array(b64u);
    if (ArrayBuffer.isView(b64u)) return new Uint8Array(b64u.buffer, b64u.byteOffset, b64u.byteLength);
    var s = String(b64u || "").replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4 !== 0) s += "=";
    var bin = typeof atob === "function"
      ? atob(s)
      : Buffer.from(s, "base64").toString("binary");
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) {
      out[i] = bin.charCodeAt(i);
    }
    return out;
  }

  function toB64u(buf) {
    if (!buf) return "";
    var bytes = buf instanceof Uint8Array
      ? buf
      : (ArrayBuffer.isView(buf)
          ? new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength)
          : new Uint8Array(buf));
    var bin = "";
    for (var i = 0; i < bytes.length; i++) {
      bin += String.fromCharCode(bytes[i]);
    }
    var b64 = typeof btoa === "function"
      ? btoa(bin)
      : Buffer.from(bytes).toString("base64");
    return b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function isWebAuthnSupported() {
    return Boolean(
      typeof global !== "undefined" &&
      global.PublicKeyCredential &&
      global.isSecureContext !== false &&
      typeof navigator !== "undefined" &&
      navigator &&
      navigator.credentials &&
      typeof navigator.credentials.get === "function" &&
      typeof navigator.credentials.create === "function"
    );
  }

  async function webauthnJsonPost(url, body, opts) {
    var o = opts || {};
    var hdrs = {
      "Content-Type": "application/json",
      "X-Requested-With": "XMLHttpRequest",
      "X-Control-Surface": o.surface === "admin" ? "desktop" : "mobile",
    };
    if (typeof o.headers === "function") {
      try { Object.assign(hdrs, o.headers(true) || {}); } catch (_) {}
    } else if (o.headers && typeof o.headers === "object") {
      Object.assign(hdrs, o.headers);
    }
    if (typeof o.api === "function") {
      return await o.api(url, { method: "POST", headers: hdrs, body: JSON.stringify(body || {}) });
    }
    var resp = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: hdrs,
      body: JSON.stringify(body || {}),
    });
    var data = resp.status === 204 ? {} : await resp.json().catch(function () { return null; });
    if (!resp.ok) {
      var err = new Error(errText(data, "请求失败 (" + resp.status + ")"));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function prepareCreationOptions(raw) {
    var pk = raw && raw.publicKey ? raw.publicKey : (raw && raw.options ? raw.options : raw);
    var cloned = Object.assign({}, pk);
    cloned.challenge = toBuf(pk.challenge);
    if (pk.user && typeof pk.user === "object") {
      cloned.user = Object.assign({}, pk.user, { id: toBuf(pk.user.id) });
    }
    if (Array.isArray(pk.excludeCredentials)) {
      cloned.excludeCredentials = pk.excludeCredentials.map(function (c) {
        return Object.assign({}, c, { id: toBuf(c.id) });
      });
    }
    return cloned;
  }

  function prepareRequestOptions(raw) {
    var pk = raw && raw.publicKey ? raw.publicKey : (raw && raw.options ? raw.options : raw);
    var cloned = Object.assign({}, pk);
    cloned.challenge = toBuf(pk.challenge);
    if (Array.isArray(pk.allowCredentials)) {
      cloned.allowCredentials = pk.allowCredentials.map(function (c) {
        return Object.assign({}, c, { id: toBuf(c.id) });
      });
    }
    return cloned;
  }

  async function createPasskey(labelOrOptions, opts) {
    if (!isWebAuthnSupported()) {
      throw new Error("当前浏览器或非 HTTPS 环境不支持注册通行密钥 / Face ID");
    }
    if (labelOrOptions && typeof labelOrOptions === "object" && (labelOrOptions.challenge || labelOrOptions.publicKey || labelOrOptions.options)) {
      var pubKeyObj = prepareCreationOptions(labelOrOptions);
      var credDirect = await navigator.credentials.create({ publicKey: pubKeyObj });
      if (!credDirect) throw new Error("已取消通行密钥创建");
      var transportsDirect = credDirect.response && typeof credDirect.response.getTransports === "function"
        ? credDirect.response.getTransports()
        : [];
      return {
        id: credDirect.id,
        rawId: toB64u(credDirect.rawId),
        type: credDirect.type || "public-key",
        response: {
          clientDataJSON: toB64u(credDirect.response.clientDataJSON),
          attestationObject: toB64u(credDirect.response.attestationObject),
          transports: transportsDirect,
        },
      };
    }

    var label = String(labelOrOptions || "").trim() || "本机通行密钥";
    var beginRes = await webauthnJsonPost("/api/lock/webauthn/register/begin", { label: label }, opts);
    var challengeId = beginRes.challenge_id || beginRes.challengeId || "";
    var pubKey = prepareCreationOptions(beginRes.publicKey || beginRes.options || beginRes.public_key || beginRes);
    var cred = await navigator.credentials.create({ publicKey: pubKey });
    if (!cred) throw new Error("已取消 Face ID / 通行密钥注册");

    var transports = cred.response && typeof cred.response.getTransports === "function"
      ? cred.response.getTransports()
      : [];
    var credentialPayload = {
      id: cred.id,
      rawId: toB64u(cred.rawId),
      type: cred.type || "public-key",
      response: {
        clientDataJSON: toB64u(cred.response.clientDataJSON),
        attestationObject: toB64u(cred.response.attestationObject),
        transports: transports,
      },
    };
    return await webauthnJsonPost(
      "/api/lock/webauthn/register/complete",
      Object.assign({ challenge_id: challengeId, label: label, credential: credentialPayload }, credentialPayload),
      opts
    );
  }

  async function assertPasskey(publicKeyOpts) {
    if (!isWebAuthnSupported()) {
      throw new Error("当前浏览器或非 HTTPS 环境不支持 Face ID / 通行密钥验证");
    }
    var pubKey = prepareRequestOptions(publicKeyOpts);
    var assertion = await navigator.credentials.get({ publicKey: pubKey });
    if (!assertion) throw new Error("已取消身份验证");
    return {
      id: assertion.id,
      rawId: toB64u(assertion.rawId),
      type: assertion.type || "public-key",
      response: {
        clientDataJSON: toB64u(assertion.response.clientDataJSON),
        authenticatorData: toB64u(assertion.response.authenticatorData),
        signature: toB64u(assertion.response.signature),
        userHandle: assertion.response.userHandle ? toB64u(assertion.response.userHandle) : null,
      },
    };
  }

  var LockWebAuthnHelper = {
    toBuf: toBuf,
    toB64u: toB64u,
    isSupported: isWebAuthnSupported,
    createPasskey: createPasskey,
    assertPasskey: assertPasskey,
  };
  global.LockWebAuthnHelper = LockWebAuthnHelper;

  // ==========================================================================
  // Icons & Formatting Helpers
  // ==========================================================================
  var ICONS = {
    bell: '<path d="M6.5 15.5h11l-1.3-2.2V10a4.2 4.2 0 1 0-8.4 0v3.3l-1.3 2.2Z"/><path d="M10 18.5a2 2 0 0 0 4 0"/>',
    close: '<path d="M18 6L6 18"/><path d="M6 6l12 12"/>',
    peephole: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><circle cx="13.2" cy="10.8" r="0.8" fill="currentColor"/>',
    refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1"/>',
    lockOpen: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 7.6-1.6"/><circle cx="12" cy="15.5" r="1"/>',
    check: '<path d="M20 6L9 17l-5-5"/>',
    phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M11 18.5h2"/>',
    warn: '<path d="M12 4L3.5 19h17L12 4Z"/><path d="M12 10v4"/><circle cx="12" cy="16.5" r="0.7" fill="currentColor"/>',
    faceId: '<path d="M7 4H5a1 1 0 0 0-1 1v2"/><path d="M17 4h2a1 1 0 0 1 1 1v2"/><path d="M7 20H5a1 1 0 0 1-1-1v-2"/><path d="M17 20h2a1 1 0 0 0 1-1v-2"/><path d="M9 9.5v1.5"/><path d="M15 9.5v1.5"/><path d="M12 9.5v3.5h-1"/><path d="M9.5 15.5a3.5 3.5 0 0 0 5 0"/>',
    shield: '<path d="M12 3l7 3v5c0 4.8-3 8.2-7 10-4-1.8-7-5.2-7-10V6l7-3Z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.8"/>',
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
      return who ? ("已由 " + who + " 远程开锁（门锁已确认开启）") : "门锁已确认开启";
    }
    if (st === "accepted") {
      return "云端已接收指令，正在等待门锁回执确认...";
    }
    if (st === "unconfirmed") {
      return "指令已发送，暂未收到门锁开锁回执，请核实门锁状态";
    }
    if (st === "failed") {
      return "远程开锁失败，建议在优智云家 App 中操作";
    }
    if (st === "dismissed") {
      return who ? ("已由 " + who + " 忽略此次呼叫") : "已忽略此次呼叫";
    }
    if (st === "handled_by_other") {
      return who ? ("已由 " + who + " 处理") : "已由其他家庭成员处理";
    }
    if (st === "expired" || st === "timeout") {
      return "访客呼叫已过期";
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
      var startMs = Date.parse(obj.triggered_at || obj.started_at || "");
      expiresAtMs = (Number.isFinite(startMs) ? startMs : Date.now()) + Number(obj.ttl_seconds) * 1000;
    }
    if (expiresAtMs === null) {
      expiresAtMs = Date.now() + 60000;
    }

    var snapUrl = String(obj.snapshot_url || obj.image_url || "").trim();
    var thumbUrl = String(obj.thumb_url || "").trim();
    var fetchStatus = String(obj.snapshot_fetch_status || obj.media_fetch_status || "").trim().toLowerCase();
    var rawState = String(obj.state || obj.status || "ringing").toLowerCase();
    var stepupMethods = Array.isArray(obj.stepup_methods)
      ? obj.stepup_methods.map(function (m) { return String(m).toLowerCase(); })
      : (Array.isArray(raw.stepup_methods) ? raw.stepup_methods.map(function (m) { return String(m).toLowerCase(); }) : ["password"]);

    var allowed = obj.remote_unlock_allowed === true || (obj.remote_unlock_allowed === undefined && raw.remote_unlock_allowed === true);
    var reason = String(obj.remote_unlock_reason || raw.remote_unlock_reason || "请在优智云家 App 中接听并远程开锁").trim();
    var requiresPin = obj.requires_vendor_pin === true || raw.requires_vendor_pin === true;
    var unlockNonce = String(obj.unlock_nonce || raw.unlock_nonce || "").trim();
    var snapReady = Boolean(snapUrl) && fetchStatus !== "pending" && fetchStatus !== "failed";

    return {
      call_id: callId,
      device_id: String(obj.device_id || "").trim(),
      device_name: String(obj.device_name || obj.lock_name || "入户门智能门锁").trim() || "入户门智能门锁",
      state: rawState,
      status: rawState,
      triggered_at: obj.triggered_at || obj.started_at || obj.created_at || null,
      started_at: obj.started_at || obj.triggered_at || obj.created_at || null,
      expires_at: obj.expires_at || new Date(expiresAtMs).toISOString(),
      expires_at_ms: expiresAtMs,
      has_snapshot: snapReady,
      snapshot_url: snapReady ? snapUrl : "",
      thumb_url: snapReady ? (thumbUrl || snapUrl) : "",
      snapshot_fetch_status: fetchStatus || (snapReady ? "ready" : "pending"),
      snapshot_captured_at: obj.snapshot_captured_at || obj.captured_at || obj.triggered_at || obj.started_at || null,
      snapshot_source: obj.snapshot_source || obj.media_source || obj.source_type || "",
      snapshot_source_label: obj.snapshot_source_label || "",
      rotation: normalizeRotation(obj.rotation != null ? obj.rotation : obj.rotation_deg),
      remote_unlock_allowed: allowed,
      remote_unlock_reason: reason,
      stepup_methods: stepupMethods,
      requires_vendor_pin: requiresPin,
      unlock_nonce: unlockNonce,
      handled_by: String(obj.handled_by || obj.resolved_by || "").trim(),
      resolution: String(obj.resolution || "").toLowerCase(),
      _imgBust: obj._imgBust || 0,
    };
  }

  function remainingSeconds(call) {
    if (!call || !Number.isFinite(call.expires_at_ms)) return 0;
    return Math.max(0, Math.ceil((call.expires_at_ms - Date.now()) / 1000));
  }

  // ==========================================================================
  // Overlay + Step-Up Unlock State
  // ==========================================================================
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

    // Hold-to-unlock 2s gesture state
    holdActive: false,
    holdStartMs: 0,
    holdRaf: null,
    holdPointerId: null,

    // Step-Up & Unlock Confirm Modal (#lkUnlockConfirmModal)
    // SECURITY: passwords, vendor_pin, and stepup_token are NEVER persisted to storage/DOM.
    unlockModalEl: null,
    unlockPhase: "ringing", // ringing | confirming | unlocking | accepted | unlocked_confirmed | unconfirmed | failed | expired | handled_by_other
    unlockAuthMode: "password", // webauthn | password
    unlockMessage: "",
    unlockDetail: "",
    unlockBusy: false,
    acceptedPollTimer: null,
    acceptedStartedMs: 0,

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
        setTimeout(function () { toastEl.classList.remove("show"); }, 2600);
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
      err.data = data;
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
    if (state.acceptedPollTimer) {
      clearTimeout(state.acceptedPollTimer);
      state.acceptedPollTimer = null;
    }
  }

  function stopAcceptedPolling() {
    if (state.acceptedPollTimer) {
      clearTimeout(state.acceptedPollTimer);
      state.acceptedPollTimer = null;
    }
  }

  function cancelHoldGesture() {
    state.holdActive = false;
    state.holdStartMs = 0;
    state.holdPointerId = null;
    if (state.holdRaf && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(state.holdRaf);
    }
    state.holdRaf = null;
    if (state.portalEl) {
      var btn = state.portalEl.querySelector("[data-lk-hold-unlock]");
      if (btn) {
        btn.classList.remove("is-holding", "is-holding-deep");
        btn.setAttribute("aria-valuenow", "0");
        var fill = btn.querySelector(".lk-hold-fill");
        var lbl = btn.querySelector("[data-lk-hold-label]");
        if (fill) fill.style.width = "0%";
        if (lbl) lbl.textContent = "按住 2 秒授权开锁";
      }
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

  function syncBackStack(key, open, onBack) {
    var bs = global.SmartHomeUI && global.SmartHomeUI.backStack;
    if (!bs) return;
    if (open && state.surface === "h5") {
      bs.push(key, onBack);
    } else {
      bs.remove(key);
    }
  }

  function buildImgUrl(call) {
    if (!call || !call.snapshot_url) return "";
    if (!call._imgBust) return call.snapshot_url;
    var sep = call.snapshot_url.indexOf("?") >= 0 ? "&" : "?";
    return call.snapshot_url + sep + "_t=" + call._imgBust;
  }

  // ==========================================================================
  // Step-Up & Remote Unlock Confirm Modal (#lkUnlockConfirmModal)
  // ==========================================================================
  function clearSensitiveInputs(root) {
    if (!root || typeof root.querySelectorAll !== "function") return;
    var inputs = root.querySelectorAll('input[type="password"]');
    for (var i = 0; i < inputs.length; i++) {
      inputs[i].value = "";
    }
  }

  function closeUnlockModal() {
    stopAcceptedPolling();
    syncBackStack(BACKSTACK_UNLOCK_KEY, false);
    if (state.unlockModalEl) {
      clearSensitiveInputs(state.unlockModalEl);
      if (state.unlockModalEl.parentNode) {
        state.unlockModalEl.parentNode.removeChild(state.unlockModalEl);
      }
    }
    state.unlockModalEl = null;
    state.unlockBusy = false;
    state.unlockPhase = state.activeCall ? state.activeCall.state : "ringing";
    state.unlockMessage = "";
    state.unlockDetail = "";
  }

  function canUseWebAuthnForCall(call) {
    if (!call || !Array.isArray(call.stepup_methods)) return false;
    return call.stepup_methods.indexOf("webauthn") >= 0 && isWebAuthnSupported();
  }

  function renderUnlockModal() {
    if (!hasDom() || !state.unlockModalEl || !state.activeCall) return;
    var call = state.activeCall;
    var phase = state.unlockPhase;
    var rem = remainingSeconds(call);
    var urgent = rem > 0 && rem <= 15;
    var isTerminal = phase === "unlocked_confirmed" || phase === "unconfirmed" || phase === "expired" || phase === "handled_by_other";
    var isBusyPhase = phase === "unlocking" || phase === "accepted" || state.unlockBusy;
    var webauthnAvail = canUseWebAuthnForCall(call);
    var snapTime = formatHms(call.snapshot_captured_at);

    var thumbHtml = (call.has_snapshot && call.snapshot_url)
      ? '<img src="' + esc(buildImgUrl(call)) + '" alt="访客抓拍">'
      : svg("peephole", 22);

    var bodyInner = "";
    if (phase === "confirming") {
      var pinFieldHtml = call.requires_vendor_pin
        ? '<label class="lk-unlock-field">' +
            "<span>原厂 6 位门锁安全密码</span>" +
            '<input id="lkVendorPinInput" name="vendor_pin" type="password" inputmode="numeric" maxlength="6" pattern="[0-9]{6}" autocomplete="one-time-code" placeholder="请输入 6 位数字安全密码" required>' +
          "</label>"
        : "";

      if (state.unlockAuthMode === "webauthn" && webauthnAvail) {
        bodyInner =
          '<form class="lk-unlock-form" data-lk-unlock-form="webauthn">' +
            pinFieldHtml +
            (state.unlockMessage
              ? '<div class="lk-call-status-banner is-danger" role="alert">' + svg("warn", 16) + "<span>" + esc(state.unlockMessage) + "</span></div>"
              : "") +
            '<button type="submit" class="lk-call-btn-unlock" data-lk-unlock-submit="1"' + (state.unlockBusy ? " disabled" : "") + ">" +
              svg("faceId", 19) + "<span>" + (state.unlockBusy ? "正在验证身份…" : "使用 Face ID / 通行密钥验证") + "</span>" +
            "</button>" +
            '<button type="button" class="lk-unlock-switch-btn" data-lk-unlock-act="switch-password"' + (state.unlockBusy ? " disabled" : "") + ">改用账号密码验证</button>" +
          "</form>";
      } else {
        bodyInner =
          '<form class="lk-unlock-form" data-lk-unlock-form="password">' +
            '<label class="lk-unlock-field">' +
              "<span>SmartHome 账号密码</span>" +
              '<input id="lkStepupPwdInput" name="password" type="password" maxlength="128" autocomplete="current-password" placeholder="输入 SmartHome 账号密码验证" required>' +
            "</label>" +
            pinFieldHtml +
            (state.unlockMessage
              ? '<div class="lk-call-status-banner is-danger" role="alert">' + svg("warn", 16) + "<span>" + esc(state.unlockMessage) + "</span></div>"
              : "") +
            '<button type="submit" class="lk-call-btn-unlock" data-lk-unlock-submit="1"' + (state.unlockBusy ? " disabled" : "") + ">" +
              svg("shield", 18) + "<span>" + (state.unlockBusy ? "正在验证并开锁…" : "验证并授权远程开锁") + "</span>" +
            "</button>" +
            (webauthnAvail
              ? '<button type="button" class="lk-unlock-switch-btn" data-lk-unlock-act="switch-webauthn"' + (state.unlockBusy ? " disabled" : "") + ">改用 Face ID / 通行密钥验证</button>"
              : "") +
          "</form>";
      }
    } else if (phase === "unlocking") {
      bodyInner =
        '<div class="lk-unlock-status-box is-pending" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("lockOpen", 22) + "</span>" +
          "<strong>正在发送授权开锁指令...</strong>" +
          "<p>单次安全执行中，请勿重复提交。</p>" +
        "</div>";
    } else if (phase === "accepted") {
      bodyInner =
        '<div class="lk-unlock-status-box is-pending" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("shield", 22) + "</span>" +
          "<strong>云端已接收指令，正在等待门锁回执确认...</strong>" +
          "<p>正在监听门锁实时状态回执，请稍候。</p>" +
        "</div>";
    } else if (phase === "unlocked_confirmed") {
      bodyInner =
        '<div class="lk-unlock-status-box is-success" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("check", 22) + "</span>" +
          "<strong>门锁已确认开启</strong>" +
          "<p>" + esc(state.unlockDetail || "门锁已回报开锁成功，本窗口将自动关闭。") + "</p>" +
        "</div>";
    } else if (phase === "unconfirmed") {
      bodyInner =
        '<div class="lk-unlock-status-box is-warn" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("warn", 22) + "</span>" +
          "<strong>指令已发送，暂未收到门锁开锁回执，请核实门锁状态</strong>" +
          "<p>" + esc(state.unlockDetail || "为防止误开锁，平台不会自动重试；请先确认门外情况或前往优智云家 App 核查。") + "</p>" +
        "</div>";
    } else if (phase === "failed") {
      bodyInner =
        '<div class="lk-unlock-status-box is-danger" role="alert">' +
          '<span class="lk-unlock-status-ico">' + svg("warn", 22) + "</span>" +
          "<strong>" + esc(state.unlockMessage || "远程开锁失败") + "</strong>" +
          "<p>建议在优智云家 App 中操作。</p>" +
        "</div>";
    } else if (phase === "expired") {
      bodyInner =
        '<div class="lk-unlock-status-box is-warn" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("warn", 22) + "</span>" +
          "<strong>访客呼叫已过期</strong>" +
          "<p>本次门铃呼叫已超出有效授权窗口，已停止远程开锁。</p>" +
        "</div>";
    } else if (phase === "handled_by_other") {
      bodyInner =
        '<div class="lk-unlock-status-box" role="status">' +
          '<span class="lk-unlock-status-ico">' + svg("check", 22) + "</span>" +
          "<strong>" + esc(state.unlockMessage || "已由其他家庭成员处理") + "</strong>" +
          "<p>本次访客呼叫已被其他家庭成员处理完毕。</p>" +
        "</div>";
    }

    var footerHtml = "";
    if (phase === "confirming") {
      footerHtml =
        '<footer class="lk-unlock-footer">' +
          '<button type="button" class="lk-call-btn-sec is-muted" data-lk-unlock-act="close"' + (state.unlockBusy ? " disabled" : "") + ">取消</button>" +
        "</footer>";
    } else if (phase === "failed") {
      var canManualBack = remainingSeconds(call) > 0 && call.state === "ringing";
      footerHtml =
        '<footer class="lk-unlock-footer">' +
          (canManualBack
            ? '<button type="button" class="lk-call-btn-sec" data-lk-unlock-act="back-confirm">重新验证</button>'
            : "") +
          '<button type="button" class="lk-call-btn-sec is-muted" data-lk-unlock-act="close">关闭</button>' +
        "</footer>";
    } else if (isTerminal) {
      footerHtml =
        '<footer class="lk-unlock-footer">' +
          '<button type="button" class="lk-call-btn-sec" data-lk-unlock-act="close-all">关闭</button>' +
        "</footer>";
    }

    state.unlockModalEl.innerHTML =
      '<div class="lk-unlock-modal" role="dialog" aria-modal="true" aria-label="确认远程开锁">' +
        '<header class="lk-unlock-head">' +
          '<div class="lk-unlock-head-copy">' +
            "<strong>二次身份确认 · 远程开锁</strong>" +
            "<small>" + esc(call.device_name) + "</small>" +
          "</div>" +
          '<div class="lk-call-head-right">' +
            '<span class="lk-call-timer' + (isTerminal ? " is-ended" : (urgent ? " is-urgent" : "")) + '" data-lk-unlock-timer="1">' +
              (isTerminal ? "已结束" : ("剩余 " + rem + "s")) +
            "</span>" +
            (!isBusyPhase
              ? '<button type="button" class="lk-call-close" data-lk-unlock-act="close" aria-label="关闭">' + svg("close", 18) + "</button>"
              : "") +
          "</div>" +
        "</header>" +
        '<div class="lk-unlock-body">' +
          '<div class="lk-unlock-preview">' +
            '<span class="lk-unlock-thumb">' + thumbHtml + "</span>" +
            '<div class="lk-unlock-preview-meta">' +
              "<strong>" + esc(call.device_name) + "</strong>" +
              "<small>" + esc(snapTime ? ("抓拍于 " + snapTime) : "本次门铃呼叫尚无抓拍") + "</small>" +
            "</div>" +
          "</div>" +
          '<div class="lk-unlock-warn" role="note">' +
            svg("warn", 16) +
            "<span>仅在确认门外为可信访客后执行远程开锁</span>" +
          "</div>" +
          bodyInner +
        "</div>" +
        footerHtml +
      "</div>";
  }

  function pollAcceptedReceipt(callId) {
    stopAcceptedPolling();
    if (!state.activeCall || state.activeCall.call_id !== callId || state.unlockPhase !== "accepted") return;

    var elapsed = Date.now() - state.acceptedStartedMs;
    if (elapsed >= ACCEPTED_MAX_MS) {
      state.unlockPhase = "unconfirmed";
      state.unlockDetail = "等待门锁回执超时，请先核实入户门实际状态。";
      renderUnlockModal();
      return;
    }

    state.acceptedPollTimer = setTimeout(async function () {
      state.acceptedPollTimer = null;
      if (!state.activeCall || state.activeCall.call_id !== callId || state.unlockPhase !== "accepted") return;
      try {
        var res = await requestJson("/api/lock/calls/active", { method: "GET" });
        var cand = res && (res.call || (Array.isArray(res.calls) ? res.calls[0] : null));
        if (cand && String(cand.call_id || cand.id || "") === callId) {
          var st = String(cand.state || cand.status || cand.resolution || "").toLowerCase();
          if (st === "unlocked_confirmed" || st === "unlocked") {
            applyUnlockOutcome("unlocked_confirmed", cand.handled_by || "", "");
            return;
          }
          if (st === "unconfirmed") {
            applyUnlockOutcome("unconfirmed", "", cand.message || "");
            return;
          }
          if (st === "failed") {
            applyUnlockOutcome("failed", "", cand.error || cand.message || "门锁执行失败");
            return;
          }
          if (st === "handled_by_other" || st === "dismissed") {
            applyUnlockOutcome("handled_by_other", cand.handled_by || "", "");
            return;
          }
          if (st === "expired") {
            applyUnlockOutcome("expired", "", "");
            return;
          }
        } else if (res && res.active === false) {
          // Call left active slot without explicit failure — poll once more or report unconfirmed if not confirmed via SSE
          if (Date.now() - state.acceptedStartedMs >= 6000) {
            applyUnlockOutcome("unconfirmed", "", "");
            return;
          }
        }
      } catch (_) {}
      pollAcceptedReceipt(callId);
    }, ACCEPTED_POLL_MS);
  }

  function applyUnlockOutcome(outcomeState, handledBy, detailMsg) {
    stopAcceptedPolling();
    var norm = String(outcomeState || "").toLowerCase();
    if (norm === "unlocked" || norm === "confirmed" || norm === "unlocked_confirmed") {
      state.unlockPhase = "unlocked_confirmed";
      state.unlockDetail = detailMsg || "";
      renderUnlockModal();
      transitionToResolved("unlocked_confirmed", handledBy || "", false, true);
      return;
    }
    if (norm === "accepted" || norm === "pending") {
      state.unlockPhase = "accepted";
      state.acceptedStartedMs = Date.now();
      renderUnlockModal();
      if (state.activeCall) pollAcceptedReceipt(state.activeCall.call_id);
      return;
    }
    if (norm === "unconfirmed") {
      state.unlockPhase = "unconfirmed";
      state.unlockDetail = detailMsg || "";
      renderUnlockModal();
      if (state.activeCall) state.dismissedCallIds.add(state.activeCall.call_id);
      return;
    }
    if (norm === "expired") {
      state.unlockPhase = "expired";
      renderUnlockModal();
      transitionToResolved("expired", "", true, false);
      return;
    }
    if (norm === "handled_by_other" || norm === "dismissed") {
      state.unlockPhase = "handled_by_other";
      state.unlockMessage = handledBy ? ("已由 " + handledBy + " 处理") : "已由其他家庭成员处理";
      renderUnlockModal();
      transitionToResolved("handled_by_other", handledBy || "", false, true);
      return;
    }
    state.unlockPhase = "failed";
    state.unlockMessage = detailMsg || "远程开锁失败";
    renderUnlockModal();
  }

  async function executeStepUpAndUnlock(mode, formEl) {
    var call = state.activeCall;
    if (!call || state.unlockBusy) return;
    if (remainingSeconds(call) <= 0) {
      applyUnlockOutcome("expired", "", "");
      return;
    }

    // Read secrets into ephemeral local variables ONLY and immediately clear DOM inputs
    var pwdInput = formEl ? formEl.querySelector("#lkStepupPwdInput") : null;
    var pinInput = formEl ? formEl.querySelector("#lkVendorPinInput") : null;
    var password = pwdInput ? String(pwdInput.value || "") : "";
    var vendorPin = pinInput ? String(pinInput.value || "").trim() : "";

    if (mode === "password" && !password) {
      state.unlockMessage = "请输入 SmartHome 账号密码";
      renderUnlockModal();
      return;
    }
    if (call.requires_vendor_pin && !/^\d{6}$/.test(vendorPin)) {
      state.unlockMessage = "请输入 6 位数字原厂门锁安全密码";
      renderUnlockModal();
      return;
    }

    // Immediately clear inputs before network awaits
    if (pwdInput) pwdInput.value = "";
    if (pinInput) pinInput.value = "";

    state.unlockBusy = true;
    state.unlockMessage = "";
    renderUnlockModal();

    var stepupToken = "";
    try {
      var callPath = "/api/lock/calls/" + encodeURIComponent(call.call_id);
      if (mode === "webauthn") {
        var beginWa = await requestJson(callPath + "/stepup/begin", {
          method: "POST",
          body: { method: "webauthn" },
        });
        var waChallengeId = beginWa.challenge_id || beginWa.challengeId || "";
        var assertion = await assertPasskey(beginWa.publicKey || beginWa.options || beginWa.public_key || beginWa);
        var verifyWa = await requestJson(callPath + "/stepup/verify", {
          method: "POST",
          body: Object.assign(
            { method: "webauthn", challenge_id: waChallengeId, credential: assertion },
            assertion
          ),
        });
        stepupToken = String((verifyWa && (verifyWa.stepup_token || verifyWa.step_up_token || verifyWa.token)) || "");
      } else {
        var beginPwd = await requestJson(callPath + "/stepup/begin", {
          method: "POST",
          body: { method: "password" },
        });
        var pwdChallengeId = beginPwd.challenge_id || beginPwd.challengeId || "";
        var verifyPwd = await requestJson(callPath + "/stepup/verify", {
          method: "POST",
          body: { method: "password", challenge_id: pwdChallengeId, password: password },
        });
        stepupToken = String((verifyPwd && (verifyPwd.stepup_token || verifyPwd.step_up_token || verifyPwd.token)) || "");
      }
      // Wipe password immediately after step-up verify
      password = "";

      if (!stepupToken) {
        throw new Error("身份校验未返回有效凭证，请重试");
      }

      // Transition to unlocking & send SINGLE-SHOT unlock POST (ZERO auto-retry!)
      state.unlockPhase = "unlocking";
      renderUnlockModal();

      var unlockBody = {
        stepup_token: stepupToken,
        unlock_nonce: call.unlock_nonce || undefined,
      };
      if (call.requires_vendor_pin) {
        unlockBody.vendor_pin = vendorPin;
      }
      // Wipe local secrets immediately after constructing body
      stepupToken = "";
      vendorPin = "";

      var unlockRes = await requestJson(callPath + "/unlock", {
        method: "POST",
        body: unlockBody,
      });
      // Wipe body references
      unlockBody.stepup_token = "";
      if ("vendor_pin" in unlockBody) unlockBody.vendor_pin = "";

      var resState = String(
        (unlockRes && (unlockRes.state || unlockRes.status || (unlockRes.call && unlockRes.call.state))) || ""
      ).toLowerCase();
      var handledBy = String((unlockRes && (unlockRes.handled_by || (unlockRes.call && unlockRes.call.handled_by))) || "");
      var resDetail = String((unlockRes && (unlockRes.message || unlockRes.detail || unlockRes.error)) || "");

      if (unlockRes && unlockRes.confirmed === true) {
        applyUnlockOutcome("unlocked_confirmed", handledBy, resDetail);
      } else if (resState === "unlocked_confirmed" || resState === "confirmed") {
        applyUnlockOutcome("unlocked_confirmed", handledBy, resDetail);
      } else if (resState === "accepted" || resState === "pending") {
        applyUnlockOutcome("accepted", handledBy, resDetail);
      } else if (resState === "unconfirmed") {
        applyUnlockOutcome("unconfirmed", handledBy, resDetail);
      } else if (resState === "expired") {
        applyUnlockOutcome("expired", "", resDetail);
      } else if (resState === "handled_by_other" || resState === "dismissed") {
        applyUnlockOutcome("handled_by_other", handledBy, resDetail);
      } else if (unlockRes && unlockRes.ok === true) {
        // Honest: ok without confirmed means accepted / awaiting lock confirmation!
        applyUnlockOutcome("accepted", handledBy, resDetail);
      } else {
        applyUnlockOutcome("failed", "", resDetail || "门锁未能执行开锁指令");
      }
    } catch (err) {
      var msg = errText(err, "验证或开锁请求未完成");
      if (state.unlockPhase === "unlocking") {
        applyUnlockOutcome("failed", "", msg);
      } else {
        // Failed during step-up (e.g. cancelled Face ID or wrong password) — keep user on confirming step
        state.unlockPhase = "confirming";
        state.unlockMessage = msg;
        renderUnlockModal();
      }
    } finally {
      password = "";
      vendorPin = "";
      stepupToken = "";
      state.unlockBusy = false;
      if (state.unlockModalEl) clearSensitiveInputs(state.unlockModalEl);
    }
  }

  function openUnlockConfirmModal(call) {
    if (!hasDom() || !call || !call.remote_unlock_allowed || call.state !== "ringing") return;
    if (remainingSeconds(call) <= 0) {
      transitionToResolved("expired", "", true);
      return;
    }
    closeUnlockModal();

    state.unlockPhase = "confirming";
    state.unlockAuthMode = canUseWebAuthnForCall(call) ? "webauthn" : "password";
    state.unlockMessage = "";
    state.unlockDetail = "";
    state.unlockBusy = false;

    var existing = document.getElementById(UNLOCK_MODAL_ID);
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var modal = document.createElement("div");
    modal.id = UNLOCK_MODAL_ID;
    modal.className = "lk-unlock-modal-backdrop";

    modal.addEventListener("click", function (ev) {
      if (ev.target === modal && !state.unlockBusy && state.unlockPhase !== "unlocking" && state.unlockPhase !== "accepted") {
        closeUnlockModal();
        return;
      }
      var btn = ev.target && typeof ev.target.closest === "function"
        ? ev.target.closest("[data-lk-unlock-act]")
        : null;
      if (!btn || btn.disabled) return;
      var act = btn.dataset.lkUnlockAct;
      if (act === "close") {
        closeUnlockModal();
      } else if (act === "close-all") {
        closeUnlockModal();
        hideCall("unlock-done");
      } else if (act === "switch-password") {
        clearSensitiveInputs(modal);
        state.unlockAuthMode = "password";
        state.unlockMessage = "";
        renderUnlockModal();
      } else if (act === "switch-webauthn") {
        clearSensitiveInputs(modal);
        state.unlockAuthMode = "webauthn";
        state.unlockMessage = "";
        renderUnlockModal();
      } else if (act === "back-confirm") {
        state.unlockPhase = "confirming";
        state.unlockMessage = "";
        renderUnlockModal();
      }
    });

    modal.addEventListener("submit", function (ev) {
      var form = ev.target && typeof ev.target.closest === "function"
        ? ev.target.closest("[data-lk-unlock-form]")
        : null;
      if (!form) return;
      ev.preventDefault();
      var mode = form.dataset.lkUnlockForm === "webauthn" ? "webauthn" : "password";
      executeStepUpAndUnlock(mode, form);
    });

    document.body.appendChild(modal);
    state.unlockModalEl = modal;
    syncBackStack(BACKSTACK_UNLOCK_KEY, true, function () {
      if (!state.unlockBusy && state.unlockPhase !== "unlocking") {
        closeUnlockModal();
      }
    });
    renderUnlockModal();
  }

  // ==========================================================================
  // Main Global Call Overlay (#smarthomeCallPortal)
  // ==========================================================================
  function startHoldGesture(btn, pointerId) {
    if (!state.activeCall || !state.activeCall.remote_unlock_allowed || state.activeCall.state !== "ringing" || state.resolvedNotice) {
      return;
    }
    if (state.holdActive) return;
    state.holdActive = true;
    state.holdStartMs = Date.now();
    state.holdPointerId = pointerId != null ? pointerId : null;
    btn.classList.add("is-holding");

    var tick = function () {
      if (!state.holdActive || !state.portalEl) return;
      var curBtn = state.portalEl.querySelector("[data-lk-hold-unlock]");
      if (!curBtn) {
        cancelHoldGesture();
        return;
      }
      var elapsed = Date.now() - state.holdStartMs;
      var ratio = Math.min(1, elapsed / HOLD_DURATION_MS);
      var pct = Math.round(ratio * 100);
      var fill = curBtn.querySelector(".lk-hold-fill");
      var lbl = curBtn.querySelector("[data-lk-hold-label]");
      if (fill) fill.style.width = pct + "%";
      curBtn.setAttribute("aria-valuenow", String(pct));
      if (ratio >= 0.48) curBtn.classList.add("is-holding-deep");
      if (lbl) {
        var leftSec = Math.max(0.1, (HOLD_DURATION_MS - elapsed) / 1000).toFixed(1);
        lbl.textContent = ratio >= 1 ? "正在打开安全确认…" : ("继续按住… " + leftSec + "s");
      }
      if (ratio >= 1) {
        var completedCall = state.activeCall;
        cancelHoldGesture();
        if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
          try { navigator.vibrate(15); } catch (_) {}
        }
        if (typeof state.onRequestUnlock === "function") {
          try { state.onRequestUnlock(completedCall); } catch (_) {}
        } else {
          openUnlockConfirmModal(completedCall);
        }
        return;
      }
      if (typeof requestAnimationFrame === "function") {
        state.holdRaf = requestAnimationFrame(tick);
      } else {
        state.holdRaf = setTimeout(tick, 32);
      }
    };
    tick();
  }

  function bindHoldUnlockEvents(portal) {
    var btn = portal.querySelector("[data-lk-hold-unlock]");
    if (!btn) return;
    btn.addEventListener("contextmenu", function (ev) { ev.preventDefault(); });
    btn.addEventListener("pointerdown", function (ev) {
      if (ev.button && ev.button !== 0) return;
      ev.preventDefault();
      if (typeof btn.setPointerCapture === "function") {
        try { btn.setPointerCapture(ev.pointerId); } catch (_) {}
      }
      startHoldGesture(btn, ev.pointerId);
    });
    btn.addEventListener("pointerup", function () { cancelHoldGesture(); });
    btn.addEventListener("pointercancel", function () { cancelHoldGesture(); });
    btn.addEventListener("pointerleave", function () {
      if (state.holdActive) cancelHoldGesture();
    });
    btn.addEventListener("blur", function () { cancelHoldGesture(); });
    btn.addEventListener("keydown", function (ev) {
      if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
        ev.preventDefault();
        startHoldGesture(btn, null);
      }
    });
    btn.addEventListener("keyup", function (ev) {
      if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        cancelHoldGesture();
      }
    });
  }

  function renderPortal() {
    if (!hasDom() || !state.portalEl || !state.activeCall) return;
    cancelHoldGesture();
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
    } else if (call.snapshot_fetch_status === "failed") {
      stageHtml =
        '<div class="lk-call-stage">' +
          '<div class="lk-call-placeholder">' +
            '<span class="lk-call-placeholder-ico">' + svg("warn", 24) + "</span>" +
            "<p>暂时无法获取本次访客抓拍，请前往优智云家 App 查看</p>" +
            (!resolved
              ? '<button type="button" class="lk-call-refresh-btn" data-lk-call-act="refresh-snapshot"' +
                  (state.busyRefreshSnap ? " disabled" : "") + ">" +
                  svg("refresh", 14) + "<span>" + (state.busyRefreshSnap ? "正在获取…" : "刷新抓拍") + "</span>" +
                "</button>"
              : "") +
          "</div>" +
        "</div>";
    } else {
      stageHtml =
        '<div class="lk-call-stage">' +
          '<div class="lk-call-placeholder">' +
            '<span class="lk-call-placeholder-ico">' + svg("peephole", 24) + "</span>" +
            "<p>正在获取访客抓拍画面，请稍候...</p>" +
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
    if (call.remote_unlock_allowed && call.state === "ringing" && !resolved) {
      primarySlotHtml =
        '<button type="button" class="lk-hold-btn" data-action="unlock" data-lk-hold-unlock="1" ' +
          'role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-label="按住 2 秒授权开锁">' +
          '<span class="lk-hold-fill" aria-hidden="true"></span>' +
          '<span class="lk-hold-content">' + svg("lockOpen", 18) + '<span data-lk-hold-label="1">按住 2 秒授权开锁</span></span>' +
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

    bindHoldUnlockEvents(state.portalEl);
  }

  function updateCountdownTick() {
    if (!state.activeCall || state.resolvedNotice) return;
    var rem = remainingSeconds(state.activeCall);
    if (rem <= 0) {
      if (state.unlockModalEl && (state.unlockPhase === "confirming" || state.unlockPhase === "failed")) {
        applyUnlockOutcome("expired", "", "");
      } else {
        transitionToResolved("expired", "", true);
      }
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
    if (state.unlockModalEl) {
      var uTimer = state.unlockModalEl.querySelector("[data-lk-unlock-timer]");
      if (uTimer && (state.unlockPhase === "confirming" || state.unlockPhase === "unlocking" || state.unlockPhase === "accepted")) {
        uTimer.textContent = "剩余 " + rem + "s";
        if (rem <= 15) uTimer.classList.add("is-urgent");
      }
    }
  }

  function transitionToResolved(status, handledBy, showExpiredToast, keepUnlockModalBriefly) {
    if (!state.activeCall) return;
    clearTimers();
    cancelHoldGesture();
    var text = resolutionText(status, handledBy);
    var tone = (status === "unlocked_confirmed" || status === "unlocked") ? "is-success" : "is-ended";
    state.resolvedNotice = { text: text, tone: tone };
    state.dismissedCallIds.add(state.activeCall.call_id);
    if (!keepUnlockModalBriefly && state.unlockModalEl) {
      closeUnlockModal();
    }
    renderPortal();
    if (showExpiredToast) {
      notifyToast("访客呼叫已过期");
    }
    state.autoCloseTimer = setTimeout(function () {
      hideCall(status || "resolved");
    }, keepUnlockModalBriefly ? 2200 : 1500);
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
    if (normalized.state !== "ringing") {
      if (state.activeCall && state.activeCall.call_id === normalized.call_id) {
        transitionToResolved(normalized.resolution || normalized.state, normalized.handled_by, false);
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
    if (state.unlockModalEl && state.unlockPhase === "confirming") {
      renderUnlockModal();
    }
    setBodyLock(true);
    if (isNewOpen) {
      syncBackStack(BACKSTACK_CALL_KEY, true, function () {
        if (state.activeCall) state.minimizedCallIds.add(state.activeCall.call_id);
        hideCall("back");
      });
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
    cancelHoldGesture();
    closeUnlockModal();
    setBodyLock(false);
    syncBackStack(BACKSTACK_CALL_KEY, false);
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
        candidate = Object.assign({}, res, { call: res.call });
      } else if (Array.isArray(res.calls) && res.calls.length > 0) {
        candidate = res.calls[0];
      } else if (res.call_id || res.id) {
        candidate = res;
      }

      if (candidate) {
        var norm = normalizeCall(candidate);
        if (norm && norm.state === "ringing" && remainingSeconds(norm) > 0) {
          showCall(norm, o);
          return norm;
        }
        if (norm && state.activeCall && state.activeCall.call_id === norm.call_id) {
          var resolvedState = norm.resolution || norm.state;
          if (state.unlockModalEl) {
            applyUnlockOutcome(resolvedState, norm.handled_by, "");
          } else {
            transitionToResolved(resolvedState, norm.handled_by, resolvedState === "expired");
          }
        }
        return norm;
      }

      if (state.activeCall && !state.resolvedNotice && state.unlockPhase !== "accepted" && state.unlockPhase !== "unconfirmed") {
        transitionToResolved("resolved", "", false);
      }
      return null;
    } catch (_) {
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

    if (etype === "lock.call_resolved" || etype === "lock.call_expired" || etype === "lock.unlock_confirmed") {
      var callId = String(payload.call_id || ev.resource_id || "").trim();
      var resolution = String(
        payload.resolution || payload.status || (etype === "lock.unlock_confirmed" ? "unlocked_confirmed" : (etype === "lock.call_expired" ? "expired" : "resolved"))
      ).toLowerCase();
      var handledBy = String(payload.handled_by || payload.resolved_by || "").trim();
      if (callId) state.dismissedCallIds.add(callId);
      if (state.activeCall && (!callId || state.activeCall.call_id === callId)) {
        if (state.unlockModalEl) {
          applyUnlockOutcome(resolution, handledBy, "");
        } else {
          transitionToResolved(resolution, handledBy, resolution === "expired");
        }
      }
      return;
    }

    if (etype === "lock.media_ready" || etype === "lock.snapshot_ready") {
      var mediaCallId = String(payload.call_id || "").trim();
      if (state.activeCall && !state.resolvedNotice && (!mediaCallId || mediaCallId === state.activeCall.call_id)) {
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
        if (ev.key === "Escape") {
          if (state.unlockModalEl) {
            if (!state.unlockBusy && state.unlockPhase !== "unlocking") {
              ev.preventDefault();
              closeUnlockModal();
            }
            return;
          }
          if (state.portalEl && state.activeCall) {
            ev.preventDefault();
            state.minimizedCallIds.add(state.activeCall.call_id);
            hideCall("escape");
          }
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
    openUnlockConfirm: openUnlockConfirmModal,
    refreshActiveCall: refreshActiveCall,
    handleRealtimeEvent: handleRealtimeEvent,
    getActiveCall: function () { return state.activeCall; },
    destroy: destroy,
  };

  global.LockCallOverlay = LockCallOverlay;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      LockCallOverlay: LockCallOverlay,
      LockWebAuthnHelper: LockWebAuthnHelper,
      normalizeCall: normalizeCall,
      resolutionText: resolutionText,
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
