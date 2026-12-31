// Shared Whole-Home Scenes, Overview & Feishu Alerts panel for H5 (V2.0 Action-First) and Desktop.
function createScenesAlertsPanel({ container, mobile, api, headers, showToast, onNavigate }) {
  if (!container) return { load: async () => {} };

  let scenes = [];
  let overview = null;
  let alertConfig = null;
  let runningSceneId = "";
  let lastExecution = null;
  let savingConfig = false;
  let testingPush = false;
  let configExpanded = !mobile;
  let activeSheet = null; // null | { type: 'overview' } | { type: 'scene', id } | { type: 'result' }

  const SCENE_ICONS = {
    away: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>`,
    sleep: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z"/></svg>`,
    home: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5"/></svg>`,
    cooking: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2c2 3 5 5.2 5 9a5 5 0 0 1-10 0c0-2.4 1.3-4.6 3-6 .2 1.8 1.2 2.7 2 3 .3-2 .8-4 0-6Z"/><path d="M5 20h14"/></svg>`,
    kitchen_clear: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.7 7.7A2.5 2.5 0 1 1 19 12H2"/><path d="M9.6 4.6A2 2 0 1 1 11 8H2"/><path d="M12.6 19.4A2 2 0 1 0 14 16H2"/></svg>`,
    bath: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.7l5.6 7.5a7 7 0 1 1-11.2 0L12 2.7Z"/></svg>`,
    movie: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="2"/><polygon points="10 9 15 12 10 15 10 9"/></svg>`,
    default: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.2 5.4L20 10.5l-5.8 2.1L12 18l-2.2-5.4L4 10.5l5.8-2.1L12 3Z"/></svg>`,
  };

  function iconForScene(s) {
    const id = String(s?.id || "").toLowerCase();
    const name = String(s?.name || "");
    if (id.includes("away") || name.includes("离家")) return { svg: SCENE_ICONS.away, tone: "sage" };
    if (id.includes("sleep") || name.includes("睡")) return { svg: SCENE_ICONS.sleep, tone: "night" };
    if (id.includes("cool") || name.includes("清凉")) return { svg: SCENE_ICONS.home, tone: "cool" };
    if (id.includes("warm") || name.includes("温暖")) return { svg: SCENE_ICONS.home, tone: "warm" };
    if (id.includes("home") || name.includes("回家")) return { svg: SCENE_ICONS.home, tone: "warm" };
    if (id.includes("cook") || name.includes("烹饪")) return { svg: SCENE_ICONS.cooking, tone: "warm" };
    if (id.includes("clear") || name.includes("净味") || name.includes("换气")) return { svg: SCENE_ICONS.kitchen_clear, tone: "sage" };
    if (id.includes("bath") || name.includes("沐浴") || name.includes("洗澡")) return { svg: SCENE_ICONS.bath, tone: "warm" };
    if (id.includes("movie") || id.includes("cinema") || name.includes("影院") || name.includes("观影")) return { svg: SCENE_ICONS.movie, tone: "night" };
    return { svg: SCENE_ICONS.default, tone: "sage" };
  }

  function shortSummary(s) {
    const raw = String(s?.description || s?.note || "").replace(/。$/, "");
    if (raw.length <= 24) return raw;
    const firstClause = raw.split(/[，；。]/)[0];
    return firstClause.length <= 24 ? firstClause : firstClause.slice(0, 22) + "…";
  }

  function esc(value) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.escHtml === "function") {
      return window.SmartHomeUI.escHtml(value);
    }
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function formatTime(iso) {
    if (!iso) return "尚未执行";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function renderFeishuForm(cfg) {
    return `
      <form class="sa-form" data-sa-cfg-form>
        <div class="sa-toggle-row">
          <label><input type="checkbox" name="enabled" ${cfg.enabled !== false ? "checked" : ""}> 启用飞书推送</label>
          <label><input type="checkbox" name="notify_offline" ${cfg.notify_offline !== false ? "checked" : ""}> 空调离线告警</label>
          <label><input type="checkbox" name="notify_recovery" ${cfg.notify_recovery !== false ? "checked" : ""}> 恢复通知</label>
        </div>
        <div class="sa-form-grid">
          <label class="sa-field">
            <span>飞书机器人 Webhook（留空保持现有）</span>
            <input type="text" name="webhook_url" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." autocomplete="off">
          </label>
          <label class="sa-field">
            <span>签名密钥 Secret（可选，留空保持现有）</span>
            <input type="password" name="webhook_secret" placeholder="若飞书开启签名校验请填写" autocomplete="new-password">
          </label>
          <label class="sa-field">
            <span>空调久开提醒（小时）</span>
            <input type="number" name="ac_max_hours" min="1" max="72" step="0.5" value="${esc(cfg.ac_max_hours ?? 8)}">
          </label>
          <label class="sa-field">
            <span>浴霸久开提醒（分钟）</span>
            <input type="number" name="aupu_max_minutes" min="10" max="240" step="5" value="${esc(cfg.aupu_max_minutes ?? 45)}">
          </label>
          <label class="sa-field">
            <span>净水机滤芯提醒阈值（%）</span>
            <input type="number" name="purifier_filter_min_pct" min="1" max="50" step="1" value="${esc(cfg.purifier_filter_min_pct ?? 10)}">
          </label>
          <label class="sa-field">
            <span>同告警冷却时间（分钟）</span>
            <input type="number" name="cooldown_minutes" min="5" max="1440" step="5" value="${esc(cfg.cooldown_minutes ?? 60)}">
          </label>
        </div>
        <div class="sa-actions">
          <button type="submit" class="sa-btn-primary" ${savingConfig ? "disabled" : ""}>${savingConfig ? "保存中…" : "保存告警配置"}</button>
          <button type="button" class="sa-btn-ghost" data-sa-test-push ${testingPush || !cfg.webhook_configured ? "disabled" : ""}>${testingPush ? "发送中…" : "发送测试推送"}</button>
        </div>
      </form>
    `;
  }

  function renderMobileSheet() {
    if (!activeSheet) return "";
    if (activeSheet.type === "overview") {
      const devices = overview?.devices || [];
      return `
        <div class="sa-v2-sheet-backdrop" data-sa-sheet-close>
          <div class="sa-v2-sheet" role="dialog" aria-modal="true" aria-label="全屋设备状态详情">
            <div class="sa-v2-sheet-handle"></div>
            <div class="sa-v2-sheet-head">
              <h4>全屋设备状态</h4>
              <button type="button" class="sa-v2-sheet-close" data-sa-sheet-close aria-label="关闭">×</button>
            </div>
            <p class="sa-v2-sheet-desc">${overview?.checked_at ? `最近同步：${esc(formatTime(overview.checked_at))}` : "等待同步"}</p>
            <div class="sa-v2-sheet-list">
              ${devices.map((d) => `
                <div class="sa-v2-sheet-row ${d.online ? "" : "is-off"}">
                  <strong>${esc(d.name)}</strong>
                  <span>${esc(d.detail)}</span>
                </div>
              `).join("") || `<div class="sa-v2-sheet-row"><span>暂无设备状态数据</span></div>`}
            </div>
          </div>
        </div>
      `;
    }
    if (activeSheet.type === "scene") {
      const s = scenes.find((item) => item.id === activeSheet.id);
      if (!s) return "";
      return `
        <div class="sa-v2-sheet-backdrop" data-sa-sheet-close>
          <div class="sa-v2-sheet" role="dialog" aria-modal="true" aria-label="${esc(s.name)}规则详情">
            <div class="sa-v2-sheet-handle"></div>
            <div class="sa-v2-sheet-head">
              <h4>${esc(s.name)}</h4>
              <button type="button" class="sa-v2-sheet-close" data-sa-sheet-close aria-label="关闭">×</button>
            </div>
            <p class="sa-v2-sheet-desc">${esc(s.description)}</p>
            ${s.note ? `<p class="sa-v2-sheet-desc">${esc(s.note)}</p>` : ""}
            <div class="sa-v2-sheet-row">
              <span>上次执行</span>
              <span>${s.last_run_at ? `${esc(formatTime(s.last_run_at))} · ${esc(s.last_summary || "")}` : "尚未执行"}</span>
            </div>
            <button type="button" class="sa-v2-sheet-cta" data-run-scene="${esc(s.id)}" ${runningSceneId ? "disabled" : ""}>
              ${runningSceneId === s.id ? "执行中…" : `立即执行「${esc(s.name)}」`}
            </button>
          </div>
        </div>
      `;
    }
    if (activeSheet.type === "result" && lastExecution) {
      return `
        <div class="sa-v2-sheet-backdrop" data-sa-sheet-close>
          <div class="sa-v2-sheet" role="dialog" aria-modal="true" aria-label="场景执行回读结果">
            <div class="sa-v2-sheet-handle"></div>
            <div class="sa-v2-sheet-head">
              <h4>${esc(lastExecution.name)} · 执行回读</h4>
              <button type="button" class="sa-v2-sheet-close" data-sa-sheet-close aria-label="关闭">×</button>
            </div>
            <p class="sa-v2-sheet-desc">${esc(lastExecution.summary)}</p>
            <div class="sa-v2-sheet-list">
              ${(lastExecution.results || []).map((r) => `
                <div class="sa-v2-sheet-row">
                  <span>${esc(r.target)}（${esc(r.action)}）</span>
                  <span class="sa-status-${esc(r.status)}">${esc(r.detail)}</span>
                </div>
              `).join("")}
            </div>
          </div>
        </div>
      `;
    }
    return "";
  }

  function renderMobile() {
    const summary = overview?.summary || { ac_online: 0, ac_total: 0, active_count: 0, alert_count: 0 };
    const alerts = overview?.alerts || [];
    const activeDevices = overview?.active_devices || [];
    const cfg = alertConfig || {};
    const feishuStatus = cfg.webhook_configured
      ? `${cfg.enabled ? "已启用" : "已暂停"} · ${esc(cfg.webhook_preview)}`
      : "未配置 Webhook";

    const alertsHtml = alerts.length
      ? `<div class="sa-v2-alert-banner">${alerts.map((a) => {
          const isEnergy = a.category === "energy" || String(a.id || "").startsWith("energy_");
          if (isEnergy) {
            return `<button type="button" class="sa-v2-alert-link" data-sa-goto="energy"><span><strong>${esc(a.title)}</strong>：${esc(a.detail)}</span><em>查看 ›</em></button>`;
          }
          return `<div><strong>${esc(a.title)}</strong>：${esc(a.detail)}</div>`;
        }).join("")}</div>`
      : "";

    const scenesHtml = scenes.map((s) => {
      const ico = iconForScene(s);
      const isRun = runningSceneId === s.id;
      return `
        <div class="sa-v2-scene-card ${isRun ? "is-running" : ""}" data-scene-tone="${esc(ico.tone)}">
          <div class="sa-v2-scene-top">
            <span class="sa-v2-scene-ico ${ico.tone}">${ico.svg}</span>
            <button type="button" class="sa-v2-detail-btn" data-sa-scene-detail="${esc(s.id)}" aria-label="查看${esc(s.name)}详情">详情</button>
          </div>
          <div class="sa-v2-scene-body">
            <div class="sa-v2-scene-name">${esc(s.name)}</div>
            <div class="sa-v2-scene-sum">${esc(shortSummary(s))}</div>
          </div>
          <button type="button" class="sa-v2-run-btn" data-run-scene="${esc(s.id)}" ${runningSceneId ? "disabled" : ""}>
            ${isRun ? "执行中…" : "执行"}
          </button>
        </div>
      `;
    }).join("");

    const execBarHtml = lastExecution ? `
      <div class="sa-v2-exec-bar">
        <span><strong>${esc(lastExecution.name)}</strong> · ${esc(lastExecution.summary)}</span>
        <button type="button" class="sa-v2-status-btn" data-sa-open-result>回读详情</button>
      </div>
    ` : "";

    const runningHtml = activeDevices.length ? `
      <div class="sa-v2-sec-head">
        <h3>运行中设备</h3>
        <span>${activeDevices.length} 台</span>
      </div>
      <div class="sa-v2-running-card">
        ${activeDevices.map((x) => `
          <div class="sa-v2-run-row">
            <span class="sa-v2-run-left"><i class="sa-v2-run-dot"></i>${esc(x.device)}</span>
            <span class="sa-v2-run-state">${esc(x.detail || "运行中")}</span>
          </div>
        `).join("")}
      </div>
    ` : "";

    container.innerHTML = `
      <div class="sa-v2-wrap">
        <div class="sa-v2-status-card">
          <div class="sa-v2-kpis">
            <div class="sa-v2-kpi"><strong>${summary.ac_online}/${summary.ac_total}</strong><span>空调在线</span></div>
            <div class="sa-v2-kpi"><strong>${summary.active_count}</strong><span>运行中</span></div>
            <div class="sa-v2-kpi ${summary.alert_count ? "has-alert" : ""}"><strong>${summary.alert_count}</strong><span>告警</span></div>
          </div>
          <button type="button" class="sa-v2-status-btn" data-sa-open-overview>设备状态 ›</button>
        </div>

        ${alertsHtml}

        <div class="sa-v2-sec-head">
          <h3>常用智能场景</h3>
          <span>逐台回读确认</span>
        </div>
        <div class="sa-v2-scene-grid">${scenesHtml}</div>
        ${execBarHtml}

        ${runningHtml}

        <div class="sa-v2-feishu-card">
          <div class="sa-v2-feishu-head">
            <div>
              <strong>飞书异常告警</strong>
              <small>${feishuStatus}</small>
            </div>
            <button type="button" class="sa-v2-status-btn" data-sa-toggle-cfg>${configExpanded ? "收起" : "配置"}</button>
          </div>
          ${configExpanded ? renderFeishuForm(cfg) : ""}
        </div>
      </div>
      ${renderMobileSheet()}
    `;
    bindEvents();
  }

  function renderDesktop() {
    const summary = overview?.summary || { ac_online: 0, ac_total: 0, active_count: 0, alert_count: 0 };
    const alerts = overview?.alerts || [];
    const activeDevices = overview?.active_devices || [];
    const deviceChips = (overview?.devices || [])
      .map((d) => `<span class="sa-chip ${d.online ? "" : "offline"}">${esc(d.name)} · ${esc(d.detail)}</span>`)
      .join("");

    const alertsHtml = alerts.length
      ? alerts.map((a) => `<div class="sa-alert-item ${a.severity === "error" ? "error" : ""}"><strong>${esc(a.title)}</strong><br>${esc(a.detail)}</div>`).join("")
      : `<div class="sa-alert-ok">当前无异常告警 · ${activeDevices.length ? "运行中：" + activeDevices.map((x) => esc(x.device)).join("、") : "全屋主要设备均处于待机/关闭状态"}</div>`;

    const scenesHtml = scenes.map((s) => `
      <div class="sa-scene-card">
        <div class="sa-scene-top">
          <span class="sa-scene-title">${esc(s.name)}</span>
          <span class="sa-scene-badge">${esc(s.icon)}</span>
        </div>
        <p class="sa-scene-desc">${esc(s.description)}</p>
        <div class="sa-scene-meta">${s.last_run_at ? `上次：${esc(formatTime(s.last_run_at))}（${esc(s.last_summary || "")}）` : esc(s.note || "")}</div>
        <button type="button" class="sa-scene-btn" data-run-scene="${esc(s.id)}" ${runningSceneId ? "disabled" : ""}>
          ${runningSceneId === s.id ? "执行中…" : "执行场景"}
        </button>
      </div>
    `).join("");

    const resultHtml = lastExecution ? `
      <div class="sa-result-list">
        <div class="sa-scene-meta"><strong>${esc(lastExecution.name)}</strong> · ${esc(lastExecution.summary)}</div>
        ${(lastExecution.results || []).map((r) => `
          <div class="sa-result-row">
            <span>${esc(r.target)}（${esc(r.action)}）</span>
            <span class="sa-status-${esc(r.status)}">${esc(r.detail)}</span>
          </div>
        `).join("")}
      </div>
    ` : "";

    const cfg = alertConfig || {};
    const feishuStatus = cfg.webhook_configured
      ? `${cfg.enabled ? "已启用" : "已暂停"} · ${esc(cfg.webhook_preview)}`
      : "未配置飞书 Webhook";

    container.innerHTML = `
      <div class="sa-stack">
        <article class="sa-card">
          <div class="sa-card-head">
            <div>
              <h3>全屋状态总览</h3>
              <small>${overview?.checked_at ? "更新于 " + esc(formatTime(overview.checked_at)) : "点击刷新获取全屋状态"}</small>
            </div>
            <button type="button" class="sa-btn-ghost" data-sa-refresh>刷新</button>
          </div>
          <div class="sa-summary-row">
            <div class="sa-metric"><strong>${summary.ac_online}/${summary.ac_total}</strong><span>空调在线</span></div>
            <div class="sa-metric"><strong>${summary.active_count}</strong><span>运行中设备</span></div>
            <div class="sa-metric ${summary.alert_count ? "has-alert" : ""}"><strong>${summary.alert_count}</strong><span>活跃告警</span></div>
          </div>
          <div class="sa-chip-list">${deviceChips}</div>
          <div class="sa-alert-list">${alertsHtml}</div>
        </article>

        <article class="sa-card">
          <div class="sa-card-head">
            <div>
              <h3>一键场景联动</h3>
              <small>逐台回读确认，单台离线不阻塞其余设备</small>
            </div>
          </div>
          <div class="sa-scene-grid">${scenesHtml}</div>
          ${resultHtml}
        </article>

        <article class="sa-card sa-card-wide">
          <div class="sa-card-head">
            <div>
              <h3>飞书异常告警</h3>
              <small>${feishuStatus}${cfg.last_push_error ? " · 上次推送失败：" + esc(cfg.last_push_error) : ""}</small>
            </div>
            <button type="button" class="sa-btn-ghost" data-sa-toggle-cfg>${configExpanded ? "收起设置" : "配置飞书"}</button>
          </div>
          ${configExpanded ? renderFeishuForm(cfg) : ""}
        </article>
      </div>
    `;
    bindEvents();
  }

  function render() {
    if (mobile) renderMobile();
    else renderDesktop();
  }

  function bindEvents() {
    if (typeof container.querySelectorAll !== "function") return;

    container.querySelector("[data-sa-refresh]")?.addEventListener("click", () => load(true));
    container.querySelector("[data-sa-toggle-cfg]")?.addEventListener("click", () => {
      configExpanded = !configExpanded;
      render();
    });
    container.querySelector("[data-sa-open-overview]")?.addEventListener("click", () => {
      activeSheet = { type: "overview" };
      render();
    });
    container.querySelector("[data-sa-open-result]")?.addEventListener("click", () => {
      activeSheet = { type: "result" };
      render();
    });
    container.querySelectorAll("[data-sa-goto]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-sa-goto");
        if (target && typeof onNavigate === "function") onNavigate(target);
      });
    });
    container.querySelectorAll("[data-sa-scene-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeSheet = { type: "scene", id: btn.getAttribute("data-sa-scene-detail") };
        render();
      });
    });
    container.querySelectorAll("[data-sa-sheet-close]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target === el) {
          activeSheet = null;
          render();
        }
      });
    });

    container.querySelectorAll("[data-run-scene]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sceneId = btn.getAttribute("data-run-scene");
        const scene = scenes.find((item) => item.id === sceneId);
        if (!scene || runningSceneId) return;
        if (!window.confirm(scene.confirm || `确认执行「${scene.name}」？`)) return;
        activeSheet = null;
        runningSceneId = sceneId;
        render();
        try {
          lastExecution = await api(`/api/scenes/${encodeURIComponent(sceneId)}/run`, {
            method: "POST",
            headers: headers(),
          });
          showToast(`${scene.name}：${lastExecution.summary}`);
          await load(false);
        } catch (err) {
          showToast(err.message || "场景执行失败");
        } finally {
          runningSceneId = "";
          render();
        }
      });
    });

    const form = container.querySelector("[data-sa-cfg-form]");
    if (form) {
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (savingConfig) return;
        const fd = new FormData(form);
        const payload = {
          enabled: form.querySelector('[name="enabled"]').checked,
          notify_offline: form.querySelector('[name="notify_offline"]').checked,
          notify_recovery: form.querySelector('[name="notify_recovery"]').checked,
          ac_max_hours: Number(fd.get("ac_max_hours")),
          aupu_max_minutes: Number(fd.get("aupu_max_minutes")),
          purifier_filter_min_pct: Number(fd.get("purifier_filter_min_pct")),
          cooldown_minutes: Number(fd.get("cooldown_minutes")),
        };
        const url = String(fd.get("webhook_url") || "").trim();
        const secret = String(fd.get("webhook_secret") || "").trim();
        if (url) payload.webhook_url = url;
        if (secret) payload.webhook_secret = secret;

        savingConfig = true;
        render();
        try {
          alertConfig = await api("/api/alerts/config", {
            method: "PUT",
            headers: { ...headers(), "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          showToast("飞书告警配置已保存");
        } catch (err) {
          showToast(err.message || "保存失败");
        } finally {
          savingConfig = false;
          render();
        }
      });
    }

    const testBtn = container.querySelector("[data-sa-test-push]");
    if (testBtn) {
      testBtn.addEventListener("click", async () => {
        if (testingPush) return;
        testingPush = true;
        render();
        try {
          await api("/api/alerts/test", { method: "POST", headers: headers() });
          showToast("测试消息已发送到飞书");
        } catch (err) {
          showToast(err.message || "飞书测试推送失败");
        } finally {
          testingPush = false;
          render();
        }
      });
    }
  }

  async function load(notify = false) {
    try {
      const [sceneList, ov, cfg] = await Promise.all([
        api("/api/scenes", { headers: headers() }),
        api("/api/overview", { headers: headers() }),
        api("/api/alerts/config", { headers: headers() }),
      ]);
      scenes = Array.isArray(sceneList) ? sceneList : [];
      overview = ov;
      alertConfig = cfg;
      render();
      if (notify) showToast("全屋总览已刷新");
    } catch (err) {
      if (notify) showToast(err.message || "加载场景总览失败");
    }
  }

  return { load };
}

