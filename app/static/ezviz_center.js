/* Ezviz Smart Camera Center — T-07.1 Commercial-Grade Mobile UI/UX
 * Preserves: Local RTSP MJPEG + Independent Low-Latency MP3 Audio, Player Lifecycle
 * State Machine, Exponential Backoff, PTZ 6-Layer Safety, Privacy Enforcement,
 * Presets, Captures, Events, Playback, Automation Templates, Dual-View & iOS 90deg Fullscreen.
 */
(function () {
  "use strict";

  const BACKOFF_MS = [1000, 2000, 4000, 8000];
  const MAX_DIAG_LOGS = 80;
  const CONTROLS_AUTOHIDE_MS = 3200;
  const PLAYER_SDK_VERSION = "ezc-hybrid-mjpeg-mp3/2.1";

  // Unified Lucide-style 1.75px stroke SVG icon library (ZERO Emoji, ZERO Unicode shapes)
  function svg(paths, size = 20) {
    return `<svg class="ezc-svg" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  }

  const ICONS = {
    play: svg('<polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/>', 18),
    playLg: svg('<polygon points="7 4 20 12 7 20 7 4" fill="currentColor" stroke="none"/>', 22),
    stop: svg('<rect x="6" y="6" width="12" height="12" rx="2.5" fill="currentColor" stroke="none"/>', 17),
    volumeOn: svg('<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/>', 19),
    volumeMid: svg('<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>', 19),
    volumeOff: svg('<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/>', 19),
    camera: svg('<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>', 19),
    maximize: svg('<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>', 18),
    minimize: svg('<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>', 18),
    close: svg('<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>', 18),
    chevronLeft: svg('<polyline points="15 18 9 12 15 6"/>', 20),
    chevronRight: svg('<polyline points="9 18 15 12 9 6"/>', 20),
    chevronUp: svg('<polyline points="18 15 12 9 6 15"/>', 20),
    chevronDown: svg('<polyline points="6 9 12 15 18 9"/>', 20),
    shield: svg('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>', 20),
    shieldOff: svg('<path d="M19.69 14a6.9 6.9 0 0 0 .31-2V5l-8-3-3.16 1.18"/><path d="M4.73 4.73 4 5v7c0 6 8 10 8 10a20.29 20.29 0 0 0 5.62-4.38"/><line x1="2" y1="2" x2="22" y2="22"/>', 20),
    bell: svg('<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>', 20),
    bellOff: svg('<path d="M13.73 21a2 2 0 0 1-3.46 0"/><path d="M18.63 13A17.89 17.89 0 0 1 18 8"/><path d="M6.26 6.26A5.86 5.86 0 0 0 6 8c0 7-3 9-3 9h14"/><path d="M18 8a6 6 0 0 0-9.33-5"/><line x1="1" y1="1" x2="23" y2="23"/>', 20),
    history: svg('<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>', 20),
    sliders: svg('<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>', 20),
    settings: svg('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>', 19),
    sun: svg('<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>', 19),
    flip: svg('<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>', 19),
    move: svg('<polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/>', 19),
    wifiOff: svg('<line x1="2" y1="2" x2="22" y2="22"/><path d="M8.5 16.5a5 5 0 0 1 7 0"/><path d="M2 8.82a15 15 0 0 1 4.17-2.65"/><path d="M10.66 5c4.01-.36 8.14.9 11.34 3.76"/><path d="M16.85 11.25a10 10 0 0 1 2.22 1.68"/><path d="M5 13a10 10 0 0 1 5.24-2.76"/><line x1="12" y1="20" x2="12.01" y2="20"/>', 28),
    hardDrive: svg('<line x1="22" y1="12" x2="2" y2="12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/><line x1="6" y1="16" x2="6.01" y2="16"/><line x1="10" y1="16" x2="10.01" y2="16"/>', 19),
    plus: svg('<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>', 15),
    refresh: svg('<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>', 16),
    info: svg('<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>', 19),
    zap: svg('<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>', 18),
    fitContain: svg('<rect x="3" y="5" width="18" height="14" rx="2"/><polyline points="9 9 7 9 7 11"/><polyline points="15 15 17 15 17 13"/>', 19),
    fitCover: svg('<path d="M8 3H5a2 2 0 0 0-2 2v3"/><path d="M21 8V5a2 2 0 0 0-2-2h-3"/><path d="M3 16v3a2 2 0 0 0 2 2h3"/><path d="M16 21h3a2 2 0 0 0 2-2v-3"/>', 19),
    download: svg('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>', 19),
    trash: svg('<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>', 19),
  };

  const state = {
    cameras: [],
    cloudConfigured: false,
    apiCallsToday: 0,
    activeCameraId: null,
    viewMode: "single", // "single" | "multi"
    subTab: "ptz", // "ptz" | "events" | "captures" | "playback"
    pbSessionId: null,
    pbHls: null,
    pbDate: "",
    pbSegments: [],
    pbActiveSeg: null,
    pbLoading: false,
    pbStatusText: "",
    pbErrorText: "",
    pbSpeed: 1,
    pbMuted: true,
    pbReqSeq: 0,

    // Player Lifecycle State Machine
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

    // Unified Controls Auto-Hide & Fullscreen Portal Manager State
    fullscreenMode: "none", // "none" | "native" | "app"
    fsPtzVisible: false, // Hidden by default in landscape fullscreen for unobstructed view!
    videoFit: "contain", // "contain" (default full frame) | "cover" (fill screen)
    fsPlaceholder: null,
    fsPortal: null,
    savedThemeColor: null,
    settingsOpen: false,
    lightboxIndex: -1,
    lightboxScale: 1,
    savedAlbumScrollY: 0,
    confirmOpen: false,
    savedScrollY: 0,
    controlsHideTimer: null,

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


  let _pbHlsPromise = null;
  function loadHlsLib() {
    if (window.Hls) return Promise.resolve(window.Hls);
    if (_pbHlsPromise) return _pbHlsPromise;
    _pbHlsPromise = new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "/static/admin/vendor/hls.light.min.js?v=1.7.5";
      s.onload = () => resolve(window.Hls || null);
      s.onerror = () => resolve(null);
      document.head.appendChild(s);
    });
    return _pbHlsPromise;
  }

  function mapPlaybackError(err) {
    const raw = String((err && err.message) || err || "");
    const status = Number(err && (err.status || err.statusCode || 0));
    if (/隐私|遮蔽/.test(raw)) return "摄像头已开启隐私遮蔽，暂不可回放历史录像";
    if (/离线|offline/i.test(raw)) return "摄像头暂时离线，请检查网络连接";
    if (status === 401 || /401|未登录|登录会话/.test(raw)) return "登录状态已过期，请重新登录";
    if (status === 403 || /403|Forbidden|无权|权限不足/.test(raw)) return "当前账号暂无录像回放权限，请联系管理员核对权限";
    if (/10002|accessToken/i.test(raw)) return "云端录像令牌已失效，请点击重新加载自动刷新";
    if (/9048|CLOUD_CONCURRENCY|并发观看通道已满/i.test(raw)) return "萤石云端并发观看通道已满（9048），请先关闭其他端回放或等待约 30 秒后重试";
    if (status === 429 || /频繁|RATE_LIMIT/i.test(raw)) return "切换过于频繁，请稍等几秒后再试";
    if (status === 404 || /暂无录像|暂无可播放录像|EMPTY_PLAYBACK|404/i.test(raw)) return "当前时间段暂无录像";
    if (/H264|H265|HEVC|编码|格式|MEDIA_ERR_SRC_NOT_SUPPORTED/i.test(raw)) return "当前录像格式暂不支持播放，请点击重新播放";
    if (/network|网络|timeout|超时|中断/i.test(raw)) return "网络连接中断，请点击重新连接";
    return "录像加载失败，请重新尝试";
  }

  function stopPlaybackSession({ keepUi = false } = {}) {
    if (state.pbHls) {
      try { state.pbHls.destroy(); } catch {}
      state.pbHls = null;
    }
    const vid = document.getElementById("ezcPbVideo");
    if (vid) {
      try { vid.pause(); } catch {}
      vid.removeAttribute("src");
      try { vid.load(); } catch {}
    }
    const sid = state.pbSessionId;
    state.pbSessionId = null;
    let stopPromise = Promise.resolve();
    if (sid) {
      try {
        stopPromise = fetch(`/api/ezviz/playback/sessions/${encodeURIComponent(sid)}`, {
          method: "DELETE",
          credentials: "same-origin",
          keepalive: true,
        }).catch(() => {});
      } catch {}
    }
    if (!keepUi) {
      state.pbLoading = false;
      state.pbStatusText = "";
    }
    return stopPromise;
  }

  function backStack() {
    return window.SmartHomeUI && window.SmartHomeUI.backStack ? window.SmartHomeUI.backStack : null;
  }

  function setSubTab(tabId) {
    if (state.subTab === 'playback' && tabId !== 'playback') stopPlaybackSession();
    state.subTab = tabId;
    const bs = backStack();
    if (tabId === "ptz") {
      if (bs) bs.remove("ezc:subpage");
    } else if (bs) {
      bs.push("ezc:subpage", () => {
        setSubTab("ptz");
      });
    }
    syncSubTabsUI();
    patchQuickControls();
    patchSubPanel();
    if (tabId === "captures") loadCaptures();
    if (tabId === "events") loadEvents(false);
  }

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
      const text = window.SmartHomeUI && typeof window.SmartHomeUI.formatError === "function" && typeof msg !== "string"
        ? window.SmartHomeUI.formatError(msg)
        : (typeof msg === "string" ? msg : (msg && msg.message ? String(msg.message) : JSON.stringify(msg)));
      state.deps.showToast(text);
    }
  }

  function privacyUnknown(cam) {
    return cam.privacy_pending === true ||
      (cam.cloud_linked && cam.capabilities?.privacy_mask && typeof cam.privacy_mask !== "boolean");
  }

  function mediaBlocked(cam) {
    return cam.privacy_mask === true || privacyUnknown(cam);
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

  // --- Controls Auto-Hide Manager (works uniformly in Portrait live & Landscape fullscreen) ---
  function clearControlsHideTimer() {
    if (state.controlsHideTimer) {
      clearTimeout(state.controlsHideTimer);
      state.controlsHideTimer = null;
    }
  }

  function showControlsAndScheduleHide(stage) {
    const target = stage || document.getElementById("ezcStage");
    clearControlsHideTimer();
    if (!target) return;
    target.classList.remove("is-controls-hidden");
    // Only auto-hide when actively playing OR in fullscreen, and NEVER while user operates PTZ or error overlay is visible!
    if (!isActivePlaybackState() && state.fullscreenMode === "none") return;
    if (state.playerState === "network_error" || state.playerState === "auth_error" || state.playerState === "unsupported") return;
    state.controlsHideTimer = setTimeout(() => {
      if (!target.isConnected) return;
      if (state.activePtzDir || state.settingsOpen) return;
      if (state.playerState === "network_error" || state.playerState === "auth_error") return;
      if (isActivePlaybackState() || state.fullscreenMode !== "none") {
        target.classList.add("is-controls-hidden");
      }
    }, CONTROLS_AUTOHIDE_MS);
  }

  // --- Independent Audio Controller (NEVER touches video <img> or player lifecycle!) ---
  function syncAudioButtonUI() {
    const btn = document.getElementById("ezcAudioBtn");
    if (!btn) return;
    if (state.audioState === "unsupported") {
      btn.classList.remove("is-active");
      btn.disabled = true;
      btn.innerHTML = ICONS.volumeOff;
      btn.setAttribute("aria-label", "无音频");
      btn.title = "当前视频流不包含音频";
    } else if (state.audioState === "enabling") {
      btn.classList.add("is-active");
      btn.disabled = false;
      btn.innerHTML = ICONS.volumeMid;
      btn.setAttribute("aria-label", "正在开启声音");
      btn.title = "正在开启声音";
    } else if (state.audioState === "unmuted") {
      btn.classList.add("is-active");
      btn.disabled = false;
      btn.innerHTML = ICONS.volumeOn;
      btn.setAttribute("aria-label", "关闭声音");
      btn.title = "声音已开启，点击静音";
    } else {
      btn.classList.remove("is-active");
      btn.disabled = false;
      btn.innerHTML = ICONS.volumeOff;
      btn.setAttribute("aria-label", "开启声音");
      btn.title = "已静音，点击开启声音";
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
    if (!cam || !cam.online || mediaBlocked(cam)) return;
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
      logDiag("audio_canplay", `canplay=${Math.round(performance.now() - clickTs)}ms`);
    };
    a.onplaying = () => {
      if (state.audioEl !== a) return;
      state.audioState = "unmuted";
      syncAudioButtonUI();
      logDiag("audio_unmuted", `click_to_sound=${Math.round(performance.now() - clickTs)}ms`);
    };
    a.onerror = () => {
      if (state.audioEl !== a) return;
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

  // --- Unified Cross-Platform Fullscreen Manager (Native + iPhone/PWA Immersive 90deg Fallback) ---
  function isIOSDevice() {
    const ua = navigator.userAgent || "";
    return /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }

  function syncFullscreenUI() {
    const stage = document.getElementById("ezcStage");
    const fsBtn = document.getElementById("ezcFsBtn");
    const ptzToggle = document.getElementById("ezcFsPtzToggleBtn");
    const fitBtn = document.getElementById("ezcFitBtn");
    const active = state.fullscreenMode !== "none";
    if (fsBtn) {
      fsBtn.innerHTML = active ? ICONS.minimize : ICONS.maximize;
      fsBtn.setAttribute("aria-label", active ? "退出全屏" : "全屏");
      fsBtn.title = active ? "退出全屏" : "全屏";
    }
    if (stage) {
      stage.classList.toggle("is-fs-ptz-open", active && state.fsPtzVisible);
      stage.classList.toggle("is-fit-cover", state.videoFit === "cover");
    }
    if (ptzToggle) {
      ptzToggle.classList.toggle("is-active", state.fsPtzVisible);
    }
    if (fitBtn) {
      const isCover = state.videoFit === "cover";
      fitBtn.innerHTML = isCover ? ICONS.fitContain : ICONS.fitCover;
      fitBtn.classList.toggle("is-active", isCover);
      fitBtn.setAttribute("aria-label", isCover ? "适应屏幕" : "填满屏幕");
      fitBtn.title = isCover ? "当前：填满屏幕，点击恢复适应屏幕" : "当前：适应屏幕，点击填满屏幕";
    }
  }

  function setImmersiveThemeColor(enable) {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    if (enable) {
      if (state.savedThemeColor === null) state.savedThemeColor = meta.getAttribute("content") || "#f5f5f7";
      meta.setAttribute("content", "#000000");
    } else if (state.savedThemeColor !== null) {
      meta.setAttribute("content", state.savedThemeColor);
      state.savedThemeColor = null;
    }
  }

  function syncLandscapeRotation() {
    const stage = document.getElementById("ezcStage");
    if (!stage) return;
    if (state.fullscreenMode !== "app") {
      stage.classList.remove("is-rotated-landscape");
      stage.style.width = "";
      stage.style.height = "";
      stage.style.left = "";
      stage.style.top = "";
      stage.style.transform = "";
      return;
    }
    const vv = window.visualViewport;
    const vw = Math.round(vv ? vv.width : window.innerWidth);
    const vh = Math.round(vv ? vv.height : window.innerHeight);
    const offsetLeft = Math.round(vv ? vv.offsetLeft : 0);
    const offsetTop = Math.round(vv ? vv.offsetTop : 0);

    if (state.fsPortal) {
      state.fsPortal.style.left = `${offsetLeft}px`;
      state.fsPortal.style.top = `${offsetTop}px`;
      state.fsPortal.style.width = `${vw}px`;
      state.fsPortal.style.height = `${vh}px`;
    }

    const isPortrait = vh > vw;
    stage.classList.toggle("is-rotated-landscape", isPortrait);
    if (isPortrait) {
      // Unified 90deg simulated landscape: swap W/H cleanly inside visualViewport!
      stage.style.width = `${vh}px`;
      stage.style.height = `${vw}px`;
      stage.style.left = "50%";
      stage.style.top = "50%";
      stage.style.transform = "translate(-50%, -50%) rotate(90deg)";
    } else {
      // Physical landscape: fill exact visualViewport with ZERO double rotation!
      stage.style.width = `${vw}px`;
      stage.style.height = `${vh}px`;
      stage.style.left = "0px";
      stage.style.top = "0px";
      stage.style.transform = "none";
    }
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
    if (state.fullscreenMode === "app") return;
    state.savedScrollY = window.scrollY || document.documentElement.scrollTop || 0;
    state.fullscreenMode = "app";
    state.fsPtzVisible = false;

    // Mount top-level Portal directly under document.body (completely escapes parent stacking contexts & bottom tabbar!)
    if (stage.parentNode && stage.parentNode.id !== "ezcFsPortal") {
      const ph = document.createElement("div");
      ph.className = "ezc-stage-placeholder";
      ph.style.height = `${stage.offsetHeight || 200}px`;
      stage.parentNode.insertBefore(ph, stage);
      state.fsPlaceholder = ph;
    }
    let portal = document.getElementById("ezcFsPortal");
    if (!portal) {
      portal = document.createElement("div");
      portal.id = "ezcFsPortal";
      portal.className = "ezc-fs-portal";
      document.body.appendChild(portal);
    }
    state.fsPortal = portal;
    portal.appendChild(stage);

    stage.classList.add("is-app-fullscreen");
    document.documentElement.classList.add("ezc-fullscreen-open");
    document.body.classList.add("ezc-fullscreen-open");
    setImmersiveThemeColor(true);
    syncLandscapeRotation();
    syncFullscreenUI();
    showControlsAndScheduleHide(stage);
    const bs = backStack();
    if (bs) bs.push("ezc:fullscreen", () => exitFullscreen());
    logDiag("fullscreen_enter", `mode=app_portal_landscape rotated=${stage.classList.contains("is-rotated-landscape")}`);
  }

  function exitFullscreen() {
    const bs = backStack();
    if (bs) bs.remove("ezc:fullscreen");
    clearControlsHideTimer();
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
    state.fsPtzVisible = false;
    state.videoFit = "contain";
    if (stage) {
      stage.classList.remove("is-app-fullscreen", "is-rotated-landscape", "is-controls-hidden", "is-fs-ptz-open", "is-fit-cover");
      stage.style.width = "";
      stage.style.height = "";
      stage.style.left = "";
      stage.style.top = "";
      stage.style.transform = "";
      // Restore stage node back to its exact original slot (zero player teardown!)
      if (state.fsPlaceholder && state.fsPlaceholder.parentNode) {
        state.fsPlaceholder.replaceWith(stage);
      }
    }
    state.fsPlaceholder = null;
    if (state.fsPortal) {
      state.fsPortal.remove();
      state.fsPortal = null;
    }
    document.documentElement.classList.remove("ezc-fullscreen-open");
    document.body.classList.remove("ezc-fullscreen-open");
    setImmersiveThemeColor(false);
    if (prevMode === "app" && state.savedScrollY > 0) {
      window.scrollTo(0, state.savedScrollY);
    }
    syncFullscreenUI();
    if (isActivePlaybackState()) showControlsAndScheduleHide(stage);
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
    const reqFn = !isIOSDevice() ? (stage.requestFullscreen || stage.webkitRequestFullscreen) : null;
    if (reqFn) {
      try {
        const ret = reqFn.call(stage);
        if (ret && typeof ret.then === "function") {
          ret.then(() => {
            state.fullscreenMode = "native";
            state.fsPtzVisible = false;
            tryLockLandscape();
            syncFullscreenUI();
            showControlsAndScheduleHide(stage);
            logDiag("fullscreen_enter", "mode=native_landscape");
          }).catch((err) => {
            logDiag("fullscreen_native_fallback", err && err.message ? err.message : "rejected");
            enterAppFullscreen(stage);
          });
        } else {
          state.fullscreenMode = "native";
          state.fsPtzVisible = false;
          tryLockLandscape();
          syncFullscreenUI();
          showControlsAndScheduleHide(stage);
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
      clearControlsHideTimer();
      tryUnlockOrientation();
      state.fullscreenMode = "none";
      state.fsPtzVisible = false;
      if (stage) stage.classList.remove("is-controls-hidden", "is-fs-ptz-open");
      syncFullscreenUI();
      logDiag("fullscreen_exit", "browser_native_exit");
    }
  }
  document.addEventListener("fullscreenchange", onNativeFullscreenChange);
  document.addEventListener("webkitfullscreenchange", onNativeFullscreenChange);
  window.addEventListener("resize", syncLandscapeRotation);
  window.addEventListener("orientationchange", syncLandscapeRotation);
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", syncLandscapeRotation);
    window.visualViewport.addEventListener("scroll", syncLandscapeRotation);
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const bs = backStack();
      if (bs && bs.popTop()) return;
      if (state.confirmOpen) closeConfirmModal();
      else if (state.settingsOpen) closeSettingsSheet();
      else if (state.lightboxIndex >= 0) closeLightbox();
      else if (state.fullscreenMode === "app") exitFullscreen();
    }
  });

  async function ensureStreamInfo(cam) {
    if (!cam || !cam.online || mediaBlocked(cam)) return null;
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
    const qualBtn = document.getElementById("ezcQualBtn");
    const fsQual = document.getElementById("ezcFsQualTag");
    const cam = currentCamera();

    const qualLabel = state.quality === "hd" ? "2.5K" : "流畅";
    if (qualBtn) {
      qualBtn.textContent = qualLabel;
      qualBtn.classList.toggle("is-active", state.quality === "hd");
    }
    if (fsQual) fsQual.textContent = qualLabel;

    if (badge && cam) {
      const isPriv = cam.privacy_mask === true;
      badge.className = `ezc-live-pill${isPriv ? " is-privacy" : (state.playerState === "playing" ? " is-live" : (cam.online ? " is-online" : " is-offline"))}`;
      let txt = "在线";
      if (privacyUnknown(cam)) txt = "隐私状态待确认";
      else if (isPriv) txt = "隐私保护中";
      else if (!cam.online) txt = "离线";
      else if (state.playerState === "playing") txt = `LIVE · ${qualLabel}`;
      else if (state.playerState === "connecting" || state.playerState === "buffering") txt = "连接中";
      else if (state.playerState === "reconnecting") txt = `重连 ${state.reconnectAttempt}/${BACKOFF_MS.length}`;
      else if (state.playerState === "network_error") txt = "连接中断";
      else if (state.playerState === "auth_error") txt = "鉴权失败";
      badge.innerHTML = `<span class="ezc-dot"></span><span>${txt}</span>`;
    }

    if (playBtn) {
      const active = isActivePlaybackState();
      playBtn.classList.toggle("is-active", active);
      playBtn.innerHTML = active ? ICONS.stop : ICONS.play;
      playBtn.setAttribute("aria-label", active ? "停止直播" : "开始直播");
      playBtn.title = active ? "停止取流" : "实时观看";
    }

    if (!overlay) return;
    if (state.playerState === "connecting" || state.playerState === "buffering") {
      overlay.hidden = false;
      overlay.innerHTML = `<div class="ezc-spinner"></div><span>正在连接实时画面…</span>`;
    } else if (state.playerState === "reconnecting") {
      overlay.hidden = false;
      overlay.innerHTML = `<div class="ezc-spinner"></div><span>正在恢复连接（${state.reconnectAttempt}/${BACKOFF_MS.length}）…</span>`;
    } else if (state.playerState === "network_error" || state.playerState === "auth_error" || state.playerState === "unsupported") {
      overlay.hidden = false;
      overlay.innerHTML = `<div class="ezc-err-ico">${ICONS.wifiOff}</div><strong>${esc(state.playerErrorText || "实时画面连接中断")}</strong>`;
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "ezc-primary-pill";
      retry.textContent = "重新连接";
      retry.addEventListener("click", (e) => {
        e.stopPropagation();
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
    clearControlsHideTimer();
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
    if (!cam || !cam.online || mediaBlocked(cam)) {
      destroyPlayer("non_recoverable", cam && !cam.online ? "offline" : "stopped");
      render();
      return;
    }
    if (document.hidden || document.body.dataset.view !== "ezviz") {
      destroyPlayer("background_stop", "paused");
      return;
    }
    if (state.reconnectTimer) return;

    if (state.reconnectAttempt >= BACKOFF_MS.length) {
      state.playerState = "network_error";
      state.playerErrorText = `画面连接中断（${reason}），请检查网络后重试`;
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
      if (!latest || latest.id !== cam.id || !latest.online || mediaBlocked(latest)) return;
      if (state.playerState !== "reconnecting") return;
      attachLiveVideoStream(latest, true);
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

    state.stallTimer = setTimeout(() => {
      if (state.instanceId !== myInstance) return;
      if (state.playerState === "connecting" || state.playerState === "buffering" || state.playerState === "reconnecting") {
        logDiag("connect_timeout", "12s without first frame");
        scheduleReconnect(cam, "首帧超时");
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
      showControlsAndScheduleHide(document.getElementById("ezcStage"));
    };

    img.onerror = () => {
      if (state.instanceId !== myInstance || !img.isConnected) return;
      if (state.stallTimer) {
        clearTimeout(state.stallTimer);
        state.stallTimer = null;
      }
      scheduleReconnect(cam, "视频流中断");
    };

    img.src = `/api/ezviz/${encodeURIComponent(cam.id)}/live.mjpeg?quality=${state.quality}&t=${Date.now()}`;
  }

  function startLivePlayback(cam, { resetBackoff = true } = {}) {
    if (!cam) return;
    if (privacyUnknown(cam)) return toast("隐私状态待确认，请先重新核实");
    if (cam.privacy_mask === true) {
      toast("隐私保护已开启，请先关闭隐私遮蔽");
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

  // --- 6-Layer PTZ Safety Controller ---
  async function stopPtzIfActive() {
    if (!state.activePtzDir) return;
    const dir = state.activePtzDir;
    state.activePtzDir = null;
    const cam = currentCamera();
    if (!cam) return;
    document.querySelectorAll(".ezc-dial-dir.is-pressing").forEach((b) => b.classList.remove("is-pressing"));
    try {
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/stop`, {
        method: "POST",
        body: JSON.stringify({ direction: dir }),
      });
    } catch (_) {}
  }

  function bindPtzDirectionButton(btn, cam, dir, stageForTimer) {
    const startMove = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (mediaBlocked(cam)) {
        toast("隐私保护开启中，请先关闭隐私遮蔽");
        return;
      }
      clearControlsHideTimer();
      btn.classList.add("is-pressing");
      state.activePtzDir = dir;
      try {
        await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/start`, {
          method: "POST",
          body: JSON.stringify({ direction: dir, speed: state.ptzSpeed, max_seconds: 3.0 }),
        });
      } catch (err) {
        btn.classList.remove("is-pressing");
        state.activePtzDir = null;
        toast(err.message || "云台控制失败");
      }
    };
    const endMove = (e) => {
      e.preventDefault();
      e.stopPropagation();
      btn.classList.remove("is-pressing");
      stopPtzIfActive();
      if (stageForTimer) showControlsAndScheduleHide(stageForTimer);
    };
    btn.addEventListener("pointerdown", startMove);
    btn.addEventListener("pointerup", endMove);
    btn.addEventListener("pointercancel", endMove);
    btn.addEventListener("pointerleave", () => {
      if (state.activePtzDir === dir) {
        stopPtzIfActive();
        if (stageForTimer) showControlsAndScheduleHide(stageForTimer);
      }
    });
  }

  function buildCircularPtzDial(cam, { compact = false, stage = null } = {}) {
    const dial = document.createElement("div");
    dial.className = `ezc-dial${compact ? " is-compact" : ""}`;

    const dirs = [
      { dir: "up", cls: "is-up", ico: ICONS.chevronUp, label: "向上转动" },
      { dir: "right", cls: "is-right", ico: ICONS.chevronRight, label: "向右转动" },
      { dir: "down", cls: "is-down", ico: ICONS.chevronDown, label: "向下转动" },
      { dir: "left", cls: "is-left", ico: ICONS.chevronLeft, label: "向左转动" },
    ];
    dirs.forEach((d) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-dial-dir ${d.cls}`;
      btn.innerHTML = d.ico;
      btn.setAttribute("aria-label", d.label);
      bindPtzDirectionButton(btn, cam, d.dir, stage);
      dial.append(btn);
    });

    const center = document.createElement("button");
    center.type = "button";
    center.className = "ezc-dial-stop";
    center.innerHTML = ICONS.stop;
    center.setAttribute("aria-label", "停止云台");
    center.title = "停止";
    center.addEventListener("click", (e) => {
      e.stopPropagation();
      if (stage) showControlsAndScheduleHide(stage);
      stopPtzIfActive();
      apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/ptz/stop`, { method: "POST", body: "{}" }).catch(() => {});
      toast("已停止云台");
    });
    dial.append(center);
    return dial;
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
    stopPlaybackSession();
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
      if (state.settingsOpen) renderSettingsSheet();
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
    const activeCam = currentCamera();
    if (state.subTab === "playback" && activeCam) {
      if (mediaBlocked(activeCam) || !activeCam.online) {
        stopPlaybackSession();
      } else if (document.getElementById("ezcPbVideo")) {
        // NEVER destroy active historical playback DOM or re-query recordings during 10s background poll!
        return;
      }
    }
    if (isActivePlaybackState() && activeCam && activeCam.online && !mediaBlocked(activeCam)) {
      // NEVER destroy active live player DOM during background poll!
      syncPlayerOverlayUI();
      patchQuickControls();
      return;
    }
    if (isActivePlaybackState() && activeCam && (mediaBlocked(activeCam) || !activeCam.online)) {
      destroyPlayer(mediaBlocked(activeCam) ? "privacy_enabled" : "device_offline", mediaBlocked(activeCam) ? "stopped" : "offline");
    }
    render();
  }

  // --- Video Stage (Unified Portrait + Immersive Landscape Fullscreen) ---
  function buildStage(cam, isMulti = false) {
    const stage = document.createElement("div");
    stage.className = "ezc-stage";
    if (!isMulti) stage.id = "ezcStage";

    // Top HUD (Portrait status badge + abnormal-only alerts)
    const hudTop = document.createElement("div");
    hudTop.className = "ezc-hud-top";

    const badge = document.createElement("div");
    if (!isMulti) badge.id = "ezcLiveBadge";
    const isPriv = cam.privacy_mask === true;
    const qualLabel = state.quality === "hd" ? "2.5K" : "流畅";
    badge.className = `ezc-live-pill${isPriv ? " is-privacy" : (state.playerState === "playing" && !isMulti ? " is-live" : (cam.online ? " is-online" : " is-offline"))}`;
    badge.innerHTML = `<span class="ezc-dot"></span><span>${
      privacyUnknown(cam) ? "隐私状态待确认" : isPriv ? "隐私保护中" : (cam.online ? (state.playerState === "playing" && !isMulti ? `LIVE · ${qualLabel}` : "在线") : "离线")
    }</span>`;
    hudTop.append(badge);

    // Only surface critical/abnormal alerts on video top-right (SD normal lives in More Settings)
    const rightTags = document.createElement("div");
    rightTags.className = "ezc-hud-alerts";
    if (cam.defence === true) {
      const p = document.createElement("span");
      p.className = "ezc-alert-pill is-armed";
      p.textContent = "布防中";
      rightTags.append(p);
    }
    if (cam.sd_card_ok === false) {
      const p = document.createElement("span");
      p.className = "ezc-alert-pill is-warn";
      p.textContent = "SD卡异常";
      rightTags.append(p);
    }
    hudTop.append(rightTags);
    stage.append(hudTop);

    if (privacyUnknown(cam)) {
      const shield = document.createElement("div");
      shield.className = "ezc-shield";
      shield.innerHTML = "<strong>隐私状态待确认</strong><span>视频已暂停，请重新核实设备状态</span>";
      stage.append(shield);
      return stage;
    }

    // Privacy Shield
    if (isPriv) {
      const shield = document.createElement("div");
      shield.className = "ezc-shield";
      shield.innerHTML = `<div class="ezc-shield-ico">${ICONS.shield}</div><strong>隐私保护已开启</strong><span>镜头物理遮蔽中，视频流已停止</span>`;
      if (!isMulti && cam.capabilities && cam.capabilities.privacy_mask) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ezc-primary-pill";
        btn.textContent = "关闭隐私保护";
        btn.addEventListener("click", () => togglePrivacy(cam, false));
        shield.append(btn);
      }
      stage.append(shield);
      return stage;
    }

    // Offline Shield
    if (!cam.online) {
      const off = document.createElement("div");
      off.className = "ezc-shield is-offline";
      off.innerHTML = `<div class="ezc-shield-ico">${ICONS.wifiOff}</div><strong>${esc(cam.name)} 当前离线</strong><span>请检查设备供电或网络连接</span>`;
      if (!isMulti) {
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "ezc-ghost-pill";
        retry.textContent = "重新检测";
        retry.addEventListener("click", () => refreshStatus(true));
        off.append(retry);
      }
      stage.append(off);
      return stage;
    }

    // Video Media Layer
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
      img.alt = `${cam.name} 预览画面`;
      img.loading = "lazy";
      img.src = `${cam.snapshot_url}?quality=sub&t=${Math.floor(Date.now() / 15000)}`;
      img.onerror = () => {
        img.style.opacity = "0.18";
      };
      stage.append(img);

      if (!isMulti) {
        const ov = document.createElement("div");
        ov.className = "ezc-play-center";
        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "ezc-play-circle";
        playBtn.innerHTML = ICONS.playLg;
        playBtn.setAttribute("aria-label", "实时观看");
        playBtn.addEventListener("click", () => startLivePlayback(cam, { resetBackoff: true }));
        ov.append(playBtn);
        stage.append(ov);
      }
    }

    if (!isMulti) {
      // Landscape Fullscreen Top Bar (Single Exit button + Camera Name + Online Dot + Quality)
      const fsTop = document.createElement("div");
      fsTop.className = "ezc-fs-topbar";
      const fsLeft = document.createElement("div");
      fsLeft.className = "ezc-fs-left";
      const fsExit = document.createElement("button");
      fsExit.type = "button";
      fsExit.className = "ezc-ctrl-ico";
      fsExit.innerHTML = ICONS.chevronLeft;
      fsExit.setAttribute("aria-label", "退出全屏");
      fsExit.title = "退出全屏";
      fsExit.addEventListener("click", (e) => {
        e.stopPropagation();
        exitFullscreen();
      });
      const fsMeta = document.createElement("div");
      fsMeta.className = "ezc-fs-meta";
      fsMeta.innerHTML = `<strong>${esc(cam.name)}</strong><span class="ezc-fs-status"><i class="ezc-dot ${cam.online ? "is-live" : ""}"></i>${cam.online ? "在线" : "离线"}</span>`;
      fsLeft.append(fsExit, fsMeta);

      const fsQualTag = document.createElement("span");
      fsQualTag.id = "ezcFsQualTag";
      fsQualTag.className = "ezc-fs-qual-badge";
      fsQualTag.textContent = qualLabel;
      fsTop.append(fsLeft, fsQualTag);
      stage.append(fsTop);

      // Collapsible Right-Side Floating Circular PTZ Overlay (Landscape Fullscreen Only)
      if (cam.capabilities && cam.capabilities.ptz && !cam.privacy_mask) {
        const fsPtzWrap = document.createElement("div");
        fsPtzWrap.className = "ezc-fs-ptz-wrap";
        fsPtzWrap.append(buildCircularPtzDial(cam, { compact: true, stage }));
        stage.append(fsPtzWrap);
      }

      // Unified Sleek Translucent Bottom Control Bar (Portrait + Landscape)
      const bar = document.createElement("div");
      bar.className = "ezc-player-bar";

      const left = document.createElement("div");
      left.className = "ezc-bar-group";

      const playToggle = document.createElement("button");
      playToggle.id = "ezcPlayToggleBtn";
      playToggle.type = "button";
      playToggle.className = `ezc-ctrl-ico${isActivePlaybackState() ? " is-active" : ""}`;
      playToggle.innerHTML = isActivePlaybackState() ? ICONS.stop : ICONS.play;
      playToggle.setAttribute("aria-label", isActivePlaybackState() ? "停止直播" : "开始直播");
      playToggle.addEventListener("click", (e) => {
        e.stopPropagation();
        if (isActivePlaybackState()) {
          destroyPlayer("user_stop", "stopped");
          render();
        } else {
          startLivePlayback(cam, { resetBackoff: true });
        }
      });

      const audioBtn = document.createElement("button");
      audioBtn.id = "ezcAudioBtn";
      audioBtn.type = "button";
      audioBtn.className = `ezc-ctrl-ico${state.audioState === "unmuted" || state.audioState === "enabling" ? " is-active" : ""}`;
      audioBtn.innerHTML = state.audioState === "unmuted" ? ICONS.volumeOn : (state.audioState === "enabling" ? ICONS.volumeMid : ICONS.volumeOff);
      audioBtn.setAttribute("aria-label", "声音切换");
      audioBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        showControlsAndScheduleHide(stage);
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

      left.append(playToggle, audioBtn);

      const right = document.createElement("div");
      right.className = "ezc-bar-group";

      const qualBtn = document.createElement("button");
      qualBtn.id = "ezcQualBtn";
      qualBtn.type = "button";
      qualBtn.className = `ezc-ctrl-pill${state.quality === "hd" ? " is-active" : ""}`;
      qualBtn.textContent = qualLabel;
      qualBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        showControlsAndScheduleHide(stage);
        state.quality = state.quality === "hd" ? "sub" : "hd";
        if (isActivePlaybackState()) {
          syncPlayerOverlayUI();
          ensureStreamInfo(cam);
          attachLiveVideoStream(cam, false);
        } else {
          toast(`已切换默认画质：${state.quality === "hd" ? "2.5K 高清" : "流畅"}`);
          render();
        }
      });

      const capBtn = document.createElement("button");
      capBtn.type = "button";
      capBtn.className = "ezc-ctrl-ico";
      capBtn.innerHTML = ICONS.camera;
      capBtn.setAttribute("aria-label", "抓拍");
      capBtn.title = "抓拍";
      capBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        showControlsAndScheduleHide(stage);
        doCapture(cam);
      });

      // Landscape-only Video Fit toggle (适应屏幕 contain / 填满屏幕 cover)
      const fitBtn = document.createElement("button");
      fitBtn.id = "ezcFitBtn";
      fitBtn.type = "button";
      fitBtn.className = "ezc-ctrl-ico ezc-only-fs";
      fitBtn.innerHTML = ICONS.fitCover;
      fitBtn.setAttribute("aria-label", "填满屏幕");
      fitBtn.title = "适应/填满屏幕";
      fitBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        state.videoFit = state.videoFit === "cover" ? "contain" : "cover";
        syncFullscreenUI();
        showControlsAndScheduleHide(stage);
        toast(state.videoFit === "cover" ? "已切换：填满屏幕" : "已恢复：适应屏幕");
      });

      // Landscape-only PTZ overlay toggle button (replaces duplicate exit button!)
      if (cam.capabilities && cam.capabilities.ptz) {
        const ptzToggle = document.createElement("button");
        ptzToggle.id = "ezcFsPtzToggleBtn";
        ptzToggle.type = "button";
        ptzToggle.className = "ezc-ctrl-ico ezc-only-fs";
        ptzToggle.innerHTML = ICONS.move;
        ptzToggle.setAttribute("aria-label", "云台控制");
        ptzToggle.title = "显示/隐藏云台";
        ptzToggle.addEventListener("click", (e) => {
          e.stopPropagation();
          state.fsPtzVisible = !state.fsPtzVisible;
          syncFullscreenUI();
          showControlsAndScheduleHide(stage);
        });
        right.append(ptzToggle);
      }

      // Portrait-only Fullscreen enter button (hidden in fullscreen since Top Bar owns Exit!)
      const fsBtn = document.createElement("button");
      fsBtn.id = "ezcFsBtn";
      fsBtn.type = "button";
      fsBtn.className = "ezc-ctrl-ico ezc-only-portrait";
      fsBtn.innerHTML = ICONS.maximize;
      fsBtn.setAttribute("aria-label", "全屏");
      fsBtn.title = "全屏";
      fsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleFullscreen(stage);
      });

      right.append(fitBtn, qualBtn, capBtn, fsBtn);
      bar.append(left, right);
      stage.append(bar);

      // Tap video surface to toggle control bar in both Portrait live & Landscape fullscreen
      stage.addEventListener("click", (e) => {
        if (!isActivePlaybackState() && state.fullscreenMode === "none") return;
        if (e.target.closest && e.target.closest(".ezc-player-bar, .ezc-fs-topbar, .ezc-fs-ptz-wrap, button")) {
          showControlsAndScheduleHide(stage);
          return;
        }
        if (stage.classList.contains("is-controls-hidden")) {
          showControlsAndScheduleHide(stage);
        } else {
          clearControlsHideTimer();
          stage.classList.add("is-controls-hidden");
        }
      });
    }

    return stage;
  }

  // --- Device Control Actions ---
  async function togglePrivacy(cam, enabled) {
    if (state.loadingAction) return;
    state.loadingAction = true;
    try {
      if (enabled) destroyPlayer("privacy_toggle_on", "stopped");
      const result = await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/privacy`, {
        method: "POST",
        body: JSON.stringify({ enabled: Boolean(enabled) }),
      });
      if (result?.confirmed !== true || result.privacy_mask !== enabled || result.camera_id !== cam.id) {
        throw new Error("隐私操作未确认，请重新核实");
      }
      cam.privacy_mask = result.privacy_mask;
      toast(enabled ? `${cam.name} 已开启隐私保护` : `${cam.name} 已关闭隐私保护`);
      render();
      refreshStatus(false);
    } catch (err) {
      const selected = state.cameras.find(c => c.id === cam.id);
      if (selected) {
        selected.privacy_mask = null;
        selected.privacy_pending = true;
        render();
      }
      toast(err.message || "隐私保护设置失败");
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
      toast(err.message || "布防设置失败");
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
      if (state.settingsOpen) renderSettingsSheet();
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
    if (mediaBlocked(cam)) return toast("隐私保护中或状态未确认，禁止抓拍");
    try {
      toast("正在高清抓拍…");
      await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/capture`, {
        method: "POST",
        body: JSON.stringify({ quality: "hd", source: "local_rtsp", note: "手动抓拍" }),
      });
      toast("已保存到相册");
      if (state.subTab === "captures") loadCaptures();
    } catch (err) {
      toast(err.message || "抓拍失败");
    }
  }

  // --- High-Frequency 4-Button Quick Controls ---
  function buildQuickControls(cam) {
    const caps = cam.capabilities || {};
    const grid = document.createElement("div");
    grid.id = "ezcQuickGrid";
    grid.className = "ezc-quick-grid";

    const items = [];
    if (caps.privacy_mask === true) {
      items.push({
        ico: cam.privacy_mask ? ICONS.shield : ICONS.shieldOff,
        label: "隐私保护",
        sub: privacyUnknown(cam) ? "点击核实" : cam.privacy_mask ? "已开启" : "已关闭",
        cls: cam.privacy_mask ? "is-privacy-on" : "",
        onClick: () => privacyUnknown(cam) ? refreshStatus(true) : togglePrivacy(cam, !cam.privacy_mask),
      });
    }
    if (caps.defence === true) {
      items.push({
        ico: cam.defence ? ICONS.bell : ICONS.bellOff,
        label: "布防控制",
        sub: cam.defence ? "布防中" : "已撤防",
        cls: cam.defence ? "is-active" : "",
        onClick: () => toggleDefence(cam, !cam.defence),
      });
    }
    items.push({
      ico: ICONS.history,
      label: "录像回放",
      sub: cam.sd_card_ok ? "本地录像" : "查看存储",
      cls: state.subTab === "playback" ? "is-active" : "",
      onClick: () => setSubTab("playback"),
    });
    items.push({
      ico: ICONS.sliders,
      label: "更多设置",
      sub: "设备与高级",
      cls: "",
      onClick: () => openSettingsSheet(),
    });

    items.forEach((it) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-quick-card ${it.cls}`.trim();
      btn.innerHTML = `<span class="ezc-q-well">${it.ico}</span><span class="ezc-q-title">${it.label}</span><span class="ezc-q-state">${it.sub}</span>`;
      btn.addEventListener("click", it.onClick);
      grid.append(btn);
    });
    return grid;
  }

  function patchQuickControls() {
    const old = document.getElementById("ezcQuickGrid");
    const cam = currentCamera();
    if (!old || !cam) return;
    old.replaceWith(buildQuickControls(cam));
  }

  function syncSubTabsUI() {
    document.querySelectorAll("#ezcSubTabs .ezc-subtab").forEach((el) => {
      el.classList.toggle("is-active", el.dataset.tabId === state.subTab);
    });
  }

  function patchSubPanel() {
    const host = document.getElementById("ezcSubPanelHost");
    const cam = currentCamera();
    if (!host || !cam) return;
    host.innerHTML = "";
    if (state.subTab === "ptz") host.append(buildPtzPanel(cam));
    else if (state.subTab === "events") host.append(buildEventsPanel(cam));
    else if (state.subTab === "captures") host.append(buildCapturesPanel(cam));
    else host.append(buildPlaybackPanel(cam));
  }

  // --- Sub-Panel 1: Circular PTZ Dial + Speed Segmented Control + Presets ---
  function buildPtzPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const caps = cam.capabilities || {};
    if (!caps.ptz) {
      panel.innerHTML = `<div class="ezc-empty">当前摄像头不支持云台转动。</div>`;
      return panel;
    }

    const body = document.createElement("div");
    body.className = "ezc-ptz-body";
    body.append(buildCircularPtzDial(cam, { compact: false }));

    const controls = document.createElement("div");
    controls.className = "ezc-ptz-controls";

    const spdRow = document.createElement("div");
    spdRow.className = "ezc-speed-bar";
    const spdLabel = document.createElement("span");
    spdLabel.className = "ezc-speed-label";
    spdLabel.textContent = "云台速度";
    const spdSeg = document.createElement("div");
    spdSeg.className = "ezc-speed-seg";
    [{ v: 0, t: "慢速" }, { v: 1, t: "中速" }, { v: 2, t: "快速" }].forEach((s) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `ezc-speed-opt${state.ptzSpeed === s.v ? " is-active" : ""}`;
      b.textContent = s.t;
      b.addEventListener("click", () => {
        state.ptzSpeed = s.v;
        patchSubPanel();
      });
      spdSeg.append(b);
    });
    spdRow.append(spdLabel, spdSeg);

    const tip = document.createElement("p");
    tip.className = "ezc-ptz-hint";
    tip.textContent = "按住转动，松开停止";

    controls.append(spdRow, tip);
    body.append(controls);
    panel.append(body);

    if (caps.ptz_presets) {
      const preSec = document.createElement("div");
      preSec.className = "ezc-section-divider";
      const preHeader = document.createElement("div");
      preHeader.className = "ezc-sec-head";
      preHeader.innerHTML = `<strong>常用预置点</strong>`;
      const addBtn = document.createElement("button");
      addBtn.type = "button";
      addBtn.className = "ezc-text-btn";
      addBtn.innerHTML = `${ICONS.plus}<span>保存当前位置</span>`;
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
      preSec.append(preHeader);

      const wrap = document.createElement("div");
      wrap.className = "ezc-presets-wrap";
      const presets = Array.isArray(cam.presets) ? cam.presets : [];
      if (!presets.length) {
        wrap.innerHTML = `<span class="ezc-muted-note">调整好角度后，点击右上角即可保存快捷位置。</span>`;
      } else {
        presets.forEach((p) => {
          const pill = document.createElement("div");
          pill.className = "ezc-preset-pill";
          const go = document.createElement("button");
          go.type = "button";
          go.className = "ezc-preset-go";
          go.textContent = p.name || `位置 ${p.preset_index}`;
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
          del.className = "ezc-preset-del";
          del.innerHTML = ICONS.close;
          del.setAttribute("aria-label", "删除预置点");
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
      preSec.append(wrap);
      panel.append(preSec);
    }

    return panel;
  }

  function buildSubpageHeader(title, rightEl) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.createSubpageBar === "function") {
      return window.SmartHomeUI.createSubpageBar({
        title,
        backLabel: "返回监控",
        onBack: () => setSubTab("ptz"),
        rightEl,
      });
    }
    const bar = document.createElement("div");
    bar.className = "sh-subpage-bar";
    const back = document.createElement("button");
    back.type = "button";
    back.className = "sh-subpage-back";
    back.innerHTML = ICONS.chevronLeft;
    back.addEventListener("click", () => setSubTab("ptz"));
    const t = document.createElement("strong");
    t.className = "sh-subpage-title";
    t.textContent = title;
    const r = document.createElement("div");
    r.className = "sh-subpage-right";
    if (rightEl) r.append(rightEl);
    bar.append(back, t, r);
    return bar;
  }

  // --- Sub-Panel 2: Events ---
  function buildEventsPanel() {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const acts = document.createElement("div");
    acts.className = "ezc-sec-actions";
    const syncBtn = document.createElement("button");
    syncBtn.type = "button";
    syncBtn.className = "ezc-text-btn";
    syncBtn.innerHTML = `${ICONS.refresh}<span>同步</span>`;
    syncBtn.addEventListener("click", () => {
      toast("正在同步云端告警…");
      loadEvents(true);
    });
    const ackBtn = document.createElement("button");
    ackBtn.type = "button";
    ackBtn.className = "ezc-text-btn is-subtle";
    ackBtn.textContent = "已读";
    ackBtn.addEventListener("click", async () => {
      await apiCall("/api/ezviz/events/ack", { method: "POST", body: "{}" }).catch(() => {});
      loadEvents(false);
    });
    acts.append(syncBtn, ackBtn);
    panel.append(buildSubpageHeader("告警事件", acts));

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
      row.className = `ezc-row-item${ev.severity === "warning" ? " is-warn" : ""}`;
      const main = document.createElement("div");
      main.className = "ezc-row-main";
      main.innerHTML = `<strong></strong><small></small>`;
      main.querySelector("strong").textContent = ev.summary || ev.event_type;
      main.querySelector("small").textContent = `${(ev.occurred_at || "").replace("T", " ").slice(0, 16)}${ev.acknowledged ? "" : " · 未读"}`;
      row.append(main);
      list.append(row);
    });
    panel.append(list);
    return panel;
  }

  // --- Confirm Dialog (Priority #1 in BackStack) ---
  function closeConfirmModal() {
    state.confirmOpen = false;
    const bs = backStack();
    if (bs) bs.remove("ezc:confirm");
    const m = document.getElementById("ezcConfirmModal");
    if (m) m.remove();
  }

  function openConfirmModal({ title, message, confirmText = "确认删除", onConfirm }) {
    closeConfirmModal();
    state.confirmOpen = true;
    const bs = backStack();
    if (bs) bs.push("ezc:confirm", () => closeConfirmModal());

    const backdrop = document.createElement("div");
    backdrop.id = "ezcConfirmModal";
    backdrop.className = "ezc-confirm-backdrop";
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeConfirmModal();
    });

    const card = document.createElement("div");
    card.className = "ezc-confirm-card";
    card.setAttribute("role", "alertdialog");
    card.innerHTML = `<strong>${esc(title)}</strong><p>${esc(message)}</p>`;

    const actions = document.createElement("div");
    actions.className = "ezc-confirm-actions";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "ezc-confirm-btn";
    cancelBtn.textContent = "取消";
    cancelBtn.addEventListener("click", closeConfirmModal);

    const okBtn = document.createElement("button");
    okBtn.type = "button";
    okBtn.className = "ezc-confirm-btn is-danger";
    okBtn.textContent = confirmText;
    okBtn.addEventListener("click", async () => {
      closeConfirmModal();
      if (typeof onConfirm === "function") await onConfirm();
    });

    actions.append(cancelBtn, okBtn);
    card.append(actions);
    backdrop.append(card);
    document.body.append(backdrop);
  }

  // --- Immersive Photo Lightbox (Top-Level Body Portal, Swipe + Pinch/Double-Tap Zoom + Save + Confirm Delete) ---
  function closeLightbox() {
    const bs = backStack();
    if (bs) bs.remove("ezc:lightbox");
    state.lightboxIndex = -1;
    state.lightboxScale = 1;
    const portal = document.getElementById("ezcLightboxPortal");
    if (portal) portal.remove();
    if (state.fullscreenMode === "none") {
      document.documentElement.classList.remove("ezc-fullscreen-open");
      document.body.classList.remove("ezc-fullscreen-open");
      setImmersiveThemeColor(false);
    }
    if (state.savedAlbumScrollY > 0) {
      window.scrollTo(0, state.savedAlbumScrollY);
    }
  }

  function openLightbox(index) {
    if (!state.captures.length) return;
    if (state.lightboxIndex < 0) {
      state.savedAlbumScrollY = window.scrollY || document.documentElement.scrollTop || 0;
    }
    state.lightboxIndex = Math.max(0, Math.min(index, state.captures.length - 1));
    state.lightboxScale = 1;
    const bs = backStack();
    if (bs) bs.push("ezc:lightbox", () => closeLightbox());

    document.documentElement.classList.add("ezc-fullscreen-open");
    document.body.classList.add("ezc-fullscreen-open");
    setImmersiveThemeColor(true);
    renderLightbox();
  }

  function renderLightbox() {
    const cap = state.captures[state.lightboxIndex];
    if (!cap) {
      closeLightbox();
      return;
    }
    let portal = document.getElementById("ezcLightboxPortal");
    if (!portal) {
      portal = document.createElement("div");
      portal.id = "ezcLightboxPortal";
      portal.className = "ezc-lb-portal";
      document.body.append(portal);
    }
    portal.innerHTML = "";

    const top = document.createElement("div");
    top.className = "ezc-lb-topbar";
    const backBtn = document.createElement("button");
    backBtn.type = "button";
    backBtn.className = "ezc-ctrl-ico";
    backBtn.innerHTML = ICONS.chevronLeft;
    backBtn.setAttribute("aria-label", "返回相册");
    backBtn.addEventListener("click", closeLightbox);

    const meta = document.createElement("div");
    meta.className = "ezc-lb-meta";
    meta.innerHTML = `<strong>${state.lightboxIndex + 1} / ${state.captures.length}</strong><small>${esc((cap.created_at || "").replace("T", " ").slice(0, 16))}</small>`;

    const spacer = document.createElement("div");
    spacer.style.width = "44px";
    top.append(backBtn, meta, spacer);

    const canvas = document.createElement("div");
    canvas.className = "ezc-lb-canvas";
    const img = document.createElement("img");
    img.className = "ezc-lb-img";
    img.src = cap.image_url;
    img.alt = cap.note || cap.camera_name || "抓拍图片";

    function applyScale(s) {
      state.lightboxScale = Math.max(1, Math.min(4, s));
      img.style.transform = state.lightboxScale > 1 ? `scale(${state.lightboxScale.toFixed(2)})` : "";
    }

    // Touch gestures: double-tap zoom, pinch zoom, horizontal swipe prev/next
    let lastTapTs = 0;
    let swipeStartX = 0;
    let pinchStartDist = 0;
    let pinchStartScale = 1;

    canvas.addEventListener("touchstart", (e) => {
      if (e.touches.length === 2) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        pinchStartDist = Math.hypot(dx, dy);
        pinchStartScale = state.lightboxScale;
      } else if (e.touches.length === 1) {
        swipeStartX = e.touches[0].clientX;
      }
    }, { passive: true });

    canvas.addEventListener("touchmove", (e) => {
      if (e.touches.length === 2 && pinchStartDist > 10) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        const dist = Math.hypot(dx, dy);
        applyScale(pinchStartScale * (dist / pinchStartDist));
      }
    }, { passive: true });

    canvas.addEventListener("touchend", (e) => {
      if (e.touches.length === 0 && pinchStartDist > 0) {
        pinchStartDist = 0;
        return;
      }
      if (e.changedTouches.length === 1 && state.lightboxScale <= 1.05) {
        const dx = e.changedTouches[0].clientX - swipeStartX;
        if (Math.abs(dx) > 48) {
          if (dx < 0 && state.lightboxIndex < state.captures.length - 1) {
            openLightbox(state.lightboxIndex + 1);
            return;
          }
          if (dx > 0 && state.lightboxIndex > 0) {
            openLightbox(state.lightboxIndex - 1);
            return;
          }
        }
        const now = Date.now();
        if (now - lastTapTs < 300) {
          applyScale(state.lightboxScale > 1.2 ? 1 : 2);
          lastTapTs = 0;
        } else {
          lastTapTs = now;
        }
      }
    });

    img.addEventListener("dblclick", () => {
      applyScale(state.lightboxScale > 1.2 ? 1 : 2);
    });

    canvas.append(img);

    if (state.lightboxIndex > 0) {
      const prevBtn = document.createElement("button");
      prevBtn.type = "button";
      prevBtn.className = "ezc-lb-nav is-prev";
      prevBtn.innerHTML = ICONS.chevronLeft;
      prevBtn.setAttribute("aria-label", "上一张");
      prevBtn.addEventListener("click", () => openLightbox(state.lightboxIndex - 1));
      canvas.append(prevBtn);
    }
    if (state.lightboxIndex < state.captures.length - 1) {
      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "ezc-lb-nav is-next";
      nextBtn.innerHTML = ICONS.chevronRight;
      nextBtn.setAttribute("aria-label", "下一张");
      nextBtn.addEventListener("click", () => openLightbox(state.lightboxIndex + 1));
      canvas.append(nextBtn);
    }

    const bottom = document.createElement("div");
    bottom.className = "ezc-lb-bottombar";

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "ezc-lb-act";
    saveBtn.innerHTML = `${ICONS.download}<span>保存图片</span>`;
    saveBtn.addEventListener("click", () => {
      const a = document.createElement("a");
      a.href = cap.image_url;
      a.download = `ezviz_${cap.id || Date.now()}.jpg`;
      document.body.append(a);
      a.click();
      a.remove();
      toast("已开始保存图片");
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "ezc-lb-act is-danger";
    delBtn.innerHTML = `${ICONS.trash}<span>删除图片</span>`;
    delBtn.addEventListener("click", () => {
      openConfirmModal({
        title: "删除抓拍图片",
        message: "删除后无法恢复，确定要删除这张抓拍照片吗？",
        confirmText: "确认删除",
        onConfirm: async () => {
          try {
            await apiCall(`/api/ezviz/captures/${encodeURIComponent(cap.id)}`, { method: "DELETE" });
            state.captures = state.captures.filter((x) => x.id !== cap.id);
            toast("已删除图片");
            patchSubPanel();
            if (!state.captures.length) closeLightbox();
            else openLightbox(Math.min(state.lightboxIndex, state.captures.length - 1));
          } catch (err) {
            toast(err.message || "删除失败");
          }
        },
      });
    });

    bottom.append(saveBtn, delBtn);
    portal.append(top, canvas, bottom);
  }

  // --- Sub-Panel 3: Captures Album (with Unified Back Header + Lightbox Preview) ---
  function buildCapturesPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ezc-text-btn";
    btn.innerHTML = `${ICONS.camera}<span>立即抓拍</span>`;
    btn.addEventListener("click", async () => {
      await doCapture(cam);
      loadCaptures();
    });
    panel.append(buildSubpageHeader("抓拍相册", btn));

    if (!state.captures.length) {
      const empty = document.createElement("div");
      empty.className = "ezc-empty";
      empty.textContent = "暂无抓拍照片，点击右上角即可保存高清画面。";
      panel.append(empty);
      return panel;
    }

    const grid = document.createElement("div");
    grid.className = "ezc-gallery";
    state.captures.forEach((cap, idx) => {
      const card = document.createElement("div");
      card.className = "ezc-cap-card";
      const img = document.createElement("img");
      img.src = cap.image_url;
      img.alt = cap.note || cap.camera_name;
      img.loading = "lazy";
      img.addEventListener("click", () => openLightbox(idx));
      const meta = document.createElement("div");
      meta.className = "ezc-cap-meta";
      const t = document.createElement("span");
      t.textContent = (cap.created_at || "").replace("T", " ").slice(5, 16);
      const del = document.createElement("button");
      del.type = "button";
      del.className = "ezc-cap-del";
      del.textContent = "删除";
      del.addEventListener("click", () => {
        openConfirmModal({
          title: "删除抓拍图片",
          message: "删除后无法恢复，确定要删除这张抓拍照片吗？",
          confirmText: "确认删除",
          onConfirm: async () => {
            try {
              await apiCall(`/api/ezviz/captures/${encodeURIComponent(cap.id)}`, { method: "DELETE" });
              state.captures = state.captures.filter((x) => x.id !== cap.id);
              patchSubPanel();
            } catch (err) {
              toast(err.message || "删除失败");
            }
          },
        });
      });
      meta.append(t, del);
      card.append(img, meta);
      grid.append(card);
    });
    panel.append(grid);
    return panel;
  }

  // --- Sub-Panel 4: Playback (with Unified Back Header) ---
  function buildPlaybackPanel(cam) {
    const panel = document.createElement("div");
    panel.className = "ezc-panel";
    panel.append(buildSubpageHeader("录像回放"));

    const stRow = document.createElement("div");
    stRow.className = "ezc-row-item";
    stRow.innerHTML = `
      <span class="ezc-row-ico">${ICONS.hardDrive}</span>
      <div class="ezc-row-main">
        <strong>本地 SD 卡录像</strong>
        <small>${cam.sd_card_ok ? "存储卡状态正常，支持按需查询历史录像" : "未检测到可用 SD 卡"} · 云存储：${cam.cloud_storage_active ? "已开通" : "未开通"}</small>
      </div>
    `;
    panel.append(stRow);

    const bjNow = new Date(Date.now() + 8 * 3600000);
    const today = bjNow.toISOString().slice(0, 10);
    if (!state.pbDate) state.pbDate = today;

    // 1. In-App Compatible Video Player Stage (H.264+AAC HLS for iPhone Safari/PWA & PC Chrome/Edge)
    const stage = document.createElement("div");
    stage.className = "ezc-pb-stage";
    stage.innerHTML = `
      <video id="ezcPbVideo" class="ezc-pb-video" playsinline webkit-playsinline controls ${state.pbMuted ? "muted" : ""}></video>
      <div class="ezc-pb-overlay" id="ezcPbOverlay" ${state.pbSessionId ? "hidden" : ""}>
        <div class="ezc-pb-status" id="ezcPbStatus">${esc(state.pbErrorText || state.pbStatusText || (mediaBlocked(cam) ? "隐私遮蔽已开启，请先关闭隐私保护后再回放" : "请选择日期与录像片段开始回放"))}</div>
        <div class="ezc-pb-overlay-actions">
          <button type="button" class="ezc-pb-mini-btn" id="ezcPbRetryBtn" hidden>重新播放</button>
          <button type="button" class="ezc-pb-mini-btn is-primary" id="ezcPbBackLiveBtn">返回实时观看</button>
        </div>
      </div>
    `;
    panel.append(stage);

    // Quick transport bar (Play/Pause, -15s, +15s, Speed, Sound, Fullscreen, Back to Live)
    const ctrlBar = document.createElement("div");
    ctrlBar.className = "ezc-pb-controls";
    ctrlBar.innerHTML = `
      <button type="button" class="ezc-pb-ctrl" data-pb-act="toggle">播放/暂停</button>
      <button type="button" class="ezc-pb-ctrl" data-pb-act="rew">-15秒</button>
      <button type="button" class="ezc-pb-ctrl" data-pb-act="fwd">+15秒</button>
      <button type="button" class="ezc-pb-ctrl" data-pb-act="speed">${state.pbSpeed}x</button>
      <button type="button" class="ezc-pb-ctrl" data-pb-act="mute">${state.pbMuted ? "静音" : "有声"}</button>
      <button type="button" class="ezc-pb-ctrl" data-pb-act="fs">全屏</button>
      <button type="button" class="ezc-pb-ctrl is-live" data-pb-act="live">实时</button>
    `;
    panel.append(ctrlBar);

    const setOverlay = (text, { isError = false, show = true } = {}) => {
      state.pbStatusText = isError ? "" : text;
      state.pbErrorText = isError ? text : "";
      const ov = document.getElementById("ezcPbOverlay");
      const stEl = document.getElementById("ezcPbStatus");
      const retryEl = document.getElementById("ezcPbRetryBtn");
      if (stEl) stEl.textContent = text;
      if (retryEl) retryEl.hidden = !isError;
      if (ov) ov.hidden = !show;
    };

    const startCompatPlayback = async (startTime, stopTime) => {
      if (mediaBlocked(cam)) {
        setOverlay("摄像头已开启隐私遮蔽，暂不可回放历史录像", { isError: true });
        return;
      }
      if (!cam.online) {
        setOverlay("摄像头暂时离线，请检查网络连接", { isError: true });
        return;
      }
      if (state.pbSessionId && state.pbActiveSeg && state.pbActiveSeg.start_time === startTime && state.pbActiveSeg.stop_time === stopTime && !state.pbErrorText) {
        const v = document.getElementById("ezcPbVideo");
        if (v && v.paused) v.play().catch(() => {});
        return;
      }
      const reqToken = ++state.pbReqSeq;
      state.pbActiveSeg = { start_time: startTime, stop_time: stopTime };
      await stopPlaybackSession({ keepUi: true });
      if (reqToken !== state.pbReqSeq) return;
      state.pbLoading = true;
      setOverlay("正在加载历史录像…", { show: true });
      try {
        const res = await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/playback/session`, {
          method: "POST",
          body: JSON.stringify({
            start_time: startTime,
            stop_time: stopTime,
            source: cam.sd_card_ok ? "local" : "cloud",
          }),
        });
        if (reqToken !== state.pbReqSeq) {
          if (res && res.session_id) {
            fetch(`/api/ezviz/playback/sessions/${encodeURIComponent(res.session_id)}`, { method: "DELETE", credentials: "same-origin", keepalive: true }).catch(() => {});
          }
          return;
        }
        if (!res || !res.hls_url) throw new Error("EMPTY_PLAYBACK");
        state.pbSessionId = res.session_id;
        const vid = document.getElementById("ezcPbVideo");
        if (!vid) return;
        vid.muted = state.pbMuted;
        vid.playbackRate = state.pbSpeed;
        const onFail = () => setOverlay("网络连接中断或录像加载失败，请点击重新播放", { isError: true });
        vid.onerror = onFail;
        vid.onloadeddata = () => {
          state.pbLoading = false;
          setOverlay("", { show: false });
        };
        if (vid.canPlayType("application/vnd.apple.mpegurl")) {
          vid.src = res.hls_url;
          vid.play().catch(() => setOverlay("录像已就绪，请点击播放按钮", { show: false }));
        } else {
          const Hls = await loadHlsLib();
          if (!Hls || !Hls.isSupported()) {
            setOverlay("当前浏览器暂不支持此录像格式", { isError: true });
            return;
          }
          const hls = new Hls({ maxBufferLength: 20, maxMaxBufferLength: 40, backBufferLength: 15 });
          state.pbHls = hls;
          hls.on(Hls.Events.ERROR, (_, data) => { if (data && data.fatal) onFail(); });
          hls.on(Hls.Events.MANIFEST_PARSED, () => {
            vid.play().catch(() => {});
          });
          hls.loadSource(res.hls_url);
          hls.attachMedia(vid);
        }
      } catch (err) {
        state.pbLoading = false;
        setOverlay(mapPlaybackError(err), { isError: true });
      }
    };

    stage.querySelector("#ezcPbBackLiveBtn")?.addEventListener("click", () => {
      stopPlaybackSession();
      setSubTab("ptz");
    });
    stage.querySelector("#ezcPbRetryBtn")?.addEventListener("click", () => {
      if (state.pbActiveSeg) startCompatPlayback(state.pbActiveSeg.start_time, state.pbActiveSeg.stop_time);
    });

    ctrlBar.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-pb-act]");
      if (!btn) return;
      const act = btn.dataset.pbAct;
      const vid = document.getElementById("ezcPbVideo");
      if (act === "live") {
        stopPlaybackSession();
        setSubTab("ptz");
        return;
      }
      if (!vid) return;
      if (act === "toggle") {
        if (vid.paused) vid.play().catch(() => {});
        else vid.pause();
      } else if (act === "rew") {
        vid.currentTime = Math.max(0, (vid.currentTime || 0) - 15);
      } else if (act === "fwd") {
        vid.currentTime = (vid.currentTime || 0) + 15;
      } else if (act === "speed") {
        const speeds = [0.5, 1, 1.5, 2];
        state.pbSpeed = speeds[(speeds.indexOf(state.pbSpeed) + 1) % speeds.length];
        vid.playbackRate = state.pbSpeed;
        btn.textContent = `${state.pbSpeed}x`;
      } else if (act === "mute") {
        state.pbMuted = !state.pbMuted;
        vid.muted = state.pbMuted;
        btn.textContent = state.pbMuted ? "静音" : "有声";
      } else if (act === "fs") {
        if (typeof vid.webkitEnterFullscreen === "function") vid.webkitEnterFullscreen();
        else if (typeof vid.requestFullscreen === "function") vid.requestFullscreen().catch(() => {});
      }
    });

    // 2. Date Selector + 24-Hour Recording Timeline
    const timelineBox = document.createElement("div");
    timelineBox.className = "ezc-pb-timeline-box";
    timelineBox.innerHTML = `
      <div class="ezc-pb-tl-head">
        <label class="ezc-pb-field"><span>录像日期</span><input type="date" id="ezcPbDate" value="${esc(state.pbDate)}" max="${today}"></label>
        <button type="button" class="ezc-pb-mini-btn" id="ezcPbRefreshTl">刷新片段</button>
      </div>
      <div class="ezc-pb-tl-track" id="ezcPbTrack" title="点击高亮片段开始回放"></div>
      <div class="ezc-pb-tl-scale"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>
      <div class="ezc-pb-seg-list" id="ezcPbSegList"><span class="ezc-muted-note">正在查询当日录像片段…</span></div>
    `;
    panel.append(timelineBox);

    const loadRecordingsForDate = async (dateStr) => {
      const track = document.getElementById("ezcPbTrack");
      const listEl = document.getElementById("ezcPbSegList");
      if (!track || !listEl) return;
      if (mediaBlocked(cam)) {
        listEl.innerHTML = `<span class="ezc-muted-note">隐私遮蔽开启中，暂不可查询录像片段</span>`;
        track.innerHTML = "";
        return;
      }
      listEl.innerHTML = `<span class="ezc-muted-note">正在查询 ${esc(dateStr)} 录像片段…</span>`;
      try {
        const src = cam.sd_card_ok ? "local" : "cloud";
        const res = await apiCall(`/api/ezviz/${encodeURIComponent(cam.id)}/recordings?date=${encodeURIComponent(dateStr)}&source=${encodeURIComponent(src)}`);
        const segs = Array.isArray(res?.segments) ? res.segments : [];
        state.pbSegments = segs;
        if (!segs.length) {
          track.innerHTML = "";
          listEl.innerHTML = `<span class="ezc-muted-note">当前日期暂无录像片段</span>`;
          return;
        }
        track.innerHTML = segs.map((s, idx) => {
          const left = ((s.start_sec / 86400) * 100).toFixed(3);
          const width = Math.max(0.45, ((Math.max(30, s.end_sec - s.start_sec) / 86400) * 100)).toFixed(3);
          return `<span class="ezc-pb-tl-bar${s.type === "ALARM" ? " is-alarm" : ""}" data-seg-idx="${idx}" style="left:${left}%;width:${width}%" title="${esc(s.start_hm)} - ${esc(s.stop_hm)}"></span>`;
        }).join("");
        const latest = segs[segs.length - 1];
        if (latest) {
          const sInp = document.getElementById("ezcPbStart");
          const eInp = document.getElementById("ezcPbEnd");
          if (sInp) sInp.value = latest.start_hm.slice(0, 5);
          if (eInp) eInp.value = latest.stop_hm.slice(0, 5);
        }
        const recent = segs.slice(-24).reverse();
        listEl.innerHTML = recent.map((s) => {
          const origIdx = segs.indexOf(s);
          const dur = s.duration_sec >= 60 ? `${Math.round(s.duration_sec / 60)}分钟` : `${s.duration_sec}秒`;
          return `<button type="button" class="ezc-pb-seg-chip" data-seg-idx="${origIdx}"><span>${esc(s.start_hm)}</span><small>${esc(dur)}</small></button>`;
        }).join("");
      } catch (err) {
        track.innerHTML = "";
        listEl.innerHTML = `<span class="ezc-muted-note">${esc(mapPlaybackError(err))}</span>`;
      }
    };

    const onSegClick = (ev) => {
      const el = ev.target.closest("[data-seg-idx]");
      if (!el) return;
      const seg = state.pbSegments[Number(el.dataset.segIdx)];
      if (!seg) return;
      const sInp = document.getElementById("ezcPbStart");
      const eInp = document.getElementById("ezcPbEnd");
      if (sInp) sInp.value = seg.start_hm.slice(0, 5);
      if (eInp) eInp.value = seg.stop_hm.slice(0, 5);
      startCompatPlayback(seg.start_time, seg.stop_time);
    };
    timelineBox.querySelector("#ezcPbTrack")?.addEventListener("click", onSegClick);
    timelineBox.querySelector("#ezcPbSegList")?.addEventListener("click", onSegClick);
    timelineBox.querySelector("#ezcPbDate")?.addEventListener("change", (e) => {
      state.pbDate = e.target.value || today;
      loadRecordingsForDate(state.pbDate);
    });
    timelineBox.querySelector("#ezcPbRefreshTl")?.addEventListener("click", () => loadRecordingsForDate(state.pbDate));
    setTimeout(() => loadRecordingsForDate(state.pbDate), 0);

    // 3. Custom Time Range Form
    const form = document.createElement("div");
    form.className = "ezc-playback-bar";
    form.innerHTML = `
      <label class="ezc-pb-field"><span>开始</span><input type="time" id="ezcPbStart" value="08:00"></label>
      <label class="ezc-pb-field"><span>结束</span><input type="time" id="ezcPbEnd" value="08:30"></label>
    `;
    const queryBtn = document.createElement("button");
    queryBtn.type = "button";
    queryBtn.className = "ezc-primary-pill";
    queryBtn.textContent = "开始回放";
    queryBtn.addEventListener("click", () => {
      const d = (document.getElementById("ezcPbDate") || {}).value || state.pbDate || today;
      const s = (document.getElementById("ezcPbStart") || {}).value || "08:00";
      const e = (document.getElementById("ezcPbEnd") || {}).value || "08:30";
      if (s >= e) { toast("结束时间须晚于开始时间"); return; }
      startCompatPlayback(`${d} ${s}:00`, `${d} ${e}:00`);
    });
    form.append(queryBtn);
    panel.append(form);

    const moreHint = document.createElement("div");
    moreHint.className = "ezc-sec-head ezc-section-divider";
    moreHint.innerHTML = `<span class="ezc-muted-note">需要配置指示灯、画面翻转或安防自动化？</span>`;
    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "ezc-text-btn";
    openBtn.textContent = "打开更多设置";
    openBtn.addEventListener("click", openSettingsSheet);
    moreHint.append(openBtn);
    panel.append(moreHint);

    return panel;
  }

  // --- More Settings Bottom Sheet Modal (Retains 100% of Low-Frequency & Advanced Features) ---
  function openSettingsSheet() {
    state.settingsOpen = true;
    const bs = backStack();
    if (bs) bs.push("ezc:settings", () => closeSettingsSheet());
    loadTemplates();
    renderSettingsSheet();
  }

  function closeSettingsSheet() {
    state.settingsOpen = false;
    const bs = backStack();
    if (bs) bs.remove("ezc:settings");
    const modal = document.getElementById("ezcSettingsModal");
    if (modal) modal.remove();
  }

  function renderSettingsSheet() {
    const cam = currentCamera();
    if (!cam) return;
    let modal = document.getElementById("ezcSettingsModal");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "ezcSettingsModal";
      modal.className = "ezc-sheet-backdrop";
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeSettingsSheet();
      });
      document.body.append(modal);
    }
    const caps = cam.capabilities || {};
    modal.innerHTML = "";

    const sheet = document.createElement("div");
    sheet.className = "ezc-sheet";
    sheet.setAttribute("role", "dialog");
    sheet.setAttribute("aria-label", "更多设置");

    const handle = document.createElement("div");
    handle.className = "ezc-sheet-handle";

    const head = document.createElement("div");
    head.className = "ezc-sheet-head";
    head.innerHTML = `<strong>${esc(cam.name)} · 更多设置</strong>`;
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "ezc-sheet-close";
    closeBtn.innerHTML = ICONS.close;
    closeBtn.setAttribute("aria-label", "关闭");
    closeBtn.addEventListener("click", closeSettingsSheet);
    head.append(closeBtn);

    const body = document.createElement("div");
    body.className = "ezc-sheet-body";

    // Group 1: Device Controls (Indicator Light, Mirror Flip)
    if (caps.indicator_light === true || caps.ptz_mirror === true) {
      const grp = document.createElement("div");
      grp.className = "ezc-sheet-group";
      if (caps.indicator_light === true) {
        const row = document.createElement("div");
        row.className = "ezc-sheet-row";
        row.innerHTML = `<span class="ezc-row-ico">${ICONS.sun}</span><div class="ezc-row-main"><strong>状态指示灯</strong><small>${cam.indicator_light ? "已开启" : "已关闭"}</small></div>`;
        const sw = document.createElement("button");
        sw.type = "button";
        sw.className = `ezc-switch${cam.indicator_light ? " is-on" : ""}`;
        sw.setAttribute("aria-pressed", String(Boolean(cam.indicator_light)));
        sw.addEventListener("click", () => toggleLight(cam, !cam.indicator_light));
        row.append(sw);
        grp.append(row);
      }
      if (caps.ptz_mirror === true) {
        const row = document.createElement("div");
        row.className = "ezc-sheet-row";
        row.innerHTML = `<span class="ezc-row-ico">${ICONS.flip}</span><div class="ezc-row-main"><strong>画面翻转</strong><small>中心镜像翻转（倒装时使用）</small></div>`;
        const act = document.createElement("button");
        act.type = "button";
        act.className = "ezc-text-btn";
        act.textContent = "立即翻转";
        act.addEventListener("click", () => doMirror(cam));
        row.append(act);
        grp.append(row);
      }
      body.append(grp);
    }

    // Group 2: Storage & Device Info (technical details cleanly moved here!)
    const infoGrp = document.createElement("div");
    infoGrp.className = "ezc-sheet-group";
    infoGrp.innerHTML = `
      <div class="ezc-sheet-row">
        <span class="ezc-row-ico">${ICONS.hardDrive}</span>
        <div class="ezc-row-main">
          <strong>存储状态</strong>
          <small>SD 卡：${cam.sd_card_ok ? "正常" : "未检测到"} · 云存储：${cam.cloud_storage_active ? "已开通" : "未开通"}</small>
        </div>
      </div>
      <div class="ezc-sheet-row">
        <span class="ezc-row-ico">${ICONS.info}</span>
        <div class="ezc-row-main">
          <strong>设备信息</strong>
          <small>${[
            cam.serial_masked ? `序列号 ${esc(cam.serial_masked)}` : "",
            cam.firmware ? `固件 ${esc(cam.firmware)}` : "",
            cam.signal != null ? `Wi-Fi ${esc(cam.signal)}%` : "",
            state.cloudConfigured ? "本地流 + 萤石云控制" : "本地局域网直连",
            `今日云API ${esc(state.apiCallsToday)} 次`,
          ].filter(Boolean).join(" · ")}</small>
        </div>
      </div>
    `;
    body.append(infoGrp);

    // Group 3: Automation Templates
    const autoGrp = document.createElement("div");
    autoGrp.className = "ezc-sheet-group";
    const autoHead = document.createElement("div");
    autoHead.className = "ezc-sheet-label";
    autoHead.innerHTML = `${ICONS.zap}<span>关联安防自动化</span>`;
    autoGrp.append(autoHead);
    if (!state.templates.length) {
      const em = document.createElement("div");
      em.className = "ezc-muted-note";
      em.style.padding = "8px 14px 12px";
      em.textContent = "正在加载推荐场景模板…";
      autoGrp.append(em);
    } else {
      state.templates.forEach((tpl) => {
        const row = document.createElement("div");
        row.className = "ezc-sheet-row";
        const main = document.createElement("div");
        main.className = "ezc-row-main";
        main.innerHTML = `<strong></strong><small></small>`;
        main.querySelector("strong").textContent = tpl.name;
        main.querySelector("small").textContent = tpl.description;
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "ezc-text-btn";
        addBtn.textContent = "添加";
        addBtn.addEventListener("click", async () => {
          try {
            await apiCall("/api/automations", { method: "POST", body: JSON.stringify(tpl.rule) });
            toast(`已创建「${tpl.name}」（默认停用）`);
          } catch (err) {
            toast(err.message || "创建规则失败");
          }
        });
        row.append(main, addBtn);
        autoGrp.append(row);
      });
    }
    body.append(autoGrp);

    // Group 4: Diagnostics & PTZ Safety Technical Note
    const diag = document.createElement("details");
    diag.className = "ezc-diag-box";
    diag.innerHTML = `<summary>播放器诊断与安全说明（已脱敏 · ${state.diagLogs.length} 条）</summary>`;
    const safeNote = document.createElement("p");
    safeNote.className = "ezc-muted-note";
    safeNote.style.margin = "8px 0 6px";
    safeNote.textContent = "云台内置服务端 3 秒防失控超时保护；页面切换、失焦或触控中断时自动发送停止指令。";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "ezc-text-btn";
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
    diag.append(safeNote, copyBtn, pre);
    body.append(diag);

    sheet.append(handle, head, body);
    modal.append(sheet);
  }

  // --- Root Render ---
  function render() {
    const container = document.getElementById("ezvizGrid");
    if (!container) return;
    container.innerHTML = "";
    const root = document.createElement("div");
    root.className = "ezc-root";

    if (!state.cameras.length) {
      root.innerHTML = `<div class="ezc-empty">暂未检测到已配置的摄像头。</div>`;
      container.append(root);
      return;
    }

    // Unified Lightweight Top Switcher (NO duplicate title, NO duplicate refresh!)
    const top = document.createElement("div");
    top.className = "ezc-topbar";

    const seg = document.createElement("div");
    seg.className = "ezc-seg";
    state.cameras.forEach((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ezc-seg-btn${state.viewMode === "single" && state.activeCameraId === c.id ? " is-active" : ""}`;
      btn.innerHTML = `<span class="ezc-seg-dot ${c.online ? "is-on" : ""}"></span><span>${esc(c.name.replace("摄像头", ""))}</span>`;
      btn.addEventListener("click", () => {
        if (state.activeCameraId !== c.id || state.viewMode !== "single") {
          stopPtzIfActive();
          stopPlaybackSession();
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

    const gearBtn = document.createElement("button");
    gearBtn.type = "button";
    gearBtn.className = "ezc-top-gear";
    gearBtn.innerHTML = ICONS.settings;
    gearBtn.setAttribute("aria-label", "更多设置");
    gearBtn.title = "更多设置";
    gearBtn.addEventListener("click", openSettingsSheet);

    top.append(seg, gearBtn);
    root.append(top);

    // Multi-Camera View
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
        info.className = "ezc-multi-info";
        info.innerHTML = `<strong>${esc(c.name)}</strong><small>${
          privacyUnknown(c) ? "隐私状态待确认" : c.privacy_mask ? "隐私保护中" : (c.online ? (c.defence ? "在线 · 布防中" : "在线") : "离线")
        }</small>`;
        const enter = document.createElement("button");
        enter.type = "button";
        enter.className = "ezc-text-btn";
        enter.textContent = "进入查看";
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
    root.append(buildQuickControls(cam));

    // Simplified 4-Tab Bar: 云台 | 事件 | 相册 | 回放
    const subtabs = document.createElement("div");
    subtabs.id = "ezcSubTabs";
    subtabs.className = "ezc-subtabs";
    const tabs = [
      { id: "ptz", label: "云台" },
      { id: "events", label: state.unreadEvents > 0 ? `事件 ${state.unreadEvents}` : "事件" },
      { id: "captures", label: "相册" },
      { id: "playback", label: "回放" },
    ];
    tabs.forEach((t) => {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.tabId = t.id;
      b.className = `ezc-subtab${state.subTab === t.id ? " is-active" : ""}`;
      b.textContent = t.label;
      b.addEventListener("click", () => setSubTab(t.id));
      subtabs.append(b);
    });
    root.append(subtabs);

    const subHost = document.createElement("div");
    subHost.id = "ezcSubPanelHost";
    if (state.subTab === "ptz") subHost.append(buildPtzPanel(cam));
    else if (state.subTab === "events") subHost.append(buildEventsPanel(cam));
    else if (state.subTab === "captures") subHost.append(buildCapturesPanel(cam));
    else subHost.append(buildPlaybackPanel(cam));
    root.append(subHost);

    container.append(root);
    syncPlayerOverlayUI();
    syncAudioButtonUI();
    syncFullscreenUI();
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
      closeConfirmModal();
      closeSettingsSheet();
      closeLightbox();
      const bs = backStack();
      if (bs) bs.removePrefix("ezc:");
      stopPtzIfActive();
      if (isActivePlaybackState() || state.audioEl) {
        destroyPlayer("leave_view", "stopped");
      }
    },
    refresh: refreshStatus,
    openSettings: openSettingsSheet,
    closeSettings: closeSettingsSheet,
    openSubTab: setSubTab,
    openLightboxForTest(idx = 0) {
      openLightbox(idx);
    },
    closeLightboxForTest() {
      closeLightbox();
    },
    enterFullscreenForTest() {
      const st = document.getElementById("ezcStage");
      if (st) enterAppFullscreen(st);
    },
    exitFullscreenForTest() {
      exitFullscreen();
    },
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
