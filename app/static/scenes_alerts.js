// Shared Whole-Home Scenes, Overview & Feishu Alerts panel for H5 and Desktop.
function createScenesAlertsPanel({ container, mobile, api, headers, showToast }) {
  if (!container) return { load: async () => {} };

  let scenes = [];
  let overview = null;
  let alertConfig = null;
  let runningSceneId = "";
  let lastExecution = null;
  let savingConfig = false;
  let testingPush = false;
  let configExpanded = !mobile;

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatTime(iso) {
    if (!iso) return "尚未执行";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function render() {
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
          ${configExpanded ? `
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
          ` : ""}
        </article>
      </div>
    `;

    bindEvents();
  }

  function bindEvents() {
    const refreshBtn = container.querySelector("[data-sa-refresh]");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => load(true));
    }
    const toggleBtn = container.querySelector("[data-sa-toggle-cfg]");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", () => {
        configExpanded = !configExpanded;
        render();
      });
    }
    container.querySelectorAll("[data-run-scene]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sceneId = btn.getAttribute("data-run-scene");
        const scene = scenes.find((item) => item.id === sceneId);
        if (!scene || runningSceneId) return;
        if (!window.confirm(scene.confirm || `确认执行「${scene.name}」？`)) return;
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
