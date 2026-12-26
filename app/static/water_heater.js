// Shared Huawei SmartHome gas water heater panel for H5 (iPhone 16 Pro optimized) and Desktop.
function createWaterHeaterPanel({ mobile, api, headers, showToast, onUpdate }) {
  const host = document.querySelector(mobile ? "#waterHeaterView .water-heater-card" : "#desktopWaterHeater");
  const dialog = document.querySelector(mobile ? "#waterHeaterAuthDialog" : "#desktopWaterHeaterAuthDialog");
  if (!host || !dialog) {
    return { render: () => {}, refresh: async () => {}, openAuth: () => {} };
  }

  let data = null;
  let schedules = [];
  let schedulesLoaded = false;
  let busy = false;
  let pendingField = null;
  let whSeq = 0;
  let followUpTimer = null;
  let savingSched = false;
  let tempDraft = null;
  let modeDraft = null;
  let schedFormDraft = { start_time: "07:00", end_time: "08:30", repeat: "workdays" };
  let authState = {
    step: "credentials",
    sessionId: "",
    prompt: "",
    channels: [],
    error: "",
    submitting: false,
    sendingCode: false,
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ensureControlsMount() {
    let mount = host.querySelector(".wh-dynamic-mount");
    if (!mount) {
      mount = document.createElement("div");
      mount.className = "wh-dynamic-mount";
      const anchorBtn = host.querySelector(mobile ? "#waterHeaterAuthButton" : "#desktopWaterHeaterBadge");
      if (anchorBtn && anchorBtn.parentNode === host) {
        host.insertBefore(mount, anchorBtn);
      } else {
        host.appendChild(mount);
      }
    }
    return mount;
  }

  async function loadSchedules() {
    try {
      const list = await api("/api/water-heater/schedules", { headers: headers() });
      schedules = Array.isArray(list) ? list : [];
      schedulesLoaded = true;
      if (data) render(data);
    } catch {
      // ignore transient poll error
    }
  }

  function renderDialog() {
    const closeId = mobile ? "closeWaterHeaterAuthDialog" : "closeDesktopWaterHeaterAuthDialog";
    const challengeHtml = authState.step === "challenge" ? `
      <p class="wh-auth-prompt">${esc(authState.prompt || "请输入华为账号安全验证码完成登录。")}</p>
      <form class="wh-auth-form" data-wh-verify-form>
        ${authState.channels.length ? `
        <label>
          <span>验证方式</span>
          <div class="wh-auth-row">
            <select name="channel_key">
              ${authState.channels.map((ch) => `<option value="${esc(ch.key)}">${esc(ch.kind === "sms" ? "短信" : ch.kind === "email" ? "邮箱" : "设备")} · ${esc(ch.name)}</option>`).join("")}
            </select>
            <button type="button" class="wh-btn secondary" data-wh-send-code ${authState.sendingCode ? "disabled" : ""}>${authState.sendingCode ? "发送中…" : "发送验证码"}</button>
          </div>
        </label>` : ""}
        <label>
          <span>验证码</span>
          <input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" placeholder="输入收到的验证码" required>
        </label>
        <div class="wh-footer-actions">
          <button type="submit" class="wh-btn" ${authState.submitting ? "disabled" : ""}>${authState.submitting ? "验证中…" : "完成验证并接入"}</button>
          <button type="button" class="wh-btn secondary" data-wh-back-cred>返回重填密码</button>
        </div>
        <p class="wh-auth-error">${esc(authState.error)}</p>
      </form>
    ` : `
      <p>使用绑定了史密斯燃气热水器的<strong>华为智慧生活</strong>账号登录。密码仅用于本次向华为鉴权，服务器不会保存密码。</p>
      <form class="wh-auth-form" data-wh-login-form>
        <label>
          <span>华为账号（手机号或邮箱）</span>
          <input type="text" name="account" autocomplete="username" placeholder="例如 139xxxx0000" required>
        </label>
        <label>
          <span>华为账号密码</span>
          <input type="password" name="password" autocomplete="current-password" placeholder="华为账号密码" required>
        </label>
        <div class="wh-footer-actions">
          <button type="submit" class="wh-btn" ${authState.submitting ? "disabled" : ""}>${authState.submitting ? "登录中…" : "登录华为智慧生活"}</button>
          ${data?.cloud_authorized ? `<button type="button" class="wh-btn danger" data-wh-logout ${authState.submitting ? "disabled" : ""}>退出授权</button>` : ""}
        </div>
        <p class="wh-auth-error">${esc(authState.error)}</p>
      </form>
    `;

    dialog.innerHTML = `
      <div class="cloud-auth-dialog">
        <button type="button" class="dialog-close" id="${closeId}" aria-label="关闭">×</button>
        <span class="micro-label">HUAWEI SMART HOME</span>
        <h3>华为智慧生活云端授权</h3>
        ${challengeHtml}
      </div>
    `;

    dialog.querySelector(`#${closeId}`)?.addEventListener("click", () => dialog.close());

    const loginForm = dialog.querySelector("[data-wh-login-form]");
    if (loginForm) {
      loginForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (authState.submitting) return;
        const fd = new FormData(loginForm);
        const account = String(fd.get("account") || "").trim();
        const password = String(fd.get("password") || "");
        if (!account || !password) return;
        authState.submitting = true;
        authState.error = "";
        renderDialog();
        try {
          const res = await api("/api/water-heater/auth/begin", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify({ account, password }),
          });
          if (res.status === "authenticated") {
            dialog.close();
            if (res.water_heater) render(res.water_heater);
            loadSchedules();
            showToast("华为智慧生活授权成功");
          } else if (res.status === "challenge") {
            authState.step = "challenge";
            authState.sessionId = res.session_id || "";
            authState.prompt = res.prompt || "";
            authState.channels = Array.isArray(res.channels) ? res.channels : [];
            authState.error = "";
          }
        } catch (err) {
          authState.error = err.message || "华为登录失败";
        } finally {
          authState.submitting = false;
          if (dialog.open) renderDialog();
        }
      });
    }

    const sendBtn = dialog.querySelector("[data-wh-send-code]");
    if (sendBtn) {
      sendBtn.addEventListener("click", async () => {
        if (authState.sendingCode || !authState.sessionId) return;
        const select = dialog.querySelector('select[name="channel_key"]');
        const channelKey = select ? select.value : (authState.channels[0]?.key || "");
        if (!channelKey) return;
        authState.sendingCode = true;
        authState.error = "";
        renderDialog();
        try {
          const res = await api("/api/water-heater/auth/send-code", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify({ session_id: authState.sessionId, channel_key: channelKey }),
          });
          authState.prompt = res.prompt || "验证码已发送，请查收。";
          if (Array.isArray(res.channels)) authState.channels = res.channels;
          showToast("验证码已发送");
        } catch (err) {
          authState.error = err.message || "发送验证码失败";
        } finally {
          authState.sendingCode = false;
          if (dialog.open) renderDialog();
        }
      });
    }

    const verifyForm = dialog.querySelector("[data-wh-verify-form]");
    if (verifyForm) {
      verifyForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (authState.submitting || !authState.sessionId) return;
        const fd = new FormData(verifyForm);
        const code = String(fd.get("code") || "").trim();
        if (!code) return;
        authState.submitting = true;
        authState.error = "";
        renderDialog();
        try {
          const res = await api("/api/water-heater/auth/verify", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify({ session_id: authState.sessionId, code }),
          });
          authState.step = "credentials";
          authState.sessionId = "";
          dialog.close();
          if (res.water_heater) render(res.water_heater);
          loadSchedules();
          showToast("华为智慧生活验证通过，已同步设备");
        } catch (err) {
          authState.error = err.message || "验证码验证失败";
        } finally {
          authState.submitting = false;
          if (dialog.open) renderDialog();
        }
      });
    }

    dialog.querySelector("[data-wh-back-cred]")?.addEventListener("click", () => {
      authState.step = "credentials";
      authState.sessionId = "";
      authState.error = "";
      renderDialog();
    });

    dialog.querySelector("[data-wh-logout]")?.addEventListener("click", async () => {
      if (!window.confirm("确认退出华为智慧生活云端授权？")) return;
      authState.submitting = true;
      renderDialog();
      try {
        const res = await api("/api/water-heater/auth/logout", {
          method: "POST",
          headers: headers(),
        });
        dialog.close();
        render(res);
        showToast("已退出华为授权");
      } catch (err) {
        authState.error = err.message || "退出失败";
      } finally {
        authState.submitting = false;
        if (dialog.open) renderDialog();
      }
    });
  }

  function openAuth() {
    authState.error = "";
    renderDialog();
    if (!dialog.open) dialog.showModal();
  }

  async function sendCommand(payload) {
    if (busy || !data?.control_ready) return;
    busy = true;
    pendingField = Object.keys(payload || {})[0] || null;
    if (followUpTimer) {
      clearTimeout(followUpTimer);
      followUpTimer = null;
    }
    const mySeq = ++whSeq;
    render(data);
    try {
      const updated = await api("/api/water-heater/command", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify(payload),
      });
      tempDraft = null;
      modeDraft = null;
      whSeq = Math.max(whSeq, mySeq);
      render(updated);
      if (typeof onUpdate === "function") onUpdate(updated);
      if (updated && updated.command_confirmed === false) {
        showToast("指令已下发，等待热水器同步最新状态…");
        const followSeq = whSeq;
        followUpTimer = setTimeout(() => {
          followUpTimer = null;
          if (whSeq !== followSeq) return;
          refresh(true).catch(() => {});
        }, 2200);
      } else {
        showToast("燃气热水器状态已同步");
      }
    } catch (err) {
      showToast(err.message || "燃气热水器操作失败");
    } finally {
      busy = false;
      pendingField = null;
      render(data);
    }
  }

  function formatRuleNote(item) {
    if (!item.enabled) return "已暂停";
    if (item.is_range) {
      const parts = [];
      if (item.last_on_status === "ok") parts.push(`开:已执行`);
      else if (item.last_on_status === "failed") parts.push(`开:失败(${item.last_on_error || ""})`);
      if (item.last_off_status === "ok") parts.push(`关:已执行`);
      else if (item.last_off_status === "failed") parts.push(`关:失败(${item.last_off_error || ""})`);
      return parts.length ? parts.join(" · ") : "自动按时段开关";
    }
    if (item.last_status === "ok") return `上次已执行 (${item.last_fired_date || ""})`;
    if (item.last_status === "failed") return `上次失败：${item.last_error || ""}`;
    return "等待执行";
  }

  function render(device) {
    if (!device) return;
    data = device;
    const connected = Boolean(device.cloud_authorized && device.dev_id);
    if (host.classList) host.classList.toggle("is-connected", connected);

    if (connected && !schedulesLoaded) {
      schedulesLoaded = true;
      loadSchedules();
    }

    if (mobile) {
      const s = document.querySelector("#waterHeaterStatus");
      const l = document.querySelector("#waterHeaterLanStatus");
      const c = document.querySelector("#waterHeaterCloudStatus");
      const n = document.querySelector("#waterHeaterNotice");
      const b = document.querySelector("#waterHeaterAuthButton");
      if (s) s.textContent = connected
        ? `${device.room || "厨房"} · ${device.model || "JSQ-SJS"} · ${device.status_text || ""}`
        : (device.status_text || "");
      if (l) l.textContent = device.online ? "在线" : (device.cloud_authorized ? "离线" : "未连接");
      if (c) c.textContent = device.cloud_authorized ? (device.control_ready ? "已授权 · 可控" : "已授权") : "未授权";
      if (n) n.textContent = device.notice || "";
      if (b) b.textContent = device.cloud_authorized ? "管理华为云授权" : "登录华为智慧生活";
    } else {
      const s = document.querySelector("#desktopWaterHeaterStatus");
      const c = document.querySelector("#desktopWaterHeaterControl");
      const b = document.querySelector("#desktopWaterHeaterBadge");
      if (s) s.textContent = `${device.model || "JSQ-SJS"} · ${device.status_text || ""}`;
      if (c) c.textContent = device.control_ready ? "已可控制" : (device.cloud_authorized ? "已授权" : "等待授权");
      if (b) {
        b.textContent = device.cloud_authorized ? "管理云授权" : "登录华为智慧生活";
        b.classList.toggle("online", Boolean(device.online));
      }
    }

    const mount = ensureControlsMount();
    if (!device.cloud_authorized) {
      mount.innerHTML = "";
      return;
    }

    const activeEl = document.activeElement;
    if (activeEl && mount.contains(activeEl) && activeEl.matches("input, select")) {
      return;
    }

    const caps = Array.isArray(device.capabilities) ? device.capabilities : [];
    const minT = Number(device.min_temperature || 35);
    const maxT = Number(device.max_temperature || 60);
    const curTarget = device.target_temperature;
    const selectedT = tempDraft ?? curTarget ?? 45;
    const tempOptions = [];
    for (let t = minT; t <= maxT; t += 1) {
      tempOptions.push(`<option value="${t}" ${t === selectedT ? "selected" : ""}>${t}℃</option>`);
    }

    const hasAlert = device.gas_safe === false || device.machine_safe === false || Boolean(device.fault_code);
    const safeLabel = device.gas_safe === false ? "燃气告警"
      : device.machine_safe === false ? "整机故障"
      : device.burning ? "燃烧中"
      : device.looping ? "零冷水循环"
      : "安全待机";

    const metricsHtml = mobile ? `
      <div class="wh-hero-stage">
        <div class="wh-hero-top">
          <div>
            <span class="micro-label">设定沐浴水温</span>
            <div class="wh-hero-temp"><strong data-wh-hero-temp>${selectedT != null ? selectedT : (curTarget != null ? curTarget : "—")}</strong><span>℃</span></div>
          </div>
          ${caps.includes("target_temperature") ? `
          <div class="wh-temp-stepper">
            <button type="button" class="wh-step-btn" data-wh-temp-step="-1" ${!device.control_ready || busy || selectedT <= minT ? "disabled" : ""} aria-label="降低水温">−</button>
            <button type="button" class="wh-step-btn" data-wh-temp-step="1" ${!device.control_ready || busy || selectedT >= maxT ? "disabled" : ""} aria-label="升高水温">＋</button>
          </div>` : ""}
        </div>
        <div class="wh-hero-apply-row" data-wh-hero-apply-row ${selectedT === curTarget ? "hidden" : ""}>
          <span>待确认水温：<b data-wh-hero-draft>${selectedT}</b>℃（当前 ${curTarget ?? "—"}℃）</span>
          <button type="button" class="wh-hero-apply-btn" data-wh-hero-apply ${!device.control_ready || busy ? "disabled" : ""}>确认调整</button>
        </div>
        <div class="wh-hero-sub">
          <div><span>实时进水温度</span><strong>${device.current_temperature != null ? device.current_temperature + "℃" : "—"}</strong></div>
          <div class="${hasAlert ? "is-alert" : ""}"><span>当前运行状态</span><strong>${esc(safeLabel)}</strong></div>
        </div>
      </div>
    ` : `
      <div class="wh-metrics">
        <div class="wh-metric"><strong>${curTarget != null ? curTarget + "℃" : "—"}</strong><span>设定温度</span></div>
        <div class="wh-metric"><strong>${device.current_temperature != null ? device.current_temperature + "℃" : "—"}</strong><span>进水温度</span></div>
        <div class="wh-metric ${hasAlert ? "is-alert" : ""}"><strong>${esc(safeLabel)}</strong><span>运行状态</span></div>
      </div>
    `;

    const quickButtons = [];
    if (caps.includes("power")) {
      quickButtons.push(`
        <button type="button" class="wh-quick-btn ${device.power ? "is-on" : ""}" data-wh-power ${!device.control_ready || busy ? "disabled" : ""}>
          <span>电源开关</span>
          <small>${busy && pendingField === "power" ? "同步中…" : (device.power ? "已开启" : "已关闭")}</small>
        </button>
      `);
    }
    if (caps.includes("preheat")) {
      let preSub = device.preheat ? "已开启" : "已关闭";
      if (device.preheat && device.preheat_auto_off_at) {
        const remMs = Date.parse(device.preheat_auto_off_at) - Date.now();
        if (Number.isFinite(remMs) && remMs > 0) {
          const sec = Math.ceil(remMs / 1000);
          preSub = `已开启 · 剩 ${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
        }
      }
      quickButtons.push(`
        <button type="button" class="wh-quick-btn ${device.preheat ? "is-on" : ""}" data-wh-preheat ${!device.control_ready || busy ? "disabled" : ""}>
          <span>一键零冷水</span>
          <small>${busy && pendingField === "preheat" ? "同步中…" : preSub}</small>
        </button>
      `);
    }
    if (caps.includes("boost")) {
      quickButtons.push(`
        <button type="button" class="wh-quick-btn ${device.boost ? "is-on" : ""}" data-wh-boost ${!device.control_ready || busy ? "disabled" : ""}>
          <span>增压模式</span>
          <small>${busy && pendingField === "boost" ? "同步中…" : (device.boost ? "已开启" : "已关闭")}</small>
        </button>
      `);
    }
    const quickRowHtml = quickButtons.length ? `<div class="wh-quick-grid">${quickButtons.join("")}</div>` : "";

    const tempRow = (!mobile && caps.includes("target_temperature")) ? `
      <div class="wh-control-row">
        <div><strong>设定水温</strong><small>${minT}℃–${maxT}℃</small></div>
        <div class="wh-control-actions">
          <select class="wh-select" data-wh-temp-select ${!device.control_ready || busy ? "disabled" : ""}>
            ${tempOptions.join("")}
          </select>
          <button type="button" class="wh-btn" data-wh-temp-apply ${!device.control_ready || busy || selectedT === curTarget ? "disabled" : ""}>应用</button>
        </div>
      </div>
    ` : "";

    const modes = [[0, "标准模式"], [1, "厨房模式"], [2, "夏季淋浴"], [3, "冬季泡澡"]];
    const shortModes = [[0, "标准"], [1, "厨房"], [2, "夏季"], [3, "冬季"]];
    const selectedMode = modeDraft ?? device.mode ?? 0;
    const modeRow = caps.includes("mode") ? (mobile ? `
      <div class="wh-mode-card">
        <div class="dev-section-head"><strong>用水模式</strong><span>当前：${esc(device.mode_label || "标准模式")}</span></div>
        <div class="wh-mode-pills">
          ${shortModes.map(([mVal, mShort]) => `<button type="button" class="wh-mode-pill${mVal === device.mode ? " is-active" : ""}" data-wh-mode-pill="${mVal}" ${!device.control_ready || busy ? "disabled" : ""}>${mShort}</button>`).join("")}
        </div>
      </div>
    ` : `
      <div class="wh-control-row">
        <div><strong>运行模式</strong><small>当前：${esc(device.mode_label || "标准模式")}</small></div>
        <div class="wh-control-actions">
          <select class="wh-select" data-wh-mode-select ${!device.control_ready || busy ? "disabled" : ""}>
            ${modes.map(([mVal, mName]) => `<option value="${mVal}" ${mVal === selectedMode ? "selected" : ""}>${mName}</option>`).join("")}
          </select>
          <button type="button" class="wh-btn" data-wh-mode-apply ${!device.control_ready || busy || selectedMode === device.mode ? "disabled" : ""}>应用</button>
        </div>
      </div>
    `) : "";

    // Unified Time-Range Zero-Cold-Water Schedule card
    const schedListHtml = schedules.length
      ? schedules.map((item) => {
          const title = item.is_range
            ? `${esc(item.start_time)} ~ ${esc(item.end_time)}`
            : esc(item.time);
          const tag = item.is_range ? esc(item.repeat_label) : `${esc(item.action_label)} · ${esc(item.repeat_label)}`;
          return `
            <div class="wh-sched-item ${item.enabled ? "" : "is-disabled"}">
              <div class="wh-sched-info">
                <span class="wh-sched-time">${title}</span>
                <span class="wh-sched-tag ${!item.is_range && item.action === "off" ? "is-off" : ""}">${tag}</span>
                <span class="wh-sched-sub">${esc(formatRuleNote(item))}</span>
              </div>
              <div class="wh-sched-actions">
                <button type="button" class="wh-btn secondary sm" data-wh-sched-toggle="${esc(item.id)}" data-wh-sched-next="${item.enabled ? "0" : "1"}">${item.enabled ? "暂停" : "启用"}</button>
                <button type="button" class="wh-btn danger sm" data-wh-sched-del="${esc(item.id)}">删除</button>
              </div>
            </div>
          `;
        }).join("")
      : `<p class="wh-sched-empty">尚未设置零冷水定时时段（到点自动开、结束自动关）</p>`;

    const scheduleCardHtml = caps.includes("preheat") ? `
      <div class="wh-sched-card">
        <div class="wh-sched-head">
          <strong>一键零冷水定时时段</strong>
          <small>到点自动开 · 结束自动关</small>
        </div>
        <form class="wh-sched-form" data-wh-sched-form>
          <div class="wh-sched-time-row">
            <label>
              <span>开启时间</span>
              <input class="wh-time-input" type="time" name="start_time" value="${esc(schedFormDraft.start_time)}" required>
            </label>
            <span class="wh-sched-sep">~</span>
            <label>
              <span>关闭时间</span>
              <input class="wh-time-input" type="time" name="end_time" value="${esc(schedFormDraft.end_time)}" required>
            </label>
          </div>
          <div class="wh-sched-submit-row">
            <select class="wh-select" name="repeat" aria-label="重复周期">
              <option value="workdays" ${schedFormDraft.repeat === "workdays" ? "selected" : ""}>工作日 (周一~五)</option>
              <option value="weekends" ${schedFormDraft.repeat === "weekends" ? "selected" : ""}>周末 (周六~日)</option>
              <option value="daily" ${schedFormDraft.repeat === "daily" ? "selected" : ""}>每天</option>
            </select>
            <button type="submit" class="wh-btn" ${savingSched ? "disabled" : ""}>${savingSched ? "保存中…" : "添加时段"}</button>
          </div>
        </form>
        <div class="wh-sched-list">${schedListHtml}</div>
      </div>
    ` : "";

    const discovered = Array.isArray(device.discovered_devices) ? device.discovered_devices : [];
    const pickerHtml = (!device.dev_id && discovered.length) ? `
      <div class="wh-device-picker">
        <strong>在华为智慧生活中发现 ${discovered.length} 台设备，请选择燃气热水器：</strong>
        <div class="wh-auth-row">
          <select class="wh-select" data-wh-dev-select>
            ${discovered.map((d) => `<option value="${esc(d.dev_id)}">${esc(d.name)} ${d.model ? "(" + esc(d.model) + ")" : ""} ${d.online ? "· 在线" : "· 离线"}</option>`).join("")}
          </select>
          <button type="button" class="wh-btn" data-wh-dev-bind>绑定</button>
        </div>
      </div>
    ` : "";

    mount.innerHTML = `
      ${connected ? metricsHtml : ""}
      ${pickerHtml}
      ${quickRowHtml}
      ${(tempRow || modeRow) ? `<div class="wh-controls">${tempRow}${modeRow}</div>` : ""}
      ${scheduleCardHtml}
    `;

    mount.querySelector("[data-wh-power]")?.addEventListener("click", () => {
      const nextPower = !device.power;
      sendCommand({ power: nextPower }, nextPower ? "确认远程开启燃气热水器？" : "确认关闭燃气热水器？");
    });

    mount.querySelector("[data-wh-preheat]")?.addEventListener("click", () => {
      const nextPre = !device.preheat;
      sendCommand({ preheat: nextPre }, nextPre ? "确认开启燃气热水器一键零冷水？" : "确认关闭一键零冷水？");
    });

    mount.querySelector("[data-wh-boost]")?.addEventListener("click", () => {
      const nextBoost = !device.boost;
      sendCommand({ boost: nextBoost }, nextBoost ? "确认开启燃气热水器增压模式？" : "确认关闭增压模式？");
    });

    const tempSel = mount.querySelector("[data-wh-temp-select]");
    const tempApply = mount.querySelector("[data-wh-temp-apply]");
    const heroTemp = mount.querySelector("[data-wh-hero-temp]");
    if (tempSel && tempApply) {
      tempSel.addEventListener("change", () => {
        tempDraft = Number(tempSel.value);
        if (heroTemp) heroTemp.textContent = String(tempDraft);
        tempApply.disabled = !device.control_ready || busy || tempDraft === curTarget;
      });
      tempApply.addEventListener("click", () => {
        const val = Number(tempSel.value);
        sendCommand({ target_temperature: val }, `确认将燃气热水器设定温度调整为 ${val}℃？`);
      });
    }
    const heroApplyRow = mount.querySelector("[data-wh-hero-apply-row]");
    const heroDraftEl = mount.querySelector("[data-wh-hero-draft]");
    const heroApplyBtn = mount.querySelector("[data-wh-hero-apply]");
    if (heroApplyBtn) {
      heroApplyBtn.addEventListener("click", () => {
        const val = Number.isFinite(tempDraft) ? tempDraft : curTarget;
        if (val != null) sendCommand({ target_temperature: val }, `确认将燃气热水器设定温度调整为 ${val}℃？`);
      });
    }
    if (typeof mount.querySelectorAll === "function") {
      mount.querySelectorAll("[data-wh-temp-step]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const delta = Number(btn.dataset.whTempStep);
          const base = Number.isFinite(tempDraft) ? tempDraft : (curTarget ?? 42);
          const next = Math.max(minT, Math.min(maxT, base + delta));
          tempDraft = next;
          if (tempSel) tempSel.value = String(next);
          if (heroTemp) heroTemp.textContent = String(next);
          if (heroDraftEl) heroDraftEl.textContent = String(next);
          if (heroApplyRow) heroApplyRow.hidden = next === curTarget;
          if (tempApply) tempApply.disabled = !device.control_ready || busy || next === curTarget;
        });
      });
      mount.querySelectorAll("[data-wh-mode-pill]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const val = Number(btn.dataset.whModePill);
          if (val === device.mode) return;
          const label = modes.find(([v]) => v === val)?.[1] || String(val);
          sendCommand({ mode: val }, `确认将燃气热水器切换为「${label}」？`);
        });
      });
    }

    const modeSel = mount.querySelector("[data-wh-mode-select]");
    const modeApply = mount.querySelector("[data-wh-mode-apply]");
    if (modeSel && modeApply) {
      modeSel.addEventListener("change", () => {
        modeDraft = Number(modeSel.value);
        modeApply.disabled = !device.control_ready || busy || modeDraft === device.mode;
      });
      modeApply.addEventListener("click", () => {
        const val = Number(modeSel.value);
        const label = modes.find(([v]) => v === val)?.[1] || String(val);
        sendCommand({ mode: val }, `确认将燃气热水器切换为「${label}」？`);
      });
    }

    const schedForm = mount.querySelector("[data-wh-sched-form]");
    if (schedForm) {
      schedForm.addEventListener("change", () => {
        const fd = new FormData(schedForm);
        schedFormDraft = {
          start_time: String(fd.get("start_time") || "07:00"),
          end_time: String(fd.get("end_time") || "08:30"),
          repeat: String(fd.get("repeat") || "workdays"),
        };
      });
      schedForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (savingSched) return;
        const fd = new FormData(schedForm);
        const payload = {
          start_time: String(fd.get("start_time") || ""),
          end_time: String(fd.get("end_time") || ""),
          repeat: String(fd.get("repeat") || "workdays"),
          enabled: true,
        };
        if (!/^\d{2}:\d{2}$/.test(payload.start_time) || !/^\d{2}:\d{2}$/.test(payload.end_time)) {
          showToast("请选择有效的开启和关闭时间");
          return;
        }
        if (payload.start_time === payload.end_time) {
          showToast("开启时间和关闭时间不能相同");
          return;
        }
        schedFormDraft = { start_time: payload.start_time, end_time: payload.end_time, repeat: payload.repeat };
        savingSched = true;
        render(data);
        try {
          await api("/api/water-heater/schedules", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          await loadSchedules();
          showToast("零冷水定时时段已添加");
        } catch (err) {
          showToast(err.message || "添加定时失败");
        } finally {
          savingSched = false;
          render(data);
        }
      });
    }

    mount.querySelectorAll("[data-wh-sched-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-wh-sched-toggle");
        const nextEnabled = btn.getAttribute("data-wh-sched-next") === "1";
        try {
          await api(`/api/water-heater/schedules/${encodeURIComponent(id)}`, {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify({ enabled: nextEnabled }),
          });
          await loadSchedules();
          showToast(nextEnabled ? "定时时段已启用" : "定时时段已暂停");
        } catch (err) {
          showToast(err.message || "更新失败");
        }
      });
    });

    mount.querySelectorAll("[data-wh-sched-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-wh-sched-del");
        if (!window.confirm("确认删除这条零冷水定时时段？")) return;
        try {
          await api(`/api/water-heater/schedules/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers(),
          });
          await loadSchedules();
          showToast("定时时段已删除");
        } catch (err) {
          showToast(err.message || "删除失败");
        }
      });
    });

    mount.querySelector("[data-wh-dev-bind]")?.addEventListener("click", async () => {
      const sel = mount.querySelector("[data-wh-dev-select]");
      if (!sel?.value) return;
      try {
        const updated = await api("/api/water-heater/select", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ dev_id: sel.value }),
        });
        render(updated);
        showToast("已绑定目标燃气热水器");
      } catch (err) {
        showToast(err.message || "绑定失败");
      }
    });
  }

  const authBtn = document.querySelector(mobile ? "#waterHeaterAuthButton" : "#desktopWaterHeaterBadge");
  if (authBtn && typeof authBtn.addEventListener === "function") {
    authBtn.addEventListener("click", (event) => {
      event.preventDefault();
      openAuth();
    });
  }

  async function refresh(force = false) {
    const reqSeq = whSeq;
    const url = force ? "/api/water-heater?refresh=1" : "/api/water-heater";
    const res = await api(url, { headers: headers() });
    await loadSchedules();
    if (reqSeq !== whSeq) return data;
    render(res);
    if (typeof onUpdate === "function") onUpdate(res);
    return res;
  }

  return { render, refresh, openAuth };
}
