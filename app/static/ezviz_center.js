/* Ezviz Smart Camera Center — P1..P6 + Player Lifecycle State Machine, Independent Audio & Exponential Backoff */
(function () {
  "use strict";

  const BACKOFF_MS = [1000, 2000, 4000, 8000];
  const MAX_DIAG_LOGS = 80;
  const PLAYER_SDK_VERSION = "ezc-hybrid-mjpeg-mp3/2.0";

  const state = {
    cameras: [],
    cloudConfigured: false,
    apiCallsToday: 0,
    activeCameraId: null,
    viewMode: "single", // "single" | "multi"
    subTab: "ptz", // "ptz" | "captures" | "events" | "more"

    // Player Lifecycle State Machine:
    // uninitialized | connecting | buffering | playing | reconnecting | paused | offline | network_error | auth_error | unsupported | stopped
    playerState: "uninitialized",
    playerErrorText: "",
    instanceId: null,
    initCount: 0,
    playStartedAt: 0,
    firstFrameMs: null,
    reconnectAttempt: 0,
    reconnectTimer: null,
    stallTimer: null,
    wasPlayingBeforeHide: false,

    // Video & Independent Audio State
    quality: "sub", // "sub" | "hd"
    audioState: "muted", // "muted" | "enabling" | "unmuted" | "unsupported"
    audioEl: null,
    audioCamId: null,
    audioClickTs: 0,
    streamInfoByCam: {},

    // Unified Fullscreen Manager State
    fullscreenMode: "none", // "none" | "native" | "app"
    savedScrollY: 0,
    fsControlsTimer: null,

    // PTZ & Data
    ptzSpeed: 1,
    activePtzDir: null,
    captures: [],
    events: [],
    unreadEvents: 0,
    templates: [],
    loadingAction: false,
    diagLogs: [],
    deps: null,
  };

  function esc(v) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.escHtml === "function") {
      return window.SmartHomeUI.escHtml(v);
    }
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function scrubText(v) {
    return String(v == null ? "" : v)
      .replace(/(accessToken|appSecret|password|token|authorization)=([^&\s]+)/gi, "$1=***")
      .replace(/rtsp:\/\/[^@\s]+@/gi, "rtsp://***@");
  }

  function logDiag(event, detail = "") {
    const cam = currentCamera();
    const sinfo = cam ? state.streamInfoByCam[`${cam.id}:${state.quality}`] : null;
    const entry = {
      ts: new Date().toISOString().slice(11, 23),
      cameraId: cam ? cam.id : "-",
      instanceId: state.instanceId || "-",
      initCount: state.initCount,
      sdk: PLAYER_SDK_VERSION,
      protocol: sinfo ? sinfo.protocol : "RTSP/LAN -> MJPEG + MP3",
      video: sinfo ? `${sinfo.video_codec} ${sinfo.resolution}` : state.quality,
      audio: sinfo ? (sinfo.has_audio ? `${sinfo.audio_codec}->mp3` : "none") : "pending",
      state: state.playerState,
      audioState: state.audioState,
      firstFrameMs: state.firstFrameMs,
      reconnectAttempt: state.reconnectAttempt,
      event,
      detail: scrubText(detail),
    };
    state.diagLogs.push(entry);
    if (state.diagLogs.length > MAX_DIAG_LOGS) {
      state.diagLogs.splice(0, state.diagLogs.length - MAX_DIAG_LOGS);
    }
    const pre = document.getElementById("ezcDiagPre");
    if (pre) pre.textContent = formatDiagText();
  }

  function formatDiagText() {
    return state.diagLogs
      .slice(-30)
      .reverse()
      .map((e) => `[${e.ts}] #${e.initCount} ${e.cameraId} (${e.state}/${e.audioState}) ${e.event}${e.firstFrameMs != null ? ` ttff=${e.firstFrameMs}ms` : ""}${e.detail ? ` — ${e.detail}` : ""}`)
      .join("\n");
  }

  function apiCall(path, options = {}) {
    const mergedHeaders = Object.assign(
      options.body !== undefined ? { "Content-Type": "application/json" } : {},
      options.headers || {}
    );
    const mergedOptions = Object.assign({}, options, { headers: mergedHeaders });
    if (state.deps && typeof state.deps.api === "function") {
      return state.deps.api(path, mergedOptions);
    }
    return fetch(path, Object.assign({}, mergedOptions, { credentials: "same-origin" }))
      .then(async (r) => {
        const data = await r.json().catch(() => ({}));
        if (!r.ok) {
          const detail = Array.isArray(data.detail)
            ? data.detail.map((d) => d.msg || JSON.stringify(d)).join("; ")
            : (typeof data.detail === "string" ? data.detail : `请求失败 (${r.status})`);
          const err = new Error(detail);
          err.status = r.status;
          throw err;
        }
        return data;
      });
  }

  function toast(msg) {
    if (state.deps && typeof state.deps.showToast === "function") {
      const text = typeof msg === "string" ? msg : (msg && msg.message ? String(msg.message) : JSON.stringify(msg));
      state.deps.showToast(text);
    }
  }

  function currentCamera() {
    if (!state.cameras.length) return null;
    const found = state.cameras.find((c) => c.id === state.activeCameraId);
    if (found) return found;
    state.activeCameraId = state.cameras[0].id;
    return state.cameras[0];
  }

  function isActivePlaybackState() {
    return state.playerState === "connecting" || state.playerState === "buffering" || state.playerState === "playing" || state.playerState === "reconnecting";
  }

  function clearReconnectTimer() {
    if (state.reconnectTimer) {
      clearTimeout(state.reconnectTimer);
      state.reconnectTimer = null;
    }
    if (state.stallTimer) {
      clearTimeout(state.stallTimer);
      state.stallTimer = null;
    }
  }

  // --- Independent Audio Controller (NEVER touches video <img> or player lifecycle!) ---
  function syncAudioButtonUI() {
    const btn = document.getElementById("ezcAudioBtn");
    if (!btn) return;
    if (state.audioState === "unsupported") {
      btn.classList.remove("is-on");
      btn.disabled = true;
      btn.textContent = "🔇 无音频";
      btn.title = "当前视频流不包含音频";
    } else if (state.audioState === "enabling") {
      btn.classList.add("is-on");
      btn.disabled = false;
      btn.textContent = "🔉 开启中…";
    } else if (state.audioState === "unmuted") {
      btn.classList.add("is-on");
      btn.disabled = false;
      btn.textContent = "🔊 声音开";
    } else {
      btn.classList.remove("is-on");
      btn.disabled = false;
      btn.textContent = "🔇 静音";
    }
  }

  function destroyAudio(reason = "destroy") {
    const prev = state.audioState;
    if (state.audioEl) {
      const a = state.audioEl;
      state.audioEl = null;
      state.audioCamId = null;
      a.onerror = null;
      a.oncanplay = null;
      a.onplaying = null;
      try {
        a.pause();
        a.removeAttribute("src");
        a.load();
      } catch (_) {}
    }
    if (state.audioState !== "unsupported") {
      state.audioState = "muted";
    }
    if (prev === "unmuted" || prev === "enabling") {
      logDiag("audio_destroyed", reason);
    }
    syncAudioButtonUI();
  }

  function stopAudio(reason = "user_mute") {
    // Keep warm audio element muted during active live playback for <5ms instant re-unmute!
    if (reason === "user_mute" && state.audioEl && isActivePlaybackState()) {
      state.audioEl.muted = true;
      state.audioState = "muted";
      logDiag("audio_muted", "instant_mute_warm_reuse");
      syncAudioButtonUI();
      return;
    }
    destroyAudio(reason);
  }

  function startAudio(cam) {
    if (!cam || !cam.online || cam.privacy_mask) return;
    const clickTs = performance.now();
    state.audioClickTs = clickTs;

    const sinfo = state.streamInfoByCam[`${cam.id}:${state.quality}`];
    if (sinfo && sinfo.has_audio === false) {
      state.audioState = "unsupported";
      syncAudioButtonUI();
      toast("当前视频流不包含音频");
      logDiag("audio_unsupported", "stream-info reports has_audio=false");
      return;
    }

    // Fast path: reuse warm audio track for the same camera (<5ms!)
    if (state.audioEl && state.audioCamId === cam.id && !state.audioEl.error && state.audioEl.readyState >= 2) {
      state.audioEl.muted = false;
      state.audioEl.volume = 1.0;
      const p = state.audioEl.play();
      if (p && typeof p.catch === "function") p.catch(() => {});
      state.audioState = "unmuted";
      syncAudioButtonUI();
      const elapsed = Math.round(performance.now() - clickTs);
      logDiag("audio_unmuted_instant", `reuse=true elapsed=${elapsed}ms`);
      return;
    }

    destroyAudio("restart");
    state.audioState = "enabling";
    syncAudioButtonUI();
    logDiag("audio_enabling", `cam=${cam.id} cold_connect=true`);

    const a = new Audio();
    a.preload = "none";
    a.muted = false;
    a.volume = 1.0;
    a.src = `/api/ezviz/${encodeURIComponent(cam.id)}/live.mp3?t=${Date.now()}`;
    state.audioEl = a;
    state.audioCamId = cam.id;

    a.oncanplay = () => {
      if (state.audioEl !== a) return;
      const canplayMs = Math.round(performance.now() - clickTs);
      logDiag("audio_canplay", `canplay=${canplayMs}ms`);
    };
    a.onplaying = () => {
      if (state.audioEl !== a) return;
      const playMs = Math.round(performance.now() - clickTs);
      state.audioState = "unmuted";
      syncAudioButtonUI();
      logDiag("audio_unmuted", `click_to_sound=${playMs}ms`);
    };
    a.onerror = () => {
      if (state.audioEl !== a) return;
      // Audio failure MUST NEVER interrupt or destroy the video player!
      destroyAudio("audio_stream_error");
      toast("音频开启失败，视频画面继续播放");
      logDiag("audio_error", "live.mp3 playback error (video preserved)");
    };
    const p = a.play();
    if (p && typeof p.catch === "function") {
      p.catch((err) => {
        if (state.audioEl !== a) return;
        destroyAudio("autoplay_blocked");
        toast("浏览器限制声音播放，请再次点击开启声音");
        logDiag("audio_error", `play() rejected: ${err && err.name ? err.name : "blocked"}`);
      });
    }
  }

  // --- Unified Cross-Platform Fullscreen Manager (Native + iPhone/PWA Immersive Fallback) ---
  function isIOSDevice() {
    const ua = navigator.userAgent || "";
    return /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }

  function clearFsControlsTimer() {
    if (state.fsControlsTimer) {
      clearTimeout(state.fsControlsTimer);
      state.fsControlsTimer = null;
    }
  }

  function scheduleFsControlsHide(stage) {
    clearFsControlsTimer();
    if (!stage || state.fullscreenMode === "none") return;
    stage.classList.remove("is-controls-hidden");
    state.fsControlsTimer = setTimeout(() => {
      if (state.fullscreenMode !== "none" && stage.isConnected) {
        stage.classList.add("is-controls-hidden");
      }
    }, 4000);
  }

  function syncFullscreenButtonUI() {
    const btn = document.getElementById("ezcFsBtn");
    if (!btn) return;
    const active = state.fullscreenMode !== "none";
    btn.classList.toggle("is-on", active);
    btn.textContent = active ? "✕ 退出全屏" : "⛶ 全屏";
  }

  function syncLandscapeRotation() {
    const stage = document.getElementById("ezcStage");
    if (!stage) return;
    if (state.fullscreenMode !== "app") {
      stage.classList.remove("is-rotated-landscape");
      return;
    }
    // Only apply 90-degree simulated landscape when the physical viewport is still portrait.
    // If user physically rotates phone to landscape, auto-adapt without double rotation!
    const isPortrait = window.innerHeight > window.innerWidth;
    stage.classList.toggle("is-rotated-landscape", isPortrait);
  }

  function tryLockLandscape() {
    try {
      if (screen.orientation && typeof screen.orientation.lock === "function") {
        const p = screen.orientation.lock("landscape");
        if (p && typeof p.catch === "function") p.catch(() => {});
      }
    } catch (_) {}
  }

  function tryUnlockOrientation() {
    try {
      if (screen.orientation && typeof screen.orientation.unlock === "function") {
        screen.orientation.unlock();
      }
    } catch (_) {}
  }

  function enterAppFullscreen(stage) {
    if (!stage) return;
    state.savedScrollY = window.scrollY || document.documentElement.scrollTop || 0;
    state.fullscreenMode = "app";
    stage.classList.add("is-app-fullscreen");
    document.body.classList.add("ezc-fullscreen-open");
    syncLandscapeRotation();
    syncFullscreenButtonUI();
    scheduleFsControlsHide(stage);
    logDiag("fullscreen_enter", `mode=app_landscape rotated=${stage.classList.contains("is-rotated-landscape")}`);
  }

  function exitFullscreen() {
    clearFsControlsTimer();
    const stage = document.getElementById("ezcStage");
    const prevMode = state.fullscreenMode;
    tryUnlockOrientation();
    if (prevMode === "native") {
      const exitFn = document.exitFullscreen || document.webkitExitFullscreen;
      if (exitFn && (document.fullscreenElement || document.webkitFullscreenElement)) {
        try {
          const r = exitFn.call(document);
          if (r && typeof r.catch === "function") r.catch(() => {});
        } catch (_) {}
      }
    }
    state.fullscreenMode = "none";
    if (stage) {
      stage.classList.remove("is-app-fullscreen", "is-rotated-landscape", "is-controls-hidden");
    }
    document.body.classList.remove("ezc-fullscreen-open");
    if (prevMode === "app" && state.savedScrollY > 0) {
      window.scrollTo(0, state.savedScrollY);
    }
    syncFullscreenButtonUI();
    if (prevMode !== "none") {
      logDiag("fullscreen_exit", `prev_mode=${prevMode}`);
    }
  }

  function toggleFullscreen(stage) {
    if (!stage) return;
    if (state.fullscreenMode !== "none") {
      exitFullscreen();
      return;
    }
    // Tier 1: Native Fullscreen + Screen Orientation Landscape Lock (Android Chrome / Desktop)
    // Tier 2: iPhone Safari / iOS PWA / fallback -> In-App Simulated 90deg Landscape Fullscreen
    const reqFn = !isIOSDevice() ? (stage.requestFullscreen || stage.webkitRequestFullscreen) : null;
    if (reqFn) {
      try {
        const ret = reqFn.call(stage);
        if (ret && typeof ret.then === "function") {
          ret.then(() => {
            state.fullscreenMode = "native";
            tryLockLandscape();
            syncFullscreenButtonUI();
            scheduleFsControlsHide(stage);
            logDiag("fullscreen_enter", "mode=native_landscape");
          }).catch((err) => {
            logDiag("fullscreen_native_fallback", err && err.message ? err.message : "rejected");
            enterAppFullscreen(stage);
          });
        } else {
          state.fullscreenMode = "native";
          tryLockLandscape();
          syncFullscreenButtonUI();
          scheduleFsControlsHide(stage);
          logDiag("fullscreen_enter", "mode=native_webkit_landscape");
        }
        return;
      } catch (err) {
        logDiag("fullscreen_native_fallback", err && err.message ? err.message : "exception");
      }
    }
    enterAppFullscreen(stage);
  }

  function onNativeFullscreenChange() {
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement;
    const stage = document.getElementById("ezcStage");
    if (!fsEl && state.fullscreenMode === "native") {
      clearFsControlsTimer();
      tryUnlockOrientation();
      state.fullscreenMode = "none";
      if (stage) stage.classList.remove("is-controls-hidden");
      syncFullscreenButtonUI();
      logDiag("fullscreen_exit", "browser_native_exit");
    }
  }
  document.addEventListener("fullscreenchange", onNativeFullscreenChange);
  document.addEventListener("webkitfullscreenchange", onNativeFullscreenChange);
  window.addEventListener("resize", syncLandscapeRotation);
  window.addEventListener("orientationchange", syncLandscapeRotation);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.fullscreenMode === "app") {
      exitFullscreen();
    }
  });

  async function ensureStreamInfo(cam) {
    if (!cam || !cam.online || cam.privacy_mask) return null;
    const key = `${cam.id}:${state.quality}`;
    if (state.streamInfoByCam[key]) return state.streamInfoByCam[key];
    try {
      const info = await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/stream-info?quality=${state.quality}`);
      state.streamInfoByCam[key] = info;
      if (info && info.has_audio === false) {
        state.audioState = "unsupported";
        syncAudioButtonUI();
      } else if (state.audioState === "unsupported") {
        state.audioState = "muted";
        syncAudioButtonUI();
      }
      logDiag("stream_info", `${info.video_codec} ${info.resolution} audio=${info.has_audio ? info.audio_codec : "none"}`);
      return info;
    } catch (_) {
      return null;
    }
  }

  // --- In-place Player Status Overlay & Badge Patching (zero DOM teardown!) ---
  function syncPlayerOverlayUI() {
    const badge = document.getElementById("ezcLiveBadge");
    const overlay = document.getElementById("ezcStatusOverlay");
    const playBtn = document.getElementById("ezcPlayToggleBtn");
    const cam = currentCamera();

    if (badge && cam) {
      const isPriv = cam.privacy_mask === true;
      badge.className = `ezc-stage-badge${isPriv ? " is-privacy" : (state.playerState === "playing" ? " is-live" : "")}`;
      let txt = "在线";
      if (isPriv) txt = "隐私遮蔽中";
      else if (!cam.online) txt = "设备离线";
      else if (state.playerState === "playing") txt = `LIVE · ${state.quality === "hd" ? "2.5K高清" : "流畅"}`;
      else if (state.playerState === "connecting" || state.playerState === "buffering") txt = "连接中…";
      else if (state.playerState === "reconnecting") txt = `恢复连接 (${state.reconnectAttempt}/${BACKOFF_MS.length})`;
      else if (state.playerState === "network_error") txt = "连接中断";
      else if (state.playerState === "auth_error") txt = "鉴权失败";
      badge.innerHTML = `<span class="ezc-dot"></span><span>${txt}</span>`;
    }

    if (playBtn) {
      const active = isActivePlaybackState();
      playBtn.className = `ezc-bar-btn${active ? " is-on" : ""}`;
      playBtn.textContent = active ? "⏸ 停止" : "▶ 直播";
    }

    if (!overlay) return;
    if (state.playerState === "connecting" || state.playerState === "buffering") {
      overlay.hidden = false;
      overlay.innerHTML = `<div class="ezc-spinner"></div><span>正在建立实时视频连接…</span>`;
    } else if (state.playerState === "reconnecting") {
      overlay.hidden = false;
      overlay.innerHTML = `<div class="ezc-spinner"></div><span>正在恢复连接（第 ${state.reconnectAttempt}/${BACKOFF_MS.length} 次）…</span>`;
    } else if (state.playerState === "network_error" || state.playerState === "auth_error" || state.playerState === "unsupported") {
      overlay.hidden = false;
      overlay.innerHTML = `<div>${esc(state.playerErrorText || "实时画面连接异常")}</div>`;
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "ezc-shield-btn";
      retry.textContent = "重新连接";
      retry.addEventListener("click", () => {
        const c = currentCamera();
        if (c) startLivePlayback(c, { resetBackoff: true });
      });
      overlay.append(retry);
    } else {
      overlay.hidden = true;
    }
  }

  function destroyPlayer(reason = "stop", nextState = "stopped") {
    if (state.fullscreenMode !== "none") exitFullscreen();
    clearReconnectTimer();
    destroyAudio(reason);
    const hadInstance = Boolean(state.instanceId);
    const root = document.getElementById("ezvizGrid");
    if (root) {
      root.querySelectorAll("img[data-ezc-live]").forEach((node) => {
        node.onload = null;
        node.onerror = null;
        node.removeAttribute("src");
      });
    }
    state.playerState = nextState;
    state.reconnectAttempt = 0;
    if (hadInstance) {
      logDiag("destroy", `reason=${reason} next=${nextState}`);
    }
    state.instanceId = null;
    syncPlayerOverlayUI();
  }

  function scheduleReconnect(cam, reason) {
    if (!cam || !cam.online || cam.privacy_mask) {
      destroyPlayer("non_recoverable", cam && !cam.online ? "offline" : "stopped");
      render();
      return;
    }
    if (document.hidden || document.body.dataset.view !== "ezviz") {
      destroyPlayer("background_stop", "paused");
      return;
    }
    if (state.reconnectTimer) return; // Prevent concurrent reconnect tasks!

    if (state.reconnectAttempt >= BACKOFF_MS.length) {
      state.playerState = "network_error";
      state.playerErrorText = `多次重连未恢复（${reason}），请检查摄像头网络后手动重连`;
      logDiag("reconnect_exhausted", reason);
      syncPlayerOverlayUI();
      return;
    }

    const delay = BACKOFF_MS[state.reconnectAttempt];
    state.reconnectAttempt += 1;
    state.playerState = "reconnecting";
    logDiag("reconnect_scheduled", `attempt=${state.reconnectAttempt}/${BACKOFF_MS.length} delay=${delay}ms reason=${reason}`);
    syncPlayerOverlayUI();

    state.reconnectTimer = setTimeout(() => {
      state.reconnectTimer = null;
      const latest = currentCamera();
      if (!latest || latest.id !== cam.id || !latest.online || latest.privacy_mask) return;
      if (state.playerState !== "reconnecting") return;
      attachLiveVideoStream(latest, /* isReconnect */ true);
    }, delay);
  }

  function attachLiveVideoStream(cam, isReconnect = false) {
    const img = document.getElementById("ezcLiveImg");
    if (!img) {
      render();
      return;
    }
    clearReconnectTimer();
    if (!isReconnect) {
      state.initCount += 1;
      state.instanceId = `ezp-${cam.id}-${state.initCount}`;
      state.firstFrameMs = null;
      state.playerState = "connecting";
    }
    state.playStartedAt = performance.now();
    const myInstance = state.instanceId;
    logDiag(isReconnect ? "reconnect_try" : "init", `quality=${state.quality}`);
    syncPlayerOverlayUI();

    // Timeout guard if no first frame arrives within 12s
    state.stallTimer = setTimeout(() => {
      if (state.instanceId !== myInstance) return;
      if (state.playerState === "connecting" || state.playerState === "buffering" || state.playerState === "reconnecting") {
        logDiag("connect_timeout", "12s without first frame");
        scheduleReconnect(cam, "首帧加载超时");
      }
    }, 12000);

    img.onload = () => {
      if (state.instanceId !== myInstance || !img.isConnected) return;
      if (state.stallTimer) {
        clearTimeout(state.stallTimer);
        state.stallTimer = null;
      }
      if (state.firstFrameMs === null) {
        state.firstFrameMs = Math.round(performance.now() - state.playStartedAt);
        logDiag("first_frame", `ttff=${state.firstFrameMs}ms`);
      }
      state.playerState = "playing";
      state.reconnectAttempt = 0;
      state.playerErrorText = "";
      syncPlayerOverlayUI();
    };

    img.onerror = () => {
      if (state.instanceId !== myInstance || !img.isConnected) return;
      if (state.stallTimer) {
        clearTimeout(state.stallTimer);
        state.stallTimer = null;
      }
      scheduleReconnect(cam, "视频流连接中断");
    };

    img.src = `/api/ezviz/${encodeURIComponent(cam.id)}/live.mjpeg?quality=${state.quality}&t=${Date.now()}`;
  }

  function startLivePlayback(cam, { resetBackoff = true } = {}) {
    if (!cam) return;
    if (cam.privacy_mask === true) {
      toast("镜头遮蔽已开启，请先关闭隐私遮蔽");
      return;
    }
    if (!cam.online) {
      state.playerState = "offline";
      syncPlayerOverlayUI();
      toast(`${cam.name} 当前离线`);
      return;
    }
    clearReconnectTimer();
    if (resetBackoff) {
      state.reconnectAttempt = 0;
      state.playerErrorText = "";
    }
    state.playerState = "connecting";
    ensureStreamInfo(cam);
    render();
    attachLiveVideoStream(cam, false);
  }

  async function stopPtzIfActive() {
    if (!state.activePtzDir) return;
    const dir = state.activePtzDir;
    state.activePtzDir = null;
    const cam = currentCamera();
    if (!cam) return;
    document.querySelectorAll(".ezc-ptz-btn.is-pressing").forEach((b) => b.classList.remove("is-pressing"));
    try {
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/stop`, {
        method: "POST",
        body: JSON.stringify({ direction: dir }),
      });
    } catch (_) {}
  }

  // Page visibility / network online lifecycle hooks
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stopPtzIfActive();
      state.wasPlayingBeforeHide = isActivePlaybackState();
      if (state.wasPlayingBeforeHide) {
        destroyPlayer("page_hidden", "paused");
      }
    } else if (state.wasPlayingBeforeHide && document.body.dataset.view === "ezviz") {
      state.wasPlayingBeforeHide = false;
      const cam = currentCamera();
      if (cam && cam.online && !cam.privacy_mask) {
        logDiag("foreground_resume", "resuming live playback");
        startLivePlayback(cam, { resetBackoff: true });
      }
    }
  });
  window.addEventListener("online", () => {
    if (document.body.dataset.view !== "ezviz") return;
    if (state.playerState === "network_error" || state.playerState === "reconnecting") {
      const cam = currentCamera();
      if (cam && cam.online && !cam.privacy_mask) {
        logDiag("network_online", "auto-reconnecting");
        startLivePlayback(cam, { resetBackoff: true });
      }
    }
  });
  window.addEventListener("pagehide", () => {
    stopPtzIfActive();
    destroyPlayer("pagehide", "stopped");
  });
  window.addEventListener("blur", () => {
    stopPtzIfActive();
  });

  async function refreshStatus(force = false) {
    try {
      const data = await apiCall(`/api/ezviz${force ? "?force=1" : ""}`);
      updateFromModel(data);
      if (state.deps && state.deps.model) {
        state.deps.model.ezviz = data;
      }
      if (state.deps && typeof state.deps.onStatusUpdated === "function") {
        state.deps.onStatusUpdated(data);
      }
    } catch (err) {
      toast(err.message || "刷新摄像头状态失败");
    }
  }

  async function loadCaptures() {
    const cam = currentCamera();
    if (!cam) return;
    try {
      const data = await apiCall(`/api/ezviz/captures?camera_id=${encodeURIComponent(cam.id)}&limit=24`);
      state.captures = Array.isArray(data.captures) ? data.captures : [];
      if (!isActivePlaybackState()) render();
      else patchSubPanel();
    } catch (_) {}
  }

  async function loadEvents(sync = false) {
    const cam = currentCamera();
    if (!cam) return;
    try {
      const data = await apiCall(`/api/ezviz/events?camera_id=${encodeURIComponent(cam.id)}&limit=30&sync=${sync ? 1 : 0}`);
      state.events = Array.isArray(data.events) ? data.events : [];
      state.unreadEvents = Number(data.unread_count || 0);
      if (!isActivePlaybackState()) render();
      else patchSubPanel();
    } catch (_) {}
  }

  async function loadTemplates() {
    if (state.templates.length) return;
    try {
      const data = await apiCall("/api/ezviz/templates");
      state.templates = Array.isArray(data.templates) ? data.templates : [];
      if (!isActivePlaybackState()) render();
      else patchSubPanel();
    } catch (_) {}
  }

  function updateFromModel(data) {
    if (!data || !Array.isArray(data.cameras)) return;
    state.cameras = data.cameras;
    state.cloudConfigured = Boolean(data.cloud_configured);
    state.apiCallsToday = Number(data.api_calls_today || 0);
    if (!state.activeCameraId && state.cameras.length) {
      state.activeCameraId = state.cameras[0].id;
    }
    const summaryEl = document.getElementById("ezvizSummary");
    if (summaryEl) {
      const online = state.cameras.filter((c) => c.online).length;
      const priv = state.cameras.filter((c) => c.privacy_mask === true).length;
      const armed = state.cameras.filter((c) => c.defence === true).length;
      const parts = [`${online}/${state.cameras.length} 路在线`];
      if (priv > 0) parts.push(`${priv} 路隐私遮蔽`);
      if (armed > 0) parts.push(`${armed} 路布防中`);
      parts.push(state.cloudConfigured ? "本地流+萤石云控制" : "本地局域网直连");
      summaryEl.textContent = parts.join(" · ");
    }
    const activeCam = currentCamera();
    if (isActivePlaybackState() && activeCam && activeCam.online && !activeCam.privacy_mask) {
      // NEVER destroy active live player DOM during 10s background poll!
      syncPlayerOverlayUI();
      return;
    }
    if (isActivePlaybackState() && activeCam && (activeCam.privacy_mask || !activeCam.online)) {
      destroyPlayer(activeCam.privacy_mask ? "privacy_enabled" : "device_offline", activeCam.privacy_mask ? "stopped" : "offline");
    }
    render();
  }

  function buildStage(cam, isMulti = false) {
    const stage = document.createElement("div");
    stage.className = "ezc-stage";
    stage.id = isMulti ? "" : "ezcStage";

    const badge = document.createElement("div");
    if (!isMulti) badge.id = "ezcLiveBadge";
    const isPriv = cam.privacy_mask === true;
    badge.className = `ezc-stage-badge${isPriv ? " is-privacy" : (cam.online ? " is-live" : "")}`;
    badge.innerHTML = `<span class="ezc-dot"></span><span>${
      isPriv ? "隐私遮蔽中" : (cam.online ? (state.playerState === "playing" && !isMulti ? `LIVE · ${state.quality === "hd" ? "2.5K高清" : "流畅"}` : "在线") : "离线")
    }</span>`;
    stage.append(badge);

    const rightTags = document.createElement("div");
    rightTags.className = "ezc-stage-status-right";
    if (cam.defence === true) {
      const p = document.createElement("span");
      p.className = "ezc-mini-pill is-armed";
      p.textContent = "布防中";
      rightTags.append(p);
    }
    if (cam.sd_card_ok === true) {
      const p = document.createElement("span");
      p.className = "ezc-mini-pill";
      p.textContent = "SD卡正常";
      rightTags.append(p);
    }
    stage.append(rightTags);

    if (isPriv) {
      const shield = document.createElement("div");
      shield.className = "ezc-privacy-shield";
      shield.innerHTML = `<div style="font-size:28px">🛡️</div><strong>镜头已物理遮蔽 · 隐私保护中</strong><span>画面抓取与实时视频流已自动停止</span>`;
      if (!isMulti && cam.capabilities && cam.capabilities.privacy_mask) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ezc-shield-btn";
        btn.textContent = "关闭隐私遮蔽";
        btn.addEventListener("click", () => togglePrivacy(cam, false));
        shield.append(btn);
      }
      stage.append(shield);
      return stage;
    }

    if (!cam.online) {
      const off = document.createElement("div");
      off.className = "ezc-offline-shield";
      off.innerHTML = `<div style="font-size:26px">📡</div><strong>${esc(cam.name)} 当前离线</strong><span>请检查设备供电或局域网连接 (${esc(cam.ip)})</span>`;
      stage.append(off);
      return stage;
    }

    if (!isMulti && isActivePlaybackState()) {
      const img = document.createElement("img");
      img.id = "ezcLiveImg";
      img.dataset.ezcLive = "1";
      img.alt = `${cam.name} 实时画面`;
      stage.append(img);

      const overlay = document.createElement("div");
      overlay.id = "ezcStatusOverlay";
      overlay.className = "ezc-status-overlay";
      overlay.hidden = true;
      stage.append(overlay);
    } else {
      const img = document.createElement("img");
      img.alt = `${cam.name} 预览快照`;
      img.loading = "lazy";
      img.src = `${cam.snapshot_url}?quality=sub&t=${Math.floor(Date.now() / 15000)}`;
      img.onerror = () => {
        img.style.opacity = "0.2";
      };
      stage.append(img);

      if (!isMulti) {
        const ov = document.createElement("div");
        ov.className = "ezc-play-overlay";
        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "ezc-play-btn";
        playBtn.textContent = "▶ 实时观看";
        playBtn.addEventListener("click", () => startLivePlayback(cam, { resetBackoff: true }));
        ov.append(playBtn);
        stage.append(ov);
      }
    }

    if (!isMulti) {
      const bar = document.createElement("div");
      bar.className = "ezc-player-bar";

      const left = document.createElement("div");
      left.className = "ezc-bar-group";

      const playToggle = document.createElement("button");
      playToggle.id = "ezcPlayToggleBtn";
      playToggle.type = "button";
      playToggle.className = `ezc-bar-btn${isActivePlaybackState() ? " is-on" : ""}`;
      playToggle.textContent = isActivePlaybackState() ? "⏸ 停止" : "▶ 直播";
      playToggle.addEventListener("click", () => {
        if (isActivePlaybackState()) {
          destroyPlayer("user_stop", "stopped");
          render();
        } else {
          startLivePlayback(cam, { resetBackoff: true });
        }
      });

      const qualBtn = document.createElement("button");
      qualBtn.type = "button";
      qualBtn.className = `ezc-bar-btn${state.quality === "hd" ? " is-on" : ""}`;
      qualBtn.textContent = state.quality === "hd" ? "2.5K 高清" : "流畅";
      qualBtn.addEventListener("click", () => {
        state.quality = state.quality === "hd" ? "sub" : "hd";
        if (isActivePlaybackState()) {
          // Explicit source change: keep audio untouched, only switch video stream quality
          qualBtn.className = `ezc-bar-btn${state.quality === "hd" ? " is-on" : ""}`;
          qualBtn.textContent = state.quality === "hd" ? "2.5K 高清" : "流畅";
          ensureStreamInfo(cam);
          attachLiveVideoStream(cam, false);
        } else {
          toast(`已切换默认画质：${state.quality === "hd" ? "2.5K 高清" : "流畅"}`);
          render();
        }
      });

      const audioBtn = document.createElement("button");
      audioBtn.id = "ezcAudioBtn";
      audioBtn.type = "button";
      audioBtn.className = `ezc-bar-btn${state.audioState === "unmuted" || state.audioState === "enabling" ? " is-on" : ""}`;
      audioBtn.textContent =
        state.audioState === "unsupported" ? "🔇 无音频"
          : (state.audioState === "enabling" ? "🔉 开启中…"
            : (state.audioState === "unmuted" ? "🔊 声音开" : "🔇 静音"));
      audioBtn.addEventListener("click", () => {
        // STRICTLY DECOUPLED FROM VIDEO PLAYER LIFECYCLE!
        if (state.audioState === "unsupported") {
          toast("当前视频流不包含音频");
          return;
        }
        if (state.audioState === "unmuted" || state.audioState === "enabling") {
          stopAudio("user_mute");
        } else {
          startAudio(cam);
        }
      });

      left.append(playToggle, qualBtn, audioBtn);

      const right = document.createElement("div");
      right.className = "ezc-bar-group";

      const capBtn = document.createElement("button");
      capBtn.type = "button";
      capBtn.className = "ezc-bar-btn";
      capBtn.textContent = "📷 抓拍";
      capBtn.addEventListener("click", () => doCapture(cam));

      const fsBtn = document.createElement("button");
      fsBtn.id = "ezcFsBtn";
      fsBtn.type = "button";
      fsBtn.className = `ezc-bar-btn${state.fullscreenMode !== "none" ? " is-on" : ""}`;
      fsBtn.textContent = state.fullscreenMode !== "none" ? "✕ 退出全屏" : "⛶ 全屏";
      fsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleFullscreen(stage);
      });

      // Landscape Fullscreen Top Bar (Camera Name + Status + Prominent Exit Button)
      const fsTop = document.createElement("div");
      fsTop.className = "ezc-fs-topbar";
      const fsTitle = document.createElement("div");
      fsTitle.className = "ezc-fs-title";
      fsTitle.innerHTML = `<span class="ezc-dot" style="width:8px;height:8px;border-radius:50%;background:${cam.online ? "#22c55e" : "#94a3b8"}"></span><span>${esc(cam.name)}</span><span class="ezc-fs-sub">${cam.online ? "在线" : "离线"}</span>`;
      const fsExit = document.createElement("button");
      fsExit.type = "button";
      fsExit.className = "ezc-fs-exit-btn";
      fsExit.textContent = "✕ 退出全屏";
      fsExit.addEventListener("click", (e) => {
        e.stopPropagation();
        exitFullscreen();
      });
      fsTop.append(fsTitle, fsExit);
      stage.append(fsTop);

      // Right-side translucent floating PTZ pad in landscape fullscreen (only if camera supports PTZ)
      if (cam.capabilities && cam.capabilities.ptz && !cam.privacy_mask) {
        const fsPtz = document.createElement("div");
        fsPtz.className = "ezc-fs-ptz";
        const ptzCells = [
          null, { dir: "up", label: "▲" }, null,
          { dir: "left", label: "◀" }, { dir: "stop", label: "■" }, { dir: "right", label: "▶" },
          null, { dir: "down", label: "▼" }, null,
        ];
        ptzCells.forEach((cell) => {
          if (!cell) {
            fsPtz.append(document.createElement("div"));
            return;
          }
          const pb = document.createElement("button");
          pb.type = "button";
          pb.className = "ezc-fs-ptz-btn";
          pb.textContent = cell.label;
          if (cell.dir === "stop") {
            pb.addEventListener("click", (e) => {
              e.stopPropagation();
              scheduleFsControlsHide(stage);
              stopPtzIfActive();
              apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/stop`, { method: "POST", body: "{}" }).catch(() => {});
            });
          } else {
            const onStart = async (e) => {
              e.preventDefault();
              e.stopPropagation();
              scheduleFsControlsHide(stage);
              pb.classList.add("is-pressing");
              state.activePtzDir = cell.dir;
              try {
                await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/start`, {
                  method: "POST",
                  body: JSON.stringify({ direction: cell.dir, speed: state.ptzSpeed, max_seconds: 3.0 }),
                });
              } catch (err) {
                pb.classList.remove("is-pressing");
                state.activePtzDir = null;
                toast(err.message || "云台控制失败");
              }
            };
            const onEnd = (e) => {
              e.preventDefault();
              e.stopPropagation();
              pb.classList.remove("is-pressing");
              stopPtzIfActive();
            };
            pb.addEventListener("pointerdown", onStart);
            pb.addEventListener("pointerup", onEnd);
            pb.addEventListener("pointercancel", onEnd);
            pb.addEventListener("pointerleave", () => {
              if (state.activePtzDir === cell.dir) stopPtzIfActive();
            });
          }
          fsPtz.append(pb);
        });
        stage.append(fsPtz);
      }

      // Tap video area in fullscreen to show/hide controls
      stage.addEventListener("click", (e) => {
        if (state.fullscreenMode === "none") return;
        if (e.target.closest && e.target.closest(".ezc-player-bar, .ezc-fs-topbar, .ezc-fs-ptz, button")) {
          scheduleFsControlsHide(stage);
          return;
        }
        if (stage.classList.contains("is-controls-hidden")) {
          scheduleFsControlsHide(stage);
        } else {
          clearFsControlsTimer();
          stage.classList.add("is-controls-hidden");
        }
      });

      right.append(capBtn, fsBtn);
      bar.append(left, right);
      stage.append(bar);
    }

    return stage;
  }

  async function togglePrivacy(cam, enabled) {
    if (state.loadingAction) return;
    state.loadingAction = true;
    try {
      if (enabled) destroyPlayer("privacy_toggle_on", "stopped");
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/privacy`, {
        method: "POST",
        body: JSON.stringify({ enabled: Boolean(enabled) }),
      });
      cam.privacy_mask = Boolean(enabled);
      toast(enabled ? `${cam.name} 已开启隐私遮蔽` : `${cam.name} 已关闭隐私遮蔽`);
      render();
      refreshStatus(false);
    } catch (err) {
      toast(err.message || "镜头遮蔽设置失败");
    } finally {
      state.loadingAction = false;
    }
  }

  async function toggleDefence(cam, enabled) {
    if (state.loadingAction) return;
    state.loadingAction = true;
    try {
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/defence`, {
        method: "POST",
        body: JSON.stringify({ enabled: Boolean(enabled) }),
      });
      cam.defence = Boolean(enabled);
      toast(enabled ? `${cam.name} 已开启布防` : `${cam.name} 已撤防`);
      if (!isActivePlaybackState()) render();
      else patchQuickControls();
    } catch (err) {
      toast(err.message || "布撤防设置失败");
    } finally {
      state.loadingAction = false;
    }
  }

  async function toggleLight(cam, enabled) {
    if (state.loadingAction) return;
    state.loadingAction = true;
    try {
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/indicator-light`, {
        method: "POST",
        body: JSON.stringify({ enabled: Boolean(enabled) }),
      });
      cam.indicator_light = Boolean(enabled);
      toast(enabled ? "已开启指示灯" : "已关闭指示灯");
      if (!isActivePlaybackState()) render();
      else patchQuickControls();
    } catch (err) {
      toast(err.message || "指示灯设置失败");
    } finally {
      state.loadingAction = false;
    }
  }

  async function doMirror(cam) {
    if (state.loadingAction) return;
    state.loadingAction = true;
    try {
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/mirror`, {
        method: "POST",
        body: JSON.stringify({ command: "center" }),
      });
      toast("已发送画面翻转指令");
    } catch (err) {
      toast(err.message || "画面翻转失败");
    } finally {
      state.loadingAction = false;
    }
  }

  async function doCapture(cam) {
    try {
      toast("正在本地高清抓拍…");
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/capture`, {
        method: "POST",
        body: JSON.stringify({ quality: "hd", source: "local_rtsp", note: "手动抓拍" }),
      });
      toast("已抓拍并保存到画廊");
      if (state.subTab === "captures") loadCaptures();
    } catch (err) {
      toast(err.message || "抓拍失败");
    }
  }

  function buildQuickControls(cam) {
    const caps = cam.capabilities || {};
    const grid = document.createElement("div");
    grid.id = "ezcQuickGrid";
    grid.className = "ezc-quick-grid";

    const items = [
      {
        show: caps.privacy_mask === true,
        ico: "🛡️",
        label: "镜头遮蔽",
        sub: cam.privacy_mask ? "已开启" : "已关闭",
        cls: cam.privacy_mask ? "is-privacy-on" : "",
        onClick: () => togglePrivacy(cam, !cam.privacy_mask),
      },
      {
        show: caps.defence === true,
        ico: "🔔",
        label: cam.defence ? "布防中" : "已撤防",
        sub: cam.defence ? "点击撤防" : "点击布防",
        cls: cam.defence ? "is-active" : "",
        onClick: () => toggleDefence(cam, !cam.defence),
      },
      {
        show: caps.indicator_light === true,
        ico: "💡",
        label: "指示灯",
        sub: cam.indicator_light ? "已开启" : "已关闭",
        cls: cam.indicator_light ? "is-active" : "",
        onClick: () => toggleLight(cam, !cam.indicator_light),
      },
      {
        show: caps.ptz_mirror === true,
        ico: "🔄",
        label: "画面翻转",
        sub: "中心翻转",
        cls: "",
        onClick: () => doMirror(cam),
      },
    ].filter((x) => x.show);

    if (!items.length) return null;
    items.forEach((it) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-quick-btn ${it.cls}`.trim();
      btn.innerHTML = `<span class="ezc-q-ico">${it.ico}</span><span>${it.label}</span><span class="ezc-q-sub">${it.sub}</span>`;
      btn.addEventListener("click", it.onClick);
      grid.append(btn);
    });
    return grid;
  }

  function patchQuickControls() {
    const old = document.getElementById("ezcQuickGrid");
    const cam = currentCamera();
    if (!old || !cam) return;
    const next = buildQuickControls(cam);
    if (next) old.replaceWith(next);
  }

  function patchSubPanel() {
    const host = document.getElementById("ezcSubPanelHost");
    const cam = currentCamera();
    if (!host || !cam) return;
    host.innerHTML = "";
    if (state.subTab === "ptz") host.append(buildPtzPanel(cam));
    else if (state.subTab === "captures") host.append(buildCapturesPanel(cam));
    else if (state.subTab === "events") host.append(buildEventsPanel(cam));
    else host.append(buildMorePanel(cam));
  }

  function buildPtzPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const caps = cam.capabilities || {};
    if (!caps.ptz) {
      panel.innerHTML = `<div class="ezc-empty">当前摄像头不支持云台控制或尚未关联萤石开放平台。</div>`;
      return panel;
    }

    const layout = document.createElement("div");
    layout.className = "ezc-ptz-layout";

    const dpad = document.createElement("div");
    dpad.className = "ezc-dpad";

    const cells = [
      null, { dir: "up", label: "▲" }, null,
      { dir: "left", label: "◀" }, { dir: "stop", label: "停止", center: true }, { dir: "right", label: "▶" },
      null, { dir: "down", label: "▼" }, null,
    ];

    cells.forEach((c) => {
      if (!c) {
        dpad.append(document.createElement("div"));
        return;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-ptz-btn${c.center ? " is-center" : ""}`;
      btn.textContent = c.label;
      if (c.dir === "stop") {
        btn.addEventListener("click", () => {
          stopPtzIfActive();
          apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/stop`, { method: "POST", body: "{}" }).catch(() => {});
          toast("已发送云台停止指令");
        });
      } else {
        const startMove = async (e) => {
          e.preventDefault();
          if (cam.privacy_mask) {
            toast("镜头遮蔽开启中，请先关闭隐私遮蔽");
            return;
          }
          btn.classList.add("is-pressing");
          state.activePtzDir = c.dir;
          try {
            await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/start`, {
              method: "POST",
              body: JSON.stringify({ direction: c.dir, speed: state.ptzSpeed, max_seconds: 3.0 }),
            });
          } catch (err) {
            btn.classList.remove("is-pressing");
            state.activePtzDir = null;
            toast(err.message || "云台控制失败");
          }
        };
        const endMove = (e) => {
          e.preventDefault();
          btn.classList.remove("is-pressing");
          stopPtzIfActive();
        };
        btn.addEventListener("pointerdown", startMove);
        btn.addEventListener("pointerup", endMove);
        btn.addEventListener("pointercancel", endMove);
        btn.addEventListener("pointerleave", () => {
          if (state.activePtzDir === c.dir) stopPtzIfActive();
        });
      }
      dpad.append(btn);
    });

    const side = document.createElement("div");
    side.className = "ezc-ptz-side";

    const spdRow = document.createElement("div");
    spdRow.className = "ezc-speed-row";
    spdRow.innerHTML = `<span>云台速度</span>`;
    [{ v: 0, t: "慢" }, { v: 1, t: "中" }, { v: 2, t: "快" }].forEach((s) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `ezc-chip${state.ptzSpeed === s.v ? " is-active" : ""}`;
      b.textContent = s.t;
      b.addEventListener("click", () => {
        state.ptzSpeed = s.v;
        patchSubPanel();
      });
      spdRow.append(b);
    });

    const tip = document.createElement("small");
    tip.style.cssText = "font-size:11px;color:var(--text-secondary,#64748b)";
    tip.textContent = "按住方向键持续转动，松手立即停止（服务端内置 3 秒自动防失控保护）。";

    side.append(spdRow, tip);
    layout.append(dpad, side);
    panel.append(layout);

    if (caps.ptz_presets) {
      const preHeader = document.createElement("div");
      preHeader.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:6px;border-top:1px solid var(--border-subtle,#e5e7eb)";
      preHeader.innerHTML = `<strong style="font-size:13px">云台预置点</strong>`;
      const addBtn = document.createElement("button");
      addBtn.type = "button";
      addBtn.className = "ezc-action-sm";
      addBtn.textContent = "+ 保存当前位置";
      addBtn.addEventListener("click", async () => {
        const name = window.prompt("输入预置点名称（例如：门口、沙发）", "");
        if (!name || !name.trim()) return;
        try {
          const res = await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/presets`, {
            method: "POST",
            body: JSON.stringify({ name: name.trim() }),
          });
          cam.presets = (cam.presets || []).filter((p) => p.preset_index !== res.preset.preset_index).concat([res.preset]);
          toast(`已保存预置点「${res.preset.name}」`);
          patchSubPanel();
        } catch (err) {
          toast(err.message || "保存预置点失败");
        }
      });
      preHeader.append(addBtn);
      panel.append(preHeader);

      const wrap = document.createElement("div");
      wrap.className = "ezc-presets-wrap";
      const presets = Array.isArray(cam.presets) ? cam.presets : [];
      if (!presets.length) {
        wrap.innerHTML = `<span style="font-size:12px;color:var(--text-secondary,#64748b)">暂无预置点，调整好角度后可点击右上角保存。</span>`;
      } else {
        presets.forEach((p) => {
          const pill = document.createElement("div");
          pill.className = "ezc-preset-pill";
          const go = document.createElement("button");
          go.type = "button";
          go.textContent = `#${p.preset_index} ${p.name}`;
          go.addEventListener("click", async () => {
            try {
              await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/presets/${p.preset_index}/move`, { method: "POST", body: "{}" });
              toast(`正在转向「${p.name}」`);
            } catch (err) {
              toast(err.message || "调用预置点失败");
            }
          });
          const del = document.createElement("button");
          del.type = "button";
          del.className = "ezc-del";
          del.textContent = "×";
          del.title = "删除预置点";
          del.addEventListener("click", async () => {
            try {
              await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/presets/${p.preset_index}`, { method: "DELETE" });
              cam.presets = (cam.presets || []).filter((x) => x.preset_index !== p.preset_index);
              toast(`已删除预置点「${p.name}」`);
              patchSubPanel();
            } catch (err) {
              toast(err.message || "删除预置点失败");
            }
          });
          pill.append(go, del);
          wrap.append(pill);
        });
      }
      panel.append(wrap);
    }

    return panel;
  }

  function buildCapturesPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const head = document.createElement("div");
    head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px";
    head.innerHTML = `<strong style="font-size:13px">本地抓拍画廊（零云端费用）</strong>`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ezc-action-sm";
    btn.textContent = "📷 立即高清抓拍";
    btn.addEventListener("click", async () => {
      await doCapture(cam);
      loadCaptures();
    });
    head.append(btn);
    panel.append(head);

    if (!state.captures.length) {
      const empty = document.createElement("div");
      empty.className = "ezc-empty";
      empty.textContent = "暂无抓拍记录，点击右上角即可保存当前高清画面。";
      panel.append(empty);
      return panel;
    }

    const grid = document.createElement("div");
    grid.className = "ezc-gallery";
    state.captures.forEach((cap) => {
      const card = document.createElement("div");
      card.className = "ezc-cap-card";
      const img = document.createElement("img");
      img.src = cap.image_url;
      img.alt = cap.note || cap.camera_name;
      img.loading = "lazy";
      img.addEventListener("click", () => window.open(cap.image_url, "_blank", "noopener"));
      const meta = document.createElement("div");
      meta.className = "ezc-cap-meta";
      const t = document.createElement("span");
      t.textContent = (cap.created_at || "").replace("T", " ").slice(5, 16);
      const del = document.createElement("button");
      del.type = "button";
      del.className = "ezc-cap-del";
      del.textContent = "删除";
      del.addEventListener("click", async () => {
        try {
          await apiCall(`/api/ezviz/captures/${encodeURIComponent(cap.id)}`, { method: "DELETE" });
          state.captures = state.captures.filter((x) => x.id !== cap.id);
          patchSubPanel();
        } catch (err) {
          toast(err.message || "删除失败");
        }
      });
      meta.append(t, del);
      card.append(img, meta);
      grid.append(card);
    });
    panel.append(grid);
    return panel;
  }

  function buildEventsPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const head = document.createElement("div");
    head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap";
    head.innerHTML = `<strong style="font-size:13px">安防事件与状态记录</strong>`;
    const acts = document.createElement("div");
    acts.style.cssText = "display:flex;gap:6px";
    const syncBtn = document.createElement("button");
    syncBtn.type = "button";
    syncBtn.className = "ezc-action-sm";
    syncBtn.textContent = "同步云端告警";
    syncBtn.addEventListener("click", () => {
      toast("正在同步萤石告警…");
      loadEvents(true);
    });
    const ackBtn = document.createElement("button");
    ackBtn.type = "button";
    ackBtn.className = "ezc-action-sm";
    ackBtn.textContent = "全部已读";
    ackBtn.addEventListener("click", async () => {
      await apiCall("/api/ezviz/events/ack", { method: "POST", body: "{}" }).catch(() => {});
      loadEvents(false);
    });
    acts.append(syncBtn, ackBtn);
    head.append(acts);
    panel.append(head);

    if (!state.events.length) {
      const empty = document.createElement("div");
      empty.className = "ezc-empty";
      empty.textContent = "近期暂无告警或状态变更记录。";
      panel.append(empty);
      return panel;
    }

    const list = document.createElement("div");
    list.className = "ezc-list";
    state.events.forEach((ev) => {
      const row = document.createElement("div");
      row.className = `ezc-row-card${ev.severity === "warning" ? " is-warn" : ""}`;
      const main = document.createElement("div");
      main.className = "ezc-row-main";
      main.innerHTML = `<strong></strong><small></small>`;
      main.querySelector("strong").textContent = ev.summary || ev.event_type;
      main.querySelector("small").textContent = `${(ev.occurred_at || "").replace("T", " ").slice(0, 19)} · ${ev.source}${ev.acknowledged ? "" : " · 未读"}`;
      row.append(main);
      list.append(row);
    });
    panel.append(list);
    return panel;
  }

  function buildMorePanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";

    const stBox = document.createElement("div");
    stBox.className = "ezc-row-card";
    stBox.innerHTML = `
      <div class="ezc-row-main">
        <strong>录像与存储状态</strong>
        <small>本地 SD 卡：${cam.sd_card_ok ? "正常（支持按需回放）" : "未检测到"} · 云存储：${cam.cloud_storage_active ? "已开通" : "未开通付费服务"}</small>
      </div>
    `;
    panel.append(stBox);

    const tplHead = document.createElement("div");
    tplHead.innerHTML = `<strong style="font-size:13px">推荐安防自动化模板（默认关闭，需手动启用）</strong>`;
    panel.append(tplHead);

    const list = document.createElement("div");
    list.className = "ezc-list";
    if (!state.templates.length) {
      list.innerHTML = `<div class="ezc-empty">正在加载自动化模板…</div>`;
    } else {
      state.templates.forEach((tpl) => {
        const row = document.createElement("div");
        row.className = "ezc-row-card";
        const main = document.createElement("div");
        main.className = "ezc-row-main";
        main.innerHTML = `<strong></strong><small></small>`;
        main.querySelector("strong").textContent = tpl.name;
        main.querySelector("small").textContent = tpl.description;
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "ezc-action-sm";
        addBtn.textContent = "添加规则";
        addBtn.addEventListener("click", async () => {
          try {
            await apiCall("/api/automations", {
              method: "POST",
              body: JSON.stringify(tpl.rule),
            });
            toast(`已创建「${tpl.name}」（默认停用，可在自动化页面启用）`);
          } catch (err) {
            toast(err.message || "创建规则失败");
          }
        });
        row.append(main, addBtn);
        list.append(row);
      });
    }
    panel.append(list);

    // Sanitized Player Diagnostics Box
    const diag = document.createElement("details");
    diag.className = "ezc-diag-box";
    diag.innerHTML = `<summary>播放器诊断日志（已脱敏，共 ${state.diagLogs.length} 条）</summary>`;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "ezc-action-sm";
    copyBtn.style.marginTop = "6px";
    copyBtn.textContent = "复制诊断日志";
    copyBtn.addEventListener("click", () => {
      const txt = formatDiagText() || "暂无日志";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(() => toast("已复制脱敏诊断日志")).catch(() => toast("复制失败"));
      }
    });
    const pre = document.createElement("pre");
    pre.id = "ezcDiagPre";
    pre.className = "ezc-diag-pre";
    pre.textContent = formatDiagText() || "暂无播放日志";
    diag.append(copyBtn, pre);
    panel.append(diag);

    const meta = document.createElement("div");
    meta.className = "ezc-meta-strip";
    meta.innerHTML = [
      `<span>设备：${esc(cam.name)}</span>`,
      cam.serial_masked ? `<span>序列号：${esc(cam.serial_masked)}</span>` : "",
      cam.firmware ? `<span>固件：${esc(cam.firmware)}</span>` : "",
      cam.signal != null ? `<span>Wi-Fi：${esc(cam.signal)}%</span>` : "",
      `<span>今日云API调用：${esc(state.apiCallsToday)}次</span>`,
    ].filter(Boolean).join("");
    panel.append(meta);
    return panel;
  }

  function render() {
    const container = document.getElementById("ezvizGrid");
    if (!container) return;
    container.innerHTML = "";
    const root = document.createElement("div");
    root.className = "ezc-root";

    if (!state.cameras.length) {
      root.innerHTML = `<div class="ezc-empty">暂未检测到已配置的萤石摄像头。</div>`;
      container.append(root);
      return;
    }

    const top = document.createElement("div");
    top.className = "ezc-topbar";
    const seg = document.createElement("div");
    seg.className = "ezc-seg";

    state.cameras.forEach((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-seg-btn${state.viewMode === "single" && state.activeCameraId === c.id ? " is-active" : ""}`;
      btn.textContent = c.name.replace("摄像头", "");
      btn.addEventListener("click", () => {
        if (state.activeCameraId !== c.id || state.viewMode !== "single") {
          stopPtzIfActive();
          destroyPlayer("switch_camera", "stopped");
          state.viewMode = "single";
          state.activeCameraId = c.id;
          render();
          if (state.subTab === "captures") loadCaptures();
          if (state.subTab === "events") loadEvents(false);
        }
      });
      seg.append(btn);
    });

    if (state.cameras.length > 1) {
      const multiBtn = document.createElement("button");
      multiBtn.type = "button";
      multiBtn.className = `ezc-seg-btn${state.viewMode === "multi" ? " is-active" : ""}`;
      multiBtn.textContent = "双画面";
      multiBtn.addEventListener("click", () => {
        stopPtzIfActive();
        destroyPlayer("enter_multi_view", "stopped");
        state.viewMode = "multi";
        render();
      });
      seg.append(multiBtn);
    }

    const refBtn = document.createElement("button");
    refBtn.type = "button";
    refBtn.className = "ezc-icon-btn";
    refBtn.title = "刷新状态";
    refBtn.textContent = "↻";
    refBtn.addEventListener("click", () => {
      toast("正在刷新摄像头状态…");
      refreshStatus(true);
    });

    top.append(seg, refBtn);
    root.append(top);

    if (state.viewMode === "multi") {
      const mgrid = document.createElement("div");
      mgrid.className = "ezc-multi-grid";
      state.cameras.forEach((c) => {
        const card = document.createElement("div");
        card.className = "ezc-multi-card";
        card.append(buildStage(c, true));
        const foot = document.createElement("div");
        foot.className = "ezc-multi-foot";
        const info = document.createElement("div");
        info.innerHTML = `<strong style="display:block;font-size:14px">${esc(c.name)}</strong><small style="font-size:11px;color:var(--text-secondary,#64748b)">${
          c.privacy_mask ? "隐私遮蔽中" : (c.online ? (c.defence ? "在线 · 布防中" : "在线 · 已撤防") : "离线")
        }</small>`;
        const enter = document.createElement("button");
        enter.type = "button";
        enter.className = "ezc-action-sm";
        enter.textContent = "控制面板";
        enter.addEventListener("click", () => {
          state.viewMode = "single";
          state.activeCameraId = c.id;
          render();
        });
        foot.append(info, enter);
        card.append(foot);
        mgrid.append(card);
      });
      root.append(mgrid);
      container.append(root);
      return;
    }

    const cam = currentCamera();
    if (!cam) return;

    root.append(buildStage(cam, false));
    const quick = buildQuickControls(cam);
    if (quick) root.append(quick);

    const subtabs = document.createElement("div");
    subtabs.className = "ezc-subtabs";
    const tabs = [
      { id: "ptz", label: "云台与预置点" },
      { id: "captures", label: "抓拍画廊" },
      { id: "events", label: state.unreadEvents > 0 ? `告警事件 (${state.unreadEvents})` : "告警事件" },
      { id: "more", label: "回放与自动化" },
    ];
    tabs.forEach((t) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `ezc-subtab${state.subTab === t.id ? " is-active" : ""}`;
      b.textContent = t.label;
      b.addEventListener("click", () => {
        state.subTab = t.id;
        subtabs.querySelectorAll(".ezc-subtab").forEach((elBtn) => elBtn.classList.remove("is-active"));
        b.classList.add("is-active");
        // Patch ONLY sub-panel so active live video/audio is NEVER disturbed!
        patchSubPanel();
        if (t.id === "captures") loadCaptures();
        if (t.id === "events") loadEvents(false);
        if (t.id === "more") loadTemplates();
      });
      subtabs.append(b);
    });
    root.append(subtabs);

    const subHost = document.createElement("div");
    subHost.id = "ezcSubPanelHost";
    if (state.subTab === "ptz") subHost.append(buildPtzPanel(cam));
    else if (state.subTab === "captures") subHost.append(buildCapturesPanel(cam));
    else if (state.subTab === "events") subHost.append(buildEventsPanel(cam));
    else subHost.append(buildMorePanel(cam));
    root.append(subHost);

    container.append(root);
    syncPlayerOverlayUI();
    syncAudioButtonUI();
  }

  window.EzvizCenter = {
    init(deps) {
      state.deps = deps;
    },
    render(data) {
      if (data) updateFromModel(data);
      else render();
    },
    onLeave() {
      stopPtzIfActive();
      if (isActivePlaybackState() || state.audioEl) {
        destroyPlayer("leave_view", "stopped");
      }
    },
    refresh: refreshStatus,
    getDiagnostics() {
      return {
        playerState: state.playerState,
        audioState: state.audioState,
        instanceId: state.instanceId,
        initCount: state.initCount,
        firstFrameMs: state.firstFrameMs,
        reconnectAttempt: state.reconnectAttempt,
        logs: state.diagLogs.slice(),
      };
    },
  };
})();
