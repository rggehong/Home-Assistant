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
  let activeSheetHandle = null;
  let activeSheetKind = ""; // "" | "overview" | "scene" | "result"
  let deviceFilter = "all"; // "all" | "attention" | "active" | "standby"
  let sheetRefreshing = false;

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

  const CHEVRON_SVG = `<svg class="ln-icon sa-ds-chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>`;
  const REFRESH_SVG = `<svg class="ln-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>`;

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

  function deviceIconSvg(kind, size = 20) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.getDeviceIcon === "function") {
      return window.SmartHomeUI.getDeviceIcon(kind, size);
    }
    return SCENE_ICONS.home;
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

  function fallbackItemsFromLegacy(devices) {
    if (!Array.isArray(devices)) return [];
    return devices.map((d, idx) => {
      const name = String(d?.name || "设备");
      const detail = String(d?.detail || "");
      const online = Boolean(d?.online);
      let kind = "default";
      let view = "home";
      if (name.includes("空调")) { kind = "ac"; view = "control"; }
      else if (name.includes("电视")) { kind = "tv"; view = "tv"; }
      else if (name.includes("浴霸")) { kind = "bath"; view = "aupu"; }
      else if (name.includes("照明")) { kind = "light"; view = "opple"; }
      else if (name.includes("插座")) { kind = "plug"; view = "plug"; }
      else if (name.includes("净水")) { kind = "purifier"; view = "purifier"; }
      else if (name.includes("热水器")) { kind = "heater"; view = "water-heater"; }
      else if (name.includes("油烟机")) { kind = "hood"; view = "hood"; }
      else if (name.includes("蒸烤箱")) { kind = "oven"; view = "oven"; }
      const isActive = online && /开机|运行|开启|通电|零冷水|加热|档/.test(detail);
      return {
        id: `legacy-${idx}`,
        kind,
        icon: kind,
        name,
        room: "",
        view,
        target_id: null,
        online,
        connection_state: online ? "online" : "offline",
        run_state: !online ? "unknown" : (isActive ? "active" : "standby"),
        abnormal: !online,
        status_label: !online ? "离线" : (isActive ? "运行中" : "待机"),
        detail: detail || (online ? "在线" : "离线"),
        sort_rank: !online ? 10 : (isActive ? 30 : 40),
      };
    }).sort((a, b) => a.sort_rank - b.sort_rank);
  }

  function getDeviceItems() {
    if (Array.isArray(overview?.device_items) && overview.device_items.length > 0) {
      return overview.device_items;
    }
    return fallbackItemsFromLegacy(overview?.devices || []);
  }

  function computeDeviceStats(items) {
    const s = overview?.summary || {};
    if (typeof s.device_total === "number" && items.length === s.device_total) {
      return {
        total: s.device_total,
        online: Number(s.online_count || 0),
        offline: Number(s.offline_count || 0),
        unknown: Number(s.unknown_count || 0),
        fault: Number(s.fault_count || 0),
        abnormal: Number(s.abnormal_count || 0),
      };
    }
    let online = 0;
    let offline = 0;
    let unknown = 0;
    let fault = 0;
    let abnormal = 0;
    items.forEach((item) => {
      if (item.connection_state === "online") online += 1;
      else if (item.connection_state === "offline") offline += 1;
      else unknown += 1;
      if (item.run_state === "fault") fault += 1;
      if (item.abnormal) abnormal += 1;
    });
    return { total: items.length, online, offline, unknown, fault, abnormal };
  }

  function pillClassForItem(item) {
    if (item.run_state === "fault" || item.connection_state === "offline") {
      return "is-error";
    }
    if (item.connection_state === "unknown" || item.abnormal) {
      return "is-warning";
    }
    if (item.run_state === "active") {
      return "is-active";
    }
    if (item.connection_state === "online" && item.status_label === "在线") {
      return "is-online";
    }
    return "is-standby";
  }

  function isAttentionItem(item) {
    return Boolean(
      item.abnormal ||
      item.run_state === "fault" ||
      item.connection_state === "offline"
    );
  }

  function isActiveItem(item) {
    return item.connection_state === "online" && item.run_state === "active" && !isAttentionItem(item);
  }

  function isStandbyItem(item) {
    return item.connection_state === "online" && item.run_state !== "active" && !isAttentionItem(item);
  }

  function isPassiveUnknownItem(item) {
    return item.connection_state === "unknown" && !isAttentionItem(item);
  }

  function renderDeviceRow(item) {
    const tone = pillClassForItem(item);
    const showRoom = Boolean(item.room && !String(item.name || "").startsWith(String(item.room)));
    const navView = item.view ? esc(item.view) : "";
    const navTarget = item.target_id ? esc(item.target_id) : "";
    return `
      <button type="button" class="sa-ds-row ${isAttentionItem(item) ? "is-attention" : ""}" data-ds-nav-view="${navView}" data-ds-nav-target="${navTarget}">
        <span class="sa-ds-ico ${tone}" aria-hidden="true">${deviceIconSvg(item.icon || item.kind, 20)}</span>
        <span class="sa-ds-copy">
          <span class="sa-ds-name-line">
            <span class="sa-ds-name">${esc(item.name)}</span>
            ${showRoom ? `<span class="sa-ds-room">${esc(item.room)}</span>` : ""}
          </span>
          <span class="sa-ds-detail">${esc(item.detail || item.status_label || "")}</span>
        </span>
        <span class="sa-ds-trail">
          <span class="sh-status-pill ${tone}">${esc(item.status_label || (item.online ? "在线" : "离线"))}</span>
          ${CHEVRON_SVG}
        </span>
      </button>
    `;
  }

  function renderDeviceGroup(title, count, items, toneClass = "") {
    if (!items.length) return "";
    return `
      <section class="sa-ds-group">
        <div class="sa-ds-group-head ${toneClass}">
          <span>${esc(title)}</span>
          <em>${count}</em>
        </div>
        <div class="sa-ds-card">
          ${items.map(renderDeviceRow).join("")}
        </div>
      </section>
    `;
  }

  function buildDeviceStatusSheetHtml() {
    const items = getDeviceItems();
    const stats = computeDeviceStats(items);
    const attentionItems = items.filter(isAttentionItem);
    const activeItems = items.filter(isActiveItem);
    const standbyItems = items.filter(isStandbyItem);
    const passiveItems = items.filter(isPassiveUnknownItem);

    const summaryHtml = `
      <div class="sa-ds-summary-grid" role="group" aria-label="全屋设备统计">
        <div class="sa-ds-stat">
          <strong>${stats.total}</strong>
          <span>设备总数</span>
        </div>
        <div class="sa-ds-stat is-online">
          <strong>${stats.online}</strong>
          <span>在线</span>
        </div>
        <div class="sa-ds-stat ${stats.offline > 0 ? "is-error" : ""}">
          <strong>${stats.offline}</strong>
          <span>离线</span>
        </div>
        <div class="sa-ds-stat ${stats.unknown > 0 ? "is-warning" : ""}">
          <strong>${stats.unknown}</strong>
          <span>状态未知</span>
        </div>
      </div>
    `;

    const filters = [
      { id: "all", label: "全部", count: items.length, alert: false },
      { id: "attention", label: "需关注", count: attentionItems.length, alert: attentionItems.length > 0 },
      { id: "active", label: "运行中", count: activeItems.length, alert: false },
      { id: "standby", label: "待机", count: standbyItems.length + passiveItems.length, alert: false },
    ];

    const filtersHtml = `
      <div class="sa-ds-filters" role="tablist" aria-label="设备状态筛选">
        ${filters.map((f) => `
          <button type="button" role="tab" aria-selected="${deviceFilter === f.id ? "true" : "false"}"
            class="sa-ds-filter-chip ${deviceFilter === f.id ? "is-selected" : ""} ${f.alert ? "has-alert" : ""}"
            data-ds-filter="${esc(f.id)}">
            <span>${esc(f.label)}</span>
            <em>${f.count}</em>
          </button>
        `).join("")}
      </div>
    `;

    let listHtml = "";
    if (!items.length) {
      listHtml = `<div class="sh-sheet-empty">暂无设备状态数据，请点击右上角刷新同步。</div>`;
    } else if (deviceFilter === "attention") {
      listHtml = attentionItems.length
        ? renderDeviceGroup("异常 / 离线 / 需关注", attentionItems.length, attentionItems, "is-error")
        : `<div class="sh-sheet-empty">当前所有已接入设备连接正常，无异常或离线项。</div>`;
    } else if (deviceFilter === "active") {
      listHtml = activeItems.length
        ? renderDeviceGroup("当前运行中", activeItems.length, activeItems, "is-active")
        : `<div class="sh-sheet-empty">当前没有运行中的设备，全屋处于待机或关闭状态。</div>`;
    } else if (deviceFilter === "standby") {
      const combined = standbyItems.concat(passiveItems);
      listHtml = combined.length
        ? (
          renderDeviceGroup("待机与已关闭", standbyItems.length, standbyItems) +
          renderDeviceGroup("按需连接 / 状态未知", passiveItems.length, passiveItems, "is-warning")
        )
        : `<div class="sh-sheet-empty">当前没有待机设备。</div>`;
    } else {
      listHtml =
        renderDeviceGroup("异常与离线", attentionItems.length, attentionItems, "is-error") +
        renderDeviceGroup("运行中", activeItems.length, activeItems, "is-active") +
        renderDeviceGroup("待机与已关闭", standbyItems.length, standbyItems) +
        renderDeviceGroup("按需连接 / 状态未知", passiveItems.length, passiveItems, "is-warning");
    }

    return `
      <div class="sa-ds-sheet-wrap">
        ${summaryHtml}
        ${filtersHtml}
        <div class="sa-ds-groups">${listHtml}</div>
      </div>
    `;
  }

  function buildSheetRefreshButtonHtml() {
    return `<button type="button" class="sa-sheet-refresh-btn ${sheetRefreshing ? "is-busy" : ""}" data-sa-sheet-refresh ${sheetRefreshing ? "disabled" : ""} aria-label="刷新设备状态">${REFRESH_SVG}<span>${sheetRefreshing ? "同步中" : "刷新"}</span></button>`;
  }

  function bindOverviewSheetEvents(sheetEl, handle) {
    if (!sheetEl || typeof sheetEl.querySelectorAll !== "function") return;
    sheetEl.querySelectorAll("[data-ds-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.getAttribute("data-ds-filter") || "all";
        if (next === deviceFilter) return;
        deviceFilter = next;
        updateOverviewSheetContent(handle);
      });
    });
    sheetEl.querySelectorAll("[data-ds-nav-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const view = btn.getAttribute("data-ds-nav-view");
        const targetId = btn.getAttribute("data-ds-nav-target") || null;
        if (!view) return;
        handle.close("navigate");
        if (typeof onNavigate === "function") {
          onNavigate(view, targetId);
        }
      });
    });
    const refreshBtn = sheetEl.querySelector("[data-sa-sheet-refresh]");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", async () => {
        if (sheetRefreshing) return;
        await refreshOverviewForSheet(handle, true);
      });
    }
  }

  function updateOverviewSheetContent(handle) {
    if (!handle || activeSheetHandle !== handle || activeSheetKind !== "overview") return;
    const subtitle = overview?.checked_at
      ? `最近同步 ${formatTime(overview.checked_at)}`
      : "正在同步全屋设备…";
    handle.setSubtitle(subtitle);
    handle.setHeaderAction(buildSheetRefreshButtonHtml());
    handle.setContent(buildDeviceStatusSheetHtml());
    bindOverviewSheetEvents(handle.el, handle);
  }

  async function refreshOverviewForSheet(handle, force) {
    sheetRefreshing = true;
    updateOverviewSheetContent(handle);
    try {
      const url = force
        ? "/api/overview?include_snapshots=1&refresh=1"
        : "/api/overview?include_snapshots=1";
      const ov = await api(url, { headers: headers() });
      if (ov && typeof ov === "object") {
        overview = ov;
        render();
      }
      if (force) showToast("全屋设备状态已刷新");
    } catch (err) {
      if (force) showToast(err.message || "刷新设备状态失败");
    } finally {
      sheetRefreshing = false;
      updateOverviewSheetContent(handle);
    }
  }

  function openOverviewSheet() {
    if (!window.SmartHomeUI || typeof window.SmartHomeUI.openBottomSheet !== "function") return;
    deviceFilter = "all";
    const subtitle = overview?.checked_at
      ? `最近同步 ${formatTime(overview.checked_at)}`
      : "正在同步全屋设备…";
    const handle = window.SmartHomeUI.openBottomSheet({
      id: "sa-device-status",
      title: "全屋设备状态",
      subtitle,
      headerAction: buildSheetRefreshButtonHtml(),
      className: "sa-device-sheet",
      content: buildDeviceStatusSheetHtml(),
      onMount: (sheetEl, h) => {
        activeSheetHandle = h;
        activeSheetKind = "overview";
        bindOverviewSheetEvents(sheetEl, h);
      },
      onClose: () => {
        if (activeSheetHandle === handle) {
          activeSheetHandle = null;
          activeSheetKind = "";
        }
      },
    });
    activeSheetHandle = handle;
    activeSheetKind = "overview";
    const hasRichItems = Array.isArray(overview?.device_items) && overview.device_items.length > 0 && Boolean(overview?.snapshots);
    if (!hasRichItems && !sheetRefreshing) {
      refreshOverviewForSheet(handle, false);
    }
  }

  async function executeScene(sceneId) {
    const scene = scenes.find((item) => item.id === sceneId);
    if (!scene || runningSceneId) return;
    if (!window.confirm(scene.confirm || `确认执行「${scene.name}」？`)) return;
    if (activeSheetHandle && typeof activeSheetHandle.close === "function") {
      activeSheetHandle.close("run-scene");
    }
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
  }

  function openSceneSheet(sceneId) {
    if (!window.SmartHomeUI || typeof window.SmartHomeUI.openBottomSheet !== "function") return;
    const s = scenes.find((item) => item.id === sceneId);
    if (!s) return;
    const contentHtml = `
      <div class="sa-sheet-detail-body">
        <p class="sa-sheet-desc">${esc(s.description)}</p>
        ${s.note ? `<p class="sa-sheet-note">${esc(s.note)}</p>` : ""}
        <div class="sa-ds-card">
          <div class="sa-ds-meta-row">
            <span>上次执行</span>
            <strong>${s.last_run_at ? `${esc(formatTime(s.last_run_at))} · ${esc(s.last_summary || "")}` : "尚未执行"}</strong>
          </div>
        </div>
      </div>
    `;
    const footerHtml = `
      <button type="button" class="sa-sheet-cta" data-sa-sheet-run="${esc(s.id)}" ${runningSceneId ? "disabled" : ""}>
        ${runningSceneId === s.id ? "执行中…" : `立即执行「${esc(s.name)}」`}
      </button>
    `;
    const handle = window.SmartHomeUI.openBottomSheet({
      id: "sa-scene-detail",
      title: s.name,
      subtitle: "一键场景联动 · 逐台回读确认",
      content: contentHtml,
      footer: footerHtml,
      onMount: (sheetEl, h) => {
        activeSheetHandle = h;
        activeSheetKind = "scene";
        const runBtn = sheetEl.querySelector("[data-sa-sheet-run]");
        if (runBtn) {
          runBtn.addEventListener("click", () => {
            executeScene(runBtn.getAttribute("data-sa-sheet-run"));
          });
        }
      },
      onClose: () => {
        if (activeSheetHandle === handle) {
          activeSheetHandle = null;
          activeSheetKind = "";
        }
      },
    });
    activeSheetHandle = handle;
    activeSheetKind = "scene";
  }

  function openResultSheet() {
    if (!lastExecution) return;
    if (!window.SmartHomeUI || typeof window.SmartHomeUI.openBottomSheet !== "function") return;
    const rows = Array.isArray(lastExecution.results) ? lastExecution.results : [];
    const contentHtml = rows.length
      ? `
        <div class="sa-ds-card">
          ${rows.map((r) => `
            <div class="sa-ds-meta-row">
              <span>${esc(r.target)}（${esc(r.action)}）</span>
              <span class="sa-status-${esc(r.status)}">${esc(r.detail)}</span>
            </div>
          `).join("")}
        </div>
      `
      : `<div class="sh-sheet-empty">暂无回读明细</div>`;
    const handle = window.SmartHomeUI.openBottomSheet({
      id: "sa-scene-result",
      title: `${lastExecution.name} · 执行回读`,
      subtitle: lastExecution.summary || "",
      content: contentHtml,
      onMount: (_sheetEl, h) => {
        activeSheetHandle = h;
        activeSheetKind = "result";
      },
      onClose: () => {
        if (activeSheetHandle === handle) {
          activeSheetHandle = null;
          activeSheetKind = "";
        }
      },
    });
    activeSheetHandle = handle;
    activeSheetKind = "result";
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

  function renderMobile() {
    const summary = overview?.summary || { ac_online: 0, ac_total: 0, active_count: 0, alert_count: 0 };
    const alerts = overview?.alerts || [];
    const activeDevices = overview?.active_devices || [];
    const cfg = alertConfig || {};
    const feishuStatus = cfg.webhook_configured
      ? `${cfg.enabled ? "已启用" : "已暂停"} · ${esc(cfg.webhook_preview)}`
      : "未配置 Webhook";

    const unreadAlertCount = typeof summary.unread_alert_count === "number"
      ? summary.unread_alert_count
      : alerts.filter((a) => a && a.read !== true).length;

    const alertsHtml = alerts.length
      ? `<div class="sa-v2-alert-banner">${alerts.map((a) => {
          const isEnergy = a.category === "energy" || String(a.id || "").startsWith("energy_");
          const isRead = a.read === true;
          const stateCls = isRead ? "is-read" : "is-unread";
          const dotHtml = isRead ? "" : `<i class="sa-v2-unread-dot" aria-hidden="true"></i>`;
          if (isEnergy) {
            return `<button type="button" class="sa-v2-alert-link ${stateCls}" data-sa-goto="energy"><span class="sa-v2-alert-text">${dotHtml}<span><strong>${esc(a.title)}</strong>：${esc(a.detail)}</span></span><em>查看 ›</em></button>`;
          }
          return `<div class="sa-v2-alert-entry ${stateCls}">${dotHtml}<span><strong>${esc(a.title)}</strong>：${esc(a.detail)}</span></div>`;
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
            <span class="sa-v2-run-state">${esc(x.state || x.detail || "运行中")}</span>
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
            <div class="sa-v2-kpi ${unreadAlertCount ? "has-alert" : ""}"><strong>${summary.alert_count}</strong><span>告警</span></div>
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
      openOverviewSheet();
    });
    container.querySelector("[data-sa-open-result]")?.addEventListener("click", () => {
      openResultSheet();
    });
    container.querySelectorAll("[data-sa-goto]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-sa-goto");
        if (target && typeof onNavigate === "function") onNavigate(target);
      });
    });
    container.querySelectorAll("[data-sa-scene-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openSceneSheet(btn.getAttribute("data-sa-scene-detail"));
      });
    });
    container.querySelectorAll("[data-run-scene]").forEach((btn) => {
      btn.addEventListener("click", () => {
        executeScene(btn.getAttribute("data-run-scene"));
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
      const overviewUrl = mobile
        ? (notify ? "/api/overview?include_snapshots=1&refresh=1" : "/api/overview?include_snapshots=1")
        : (notify ? "/api/overview?refresh=1" : "/api/overview");
      const [sceneList, ov, cfg] = await Promise.all([
        api("/api/scenes", { headers: headers() }),
        api(overviewUrl, { headers: headers() }),
        api("/api/alerts/config", { headers: headers() }),
      ]);
      scenes = Array.isArray(sceneList) ? sceneList : [];
      overview = ov;
      alertConfig = cfg;
      render();
      if (activeSheetHandle && activeSheetKind === "overview") {
        updateOverviewSheetContent(activeSheetHandle);
      }
      if (notify) showToast("全屋总览已刷新");
    } catch (err) {
      if (notify) showToast(err.message || "加载场景总览失败");
    }
  }

  return { load, openDeviceStatusSheet: openOverviewSheet };
}

