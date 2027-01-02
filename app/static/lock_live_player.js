/* ==========================================================================
   SmartHome Platform — Shared Live Peephole Video & Two-Way Voice Intercom
   Usable on BOTH H5/PWA and PC Admin. Mounted on document.body > #lkLivePlayerPortal.
   Protocol:
     - POST /api/lock/devices/{device_id}/live/start -> { session_id, ws_url, max_duration_s, rotation, sample_rate, supports_intercom }
     - WS   /api/lock/devices/{device_id}/live/ws?session_id=...
       * RX binary 0x01 + JPEG frame
       * RX binary 0x02 + Int16 LE PCM downlink audio (8000 Hz mono)
       * RX text JSON: {type:"init"|"stats"|"closed", ...}
       * TX binary 0x03 + Int16 LE PCM uplink mic audio (8000 Hz mono, 640B / 40ms)
     - POST /api/lock/devices/{device_id}/live/stop { session_id }
   Zero inline event handlers (strict CSP), zero <iframe>, mandatory resource cleanup.
   ========================================================================== */
(function (global) {
  "use strict";

  var PORTAL_ID = "lkLivePlayerPortal";
  var BACKSTACK_KEY = "lk:live-player";
  var DEFAULT_MAX_DURATION_S = 90;
  var DEFAULT_SAMPLE_RATE = 8000;
  var UPLINK_CHUNK_SAMPLES = 320; // 320 samples * 2 bytes = 640 bytes = 40ms @ 8000 Hz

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
    return fallback || "连接失败，请稍后重试";
  }

  var ICONS = {
    close: '<path d="M18 6L6 18"/><path d="M6 6l12 12"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3v-4Z"/>',
    volumeOn: '<path d="M11 5L6 9H3v6h3l5 4V5Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/>',
    volumeOff: '<path d="M11 5L6 9H3v6h3l5 4V5Z"/><path d="M22 9l-6 6"/><path d="M16 9l6 6"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21"/><path d="M9 21h6"/>',
    micOff: '<path d="M9 9v2a3 3 0 0 0 5.1 2.1"/><path d="M15 9V6a3 3 0 0 0-5.6-1.5"/><path d="M5.5 11a6.5 6.5 0 0 0 10.6 5"/><path d="M12 17.5V21"/><path d="M9 21h6"/><path d="M3 3l18 18"/>',
    camera: '<rect x="3.5" y="6.5" width="17" height="12" rx="2.2"/><circle cx="12" cy="12.5" r="3"/><path d="M8.5 6.5l1.2-2h4.6l1.2 2"/>',
    fullscreen: '<path d="M8 3H5a2 2 0 0 0-2 2v3"/><path d="M21 8V5a2 2 0 0 0-2-2h-3"/><path d="M3 16v3a2 2 0 0 0 2 2h3"/><path d="M16 21h3a2 2 0 0 0 2-2v-3"/>',
    exitFullscreen: '<path d="M8 3v3a2 2 0 0 1-2 2H3"/><path d="M21 8h-3a2 2 0 0 1-2-2V3"/><path d="M3 16h3a2 2 0 0 1 2 2v3"/><path d="M16 21v-3a2 2 0 0 1 2-2h3"/>',
    lockOpen: '<rect x="5" y="11" width="14" height="9" rx="2.2"/><path d="M8 11V8a4 4 0 0 1 7.6-1.6"/><circle cx="12" cy="15.5" r="1"/>',
    refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
    warn: '<path d="M12 4L3.5 19h17L12 4Z"/><path d="M12 10v4"/><circle cx="12" cy="16.5" r="0.7" fill="currentColor"/>',
  };

  function svg(name, size) {
    var sz = size || 18;
    return (
      '<svg class="ln-icon" width="' + sz + '" height="' + sz +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      (ICONS[name] || ICONS.video) +
      "</svg>"
    );
  }

  function normalizeRotation(raw) {
    var n = Number(raw);
    if (n === 90 || n === 180 || n === 270) return n;
    return 0;
  }

  function formatClosedReason(reason) {
    var r = String(reason || "").trim().toLowerCase();
    if (!r) return "实时猫眼连接已结束";
    if (r.indexOf("duration") >= 0 || r.indexOf("max_") >= 0 || r.indexOf("battery") >= 0 || r.indexOf("limit") >= 0) {
      return "已达电池保护时长，实时连接已自动断开";
    }
    if (r.indexOf("timeout") >= 0) return "门锁猫眼响应超时，请稍后重试";
    if (r.indexOf("busy") >= 0 || r.indexOf("conflict") >= 0 || r.indexOf("occupied") >= 0) {
      return "门锁猫眼正被其他终端占用，请稍后重试";
    }
    if (r.indexOf("offline") >= 0) return "门锁当前不在线，无法唤醒猫眼";
    if (r.indexOf("stopped") >= 0 || r.indexOf("client") >= 0 || r.indexOf("user") >= 0) {
      return "实时猫眼已结束";
    }
    return String(reason);
  }

  // Linear-interpolation resampler from inputSampleRate -> targetSampleRate (Int16 LE)
  function createDownsampler(inputRate, outputRate) {
    var ratio = inputRate / outputRate;
    var pos = 0;
    var prevSample = 0;
    var hasPrev = false;

    return function pushFloat32(input) {
      if (!input || !input.length) return new Int16Array(0);
      var out = [];
      if (Math.abs(ratio - 1) < 1e-4) {
        for (var k = 0; k < input.length; k++) {
          var s = Math.max(-1, Math.min(1, input[k]));
          out.push(s < 0 ? Math.round(s * 32768) : Math.round(s * 32767));
        }
        return Int16Array.from(out);
      }

      while (pos < input.length) {
        var idx = Math.floor(pos);
        var frac = pos - idx;
        var s0;
        var s1;
        if (idx < 0) {
          s0 = hasPrev ? prevSample : input[0];
          s1 = input[0];
        } else {
          s0 = input[idx];
          s1 = idx + 1 < input.length ? input[idx + 1] : input[idx];
        }
        var sample = s0 + (s1 - s0) * frac;
        var clamped = Math.max(-1, Math.min(1, sample));
        out.push(clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767));
        pos += ratio;
      }
      prevSample = input[input.length - 1];
      hasPrev = true;
      pos -= input.length;
      return Int16Array.from(out);
    };
  }

  function encodeUplinkPacket(int16Chunk) {
    var packet = new Uint8Array(1 + int16Chunk.length * 2);
    packet[0] = 0x03;
    var dv = new DataView(packet.buffer, 1);
    for (var i = 0; i < int16Chunk.length; i++) {
      dv.setInt16(i * 2, int16Chunk[i], true);
    }
    return packet;
  }

  function decodeDownlinkPcm(bytes, offset) {
    var start = offset || 0;
    var byteLen = bytes.byteLength - start;
    var sampleCount = Math.floor(byteLen / 2);
    if (sampleCount <= 0) return null;
    var dv = new DataView(bytes.buffer, bytes.byteOffset + start, sampleCount * 2);
    var out = new Float32Array(sampleCount);
    for (var i = 0; i < sampleCount; i++) {
      out[i] = dv.getInt16(i * 2, true) / 32768;
    }
    return out;
  }

  function buildWsUrl(rawUrl, deviceId, sessionId) {
    var loc = global.location || { protocol: "http:", host: "localhost" };
    var wsProto = loc.protocol === "https:" ? "wss:" : "ws:";
    if (rawUrl && /^wss?:\/\//i.test(rawUrl)) {
      return rawUrl;
    }
    var path = rawUrl && rawUrl.charAt(0) === "/"
      ? rawUrl
      : ("/api/lock/devices/" + encodeURIComponent(deviceId) + "/live/ws?session_id=" + encodeURIComponent(sessionId));
    return wsProto + "//" + loc.host + path;
  }

  // ==========================================================================
  // Singleton Player State
  // ==========================================================================
  var state = {
    open: false,
    seq: 0,
    portalEl: null,
    canvasEl: null,
    opts: null,

    // Session & transport
    phase: "idle", // idle | connecting | live | ended | erro
    statusText: "",
    errorText: "",
    deviceId: "",
    deviceName: "入户门智能门锁",
    streamId: "",
    sessionId: "",
    rotation: 0,
    sampleRate: DEFAULT_SAMPLE_RATE,
    maxDurationS: DEFAULT_MAX_DURATION_S,
    remainingS: DEFAULT_MAX_DURATION_S,
    fps: 0,
    supportsIntercom: true,
    hasFrame: false,
    isLandscape: false,

    ws: null,
    abortCtrl: null,
    countdownTimer: null,
    frameCountWindow: 0,
    fpsWindowStart: 0,
    decodingFrame: false,
    pendingJpeg: null,
    activeBlobUrls: new Set(),

    // Audio playback (0x02 downlink)
    audioCtx: null,
    muted: false,
    nextPlayTime: 0,

    // Microphone intercom (0x03 uplink)
    talking: false,
    micBusy: false,
    micStream: null,
    micSource: null,
    micProcessor: null,
    micSinkGain: null,
    downsampler: null,
    uplinkBuf: [],

    // Global lifecycle listeners
    boundVis: null,
    boundUnload: null,
    boundKey: null,
    boundFsChange: null,
  };

  function hasDom() {
    return typeof document !== "undefined" && document && document.body && typeof document.createElement === "function";
  }

  function notifyToast(msg) {
    if (state.opts && typeof state.opts.showToast === "function") {
      try {
        state.opts.showToast(msg);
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

  function syncBackStack(open) {
    var bs = global.SmartHomeUI && global.SmartHomeUI.backStack;
    if (!bs) return;
    if (open) {
      bs.push(BACKSTACK_KEY, function () { close("back"); });
    } else {
      bs.remove(BACKSTACK_KEY);
    }
  }

  function buildHeaders(isWrite) {
    var hdrs = {
      "X-Requested-With": "XMLHttpRequest",
    };
    if (state.opts && typeof state.opts.headers === "function") {
      try {
        Object.assign(hdrs, state.opts.headers(isWrite) || {});
      } catch (_) {}
    } else if (state.opts && state.opts.headers && typeof state.opts.headers === "object") {
      Object.assign(hdrs, state.opts.headers);
    }
    if (isWrite && !hdrs["Content-Type"]) {
      hdrs["Content-Type"] = "application/json";
    }
    return hdrs;
  }

  async function postJson(url, body, signal) {
    var hdrs = buildHeaders(true);
    if (state.opts && typeof state.opts.api === "function") {
      return await state.opts.api(url, {
        method: "POST",
        headers: hdrs,
        body: JSON.stringify(body || {}),
        signal: signal,
      });
    }
    var resp = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: hdrs,
      body: JSON.stringify(body || {}),
      signal: signal,
    });
    var data = resp.status === 204 ? {} : await resp.json().catch(function () { return null; });
    if (!resp.ok) {
      var err = new Error(errText(data, "请求失败 (" + resp.status + ")"));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function sendStopBeacon(deviceId, sessionId) {
    if (!deviceId || !sessionId) return;
    var url = "/api/lock/devices/" + encodeURIComponent(deviceId) + "/live/stop";
    var payloadStr = JSON.stringify({ session_id: sessionId });
    try {
      fetch(url, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        keepalive: true,
        headers: buildHeaders(true),
        body: payloadStr,
      }).catch(function () {});
    } catch (_) {
      if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
        try {
          navigator.sendBeacon(url, new Blob([payloadStr], { type: "application/json" }));
        } catch (_) {}
      }
    }
  }

  function revokeAllBlobs() {
    if (typeof URL === "undefined" || typeof URL.revokeObjectURL !== "function") {
      state.activeBlobUrls.clear();
      return;
    }
    state.activeBlobUrls.forEach(function (u) {
      try { URL.revokeObjectURL(u); } catch (_) {}
    });
    state.activeBlobUrls.clear();
  }

  function clearCountdown() {
    if (state.countdownTimer) {
      clearInterval(state.countdownTimer);
      state.countdownTimer = null;
    }
  }

  function ensureAudioContext() {
    var AudioCtx = global.AudioContext || global.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!state.audioCtx || state.audioCtx.state === "closed") {
      try {
        state.audioCtx = new AudioCtx();
      } catch (_) {
        state.audioCtx = null;
        return null;
      }
      state.nextPlayTime = 0;
    }
    if (state.audioCtx && state.audioCtx.state === "suspended" && typeof state.audioCtx.resume === "function") {
      try { state.audioCtx.resume().catch(function () {}); } catch (_) {}
    }
    return state.audioCtx;
  }

  function closeAudioContext() {
    var ctx = state.audioCtx;
    state.audioCtx = null;
    state.nextPlayTime = 0;
    if (ctx && ctx.state !== "closed" && typeof ctx.close === "function") {
      try { ctx.close().catch(function () {}); } catch (_) {}
    }
  }

  function stopIntercom() {
    state.talking = false;
    state.micBusy = false;
    state.downsampler = null;
    state.uplinkBuf = [];

    if (state.micProcessor) {
      try { state.micProcessor.onaudioprocess = null; } catch (_) {}
      try { state.micProcessor.disconnect(); } catch (_) {}
      state.micProcessor = null;
    }
    if (state.micSource) {
      try { state.micSource.disconnect(); } catch (_) {}
      state.micSource = null;
    }
    if (state.micSinkGain) {
      try { state.micSinkGain.disconnect(); } catch (_) {}
      state.micSinkGain = null;
    }
    if (state.micStream) {
      try {
        var tracks = typeof state.micStream.getTracks === "function" ? state.micStream.getTracks() : [];
        for (var i = 0; i < tracks.length; i++) {
          try { tracks[i].stop(); } catch (_) {}
        }
      } catch (_) {}
      state.micStream = null;
    }
    updateControlsUi();
  }

  function closeTransport(notifyBackend) {
    clearCountdown();
    stopIntercom();
    if (state.abortCtrl) {
      try { state.abortCtrl.abort(); } catch (_) {}
      state.abortCtrl = null;
    }
    var prevWs = state.ws;
    state.ws = null;
    if (prevWs) {
      try {
        prevWs.onopen = null;
        prevWs.onmessage = null;
        prevWs.onerror = null;
        prevWs.onclose = null;
        if (prevWs.readyState === 0 || prevWs.readyState === 1) {
          prevWs.close(1000, "client_close");
        }
      } catch (_) {}
    }
    var prevSid = state.sessionId;
    var prevDid = state.deviceId;
    state.sessionId = "";
    state.pendingJpeg = null;
    state.decodingFrame = false;
    if (notifyBackend && prevDid && prevSid) {
      sendStopBeacon(prevDid, prevSid);
    }
  }

  function exitNativeFullscreen() {
    if (!hasDom()) return;
    var fsEl = document.fullscreenElement || document.webkitFullscreenElement;
    if (!fsEl) return;
    try {
      if (typeof document.exitFullscreen === "function") {
        document.exitFullscreen().catch(function () {});
      } else if (typeof document.webkitExitFullscreen === "function") {
        document.webkitExitFullscreen();
      }
    } catch (_) {}
  }

  // ==========================================================================
  // Audio Downlink Playback (0x02 Int16 LE PCM -> AudioContext)
  // ==========================================================================
  function playDownlinkPcm(bytes) {
    if (state.muted || !state.open) return;
    var ctx = state.audioCtx;
    if (!ctx || ctx.state === "closed") return;
    if (ctx.state === "suspended") {
      try { ctx.resume().catch(function () {}); } catch (_) {}
    }
    var samples = decodeDownlinkPcm(bytes, 1);
    if (!samples || !samples.length) return;
    var sr = state.sampleRate || DEFAULT_SAMPLE_RATE;
    try {
      var audioBuf = ctx.createBuffer(1, samples.length, sr);
      audioBuf.getChannelData(0).set(samples);
      var src = ctx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(ctx.destination);

      var now = ctx.currentTime;
      // Drift clamp: keep latency tightly bounded (<250ms) while avoiding underrun clicks
      if (state.nextPlayTime < now + 0.015 || state.nextPlayTime > now + 0.24) {
        state.nextPlayTime = now + 0.045;
      }
      src.start(state.nextPlayTime);
      state.nextPlayTime += audioBuf.duration;
    } catch (_) {}
  }

  // ==========================================================================
  // Two-Way Voice Intercom (0x03 Int16 LE PCM 8000 Hz, 640B / 40ms chunks)
  // ==========================================================================
  async function startIntercom() {
    if (state.talking || state.micBusy) return;
    if (!state.supportsIntercom) {
      notifyToast("当前门锁暂不支持语音对讲");
      return;
    }
    if (!state.ws || state.ws.readyState !== 1) {
      notifyToast("请等待猫眼视频连接成功后再开启对讲");
      return;
    }
    var md = typeof navigator !== "undefined" ? navigator.mediaDevices : null;
    if (global.isSecureContext === false || !md || typeof md.getUserMedia !== "function") {
      notifyToast("语音对讲需在 HTTPS 域名访问下使用麦克风权限");
      return;
    }

    var mySeq = state.seq;
    state.micBusy = true;
    updateControlsUi();

    try {
      var stream = await md.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      });

      if (!state.open || mySeq !== state.seq || !state.ws || state.ws.readyState !== 1) {
        var staleTracks = typeof stream.getTracks === "function" ? stream.getTracks() : [];
        for (var t = 0; t < staleTracks.length; t++) {
          try { staleTracks[t].stop(); } catch (_) {}
        }
        state.micBusy = false;
        updateControlsUi();
        return;
      }

      var ctx = ensureAudioContext();
      if (!ctx) {
        throw new Error("当前浏览器不支持音频采集");
      }

      var source = ctx.createMediaStreamSource(stream);
      var processor = ctx.createScriptProcessor(2048, 1, 1);
      var sinkGain = ctx.createGain();
      sinkGain.gain.value = 0;

      var targetRate = state.sampleRate || DEFAULT_SAMPLE_RATE;
      state.downsampler = createDownsampler(ctx.sampleRate || 48000, targetRate);
      state.uplinkBuf = [];

      processor.onaudioprocess = function (audioEv) {
        if (!state.talking || !state.ws || state.ws.readyState !== 1) return;
        var input = audioEv.inputBuffer.getChannelData(0);
        if (!input || !input.length) return;
        var resampled = state.downsampler ? state.downsampler(input) : null;
        if (!resampled || !resampled.length) return;
        for (var i = 0; i < resampled.length; i++) {
          state.uplinkBuf.push(resampled[i]);
        }
        while (state.uplinkBuf.length >= UPLINK_CHUNK_SAMPLES) {
          var chunkArr = state.uplinkBuf.splice(0, UPLINK_CHUNK_SAMPLES);
          if (state.ws && state.ws.readyState === 1 && state.ws.bufferedAmount < 65536) {
            var pkt = encodeUplinkPacket(chunkArr);
            try { state.ws.send(pkt.buffer); } catch (_) {}
          }
        }
      };

      source.connect(processor);
      processor.connect(sinkGain);
      sinkGain.connect(ctx.destination);

      state.micStream = stream;
      state.micSource = source;
      state.micProcessor = processor;
      state.micSinkGain = sinkGain;
      state.talking = true;
      state.micBusy = false;
      updateControlsUi();
      notifyToast("已开启双向语音对讲");
    } catch (err) {
      stopIntercom();
      var name = err && err.name ? String(err.name) : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        notifyToast("未获得麦克风权限，请在浏览器设置中允许麦克风访问");
      } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
        notifyToast("未检测到可用麦克风设备");
      } else {
        notifyToast(errText(err, "无法启动语音对讲"));
      }
    }
  }

  function toggleIntercom() {
    if (state.talking) {
      stopIntercom();
      notifyToast("已结束语音对讲");
    } else {
      startIntercom();
    }
  }

  // ==========================================================================
  // Video Frame Canvas Renderer (0x01 JPEG with 0/90/180/270 upright rotation)
  // ==========================================================================
  function drawDrawableToCanvas(drawable, srcW, srcH) {
    var canvas = state.canvasEl;
    if (!canvas || !srcW || !srcH) return;
    var rot = state.rotation;
    var swapped = rot === 90 || rot === 270;
    var targetW = swapped ? srcH : srcW;
    var targetH = swapped ? srcW : srcH;
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    var ctx = canvas.getContext("2d");
    if (!ctx) return;

    if (rot === 0) {
      ctx.drawImage(drawable, 0, 0, targetW, targetH);
    } else {
      ctx.save();
      ctx.translate(targetW / 2, targetH / 2);
      ctx.rotate((rot * Math.PI) / 180);
      ctx.drawImage(drawable, -srcW / 2, -srcH / 2, srcW, srcH);
      ctx.restore();
    }

    // Track first frame + local FPS
    var now = Date.now();
    state.frameCountWindow += 1;
    if (!state.fpsWindowStart) state.fpsWindowStart = now;
    if (now - state.fpsWindowStart >= 1500) {
      var measured = Math.round((state.frameCountWindow * 1000) / (now - state.fpsWindowStart));
      state.fps = measured;
      state.frameCountWindow = 0;
      state.fpsWindowStart = now;
      updateHeaderStatusUi();
    }

    if (!state.hasFrame) {
      state.hasFrame = true;
      state.phase = "live";
      updateOverlayStateUi();
    }
  }

  function processNextJpegFrame() {
    if (state.decodingFrame || !state.pendingJpeg || !state.open) return;
    var jpegBytes = state.pendingJpeg;
    state.pendingJpeg = null;
    state.decodingFrame = true;

    var mySeq = state.seq;
    var blob = new Blob([jpegBytes], { type: "image/jpeg" });

    var finish = function () {
      state.decodingFrame = false;
      if (state.open && mySeq === state.seq && state.pendingJpeg) {
        processNextJpegFrame();
      }
    };

    if (typeof global.createImageBitmap === "function") {
      global.createImageBitmap(blob).then(function (bitmap) {
        try {
          if (state.open && mySeq === state.seq) {
            drawDrawableToCanvas(bitmap, bitmap.width, bitmap.height);
          }
        } finally {
          if (typeof bitmap.close === "function") {
            try { bitmap.close(); } catch (_) {}
          }
          finish();
        }
      }).catch(function () {
        finish();
      });
      return;
    }

    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function" || typeof Image === "undefined") {
      finish();
      return;
    }
    var blobUrl = URL.createObjectURL(blob);
    state.activeBlobUrls.add(blobUrl);
    var img = new Image();
    img.onload = function () {
      try {
        if (state.open && mySeq === state.seq) {
          drawDrawableToCanvas(img, img.naturalWidth || img.width, img.naturalHeight || img.height);
        }
      } finally {
        state.activeBlobUrls.delete(blobUrl);
        try { URL.revokeObjectURL(blobUrl); } catch (_) {}
        finish();
      }
    };
    img.onerror = function () {
      state.activeBlobUrls.delete(blobUrl);
      try { URL.revokeObjectURL(blobUrl); } catch (_) {}
      finish();
    };
    img.src = blobUrl;
  }

  function captureSnapshot() {
    if (!state.canvasEl || !state.hasFrame || !hasDom()) {
      notifyToast("当前尚未收到视频画面");
      return;
    }
    var pad = function (n) { return String(n).padStart(2, "0"); };
    var d = new Date();
    var filename =
      "lock_live_" + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + "_" +
      pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds()) + ".jpg";

    if (typeof state.canvasEl.toBlob === "function") {
      state.canvasEl.toBlob(function (blob) {
        if (!blob) {
          notifyToast("抓拍保存失败");
          return;
        }
        var url = URL.createObjectURL(blob);
        state.activeBlobUrls.add(url);
        var a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () {
          state.activeBlobUrls.delete(url);
          try { URL.revokeObjectURL(url); } catch (_) {}
        }, 4000);
        notifyToast("已保存当前猫眼画面");
      }, "image/jpeg", 0.92);
      return;
    }
    try {
      var dataUrl = state.canvasEl.toDataURL("image/jpeg", 0.92);
      var link = document.createElement("a");
      link.href = dataUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      notifyToast("已保存当前猫眼画面");
    } catch (_) {
      notifyToast("抓拍保存失败");
    }
  }

  function toggleLandscape() {
    if (!state.portalEl) return;
    state.isLandscape = !state.isLandscape;
    state.portalEl.classList.toggle("is-landscape", state.isLandscape);
    if (state.isLandscape) {
      if (typeof state.portalEl.requestFullscreen === "function") {
        try { state.portalEl.requestFullscreen().catch(function () {}); } catch (_) {}
      } else if (typeof state.portalEl.webkitRequestFullscreen === "function") {
        try { state.portalEl.webkitRequestFullscreen(); } catch (_) {}
      }
    } else {
      exitNativeFullscreen();
    }
    updateControlsUi();
  }

  // ==========================================================================
  // Session Connection Flow
  // ==========================================================================
  function startCountdownTimer() {
    clearCountdown();
    state.countdownTimer = setInterval(function () {
      if (!state.open || (state.phase !== "live" && state.phase !== "connecting")) {
        clearCountdown();
        return;
      }
      if (state.remainingS > 0) {
        state.remainingS -= 1;
        updateHeaderStatusUi();
      }
      if (state.remainingS <= 0) {
        clearCountdown();
        closeTransport(true);
        state.phase = "ended";
        state.errorText = "已达电池保护时长，实时连接已自动断开";
        updateOverlayStateUi();
      }
    }, 1000);
  }

  function handleWsBinary(arrayBuf) {
    if (!arrayBuf || arrayBuf.byteLength < 2) return;
    var bytes = new Uint8Array(arrayBuf);
    var tag = bytes[0];
    if (tag === 0x01) {
      state.pendingJpeg = bytes.subarray(1);
      processNextJpegFrame();
    } else if (tag === 0x02) {
      playDownlinkPcm(bytes);
    }
  }

  function handleWsJson(text) {
    var msg;
    try {
      msg = JSON.parse(text);
    } catch (_) {
      return;
    }
    if (!msg || typeof msg !== "object") return;
    var t = String(msg.type || "").toLowerCase();
    if (t === "init") {
      if (msg.rotation != null) state.rotation = normalizeRotation(msg.rotation);
      if (Number.isFinite(Number(msg.sample_rate)) && Number(msg.sample_rate) > 0) {
        state.sampleRate = Number(msg.sample_rate);
      }
      if (Number.isFinite(Number(msg.max_duration_s)) && Number(msg.max_duration_s) > 0) {
        state.maxDurationS = Math.round(Number(msg.max_duration_s));
        state.remainingS = state.maxDurationS;
      }
      updateHeaderStatusUi();
      return;
    }
    if (t === "stats") {
      if (Number.isFinite(Number(msg.fps))) state.fps = Math.round(Number(msg.fps));
      if (Number.isFinite(Number(msg.remaining_s))) {
        state.remainingS = Math.max(0, Math.round(Number(msg.remaining_s)));
      }
      updateHeaderStatusUi();
      return;
    }
    if (t === "closed") {
      var reasonText = formatClosedReason(msg.reason);
      closeTransport(false);
      state.phase = "ended";
      state.errorText = reasonText;
      updateOverlayStateUi();
    }
  }

  async function startSession() {
    var mySeq = ++state.seq;
    closeTransport(true);

    state.phase = "connecting";
    state.hasFrame = false;
    state.errorText = "";
    state.statusText = "正在唤醒门锁猫眼...";
    state.fps = 0;
    state.frameCountWindow = 0;
    state.fpsWindowStart = 0;
    state.remainingS = state.maxDurationS || DEFAULT_MAX_DURATION_S;
    updateOverlayStateUi();
    updateHeaderStatusUi();
    updateControlsUi();

    if (typeof AbortController === "function") {
      state.abortCtrl = new AbortController();
    }

    try {
      var body = {};
      if (state.streamId) body.stream_id = state.streamId;
      var res = await postJson(
        "/api/lock/devices/" + encodeURIComponent(state.deviceId) + "/live/start",
        body,
        state.abortCtrl ? state.abortCtrl.signal : undefined
      );
      if (!state.open || mySeq !== state.seq) {
        if (res && res.session_id) sendStopBeacon(state.deviceId, res.session_id);
        return;
      }
      if (!res || !res.session_id) {
        throw new Error((res && (res.message || res.detail)) || "未能建立实时猫眼会话");
      }

      state.sessionId = String(res.session_id);
      state.rotation = normalizeRotation(res.rotation != null ? res.rotation : res.rotation_deg);
      state.sampleRate = Number.isFinite(Number(res.sample_rate)) && Number(res.sample_rate) > 0
        ? Number(res.sample_rate)
        : DEFAULT_SAMPLE_RATE;
      state.maxDurationS = Number.isFinite(Number(res.max_duration_s)) && Number(res.max_duration_s) > 0
        ? Math.round(Number(res.max_duration_s))
        : DEFAULT_MAX_DURATION_S;
      state.remainingS = state.maxDurationS;
      state.supportsIntercom = res.supports_intercom !== false;

      var wsUrl = buildWsUrl(res.ws_url, state.deviceId, state.sessionId);
      if (typeof global.WebSocket !== "function") {
        throw new Error("当前浏览器不支持实时视频流连接");
      }
      var ws = new global.WebSocket(wsUrl);
      ws.binaryType = "arraybuffer";
      state.ws = ws;

      ws.onopen = function () {
        if (!state.open || mySeq !== state.seq || state.ws !== ws) return;
        state.statusText = "猫眼已唤醒，正在接收画面...";
        startCountdownTimer();
        updateOverlayStateUi();
        updateHeaderStatusUi();
        updateControlsUi();
      };

      ws.onmessage = function (ev) {
        if (!state.open || mySeq !== state.seq || state.ws !== ws) return;
        if (typeof ev.data === "string") {
          handleWsJson(ev.data);
        } else if (ev.data instanceof ArrayBuffer) {
          handleWsBinary(ev.data);
        } else if (typeof Blob !== "undefined" && ev.data instanceof Blob && typeof ev.data.arrayBuffer === "function") {
          ev.data.arrayBuffer().then(function (ab) {
            if (state.open && mySeq === state.seq && state.ws === ws) handleWsBinary(ab);
          }).catch(function () {});
        }
      };

      ws.onerror = function () {
        if (!state.open || mySeq !== state.seq || state.ws !== ws) return;
        closeTransport(true);
        state.phase = "error";
        state.errorText = "实时视频通道连接中断，请重试";
        updateOverlayStateUi();
      };

      ws.onclose = function (closeEv) {
        if (!state.open || mySeq !== state.seq || state.ws !== ws) return;
        var reason = closeEv && closeEv.reason ? formatClosedReason(closeEv.reason) : "";
        closeTransport(false);
        if (state.phase !== "ended" && state.phase !== "error") {
          state.phase = "ended";
          state.errorText = reason || "实时猫眼连接已断开";
          updateOverlayStateUi();
        }
      };
    } catch (err) {
      if (!state.open || mySeq !== state.seq) return;
      if (err && err.name === "AbortError") return;
      closeTransport(false);
      state.phase = "error";
      state.errorText = errText(err, "唤醒门锁猫眼失败，请确认门锁网络后重试");
      updateOverlayStateUi();
    }
  }

  // ==========================================================================
  // Portal DOM Rendering & Incremental UI Updates
  // ==========================================================================
  function updateHeaderStatusUi() {
    if (!state.portalEl) return;
    var pill = state.portalEl.querySelector("[data-lk-live-status]");
    if (!pill) return;
    pill.classList.remove("is-live", "is-warn", "is-ended");
    if (state.phase === "live") {
      pill.classList.add(state.remainingS <= 15 ? "is-warn" : "is-live");
      var fpsPart = state.fps > 0 ? (" · " + state.fps + "fps") : "";
      pill.textContent = "实时连线中 · 剩余 " + state.remainingS + "s" + fpsPart;
    } else if (state.phase === "connecting") {
      pill.textContent = "正在唤醒猫眼…";
    } else if (state.phase === "ended") {
      pill.classList.add("is-ended");
      pill.textContent = "连接已结束";
    } else {
      pill.classList.add("is-warn");
      pill.textContent = "连接异常";
    }
  }

  function updateOverlayStateUi() {
    if (!state.portalEl) return;
    var overlay = state.portalEl.querySelector("[data-lk-live-state]");
    if (!overlay) return;

    if (state.phase === "live" && state.hasFrame) {
      overlay.classList.add("is-hidden");
      overlay.innerHTML = "";
    } else if (state.phase === "connecting") {
      overlay.classList.remove("is-hidden");
      overlay.innerHTML =
        '<div class="lk-live-state-card">' +
          '<span class="lk-live-spinner" aria-hidden="true"></span>' +
          "<strong>" + esc(state.statusText || "正在唤醒门锁猫眼...") + "</strong>" +
          "<p>唤醒低功耗猫眼通常需要 2~5 秒，请稍候</p>" +
        "</div>";
    } else {
      overlay.classList.remove("is-hidden");
      overlay.innerHTML =
        '<div class="lk-live-state-card">' +
          '<span class="lk-live-state-ico">' + svg(state.phase === "error" ? "warn" : "video", 26) + "</span>" +
          "<strong>" + esc(state.errorText || "实时猫眼已结束") + "</strong>" +
          "<p>门锁猫眼采用电池供电，单次实时查看最长 " + esc(state.maxDurationS) + " 秒</p>" +
          '<button type="button" class="lk-live-retry-btn" data-lk-live-act="reconnect">' +
            svg("refresh", 16) + "<span>重新连接</span>" +
          "</button>" +
        "</div>";
    }
    updateHeaderStatusUi();
    updateControlsUi();
  }

  function updateControlsUi() {
    if (!state.portalEl) return;

    var muteBtn = state.portalEl.querySelector('[data-lk-live-act="toggle-mute"]');
    if (muteBtn) {
      muteBtn.classList.toggle("is-active", !state.muted);
      muteBtn.innerHTML =
        '<span class="lk-live-ctrl-ico">' + svg(state.muted ? "volumeOff" : "volumeOn", 20) + "</span>" +
        '<span class="lk-live-ctrl-lbl">' + (state.muted ? "声音已关" : "声音开启") + "</span>";
    }

    var talkBtn = state.portalEl.querySelector('[data-lk-live-act="toggle-talk"]');
    if (talkBtn) {
      var canTalk = Boolean(state.supportsIntercom && state.ws && state.ws.readyState === 1);
      talkBtn.disabled = !canTalk || state.micBusy;
      talkBtn.classList.toggle("is-talking", state.talking);
      talkBtn.innerHTML =
        '<span class="lk-live-ctrl-ico">' + svg(state.talking ? "mic" : "mic", 22) + "</span>" +
        '<span class="lk-live-ctrl-lbl">' +
          (state.micBusy ? "启动中…" : (state.talking ? "正在对讲 · 点击结束" : "开启对讲")) +
        "</span>";
    }

    var snapBtn = state.portalEl.querySelector('[data-lk-live-act="capture"]');
    if (snapBtn) {
      snapBtn.disabled = !state.hasFrame;
    }

    var fsBtn = state.portalEl.querySelector('[data-lk-live-act="toggle-landscape"]');
    if (fsBtn) {
      fsBtn.classList.toggle("is-active", state.isLandscape);
      fsBtn.innerHTML =
        '<span class="lk-live-ctrl-ico">' + svg(state.isLandscape ? "exitFullscreen" : "fullscreen", 19) + "</span>" +
        '<span class="lk-live-ctrl-lbl">' + (state.isLandscape ? "退出全屏" : "横屏全屏") + "</span>";
    }
  }

  function renderInitialPortal() {
    if (!hasDom()) return;
    var existing = document.getElementById(PORTAL_ID);
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    var portal = document.createElement("div");
    portal.id = PORTAL_ID;
    portal.className = "lk-live-portal";
    portal.setAttribute("role", "dialog");
    portal.setAttribute("aria-modal", "true");
    portal.setAttribute("aria-label", "门锁实时猫眼与语音对讲");

    var canUnlock = Boolean(state.opts && state.opts.canUnlock && typeof state.opts.onUnlockClick === "function");

    portal.innerHTML =
      '<header class="lk-live-header">' +
        '<div class="lk-live-title-group">' +
          '<strong class="lk-live-title">' + esc(state.deviceName) + "</strong>" +
          '<span class="lk-live-status-pill" data-lk-live-status="1">正在唤醒猫眼…</span>' +
        "</div>" +
        '<button type="button" class="lk-live-close" data-lk-live-act="close" aria-label="关闭实时猫眼">' +
          svg("close", 20) +
        "</button>" +
      "</header>" +

      '<div class="lk-live-stage">' +
        '<canvas class="lk-live-canvas" data-lk-live-canvas="1"></canvas>' +
        '<div class="lk-live-state-overlay" data-lk-live-state="1"></div>' +
      "</div>" +

      '<footer class="lk-live-footer">' +
        (canUnlock
          ? '<button type="button" class="lk-live-unlock-btn" data-lk-live-act="unlock">' +
              svg("lockOpen", 18) + "<span>授权开锁</span>" +
            "</button>"
          : "") +
        '<div class="lk-live-controls">' +
          '<button type="button" class="lk-live-ctrl-btn is-active" data-lk-live-act="toggle-mute">' +
            '<span class="lk-live-ctrl-ico">' + svg("volumeOn", 20) + "</span>" +
            '<span class="lk-live-ctrl-lbl">声音开启</span>' +
          "</button>" +
          '<button type="button" class="lk-live-ctrl-btn is-primary-talk" data-lk-live-act="toggle-talk" disabled>' +
            '<span class="lk-live-ctrl-ico">' + svg("mic", 22) + "</span>" +
            '<span class="lk-live-ctrl-lbl">开启对讲</span>' +
          "</button>" +
          '<button type="button" class="lk-live-ctrl-btn" data-lk-live-act="capture" disabled>' +
            '<span class="lk-live-ctrl-ico">' + svg("camera", 19) + "</span>" +
            '<span class="lk-live-ctrl-lbl">抓拍保存</span>' +
          "</button>" +
          '<button type="button" class="lk-live-ctrl-btn" data-lk-live-act="toggle-landscape">' +
            '<span class="lk-live-ctrl-ico">' + svg("fullscreen", 19) + "</span>" +
            '<span class="lk-live-ctrl-lbl">横屏全屏</span>' +
          "</button>" +
        "</div>" +
      "</footer>";

    portal.addEventListener("click", handlePortalClick);
    document.body.appendChild(portal);
    state.portalEl = portal;
    state.canvasEl = portal.querySelector("[data-lk-live-canvas]");
    document.body.classList.add("lk-live-open");
  }

  function handlePortalClick(ev) {
    var btn = ev.target && typeof ev.target.closest === "function"
      ? ev.target.closest("[data-lk-live-act]")
      : null;
    if (!btn || btn.disabled) return;
    var act = btn.dataset.lkLiveAct;

    if (act === "close") {
      close("user");
    } else if (act === "reconnect") {
      ensureAudioContext();
      startSession();
    } else if (act === "toggle-mute") {
      state.muted = !state.muted;
      if (!state.muted) ensureAudioContext();
      updateControlsUi();
    } else if (act === "toggle-talk") {
      toggleIntercom();
    } else if (act === "capture") {
      captureSnapshot();
    } else if (act === "toggle-landscape") {
      toggleLandscape();
    } else if (act === "unlock") {
      if (state.opts && typeof state.opts.onUnlockClick === "function") {
        try { state.opts.onUnlockClick(state.opts.activeCall || null); } catch (_) {}
      }
    }
  }

  function bindGlobalCleanupListeners() {
    if (!hasDom()) return;
    state.boundVis = function () {
      if (document.hidden && state.open) {
        close("visibility_hidden");
      }
    };
    document.addEventListener("visibilitychange", state.boundVis);

    state.boundUnload = function () {
      if (state.open) {
        close("unload");
      }
    };
    global.addEventListener("pagehide", state.boundUnload);
    global.addEventListener("beforeunload", state.boundUnload);

    state.boundKey = function (ev) {
      if (ev.key === "Escape" && state.open) {
        // Yield Escape to unlock confirm modal if stacked above us
        if (document.getElementById("lkUnlockConfirmModal")) return;
        ev.preventDefault();
        close("escape");
      }
    };
    document.addEventListener("keydown", state.boundKey);

    state.boundFsChange = function () {
      if (!state.open || !state.portalEl) return;
      var fsEl = document.fullscreenElement || document.webkitFullscreenElement;
      if (!fsEl && state.isLandscape) {
        state.isLandscape = false;
        state.portalEl.classList.remove("is-landscape");
        updateControlsUi();
      }
    };
    document.addEventListener("fullscreenchange", state.boundFsChange);
    document.addEventListener("webkitfullscreenchange", state.boundFsChange);
  }

  function unbindGlobalCleanupListeners() {
    if (hasDom()) {
      if (state.boundVis) {
        document.removeEventListener("visibilitychange", state.boundVis);
        state.boundVis = null;
      }
      if (state.boundKey) {
        document.removeEventListener("keydown", state.boundKey);
        state.boundKey = null;
      }
      if (state.boundFsChange) {
        document.removeEventListener("fullscreenchange", state.boundFsChange);
        document.removeEventListener("webkitfullscreenchange", state.boundFsChange);
        state.boundFsChange = null;
      }
    }
    if (typeof global.removeEventListener === "function" && state.boundUnload) {
      global.removeEventListener("pagehide", state.boundUnload);
      global.removeEventListener("beforeunload", state.boundUnload);
      state.boundUnload = null;
    }
  }

  // ==========================================================================
  // Public API
  // ==========================================================================
  function open(opts) {
    var o = opts || {};
    var deviceId = String(o.deviceId || o.device_id || "").trim();
    if (!deviceId) {
      notifyToast("未找到门锁设备标识，无法启动实时猫眼");
      return false;
    }
    if (state.open) {
      close("reopen");
    }

    state.open = true;
    state.opts = o;
    state.deviceId = deviceId;
    state.deviceName = String(o.deviceName || o.device_name || "入户门智能门锁").trim() || "入户门智能门锁";
    state.streamId = String(o.streamId || o.stream_id || "").trim();
    state.muted = false;
    state.isLandscape = false;
    state.hasFrame = false;
    state.rotation = 0;
    state.sampleRate = DEFAULT_SAMPLE_RATE;
    state.maxDurationS = DEFAULT_MAX_DURATION_S;
    state.remainingS = DEFAULT_MAX_DURATION_S;
    state.supportsIntercom = true;

    // Unlock AudioContext synchronously inside user click/tap gesture (required on iOS Safari)
    ensureAudioContext();

    renderInitialPortal();
    bindGlobalCleanupListeners();
    syncBackStack(true);
    startSession();
    return true;
  }

  function close() {
    if (!state.open && !state.portalEl) return;
    state.open = false;
    state.seq += 1;

    closeTransport(true);
    closeAudioContext();
    revokeAllBlobs();
    exitNativeFullscreen();
    unbindGlobalCleanupListeners();
    syncBackStack(false);

    if (state.portalEl) {
      state.portalEl.removeEventListener("click", handlePortalClick);
      if (state.portalEl.parentNode) {
        state.portalEl.parentNode.removeChild(state.portalEl);
      }
    }
    state.portalEl = null;
    state.canvasEl = null;
    state.opts = null;
    state.phase = "idle";
    state.isLandscape = false;
    state.hasFrame = false;
    if (hasDom()) {
      document.body.classList.remove("lk-live-open");
    }
  }

  function isOpen() {
    return Boolean(state.open);
  }

  var LockLivePlayer = {
    open: open,
    close: close,
    isOpen: isOpen,
  };

  global.LockLivePlayer = LockLivePlayer;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      LockLivePlayer: LockLivePlayer,
      createDownsampler: createDownsampler,
      encodeUplinkPacket: encodeUplinkPacket,
      decodeDownlinkPcm: decodeDownlinkPcm,
      formatClosedReason: formatClosedReason,
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
