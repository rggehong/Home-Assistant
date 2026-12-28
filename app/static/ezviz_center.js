/* Ezviz Smart Camera Center — P1..P5 Unified Mobile Control Panel */
(function () {
  "use strict";

  const state = {
    cameras: [],
    cloudConfigured: false,
    apiCallsToday: 0,
    activeCameraId: null,
    viewMode: "single", // "single" | "multi"
    subTab: "ptz", // "ptz" | "captures" | "events" | "more"
    playing: false,
    quality: "sub", // "sub" | "hd"
    audio: false,
    audioEl: null,
    ptzSpeed: 1,
    activePtzDir: null,
    captures: [],
    events: [],
    unreadEvents: 0,
    templates: [],
    loadingAction: false,
    deps: null,
  };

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
          throw new Error(detail);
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

  function stopAudio() {
    state.audio = false;
    if (state.audioEl) {
      try {
        state.audioEl.pause();
        state.audioEl.removeAttribute("src");
        state.audioEl.load();
      } catch (_) {}
      state.audioEl = null;
    }
  }

  function startAudio(cam) {
    stopAudio();
    if (!cam || !cam.online || cam.privacy_mask) return;
    const a = new Audio();
    a.preload = "none";
    a.src = `/api/ezviz/${encodeURIComponent(cam.id)}/live.mp3?t=${Date.now()}`;
    state.audioEl = a;
    state.audio = true;
    a.onerror = () => {
      if (state.audioEl === a) {
        stopAudio();
        toast("音频流连接中断，请重试");
        const btn = document.getElementById("ezcAudioBtn");
        if (btn) {
          btn.classList.remove("is-on");
          btn.textContent = "🔇 静音";
        }
      }
    };
    const p = a.play();
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        if (state.audioEl === a) {
          stopAudio();
          toast("浏览器限制了自动播放声音，请再次点击开启声音");
        }
      });
    }
  }

  function stopLiveMedia() {
    state.playing = false;
    stopAudio();
    const root = document.getElementById("ezvizGrid");
    if (!root) return;
    root.querySelectorAll("img[data-ezc-live], video[data-ezc-live]").forEach((node) => {
      node.onerror = null;
      if (node.tagName === "VIDEO") {
        try {
          node.pause();
          node.removeAttribute("src");
          node.load();
        } catch (_) {}
      } else {
        node.removeAttribute("src");
      }
    });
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

  // Always release media and stop PTZ when tab hidden / page hidden / window blur
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stopPtzIfActive();
      if (state.playing) {
        stopLiveMedia();
        render();
      }
    }
  });
  window.addEventListener("pagehide", () => {
    stopPtzIfActive();
    stopLiveMedia();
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
      render();
    } catch (_) {}
  }

  async function loadEvents(sync = false) {
    const cam = currentCamera();
    if (!cam) return;
    try {
      const data = await apiCall(`/api/ezviz/events?camera_id=${encodeURIComponent(cam.id)}&limit=30&sync=${sync ? 1 : 0}`);
      state.events = Array.isArray(data.events) ? data.events : [];
      state.unreadEvents = Number(data.unread_count || 0);
      render();
    } catch (_) {}
  }

  async function loadTemplates() {
    if (state.templates.length) return;
    try {
      const data = await apiCall("/api/ezviz/templates");
      state.templates = Array.isArray(data.templates) ? data.templates : [];
      render();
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
    // Do NOT tear down active live video/audio DOM during 10s background polling
    const activeCam = currentCamera();
    if (state.playing && activeCam && activeCam.online && !activeCam.privacy_mask) {
      return;
    }
    if (state.playing && activeCam && (activeCam.privacy_mask || !activeCam.online)) {
      stopLiveMedia();
    }
    render();
  }

  function buildStage(cam, isMulti = false) {
    const stage = document.createElement("div");
    stage.className = "ezc-stage";

    const badge = document.createElement("div");
    const isPriv = cam.privacy_mask === true;
    badge.className = `ezc-stage-badge${isPriv ? " is-privacy" : (cam.online ? " is-live" : "")}`;
    badge.innerHTML = `<span class="ezc-dot"></span><span>${
      isPriv ? "隐私遮蔽中" : (cam.online ? (state.playing && !isMulti ? `LIVE · ${state.quality === "hd" ? "2.5K高清" : "流畅"}` : "在线") : "离线")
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
      off.innerHTML = `<div style="font-size:26px">📡</div><strong>${cam.name} 当前离线</strong><span>请检查设备供电或局域网连接 (${cam.ip})</span>`;
      stage.append(off);
      return stage;
    }

    if (!isMulti && state.playing) {
      const img = document.createElement("img");
      img.dataset.ezcLive = "1";
      img.alt = `${cam.name} 实时画面`;
      img.src = `/api/ezviz/${encodeURIComponent(cam.id)}/live.mjpeg?quality=${state.quality}&t=${Date.now()}`;
      img.onerror = () => {
        if (!state.playing || !img.isConnected) return;
        toast("实时画面连接中断，请点击重连");
        stopLiveMedia();
        render();
      };
      stage.append(img);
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
        playBtn.addEventListener("click", () => {
          state.playing = true;
          render();
        });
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
      playToggle.type = "button";
      playToggle.className = `ezc-bar-btn${state.playing ? " is-on" : ""}`;
      playToggle.textContent = state.playing ? "⏸ 停止" : "▶ 直播";
      playToggle.addEventListener("click", () => {
        if (state.playing) stopLiveMedia();
        else state.playing = true;
        render();
      });

      const qualBtn = document.createElement("button");
      qualBtn.type = "button";
      qualBtn.className = `ezc-bar-btn${state.quality === "hd" ? " is-on" : ""}`;
      qualBtn.textContent = state.quality === "hd" ? "2.5K 高清" : "流畅";
      qualBtn.addEventListener("click", () => {
        state.quality = state.quality === "hd" ? "sub" : "hd";
        if (state.playing) render();
        else toast(`已切换默认画质：${state.quality === "hd" ? "2.5K 高清" : "流畅"}`);
      });

      const audioBtn = document.createElement("button");
      audioBtn.id = "ezcAudioBtn";
      audioBtn.type = "button";
      audioBtn.className = `ezc-bar-btn${state.audio ? " is-on" : ""}`;
      audioBtn.textContent = state.audio ? "🔊 声音开" : "🔇 静音";
      audioBtn.addEventListener("click", () => {
        if (state.audio) {
          stopAudio();
          audioBtn.classList.remove("is-on");
          audioBtn.textContent = "🔇 静音";
        } else {
          startAudio(cam);
          audioBtn.classList.add("is-on");
          audioBtn.textContent = "🔊 声音开";
          if (!state.playing) {
            state.playing = true;
            render();
          }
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
      fsBtn.type = "button";
      fsBtn.className = "ezc-bar-btn";
      fsBtn.textContent = "⛶ 全屏";
      fsBtn.addEventListener("click", () => {
        if (document.fullscreenElement) {
          document.exitFullscreen().catch(() => {});
        } else if (stage.requestFullscreen) {
          stage.requestFullscreen().catch(() => {});
        } else if (stage.webkitRequestFullscreen) {
          stage.webkitRequestFullscreen();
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
      if (enabled) stopLiveMedia();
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
      render();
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
      render();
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
        render();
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
          render();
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
              render();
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
          render();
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

    // Storage & Playback status
    const stBox = document.createElement("div");
    stBox.className = "ezc-row-card";
    stBox.innerHTML = `
      <div class="ezc-row-main">
        <strong>录像与存储状态</strong>
        <small>本地 SD 卡：${cam.sd_card_ok ? "正常（支持按需回放）" : "未检测到"} · 云存储：${cam.cloud_storage_active ? "已开通" : "未开通付费服务"}</small>
      </div>
    `;
    panel.append(stBox);

    // Opt-in Automation Templates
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

    // Device Info & API stats strip
    const meta = document.createElement("div");
    meta.className = "ezc-meta-strip";
    meta.innerHTML = [
      `<span>设备：${cam.name}</span>`,
      cam.serial_masked ? `<span>序列号：${cam.serial_masked}</span>` : "",
      cam.firmware ? `<span>固件：${cam.firmware}</span>` : "",
      cam.signal != null ? `<span>Wi-Fi：${cam.signal}%</span>` : "",
      `<span>今日云API调用：${state.apiCallsToday}次</span>`,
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

    // Top camera switcher + multi-view + refresh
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
          stopLiveMedia();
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
        stopLiveMedia();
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
        info.innerHTML = `<strong style="display:block;font-size:14px">${c.name}</strong><small style="font-size:11px;color:var(--text-secondary,#64748b)">${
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

    // Sub-tabs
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
        render();
        if (t.id === "captures") loadCaptures();
        if (t.id === "events") loadEvents(false);
        if (t.id === "more") loadTemplates();
      });
      subtabs.append(b);
    });
    root.append(subtabs);

    if (state.subTab === "ptz") root.append(buildPtzPanel(cam));
    else if (state.subTab === "captures") root.append(buildCapturesPanel(cam));
    else if (state.subTab === "events") root.append(buildEventsPanel(cam));
    else root.append(buildMorePanel(cam));

    container.append(root);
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
      if (state.playing) {
        stopLiveMedia();
      }
    },
    refresh: refreshStatus,
  };
})();
