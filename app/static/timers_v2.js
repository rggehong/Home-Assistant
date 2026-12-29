/* ==========================================================================
   Smart Home Timer Center V2.1 (H5) — TIMER-3..5 + Visual Workflow Builder (WF-2)
   Reuses /api/timers/* (including checkpoints & workflow catalog) + /api/schedules
   ========================================================================== */
(function (global) {
  "use strict";

  const SCHEDULE_KIND_LABELS = {
    countdown: "倒计时",
    once: "单次",
    daily: "每天",
    workdays: "工作日",
    weekends: "周末",
    weekly: "自定义",
  };

  const WEEKDAY_SHORT = ["一", "二", "三", "四", "五", "六", "日"];
  const QUICK_COUNTDOWNS = [
    { label: "5分钟", minutes: 5 },
    { label: "10分钟", minutes: 10 },
    { label: "15分钟", minutes: 15 },
    { label: "30分钟", minutes: 30 },
    { label: "1小时", minutes: 60 },
    { label: "2小时", minutes: 120 },
    { label: "4小时", minutes: 240 },
    { label: "8小时", minutes: 480 },
  ];
  const FOLLOWUP_DELAYS = [5, 10, 15, 30, 60, 120];

  const STATUS_META = {
    success: { label: "成功", cls: "is-success" },
    partial_success: { label: "部分成功", cls: "is-warn" },
    failed: { label: "失败", cls: "is-error" },
    skipped: { label: "已跳过", cls: "" },
    waiting_delay: { label: "延时等待中", cls: "is-brand" },
    running: { label: "执行中", cls: "is-brand" },
    pending: { label: "待执行", cls: "is-brand" },
  };

  const SOURCE_LABELS = {
    timer: "定时触发",
    manual_run: "手动执行",
    retry: "失败重试",
    followup: "延时续跑",
  };

  const NODE_TYPE_META = {
    device_action: { label: "设备控制", cls: "" },
    scene: { label: "执行场景", cls: "" },
    delay: { label: "延时等待", cls: "is-delay" },
    wait_state: { label: "等待状态", cls: "is-delay" },
    condition: { label: "条件判断", cls: "is-cond" },
    branch: { label: "IF / ELSE", cls: "is-cond" },
    parallel: { label: "并行执行", cls: "" },
    notify: { label: "飞书通知", cls: "" },
  };

  const COND_OPS = [
    { value: "EQ", label: "等于 (=)" },
    { value: "NE", label: "不等于 (≠)" },
    { value: "LT", label: "小于 (<)" },
    { value: "LTE", label: "小于等于 (≤)" },
    { value: "GT", label: "大于 (>)" },
    { value: "GTE", label: "大于等于 (≥)" },
  ];

  const UNIT_LABELS = { seconds: "秒", minutes: "分钟", hours: "小时" };

  function esc(str) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.escHtml === "function") {
      return window.SmartHomeUI.escHtml(str);
    }
    return String(str == null ? "" : str).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    const tmr = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    const isTmr =
      d.getFullYear() === tmr.getFullYear() &&
      d.getMonth() === tmr.getMonth() &&
      d.getDate() === tmr.getDate();
    const hm = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
    if (sameDay) return `今天 ${hm}`;
    if (isTmr) return `明天 ${hm}`;
    return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${hm}`;
  }

  function formatTimeOnly(iso) {
    if (!iso) return "--:--";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "--:--";
    return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  function formatDuration(ms) {
    const v = Number(ms || 0);
    if (v < 1000) return `${v}ms`;
    return `${(v / 1000).toFixed(1)}s`;
  }

  function todayDateStr(offsetMin = 30) {
    const d = new Date(Date.now() + offsetMin * 60000);
    return {
      date: `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`,
      time: `${pad2(d.getHours())}:${pad2(d.getMinutes())}`,
    };
  }

  function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
  }

  function createTimerCenterPanel(opts) {
    const { container, dialog, api, headers, showToast } = opts || {};
    if (!container) return null;

    const state = {
      tab: "all",
      catalog: { devices: [], condition_devices: [], scenes: [], templates: [] },
      summary: {
        scheduler_running: true,
        last_tick_at: null,
        total_count: 0,
        enabled_count: 0,
        today_pending_count: 0,
        recent_failed_count: 0,
        pending_followups_count: 0,
      },
      timers: [],
      followups: [],
      checkpoints: [],
      legacySchedules: [],
      runs: [],
      filterDevice: "",
      logFilterStatus: "",
      logFilterTimerId: "",
      loading: false,
      busyId: "",
      editor: null,
    };

    const jsonHeaders = () => ({ ...(headers ? headers(true) : {}), "Content-Type": "application/json" });

    function getDeviceSpec(deviceId) {
      return (state.catalog.devices || []).find((d) => d.device_id === deviceId) || null;
    }

    function getCondDeviceSpec(deviceId) {
      const list = state.catalog.condition_devices && state.catalog.condition_devices.length
        ? state.catalog.condition_devices
        : state.catalog.devices || [];
      return list.find((d) => d.device_id === deviceId) || null;
    }

    function getSceneSpec(sceneId) {
      return (state.catalog.scenes || []).find((s) => s.id === sceneId) || null;
    }

    function buildDeviceActionChoices(spec) {
      if (!spec) return [];
      const choices = [];
      const props = spec.properties || [];
      const powerProp = props.find((p) => p.key === "power" || p.key === "on");
      if (powerProp) {
        choices.push({ id: "__on__", label: "开启设备", action_type: "device_on", property: null, propDef: null });
        choices.push({ id: "__off__", label: "关闭设备", action_type: "device_off", property: null, propDef: null });
      }
      for (const p of props) {
        if (p.key === "power" || p.key === "on") continue;
        const actType = p.key === "mode" ? "device_set_mode" : "device_set_value";
        choices.push({ id: `prop:${p.key}`, label: `设置${p.label}`, action_type: actType, property: p.key, propDef: p });
      }
      return choices;
    }

    function defaultValueForProp(propDef) {
      if (!propDef) return null;
      if (propDef.type === "bool") return true;
      if (propDef.type === "enum") {
        const optsList = propDef.options || [];
        return optsList.length ? optsList[0].value : "";
      }
      if (propDef.type === "number" || propDef.type === "int" || propDef.type === "float") {
        if (propDef.key === "temperature") return 24;
        if (propDef.key === "indoor_temp") return 18;
        if (propDef.min != null && propDef.max != null) {
          return Math.round((Number(propDef.min) + Number(propDef.max)) / 2);
        }
        return propDef.min != null ? Number(propDef.min) : 0;
      }
      return "";
    }

    function describeAction(act) {
      if (!act) return "";
      if (act.kind === "scene" || act.action_type === "execute_scene" || act.type === "scene") {
        const sc = getSceneSpec(act.scene_id);
        return `场景·${sc ? sc.name : act.scene_id || "未知"}`;
      }
      const spec = getDeviceSpec(act.device_id);
      const devName = spec ? spec.name : act.device_id || "设备";
      if (act.action_type === "device_on") return `${devName} 开启`;
      if (act.action_type === "device_off") return `${devName} 关闭`;
      const propDef = spec ? (spec.properties || []).find((p) => p.key === act.property) : null;
      const propLabel = propDef ? propDef.label : act.property || "参数";
      let valStr = String(act.value == null ? "" : act.value);
      if (propDef && propDef.type === "bool") {
        valStr = act.value ? "开启" : "关闭";
      } else if (propDef && propDef.type === "enum" && Array.isArray(propDef.options)) {
        const found = propDef.options.find((o) => String(o.value) === String(act.value));
        if (found) valStr = found.label;
      } else if (propDef && propDef.unit) {
        valStr = `${valStr}${propDef.unit}`;
      }
      return `${devName} ${propLabel}${valStr ? ` ${valStr}` : ""}`;
    }

    function describeCondItem(item) {
      if (!item) return "";
      const spec = getCondDeviceSpec(item.device_id);
      const devName = spec ? spec.name : item.device_id;
      const propDef = spec ? (spec.properties || []).find((p) => p.key === item.property) : null;
      const propLabel = propDef ? propDef.label : item.property;
      const opMap = { EQ: "=", NE: "≠", LT: "<", LTE: "≤", GT: ">", GTE: "≥" };
      let val = item.value;
      if (propDef && propDef.type === "bool") val = item.value ? "开启" : "关闭";
      else if (propDef && propDef.unit) val = `${val}${propDef.unit}`;
      return `${devName}.${propLabel}${opMap[item.operator] || item.operator}${val}`;
    }

    function describeWorkflowNode(node) {
      if (!node) return "";
      if (node.type === "device_action") return describeAction(node);
      if (node.type === "scene") return describeAction(node);
      if (node.type === "delay") return `等待 ${node.amount}${UNIT_LABELS[node.unit] || node.unit}`;
      if (node.type === "wait_state") return `等待 ${describeCondItem(node)}（≤${node.timeout_seconds}s）`;
      if (node.type === "condition") {
        const items = (node.condition && node.condition.items) || [];
        const joiner = node.condition && node.condition.operator === "OR" ? " 或 " : " 且 ";
        return `若 ${items.map(describeCondItem).join(joiner)}`;
      }
      if (node.type === "branch") {
        const items = (node.condition && node.condition.items) || [];
        const joiner = node.condition && node.condition.operator === "OR" ? " 或 " : " 且 ";
        const thenTxt = (node.then_nodes || []).map(describeWorkflowNode).join("→") || "无动作";
        const elseTxt = (node.else_nodes || []).length ? `，否则 ${(node.else_nodes || []).map(describeWorkflowNode).join("→")}` : "";
        return `IF(${items.map(describeCondItem).join(joiner)})→${thenTxt}${elseTxt}`;
      }
      if (node.type === "parallel") {
        return `并行[${(node.actions || []).map(describeAction).join(" + ")}]`;
      }
      if (node.type === "notify") return `通知「${node.title || "联动通知"}」`;
      return node.type || "";
    }

    function cardPrimaryTime(timer) {
      if (timer.time_of_day) return timer.time_of_day;
      return formatTimeOnly(timer.next_run_at || timer.run_at);
    }

    function repeatLabel(timer) {
      const kind = timer.schedule_kind || "once";
      if (kind === "weekly") {
        const days = (timer.weekdays || []).map((d) => WEEKDAY_SHORT[d] || "").join("·");
        return days ? `周${days}` : "自定义";
      }
      return SCHEDULE_KIND_LABELS[kind] || kind;
    }

    function buildFollowupOffAction(primaryAct) {
      if (!primaryAct || primaryAct.kind === "scene") return null;
      if (primaryAct.action_type === "device_on") {
        return { kind: "device", device_id: primaryAct.device_id, action_type: "device_off", property: null, value: null };
      }
      if (primaryAct.action_type === "device_set_value" && primaryAct.property) {
        const spec = getDeviceSpec(primaryAct.device_id);
        const propDef = spec ? (spec.properties || []).find((p) => p.key === primaryAct.property) : null;
        if (propDef && propDef.type === "bool" && primaryAct.value === true) {
          return { kind: "device", device_id: primaryAct.device_id, action_type: "device_set_value", property: primaryAct.property, value: false };
        }
      }
      return { kind: "device", device_id: primaryAct.device_id, action_type: "device_off", property: null, value: null };
    }

    /* ---------------- Data Loading ---------------- */
    async function load(silent = false) {
      if (!silent) state.loading = true;
      try {
        const reqOpts = { headers: headers ? headers() : {} };
        const [catalog, summary, timers, followups, checkpoints, runs, legacy] = await Promise.all([
          state.catalog.devices.length
            ? Promise.resolve(state.catalog)
            : api("/api/timers/catalog", reqOpts).catch(() => ({ devices: [], condition_devices: [], scenes: [], templates: [] })),
          api("/api/timers/summary", reqOpts).catch(() => state.summary),
          api("/api/timers", reqOpts).catch(() => []),
          api("/api/timers/followups?status=pending", reqOpts).catch(() => []),
          api("/api/timers/checkpoints?status=pending", reqOpts).catch(() => []),
          api("/api/timers/runs?limit=60", reqOpts).catch(() => []),
          api("/api/schedules", reqOpts).catch(() => []),
        ]);
        state.catalog = catalog || { devices: [], condition_devices: [], scenes: [], templates: [] };
        state.summary = summary || state.summary;
        state.timers = Array.isArray(timers) ? timers : [];
        state.followups = Array.isArray(followups) ? followups : [];
        state.checkpoints = Array.isArray(checkpoints) ? checkpoints : [];
        state.runs = Array.isArray(runs) ? runs : [];
        state.legacySchedules = Array.isArray(legacy) ? legacy.filter((s) => s && s.status === "pending") : [];
      } finally {
        state.loading = false;
        render();
      }
    }

    /* ---------------- Rendering Home / List / Logs ---------------- */
    function render() {
      const s = state.summary || {};
      const healthOk = s.scheduler_running !== false;
      const healthText = healthOk ? "调度正常" : "调度未就绪";
      const healthTitle = s.last_tick_at ? `最近心跳: ${formatDateTime(s.last_tick_at)}` : "服务端定时引擎";

      const visibleTimers = state.timers.filter((t) => {
        if (state.tab === "pending" && (!t.enabled || !t.next_run_at)) return false;
        if (state.filterDevice) {
          const hitAct = (t.actions || []).some((a) => a.device_id === state.filterDevice);
          const hitWf = JSON.stringify(t.workflow_nodes || []).includes(`"${state.filterDevice}"`);
          if (!hitAct && !hitWf) return false;
        }
        return true;
      });

      const visibleRuns = state.runs.filter((r) => {
        if (state.logFilterStatus && r.status !== state.logFilterStatus) return false;
        if (state.logFilterTimerId && r.timer_id !== state.logFilterTimerId) return false;
        return true;
      });

      const deviceFilterOptions = (state.catalog.devices || [])
        .map((d) => `<option value="${esc(d.device_id)}"${state.filterDevice === d.device_id ? " selected" : ""}>${esc(d.room)} · ${esc(d.name)}</option>`)
        .join("");

      container.innerHTML = `
        <div class="tc-root">
          <div class="tc-header">
            <div class="tc-title-wrap">
              <div class="tc-title-row">
                <span class="tc-health-pill${healthOk ? "" : " is-warn"}" title="${esc(healthTitle)}">
                  <span class="tc-health-dot"></span>${esc(healthText)}
                </span>
              </div>
            </div>
            <button type="button" class="tc-primary-btn" data-tc-act="open-create">+ 新建任务</button>
          </div>

          <div class="tc-stats">
            <div class="tc-stat-card">
              <span class="tc-stat-val is-brand">${Number(s.enabled_count || 0)}</span>
              <span class="tc-stat-label">已启用</span>
            </div>
            <div class="tc-stat-card">
              <span class="tc-stat-val">${Number(s.today_pending_count || 0)}</span>
              <span class="tc-stat-label">今日待执行</span>
            </div>
            <div class="tc-stat-card">
              <span class="tc-stat-val${Number(s.recent_failed_count || 0) > 0 ? " is-error" : ""}">${Number(s.recent_failed_count || 0)}</span>
              <span class="tc-stat-label">24h异常</span>
            </div>
          </div>

          <div class="tc-tabs" role="tablist" aria-label="定时任务视图切换">
            <button type="button" class="tc-tab${state.tab === "all" ? " is-active" : ""}" data-tc-tab="all" role="tab" aria-selected="${state.tab === "all"}">全部任务 (${state.timers.length})</button>
            <button type="button" class="tc-tab${state.tab === "pending" ? " is-active" : ""}" data-tc-tab="pending" role="tab" aria-selected="${state.tab === "pending"}">待执行 (${state.timers.filter((t) => t.enabled && t.next_run_at).length})</button>
            <button type="button" class="tc-tab${state.tab === "logs" ? " is-active" : ""}" data-tc-tab="logs" role="tab" aria-selected="${state.tab === "logs"}">执行记录 (${state.runs.length})</button>
          </div>

          ${state.tab !== "logs" ? renderTasksSection(visibleTimers, deviceFilterOptions) : renderLogsSection(visibleRuns)}
        </div>
      `;
    }

    function renderTasksSection(visibleTimers, deviceFilterOptions) {
      let html = "";

      if (state.timers.length > 0) {
        html += `
          <div class="tc-filters">
            <select class="tc-select-compact" data-tc-filter="device" aria-label="按设备筛选">
              <option value="">全部设备</option>
              ${deviceFilterOptions}
            </select>
            <button type="button" class="tc-icon-btn" data-tc-act="refresh" aria-label="刷新任务">刷新</button>
          </div>
        `;
      }

      if (state.checkpoints.length > 0) {
        html += `
          <div class="tc-section-card">
            <div class="tc-section-head">
              <span>待续跑延时工作流 (${state.checkpoints.length})</span>
              <span class="tc-badge is-brand">服务端持久化</span>
            </div>
            ${state.checkpoints
              .map(
                (cp) => `
                <div class="tc-mini-row">
                  <div class="tc-mini-info">
                    <strong>${esc(cp.timer_name)} · 剩余 ${(cp.remaining_nodes || []).length} 步</strong>
                    <small>预计 ${esc(formatDateTime(cp.resume_at))} 自动续跑</small>
                  </div>
                  <button type="button" class="tc-btn-ghost is-danger" data-tc-act="cancel-checkpoint" data-id="${esc(cp.id)}">取消</button>
                </div>
              `
              )
              .join("")}
          </div>
        `;
      }

      if (state.followups.length > 0) {
        html += `
          <div class="tc-section-card">
            <div class="tc-section-head">
              <span>待执行延时关闭 (${state.followups.length})</span>
              <span class="tc-badge is-brand">服务端持久化</span>
            </div>
            ${state.followups
              .map(
                (fu) => `
                <div class="tc-mini-row">
                  <div class="tc-mini-info">
                    <strong>${esc(describeAction(fu.action))}</strong>
                    <small>预计 ${esc(formatDateTime(fu.scheduled_at))} 执行</small>
                  </div>
                  <button type="button" class="tc-btn-ghost is-danger" data-tc-act="cancel-followup" data-id="${esc(fu.id)}">取消</button>
                </div>
              `
              )
              .join("")}
          </div>
        `;
      }

      if (visibleTimers.length === 0) {
        const emptyTitle = state.timers.length === 0 ? "还没有定时任务" : "当前筛选下暂无任务";
        const emptyDesc =
          state.timers.length === 0
            ? "支持单设备定时与跨设备可视化工作流（条件分支、并行执行、状态等待、延时续跑与通知）"
            : "可以切换筛选条件或新建一条定时任务";
        html += `
          <div class="tc-empty">
            <div class="tc-empty-icon" aria-hidden="true">⏱</div>
            <h4>${esc(emptyTitle)}</h4>
            <p>${esc(emptyDesc)}</p>
            <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">
              <button type="button" class="tc-primary-btn" data-tc-act="open-create">新建定时任务</button>
              <button type="button" class="tc-btn-ghost is-brand" data-tc-act="open-workflow" style="min-height:40px;padding:0 14px;border-radius:12px">跨设备工作流</button>
            </div>
          </div>
        `;
      } else {
        html += `<div class="tc-list">${visibleTimers.map(renderTimerCard).join("")}</div>`;
      }

      if (state.legacySchedules.length > 0) {
        html += `
          <div class="tc-section-card">
            <div class="tc-section-head">
              <span>设备快捷定时 (${state.legacySchedules.length})</span>
              <span class="tc-badge">兼容任务</span>
            </div>
            ${state.legacySchedules
              .map(
                (item) => `
                <div class="tc-mini-row">
                  <div class="tc-mini-info">
                    <strong>${esc(item.device_name || item.device_id)} · ${item.action === "on" ? "定时开机" : "定时关机"}</strong>
                    <small>计划 ${esc(formatDateTime(item.run_at))}</small>
                  </div>
                  <button type="button" class="tc-btn-ghost is-danger" data-tc-act="cancel-legacy" data-id="${esc(item.id)}">取消</button>
                </div>
              `
              )
              .join("")}
          </div>
        `;
      }

      return html;
    }

    function renderTimerCard(t) {
      const st = STATUS_META[t.last_status] || { label: t.last_status || "待执行", cls: "" };
      const isWf = Array.isArray(t.workflow_nodes) && t.workflow_nodes.length > 0;
      const summaryText = isWf
        ? t.workflow_nodes.map(describeWorkflowNode).join(" → ")
        : (t.actions || []).map(describeAction).join(" → ") +
          (t.followup && t.followup.delay_minutes ? `（${t.followup.delay_minutes}分钟后自动关闭）` : "");
      const nextText = t.enabled && t.next_run_at ? `下次 ${formatDateTime(t.next_run_at)}` : "已暂停";
      const busy = state.busyId === t.id;
      const dateSpan = t.date_start || t.date_end ? `${t.date_start || "起"}~${t.date_end || "长期"}` : "";

      return `
        <article class="tc-card${t.enabled ? "" : " is-disabled"}" data-timer-id="${esc(t.id)}">
          <div class="tc-card-top">
            <div class="tc-card-time-block">
              <span class="tc-card-time">${esc(cardPrimaryTime(t))}</span>
              <span class="tc-card-name">${esc(t.name)}</span>
            </div>
            <span class="tc-switch-wrap" data-tc-act="toggle" data-id="${esc(t.id)}" role="switch" aria-checked="${t.enabled}" aria-label="开关定时任务">
              <button type="button" class="tc-switch${t.enabled ? " is-on" : ""}" tabindex="-1"></button>
            </span>
          </div>

          <div class="tc-badges">
            <span class="tc-badge is-brand">${esc(repeatLabel(t))}</span>
            ${isWf ? `<span class="tc-badge is-success">跨设备工作流 · ${t.workflow_nodes.length}步</span>` : ""}
            ${t.entry_condition ? '<span class="tc-badge">含前置条件</span>' : ""}
            ${dateSpan ? `<span class="tc-badge">${esc(dateSpan)}</span>` : ""}
            ${t.followup ? `<span class="tc-badge">${t.followup.delay_minutes}分后关</span>` : ""}
            ${t.last_run_at ? `<span class="tc-badge ${st.cls}">上次${esc(st.label)}</span>` : ""}
          </div>

          <div class="tc-action-summary">${esc(summaryText)}</div>

          <div class="tc-meta-row">
            <span>${esc(nextText)}</span>
            ${t.last_error ? `<span style="color:var(--ds-state-error-text)">${esc(t.last_error)}</span>` : ""}
          </div>

          <div class="tc-card-actions">
            <button type="button" class="tc-btn-ghost is-brand" data-tc-act="run" data-id="${esc(t.id)}"${busy ? " disabled" : ""}>${busy ? "执行中…" : "立即执行"}</button>
            <button type="button" class="tc-btn-ghost" data-tc-act="edit" data-id="${esc(t.id)}">编辑</button>
            <button type="button" class="tc-btn-ghost" data-tc-act="duplicate" data-id="${esc(t.id)}">复制</button>
            <button type="button" class="tc-btn-ghost" data-tc-act="view-logs" data-id="${esc(t.id)}">记录</button>
            <button type="button" class="tc-btn-ghost is-danger" data-tc-act="delete" data-id="${esc(t.id)}">删除</button>
          </div>
        </article>
      `;
    }

    function renderLogsSection(visibleRuns) {
      const filterTimer = state.logFilterTimerId ? state.timers.find((t) => t.id === state.logFilterTimerId) : null;
      let html = `
        <div class="tc-filters">
          <select class="tc-select-compact" data-tc-filter="log-status" aria-label="按执行状态筛选">
            <option value="">全部状态</option>
            <option value="success"${state.logFilterStatus === "success" ? " selected" : ""}>成功</option>
            <option value="partial_success"${state.logFilterStatus === "partial_success" ? " selected" : ""}>部分成功</option>
            <option value="waiting_delay"${state.logFilterStatus === "waiting_delay" ? " selected" : ""}>延时等待中</option>
            <option value="failed"${state.logFilterStatus === "failed" ? " selected" : ""}>失败</option>
            <option value="skipped"${state.logFilterStatus === "skipped" ? " selected" : ""}>已跳过</option>
          </select>
          <button type="button" class="tc-icon-btn" data-tc-act="refresh">刷新</button>
        </div>
      `;

      if (state.logFilterTimerId) {
        html += `
          <div class="tc-filters">
            <button type="button" class="tc-filter-chip" data-tc-act="clear-log-timer">
              仅看任务：${esc(filterTimer ? filterTimer.name : state.logFilterTimerId)} ×
            </button>
          </div>
        `;
      }

      if (visibleRuns.length === 0) {
        html += `
          <div class="tc-empty">
            <div class="tc-empty-icon" aria-hidden="true">📋</div>
            <h4>暂无执行记录</h4>
            <p>定时任务、跨设备工作流分支判断与延时续跑结果都会完整记录在这里</p>
          </div>
        `;
        return html;
      }

      html += `<div class="tc-list">${visibleRuns
        .map((r) => {
          const st = STATUS_META[r.status] || { label: r.status, cls: "" };
          const src = SOURCE_LABELS[r.source] || r.source;
          const canRetry = r.status === "failed" || r.status === "partial_success";
          const results = Array.isArray(r.results) ? r.results : [];
          return `
            <article class="tc-card">
              <div class="tc-card-top">
                <div class="tc-card-time-block">
                  <span class="tc-card-name">${esc(r.timer_name)}</span>
                  <span class="tc-field-hint">${esc(formatDateTime(r.started_at))} · 耗时 ${esc(formatDuration(r.duration_ms))}</span>
                </div>
                <span class="tc-badge ${st.cls}">${esc(st.label)}</span>
              </div>
              <div class="tc-badges">
                <span class="tc-badge">${esc(src)}</span>
                <span class="tc-badge ${r.confirmed ? "is-success" : ""}">${r.confirmed ? "设备已确认" : "未确认/部分确认"}</span>
                ${r.retry_count > 0 ? `<span class="tc-badge">重试 #${r.retry_count}</span>` : ""}
              </div>
              ${
                results.length > 0
                  ? `<div class="tc-log-steps">${results
                      .map((step) => {
                        const nmeta = NODE_TYPE_META[step.node_type] || null;
                        const label = step.detail || describeAction(step.action || step);
                        return `
                          <div class="tc-log-step">
                            <div>
                              ${nmeta ? `<span class="tc-log-node-tag">${esc(nmeta.label)}</span>` : ""}
                              <span>${esc(label)}</span>
                              ${step.error ? `<div class="tc-log-step-err">${esc(step.error)}</div>` : ""}
                            </div>
                            <span class="tc-badge ${step.ok ? "is-success" : "is-error"}">${step.ok ? "正常" : "失败"}</span>
                          </div>
                        `;
                      })
                      .join("")}</div>`
                  : r.error
                  ? `<div class="tc-log-step-err">${esc(r.error)}</div>`
                  : ""
              }
              ${
                canRetry
                  ? `<div class="tc-card-actions"><button type="button" class="tc-btn-ghost is-brand" data-tc-act="retry-run" data-id="${esc(r.id)}"${state.busyId === r.id ? " disabled" : ""}>${state.busyId === r.id ? "重试中…" : "重新执行"}</button></div>`
                  : ""
              }
            </article>
          `;
        })
        .join("")}</div>`;

      return html;
    }

    /* ---------------- Default Node Factories ---------------- */
    function makeDefaultAction(preferredDeviceId) {
      const devices = state.catalog.devices || [];
      const spec = (preferredDeviceId && getDeviceSpec(preferredDeviceId)) || devices[0] || null;
      if (!spec) {
        const sc = (state.catalog.scenes || [])[0];
        return { kind: "scene", scene_id: sc ? sc.id : "", action_type: "execute_scene", device_id: "", property: null, value: null, delay_after_sec: 0 };
      }
      const choices = buildDeviceActionChoices(spec);
      const first = choices[0] || { action_type: "device_off", property: null, propDef: null };
      return {
        kind: "device",
        device_id: spec.device_id,
        action_type: first.action_type,
        property: first.property,
        value: first.propDef ? defaultValueForProp(first.propDef) : null,
        scene_id: "",
        delay_after_sec: 0,
      };
    }

    function makeDefaultCondItem(preferredDeviceId) {
      const list = state.catalog.condition_devices && state.catalog.condition_devices.length
        ? state.catalog.condition_devices
        : state.catalog.devices || [];
      const spec = (preferredDeviceId && getCondDeviceSpec(preferredDeviceId)) || list[0] || null;
      if (!spec || !(spec.properties || []).length) {
        return { device_id: "tv", property: "power", operator: "EQ", value: true };
      }
      const p = spec.properties[0];
      return {
        device_id: spec.device_id,
        property: p.key,
        operator: p.type === "number" || p.type === "int" || p.type === "float" ? "LT" : "EQ",
        value: defaultValueForProp(p),
      };
    }

    function makeDefaultWorkflowNode(type) {
      const devs = state.catalog.devices || [];
      const firstDev = devs[0] ? devs[0].device_id : "tv";
      const secondDev = devs[1] ? devs[1].device_id : firstDev;
      if (type === "device_action") {
        const a = makeDefaultAction(firstDev);
        return { type: "device_action", device_id: a.device_id, action_type: a.action_type, property: a.property, value: a.value };
      }
      if (type === "scene") {
        const sc = (state.catalog.scenes || [])[0];
        return { type: "scene", scene_id: sc ? sc.id : "" };
      }
      if (type === "delay") return { type: "delay", amount: 5, unit: "minutes" };
      if (type === "wait_state") {
        const c = makeDefaultCondItem("tv");
        return { type: "wait_state", device_id: c.device_id, property: c.property, operator: "EQ", value: c.value, timeout_seconds: 30, poll_interval_seconds: 3, on_timeout: "abort" };
      }
      if (type === "condition") {
        return { type: "condition", condition: { operator: "AND", unknown_policy: "fail", items: [makeDefaultCondItem()] }, on_false: "stop" };
      }
      if (type === "branch") {
        return {
          type: "branch",
          condition: { operator: "AND", unknown_policy: "fail", items: [makeDefaultCondItem()] },
          then_nodes: [makeDefaultWorkflowNode("device_action")],
          else_nodes: [],
        };
      }
      if (type === "parallel") {
        return {
          type: "parallel",
          actions: [
            { type: "device_action", device_id: firstDev, action_type: "device_off", property: null, value: null },
            { type: "device_action", device_id: secondDev, action_type: "device_off", property: null, value: null },
          ],
        };
      }
      return { type: "notify", event: "always", title: "定时联动已执行", message: "跨设备联动任务执行完成" };
    }

    /* ---------------- Editor Dialog ---------------- */
    function openEditor(existingTimer = null, preferredDeviceId = null, startWorkflowMode = false) {
      if (!dialog) return;
      const dt = todayDateStr(30);
      if (existingTimer) {
        const runDt = existingTimer.run_at ? new Date(existingTimer.run_at) : null;
        const onceDate = runDt && !Number.isNaN(runDt.getTime()) ? `${runDt.getFullYear()}-${pad2(runDt.getMonth() + 1)}-${pad2(runDt.getDate())}` : dt.date;
        const onceTime = runDt && !Number.isNaN(runDt.getTime()) ? `${pad2(runDt.getHours())}:${pad2(runDt.getMinutes())}` : dt.time;
        const hasWf = Array.isArray(existingTimer.workflow_nodes) && existingTimer.workflow_nodes.length > 0;
        state.editor = {
          id: existingTimer.id,
          mode: hasWf ? "workflow" : "quick",
          name: existingTimer.name || "",
          enabled: existingTimer.enabled !== false,
          schedule_kind: existingTimer.schedule_kind || "once",
          countdown_minutes: 30,
          once_date: onceDate,
          once_time: onceTime,
          time_of_day: existingTimer.time_of_day || "07:00",
          weekdays: Array.isArray(existingTimer.weekdays) && existingTimer.weekdays.length ? [...existingTimer.weekdays] : [0, 1, 2, 3, 4],
          date_start: existingTimer.date_start || "",
          date_end: existingTimer.date_end || "",
          entry_cond_enabled: Boolean(existingTimer.entry_condition),
          entry_condition: existingTimer.entry_condition ? deepClone(existingTimer.entry_condition) : { operator: "AND", unknown_policy: "fail", items: [makeDefaultCondItem()] },
          actions: (existingTimer.actions || []).length
            ? existingTimer.actions.map((a) => ({ ...a }))
            : [makeDefaultAction(preferredDeviceId)],
          workflow_nodes: hasWf ? deepClone(existingTimer.workflow_nodes) : [makeDefaultWorkflowNode("device_action")],
          followup_enabled: Boolean(existingTimer.followup),
          followup_minutes: existingTimer.followup ? Number(existingTimer.followup.delay_minutes || 30) : 30,
          misfire_policy: existingTimer.misfire_policy || "skip",
          max_retries: Number(existingTimer.max_retries ?? 1),
          saving: false,
        };
      } else {
        state.editor = {
          id: null,
          mode: startWorkflowMode ? "workflow" : "quick",
          name: "",
          enabled: true,
          schedule_kind: startWorkflowMode ? "daily" : "countdown",
          countdown_minutes: 30,
          once_date: dt.date,
          once_time: dt.time,
          time_of_day: "07:00",
          weekdays: [0, 1, 2, 3, 4],
          date_start: "",
          date_end: "",
          entry_cond_enabled: false,
          entry_condition: { operator: "AND", unknown_policy: "fail", items: [makeDefaultCondItem()] },
          actions: [makeDefaultAction(preferredDeviceId)],
          workflow_nodes: [makeDefaultWorkflowNode("device_action")],
          followup_enabled: false,
          followup_minutes: 30,
          misfire_policy: "skip",
          max_retries: 1,
          saving: false,
        };
      }
      renderEditor();
      if (typeof dialog.showModal === "function" && !dialog.open) dialog.showModal();
      else if (typeof dialog.setAttribute === "function") dialog.setAttribute("open", "open");
    }

    function closeEditor() {
      if (!dialog) return;
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      else if (typeof dialog.removeAttribute === "function") dialog.removeAttribute("open");
      state.editor = null;
    }

    function buildRoomGroupedOptions(list, selectedId) {
      const groups = new Map();
      for (const d of list || []) {
        const room = d.room || "其他";
        if (!groups.has(room)) groups.set(room, []);
        groups.get(room).push(d);
      }
      let out = "";
      for (const [room, devs] of groups.entries()) {
        out += `<optgroup label="${esc(room)}">`;
        for (const d of devs) {
          out += `<option value="${esc(d.device_id)}"${d.device_id === selectedId ? " selected" : ""}>${esc(d.name)}</option>`;
        }
        out += `</optgroup>`;
      }
      return out;
    }

    function renderDeviceActionFields(act, pathAttr) {
      const spec = getDeviceSpec(act.device_id);
      const choices = spec ? buildDeviceActionChoices(spec) : [];
      const currentChoiceId =
        act.action_type === "device_on"
          ? "__on__"
          : act.action_type === "device_off"
          ? "__off__"
          : `prop:${act.property || ""}`;
      const matched = choices.find((c) => c.id === currentChoiceId) || choices[0] || null;
      const propDef = matched ? matched.propDef : null;

      let valHtml = "";
      if (propDef) {
        if (propDef.type === "bool") {
          valHtml = `
            <div class="tc-row-2">
              <button type="button" class="tc-pill-btn${act.value === true ? " is-active" : ""}" data-wf-bool="${esc(pathAttr)}:1">开启</button>
              <button type="button" class="tc-pill-btn${act.value === false ? " is-active" : ""}" data-wf-bool="${esc(pathAttr)}:0">关闭</button>
            </div>
          `;
        } else if (propDef.type === "enum" && Array.isArray(propDef.options)) {
          valHtml = `
            <select class="tc-select" data-wf-val="${esc(pathAttr)}">
              ${propDef.options.map((o) => `<option value="${esc(o.value)}"${String(o.value) === String(act.value) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}
            </select>
          `;
        } else if (propDef.type === "number" || propDef.type === "int" || propDef.type === "float") {
          const step = Number(propDef.step || 1);
          valHtml = `
            <div class="tc-stepper">
              <button type="button" class="tc-stepper-btn" data-wf-step="${esc(pathAttr)}:-${step}">−</button>
              <span class="tc-stepper-val">${esc(act.value)}${esc(propDef.unit || "")}</span>
              <button type="button" class="tc-stepper-btn" data-wf-step="${esc(pathAttr)}:${step}">+</button>
            </div>
          `;
        } else {
          valHtml = `<input type="text" class="tc-input" data-wf-val="${esc(pathAttr)}" value="${esc(act.value || "")}">`;
        }
      }

      return `
        <select class="tc-select" data-wf-dev="${esc(pathAttr)}">${buildRoomGroupedOptions(state.catalog.devices, act.device_id)}</select>
        <select class="tc-select" data-wf-choice="${esc(pathAttr)}">
          ${choices.map((c) => `<option value="${esc(c.id)}"${matched && c.id === matched.id ? " selected" : ""}>${esc(c.label)}</option>`).join("")}
        </select>
        ${valHtml}
      `;
    }

    function renderConditionGroupEditor(group, groupPath) {
      const condDevs = state.catalog.condition_devices && state.catalog.condition_devices.length
        ? state.catalog.condition_devices
        : state.catalog.devices || [];
      const items = group.items || [];
      return `
        <div class="tc-wf-subbox">
          <div class="tc-wf-subhead">
            <span>条件逻辑（${group.operator === "OR" ? "满足任一 OR" : "同时满足 AND"}）</span>
            <div style="display:flex;gap:4px">
              <button type="button" class="tc-mini-btn" data-cg-op="${esc(groupPath)}:AND" style="${group.operator === "AND" ? "background:var(--ds-brand-fill);color:#fff;border-color:transparent" : ""}">AND</button>
              <button type="button" class="tc-mini-btn" data-cg-op="${esc(groupPath)}:OR" style="${group.operator === "OR" ? "background:var(--ds-brand-fill);color:#fff;border-color:transparent" : ""}">OR</button>
              <button type="button" class="tc-mini-btn" data-cg-add="${esc(groupPath)}">+ 条件</button>
            </div>
          </div>
          ${items
            .map((it, cidx) => {
              const spec = getCondDeviceSpec(it.device_id);
              const props = (spec && spec.properties) || [];
              const pdef = props.find((p) => p.key === it.property) || props[0] || null;
              let valInput = "";
              if (pdef && pdef.type === "bool") {
                valInput = `<select class="tc-select" data-cg-val="${esc(groupPath)}:${cidx}"><option value="true"${it.value === true ? " selected" : ""}>开启</option><option value="false"${it.value === false ? " selected" : ""}>关闭</option></select>`;
              } else if (pdef && pdef.type === "enum" && Array.isArray(pdef.options)) {
                valInput = `<select class="tc-select" data-cg-val="${esc(groupPath)}:${cidx}">${pdef.options.map((o) => `<option value="${esc(o.value)}"${String(o.value) === String(it.value) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
              } else {
                valInput = `<input type="number" step="0.5" class="tc-input" data-cg-val="${esc(groupPath)}:${cidx}" value="${esc(it.value == null ? "" : it.value)}" placeholder="阈值">`;
              }
              return `
                <div style="display:flex;flex-direction:column;gap:6px;padding-top:${cidx ? "6px" : "0"};border-top:${cidx ? "1px solid var(--ds-border-subtle)" : "0"}">
                  <div class="tc-cond-row">
                    <select class="tc-select" data-cg-dev="${esc(groupPath)}:${cidx}">${buildRoomGroupedOptions(condDevs, it.device_id)}</select>
                    <select class="tc-select" data-cg-prop="${esc(groupPath)}:${cidx}">
                      ${props.map((p) => `<option value="${esc(p.key)}"${p.key === it.property ? " selected" : ""}>${esc(p.label)}</option>`).join("")}
                    </select>
                  </div>
                  <div class="tc-cond-row">
                    <select class="tc-select" data-cg-leafop="${esc(groupPath)}:${cidx}">
                      ${COND_OPS.map((op) => `<option value="${op.value}"${op.value === it.operator ? " selected" : ""}>${op.label}</option>`).join("")}
                    </select>
                    <div style="display:flex;gap:4px">
                      ${valInput}
                      ${items.length > 1 ? `<button type="button" class="tc-mini-btn" data-cg-del="${esc(groupPath)}:${cidx}">×</button>` : ""}
                    </div>
                  </div>
                </div>
              `;
            })
            .join("")}
          <select class="tc-select" data-cg-unk="${esc(groupPath)}" aria-label="未知或离线状态策略">
            <option value="fail"${group.unknown_policy === "fail" ? " selected" : ""}>设备离线/状态未知时：判定不满足（安全默认）</option>
            <option value="skip"${group.unknown_policy === "skip" ? " selected" : ""}>设备离线/状态未知时：跳过</option>
          </select>
        </div>
      `;
    }

    function renderWorkflowNodeCard(node, idx, total) {
      const meta = NODE_TYPE_META[node.type] || { label: node.type, cls: "" };
      let body = "";

      if (node.type === "device_action") {
        body = renderDeviceActionFields(node, `wf.${idx}`);
      } else if (node.type === "scene") {
        body = `<select class="tc-select" data-wf-scene="wf.${idx}">${(state.catalog.scenes || []).map((sc) => `<option value="${esc(sc.id)}"${sc.id === node.scene_id ? " selected" : ""}>${esc(sc.name)}</option>`).join("")}</select>`;
      } else if (node.type === "delay") {
        body = `
          <div class="tc-row-2">
            <input type="number" min="1" max="1440" class="tc-input" data-wf-prop="wf.${idx}:amount" value="${esc(node.amount)}">
            <select class="tc-select" data-wf-prop="wf.${idx}:unit">
              <option value="seconds"${node.unit === "seconds" ? " selected" : ""}>秒</option>
              <option value="minutes"${node.unit === "minutes" ? " selected" : ""}>分钟</option>
              <option value="hours"${node.unit === "hours" ? " selected" : ""}>小时</option>
            </select>
          </div>
          <span class="tc-field-hint">服务端持久化断点计时，重启自动续跑</span>
        `;
      } else if (node.type === "wait_state") {
        const condDevs = state.catalog.condition_devices && state.catalog.condition_devices.length ? state.catalog.condition_devices : state.catalog.devices || [];
        const spec = getCondDeviceSpec(node.device_id);
        const props = (spec && spec.properties) || [];
        const pdef = props.find((p) => p.key === node.property) || props[0] || null;
        body = `
          <div class="tc-cond-row">
            <select class="tc-select" data-ws-dev="${idx}">${buildRoomGroupedOptions(condDevs, node.device_id)}</select>
            <select class="tc-select" data-ws-prop="${idx}">${props.map((p) => `<option value="${esc(p.key)}"${p.key === node.property ? " selected" : ""}>${esc(p.label)}</option>`).join("")}</select>
          </div>
          <div class="tc-cond-row">
            ${
              pdef && pdef.type === "bool"
                ? `<select class="tc-select" data-ws-val="${idx}"><option value="true"${node.value === true ? " selected" : ""}>达到开启</option><option value="false"${node.value === false ? " selected" : ""}>达到关闭</option></select>`
                : `<input type="text" class="tc-input" data-ws-val="${idx}" value="${esc(node.value == null ? "" : node.value)}" placeholder="目标状态值">`
            }
            <select class="tc-select" data-wf-prop="wf.${idx}:timeout_seconds">
              <option value="15"${Number(node.timeout_seconds) === 15 ? " selected" : ""}>超时 15秒</option>
              <option value="30"${Number(node.timeout_seconds) === 30 ? " selected" : ""}>超时 30秒</option>
              <option value="60"${Number(node.timeout_seconds) === 60 ? " selected" : ""}>超时 60秒</option>
              <option value="120"${Number(node.timeout_seconds) === 120 ? " selected" : ""}>超时 120秒</option>
            </select>
          </div>
          <select class="tc-select" data-wf-prop="wf.${idx}:on_timeout">
            <option value="abort"${node.on_timeout === "abort" ? " selected" : ""}>超时策略：终止并报错</option>
            <option value="skip"${node.on_timeout === "skip" ? " selected" : ""}>超时策略：跳过后续步骤</option>
            <option value="continue"${node.on_timeout === "continue" ? " selected" : ""}>超时策略：标记未确认并继续</option>
          </select>
        `;
      } else if (node.type === "condition") {
        body = `
          ${renderConditionGroupEditor(node.condition, `wf.${idx}.condition`)}
          <select class="tc-select" data-wf-prop="wf.${idx}:on_false">
            <option value="stop"${node.on_false === "stop" ? " selected" : ""}>条件不满足时：终止后续步骤</option>
            <option value="continue"${node.on_false === "continue" ? " selected" : ""}>条件不满足时：记录并继续</option>
          </select>
        `;
      } else if (node.type === "branch") {
        const thenNodes = node.then_nodes || [];
        const elseNodes = node.else_nodes || [];
        body = `
          ${renderConditionGroupEditor(node.condition, `wf.${idx}.condition`)}
          <div class="tc-wf-subbox">
            <div class="tc-wf-subhead">
              <span>满足时执行 (IF)</span>
              <button type="button" class="tc-mini-btn" data-br-add="${idx}:then">+ 动作</button>
            </div>
            ${thenNodes.map((sub, sidx) => `<div style="display:flex;flex-direction:column;gap:6px;padding-top:${sidx ? "6px" : "0"};border-top:${sidx ? "1px solid var(--ds-border-subtle)" : "0"}"><div style="display:flex;justify-content:space-between;align-items:center"><span class="tc-field-hint">IF 动作 ${sidx + 1}</span><button type="button" class="tc-mini-btn" data-br-del="${idx}:then:${sidx}">删除</button></div>${renderDeviceActionFields(sub, `wf.${idx}.then.${sidx}`)}</div>`).join("") || '<span class="tc-field-hint">暂无动作</span>'}
          </div>
          <div class="tc-wf-subbox">
            <div class="tc-wf-subhead">
              <span>不满足时执行 (ELSE · 可选)</span>
              <button type="button" class="tc-mini-btn" data-br-add="${idx}:else">+ 动作</button>
            </div>
            ${elseNodes.map((sub, sidx) => `<div style="display:flex;flex-direction:column;gap:6px;padding-top:${sidx ? "6px" : "0"};border-top:${sidx ? "1px solid var(--ds-border-subtle)" : "0"}"><div style="display:flex;justify-content:space-between;align-items:center"><span class="tc-field-hint">ELSE 动作 ${sidx + 1}</span><button type="button" class="tc-mini-btn" data-br-del="${idx}:else:${sidx}">删除</button></div>${renderDeviceActionFields(sub, `wf.${idx}.else.${sidx}`)}</div>`).join("") || '<span class="tc-field-hint">留空表示不满足时不执行</span>'}
          </div>
        `;
      } else if (node.type === "parallel") {
        const pacts = node.actions || [];
        const devIds = pacts.map((a) => a.device_id);
        const hasDup = new Set(devIds).size !== devIds.length;
        body = `
          ${hasDup ? '<div class="tc-log-step-err">注意：并行组中存在重复设备，请为每项选择不同设备以避免冲突</div>' : ""}
          ${pacts
            .map(
              (sub, pidx) => `
              <div class="tc-wf-subbox">
                <div class="tc-wf-subhead">
                  <span>并行设备 ${pidx + 1}</span>
                  ${pacts.length > 2 ? `<button type="button" class="tc-mini-btn" data-par-del="${idx}:${pidx}">移除</button>` : ""}
                </div>
                ${renderDeviceActionFields(sub, `wf.${idx}.par.${pidx}`)}
              </div>
            `
            )
            .join("")}
          ${pacts.length < 4 ? `<button type="button" class="tc-mini-btn" data-par-add="${idx}">+ 添加并行设备（最多4台）</button>` : ""}
        `;
      } else if (node.type === "notify") {
        body = `
          <select class="tc-select" data-wf-prop="wf.${idx}:event">
            <option value="always"${node.event === "always" ? " selected" : ""}>始终发送飞书通知</option>
            <option value="on_success"${node.event === "on_success" ? " selected" : ""}>仅执行成功时通知</option>
            <option value="on_failure"${node.event === "on_failure" ? " selected" : ""}>仅执行失败时通知</option>
            <option value="on_partial"${node.event === "on_partial" ? " selected" : ""}>仅部分成功时通知</option>
          </select>
          <input type="text" class="tc-input" data-wf-prop="wf.${idx}:title" value="${esc(node.title || "")}" placeholder="通知标题" maxlength="60">
          <input type="text" class="tc-input" data-wf-prop="wf.${idx}:message" value="${esc(node.message || "")}" placeholder="通知补充说明（可选）" maxlength="200">
        `;
      }

      return `
        <div class="tc-wf-node">
          <div class="tc-wf-node-head">
            <span class="tc-wf-node-badge">
              <span class="tc-wf-step-num">${idx + 1}</span>
              <span class="tc-wf-tag ${meta.cls}">${esc(meta.label)}</span>
            </span>
            <div class="tc-action-box-tools">
              ${idx > 0 ? `<button type="button" class="tc-mini-btn" data-wf-move="${idx}:-1">↑</button>` : ""}
              ${idx < total - 1 ? `<button type="button" class="tc-mini-btn" data-wf-move="${idx}:1">↓</button>` : ""}
              ${total > 1 ? `<button type="button" class="tc-mini-btn" data-wf-del="${idx}">删除</button>` : ""}
            </div>
          </div>
          ${body}
        </div>
      `;
    }

    function editorAutoName(ed) {
      const prefix =
        ed.schedule_kind === "countdown"
          ? `${ed.countdown_minutes}分钟后`
          : ed.schedule_kind === "once"
          ? `${ed.once_time}`
          : `${SCHEDULE_KIND_LABELS[ed.schedule_kind]} ${ed.time_of_day}`;
      if (ed.mode === "workflow") {
        const first = ed.workflow_nodes[0] ? describeWorkflowNode(ed.workflow_nodes[0]) : "跨设备联动";
        return `${prefix} · ${first}`.slice(0, 60);
      }
      const firstAct = ed.actions[0] ? describeAction(ed.actions[0]) : "定时任务";
      return `${prefix} · ${firstAct}`.slice(0, 60);
    }

    function editorPreviewText(ed) {
      let when = "";
      if (ed.schedule_kind === "countdown") {
        const t = new Date(Date.now() + Number(ed.countdown_minutes || 30) * 60000);
        when = `${ed.countdown_minutes}分钟后（预计 ${pad2(t.getHours())}:${pad2(t.getMinutes())}）`;
      } else if (ed.schedule_kind === "once") {
        when = `${ed.once_date} ${ed.once_time} 单次`;
      } else if (ed.schedule_kind === "weekly") {
        when = `每周${ed.weekdays.map((d) => WEEKDAY_SHORT[d]).join("、") || "未选"} ${ed.time_of_day}`;
      } else {
        when = `${SCHEDULE_KIND_LABELS[ed.schedule_kind]} ${ed.time_of_day}`;
      }
      const condTxt = ed.entry_cond_enabled ? ` [当 ${(ed.entry_condition.items || []).map(describeCondItem).join(ed.entry_condition.operator === "OR" ? " 或 " : " 且 ")}]` : "";
      if (ed.mode === "workflow") {
        return `${when}${condTxt} 执行工作流：${ed.workflow_nodes.map(describeWorkflowNode).join(" → ")}`;
      }
      const fu = ed.followup_enabled ? ` → ${ed.followup_minutes}分钟后自动关闭` : "";
      return `${when}${condTxt} 执行：${ed.actions.map(describeAction).join(" → ")}${fu}`;
    }

    function renderEditor(opts = {}) {
      const ed = state.editor;
      if (!dialog || !ed) return;
      const prevBody = dialog.querySelector(".tc-dialog-body");
      const prevScroll = prevBody ? prevBody.scrollTop : 0;
      const prevDetails = Array.from(dialog.querySelectorAll("details.tc-details")).map((d) => d.open);

      const kindPills = ["countdown", "once", "daily", "workdays", "weekends", "weekly"]
        .map((k) => `<button type="button" class="tc-pill-btn${ed.schedule_kind === k ? " is-active" : ""}" data-ed-kind="${k}">${SCHEDULE_KIND_LABELS[k]}</button>`)
        .join("");

      let timeBlock = "";
      if (ed.schedule_kind === "countdown") {
        const eta = new Date(Date.now() + Number(ed.countdown_minutes || 30) * 60000);
        timeBlock = `
          <div class="tc-field-label"><span>选择倒计时</span><span class="tc-field-hint">预计 ${pad2(eta.getHours())}:${pad2(eta.getMinutes())} 执行</span></div>
          <div class="tc-pill-grid is-4">${QUICK_COUNTDOWNS.map((q) => `<button type="button" class="tc-pill-btn${Number(ed.countdown_minutes) === q.minutes ? " is-active" : ""}" data-ed-cd="${q.minutes}">${q.label}</button>`).join("")}</div>
        `;
      } else if (ed.schedule_kind === "once") {
        timeBlock = `
          <div class="tc-field-label"><span>执行日期与时间</span></div>
          <div class="tc-row-2">
            <input type="date" class="tc-input" data-ed-field="once_date" value="${esc(ed.once_date)}">
            <input type="time" class="tc-input tc-input-time" data-ed-field="once_time" value="${esc(ed.once_time)}">
          </div>
        `;
      } else {
        timeBlock = `
          <div class="tc-field-label"><span>执行时间</span></div>
          <input type="time" class="tc-input tc-input-time" data-ed-field="time_of_day" value="${esc(ed.time_of_day)}">
        `;
        if (ed.schedule_kind === "weekly") {
          timeBlock += `
            <div class="tc-field-label"><span>重复星期</span></div>
            <div class="tc-pill-grid is-7">${WEEKDAY_SHORT.map((lbl, idx) => `<button type="button" class="tc-pill-btn${ed.weekdays.includes(idx) ? " is-active" : ""}" data-ed-wd="${idx}">${lbl}</button>`).join("")}</div>
          `;
        }
      }

      const templates = state.catalog.templates || [];
      let mainSectionHtml = "";
      if (ed.mode === "workflow") {
        mainSectionHtml = `
          ${
            templates.length
              ? `<div class="tc-field-group">
                  <div class="tc-field-label"><span>一键套用联动模板</span><span class="tc-field-hint">点击快速填充步骤</span></div>
                  <div class="tc-templates-strip">
                    ${templates.map((tpl) => `<button type="button" class="tc-tpl-chip" data-ed-tpl="${esc(tpl.id)}"><strong>${esc(tpl.name)}</strong><small>${esc(tpl.description)}</small></button>`).join("")}
                  </div>
                </div>`
              : ""
          }
          <div class="tc-field-group">
            <div class="tc-field-label"><span>工作流执行步骤 (${ed.workflow_nodes.length})</span><span class="tc-field-hint">按顺序编排</span></div>
            <div class="tc-timeline">
              ${ed.workflow_nodes.map((n, idx) => renderWorkflowNodeCard(n, idx, ed.workflow_nodes.length)).join("")}
            </div>
            <div class="tc-node-picker" aria-label="添加工作流节点">
              <button type="button" class="tc-node-add-btn" data-wf-add="device_action">+ 设备控制</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="delay">+ 延时等待</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="wait_state">+ 等待状态</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="condition">+ 条件判断</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="branch">+ IF/ELSE</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="parallel">+ 并行执行</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="scene">+ 智能场景</button>
              <button type="button" class="tc-node-add-btn" data-wf-add="notify">+ 飞书通知</button>
            </div>
          </div>
        `;
      } else {
        const primaryAct = ed.actions[0];
        const canFollowup = primaryAct && primaryAct.kind === "device" && (primaryAct.action_type === "device_on" || (primaryAct.action_type === "device_set_value" && primaryAct.value === true));
        mainSectionHtml = `
          <div class="tc-field-group">
            <div class="tc-field-label"><span>执行动作</span><button type="button" class="tc-mini-btn" data-ed-add-act>+ 添加动作</button></div>
            ${ed.actions
              .map((act, idx) => {
                const isScene = act.kind === "scene";
                return `
                  <div class="tc-action-box">
                    <div class="tc-action-box-head">
                      <span class="tc-action-box-title">动作 ${idx + 1}</span>
                      <div class="tc-action-box-tools">
                        ${ed.actions.length > 1 ? `<button type="button" class="tc-mini-btn" data-ed-del-act="${idx}">删除</button>` : ""}
                      </div>
                    </div>
                    <div class="tc-row-2">
                      <button type="button" class="tc-pill-btn${!isScene ? " is-active" : ""}" data-ed-act-kind="${idx}:device">控制设备</button>
                      <button type="button" class="tc-pill-btn${isScene ? " is-active" : ""}" data-ed-act-kind="${idx}:scene">执行场景</button>
                    </div>
                    ${
                      isScene
                        ? `<select class="tc-select" data-ed-act-scene="${idx}">${(state.catalog.scenes || []).map((sc) => `<option value="${esc(sc.id)}"${sc.id === act.scene_id ? " selected" : ""}>${esc(sc.name)}</option>`).join("")}</select>`
                        : renderDeviceActionFields(act, `q.${idx}`)
                    }
                  </div>
                `;
              })
              .join("")}
          </div>
          ${
            canFollowup
              ? `<div class="tc-field-group">
                  <div class="tc-checkbox-row">
                    <label for="tcFollowupToggle"><strong>执行后自动延时关闭</strong><small>服务端持久化计时，重启自动恢复</small></label>
                    <input type="checkbox" id="tcFollowupToggle" data-ed-followup-toggle${ed.followup_enabled ? " checked" : ""} style="width:20px;height:20px;accent-color:var(--ds-brand-fill,#0066cc)">
                  </div>
                  ${ed.followup_enabled ? `<div class="tc-pill-grid">${FOLLOWUP_DELAYS.map((m) => `<button type="button" class="tc-pill-btn${Number(ed.followup_minutes) === m ? " is-active" : ""}" data-ed-fu-min="${m}">${m >= 60 ? `${m / 60}小时后关` : `${m}分钟后关`}</button>`).join("")}</div>` : ""}
                </div>`
              : ""
          }
        `;
      }

      dialog.innerHTML = `
        <div class="tc-dialog-shell">
          <div class="tc-dialog-head">
            <h3>${ed.id ? "编辑定时任务" : "新建定时任务"}</h3>
            <button type="button" class="tc-dialog-close" data-ed-close aria-label="关闭">×</button>
          </div>
          <div class="tc-dialog-body">
            <div class="tc-mode-switch" role="tablist">
              <button type="button" class="tc-mode-btn${ed.mode === "quick" ? " is-active" : ""}" data-ed-mode="quick">快捷定时</button>
              <button type="button" class="tc-mode-btn${ed.mode === "workflow" ? " is-active" : ""}" data-ed-mode="workflow">跨设备工作流</button>
            </div>

            <div class="tc-field-group">
              <div class="tc-field-label"><span>触发周期</span></div>
              <div class="tc-pill-grid">${kindPills}</div>
            </div>

            <div class="tc-field-group">${timeBlock}</div>

            <details class="tc-details"${ed.entry_cond_enabled || ed.date_start || ed.date_end ? " open" : ""}>
              <summary>生效日期范围与前置条件（可选）</summary>
              <div class="tc-details-body">
                ${
                  ed.schedule_kind !== "once" && ed.schedule_kind !== "countdown"
                    ? `<div class="tc-row-2">
                        <label class="tc-field-group"><span class="tc-field-hint">开始日期</span><input type="date" class="tc-input" data-ed-field="date_start" value="${esc(ed.date_start)}"></label>
                        <label class="tc-field-group"><span class="tc-field-hint">结束日期</span><input type="date" class="tc-input" data-ed-field="date_end" value="${esc(ed.date_end)}"></label>
                      </div>`
                    : ""
                }
                <div class="tc-checkbox-row">
                  <label for="tcEntryCondToggle"><strong>触发后检查前置设备条件</strong><small>例如：仅当室温低于 18℃ 且空调关闭时才执行</small></label>
                  <input type="checkbox" id="tcEntryCondToggle" data-ed-entry-cond-toggle${ed.entry_cond_enabled ? " checked" : ""} style="width:20px;height:20px;accent-color:var(--ds-brand-fill,#0066cc)">
                </div>
                ${ed.entry_cond_enabled ? renderConditionGroupEditor(ed.entry_condition, "entry") : ""}
              </div>
            </details>

            ${mainSectionHtml}

            <div class="tc-field-group">
              <div class="tc-field-label"><span>任务名称</span><span class="tc-field-hint">留空自动生成</span></div>
              <input type="text" class="tc-input" data-ed-field="name" value="${esc(ed.name)}" placeholder="${esc(editorAutoName(ed))}" maxlength="80">
            </div>

            <details class="tc-details">
              <summary>高级策略（错过执行 / 失败重试）</summary>
              <div class="tc-details-body">
                <label class="tc-field-group">
                  <span class="tc-field-label">服务重启错过执行时</span>
                  <select class="tc-select" data-ed-field="misfire_policy">
                    <option value="skip"${ed.misfire_policy === "skip" ? " selected" : ""}>跳过，不补执行（推荐）</option>
                    <option value="compensate_off"${ed.misfire_policy === "compensate_off" ? " selected" : ""}>关闭类任务 15 分钟内补执行</option>
                  </select>
                </label>
                <label class="tc-field-group">
                  <span class="tc-field-label">失败自动重试次数</span>
                  <select class="tc-select" data-ed-field="max_retries">
                    <option value="0"${ed.max_retries === 0 ? " selected" : ""}>不重试 (0)</option>
                    <option value="1"${ed.max_retries === 1 ? " selected" : ""}>重试 1 次（推荐）</option>
                    <option value="2"${ed.max_retries === 2 ? " selected" : ""}>重试 2 次</option>
                  </select>
                </label>
              </div>
            </details>

            <div class="tc-preview-box">${esc(editorPreviewText(ed))}</div>
          </div>
          <div class="tc-dialog-foot">
            <button type="button" class="tc-btn-ghost" data-ed-close>取消</button>
            <button type="button" class="tc-primary-btn" data-ed-save${ed.saving ? " disabled" : ""}>${ed.saving ? "保存中…" : "保存任务"}</button>
          </div>
        </div>
      `;

      // Restore <details> open states and scroll position so edits never jump back to top
      const nextDetails = dialog.querySelectorAll("details.tc-details");
      prevDetails.forEach((wasOpen, i) => {
        if (nextDetails[i] && wasOpen) nextDetails[i].open = true;
      });
      const nextBody = dialog.querySelector(".tc-dialog-body");
      if (nextBody) {
        if (opts && opts.scrollToNewNode) {
          const nodes = nextBody.querySelectorAll(".tc-wf-node, .tc-action-box");
          const last = nodes[nodes.length - 1];
          nextBody.scrollTop = prevScroll;
          if (last && typeof last.scrollIntoView === "function") {
            last.scrollIntoView({ block: "nearest", behavior: "smooth" });
          }
        } else if (prevScroll > 0) {
          nextBody.scrollTop = prevScroll;
        }
      }
    }

    function resolveActionTarget(ed, path) {
      const parts = path.split(".");
      if (parts[0] === "q") return ed.actions[Number(parts[1])];
      if (parts[0] === "wf") {
        const node = ed.workflow_nodes[Number(parts[1])];
        if (!node) return null;
        if (parts.length === 2) return node;
        if (parts[2] === "then") return (node.then_nodes || [])[Number(parts[3])];
        if (parts[2] === "else") return (node.else_nodes || [])[Number(parts[3])];
        if (parts[2] === "par") return (node.actions || [])[Number(parts[3])];
      }
      return null;
    }

    function resolveCondGroup(ed, groupPath) {
      if (groupPath === "entry") return ed.entry_condition;
      const parts = groupPath.split(".");
      if (parts[0] === "wf") {
        const node = ed.workflow_nodes[Number(parts[1])];
        return node ? node.condition : null;
      }
      return null;
    }

    async function saveEditor() {
      const ed = state.editor;
      if (!ed || ed.saving) return;

      const payload = {
        name: (ed.name || "").trim() || editorAutoName(ed),
        enabled: ed.enabled !== false,
        schedule_kind: ed.schedule_kind,
        misfire_policy: ed.misfire_policy || "skip",
        max_retries: Number(ed.max_retries ?? 1),
      };

      if (ed.date_start) payload.date_start = ed.date_start;
      if (ed.date_end) payload.date_end = ed.date_end;
      if (ed.entry_cond_enabled && ed.entry_condition) {
        payload.entry_condition = ed.entry_condition;
      }

      if (ed.schedule_kind === "countdown") {
        payload.countdown_minutes = Number(ed.countdown_minutes || 30);
      } else if (ed.schedule_kind === "once") {
        if (!ed.once_date || !ed.once_time) {
          if (showToast) showToast("请选择完整的日期和时间");
          return;
        }
        payload.run_at = `${ed.once_date}T${ed.once_time}:00+08:00`;
      } else {
        payload.time_of_day = ed.time_of_day || "07:00";
        if (ed.schedule_kind === "weekly") {
          if (!ed.weekdays.length) {
            if (showToast) showToast("请至少选择一个重复星期");
            return;
          }
          payload.weekdays = [...ed.weekdays].sort((a, b) => a - b);
        }
      }

      if (ed.mode === "workflow") {
        payload.actions = [];
        payload.workflow_nodes = ed.workflow_nodes;
      } else {
        const actionsPayload = ed.actions.map((a) => {
          if (a.kind === "scene") {
            return { kind: "scene", scene_id: a.scene_id, action_type: "execute_scene", delay_after_sec: 0 };
          }
          const item = { kind: "device", device_id: a.device_id, action_type: a.action_type, delay_after_sec: 0 };
          if (a.action_type !== "device_on" && a.action_type !== "device_off") {
            item.property = a.property;
            item.value = a.value;
          }
          return item;
        });
        payload.actions = actionsPayload;
        if (ed.followup_enabled && actionsPayload[0] && actionsPayload[0].kind === "device") {
          const offAct = buildFollowupOffAction(actionsPayload[0]);
          if (offAct) payload.followup = { delay_minutes: Number(ed.followup_minutes || 30), action: offAct };
        }
      }

      ed.saving = true;
      renderEditor();
      try {
        const method = ed.id ? "PUT" : "POST";
        const url = ed.id ? `/api/timers/${encodeURIComponent(ed.id)}` : "/api/timers";
        await api(url, { method, headers: jsonHeaders(), body: JSON.stringify(payload) });
        closeEditor();
        if (showToast) showToast(ed.id ? "定时任务已更新" : "定时任务已创建");
        await load(true);
      } catch (err) {
        ed.saving = false;
        renderEditor();
        if (showToast) showToast(err && err.message ? err.message : "保存定时任务失败");
      }
    }

    /* ---------------- Event Delegation ---------------- */
    container.addEventListener("click", async (ev) => {
      const tabBtn = ev.target.closest("[data-tc-tab]");
      if (tabBtn) {
        state.tab = tabBtn.dataset.tcTab || "all";
        render();
        return;
      }
      const actEl = ev.target.closest("[data-tc-act]");
      if (!actEl) return;
      const act = actEl.dataset.tcAct;
      const id = actEl.dataset.id || "";

      if (act === "open-create") openEditor(null, null, false);
      else if (act === "open-workflow") openEditor(null, null, true);
      else if (act === "refresh") {
        await load(false);
        if (showToast) showToast("已刷新定时任务");
      } else if (act === "clear-log-timer") {
        state.logFilterTimerId = "";
        render();
      } else if (act === "edit") {
        const t = state.timers.find((x) => x.id === id);
        if (t) openEditor(t);
      } else if (act === "view-logs") {
        state.logFilterTimerId = id;
        state.tab = "logs";
        render();
      } else if (act === "toggle") {
        const t = state.timers.find((x) => x.id === id);
        if (!t) return;
        try {
          await api(`/api/timers/${encodeURIComponent(id)}/toggle`, { method: "POST", headers: jsonHeaders(), body: JSON.stringify({ enabled: !t.enabled }) });
          await load(true);
          if (showToast) showToast(!t.enabled ? "已启用定时任务" : "已暂停定时任务");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "切换状态失败");
        }
      } else if (act === "duplicate") {
        try {
          await api(`/api/timers/${encodeURIComponent(id)}/duplicate`, { method: "POST", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("已复制任务（默认暂停状态）");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "复制失败");
        }
      } else if (act === "run") {
        state.busyId = id;
        render();
        try {
          const rec = await api(`/api/timers/${encodeURIComponent(id)}/run`, { method: "POST", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast(rec && rec.status === "success" ? "已立即执行并确认" : "已触发执行，可在执行记录查看详情");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "执行失败");
        } finally {
          state.busyId = "";
          render();
        }
      } else if (act === "delete") {
        const t = state.timers.find((x) => x.id === id);
        if (typeof global.confirm === "function" && !global.confirm(`确认删除定时任务「${t ? t.name : ""}」？`)) return;
        try {
          await api(`/api/timers/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("定时任务已删除");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "删除失败");
        }
      } else if (act === "retry-run") {
        state.busyId = id;
        render();
        try {
          await api(`/api/timers/runs/${encodeURIComponent(id)}/retry`, { method: "POST", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("已重新执行该任务");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "重试失败");
        } finally {
          state.busyId = "";
          render();
        }
      } else if (act === "cancel-followup") {
        try {
          await api(`/api/timers/followups/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("已取消延时关闭任务");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "取消失败");
        }
      } else if (act === "cancel-checkpoint") {
        try {
          await api(`/api/timers/checkpoints/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("已取消延时工作流续跑");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "取消失败");
        }
      } else if (act === "cancel-legacy") {
        try {
          await api(`/api/schedules/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers ? headers() : {} });
          await load(true);
          if (showToast) showToast("已取消快捷定时");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "取消失败");
        }
      }
    });

    container.addEventListener("change", (ev) => {
      const f = ev.target.closest("[data-tc-filter]");
      if (!f) return;
      if (f.dataset.tcFilter === "device") state.filterDevice = f.value || "";
      else if (f.dataset.tcFilter === "log-status") state.logFilterStatus = f.value || "";
      render();
    });

    if (dialog) {
      dialog.addEventListener("click", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        if (ev.target.closest("[data-ed-close]")) { closeEditor(); return; }
        if (ev.target.closest("[data-ed-save]")) { saveEditor(); return; }

        const modeBtn = ev.target.closest("[data-ed-mode]");
        if (modeBtn) { ed.mode = modeBtn.dataset.edMode; renderEditor(); return; }

        const tplBtn = ev.target.closest("[data-ed-tpl]");
        if (tplBtn) {
          const tpl = (state.catalog.templates || []).find((x) => x.id === tplBtn.dataset.edTpl);
          if (tpl) {
            ed.name = tpl.name;
            ed.schedule_kind = tpl.schedule_kind || "daily";
            ed.time_of_day = tpl.time_of_day || "07:00";
            ed.workflow_nodes = deepClone(tpl.workflow_nodes || []);
            renderEditor();
          }
          return;
        }

        const kindBtn = ev.target.closest("[data-ed-kind]");
        if (kindBtn) { ed.schedule_kind = kindBtn.dataset.edKind; renderEditor(); return; }

        const cdBtn = ev.target.closest("[data-ed-cd]");
        if (cdBtn) { ed.countdown_minutes = Number(cdBtn.dataset.edCd); renderEditor(); return; }

        const wdBtn = ev.target.closest("[data-ed-wd]");
        if (wdBtn) {
          const day = Number(wdBtn.dataset.edWd);
          if (ed.weekdays.includes(day)) {
            if (ed.weekdays.length > 1) ed.weekdays = ed.weekdays.filter((d) => d !== day);
          } else ed.weekdays.push(day);
          renderEditor();
          return;
        }

        if (ev.target.closest("[data-ed-add-act]")) {
          if (ed.actions.length < 12) { ed.actions.push(makeDefaultAction()); renderEditor({ scrollToNewNode: true }); }
          return;
        }
        const delAct = ev.target.closest("[data-ed-del-act]");
        if (delAct) {
          if (ed.actions.length > 1) { ed.actions.splice(Number(delAct.dataset.edDelAct), 1); renderEditor(); }
          return;
        }
        const kindAct = ev.target.closest("[data-ed-act-kind]");
        if (kindAct) {
          const [idxStr, k] = kindAct.dataset.edActKind.split(":");
          const idx = Number(idxStr);
          if (k === "scene") {
            const sc = (state.catalog.scenes || [])[0];
            ed.actions[idx] = { kind: "scene", scene_id: sc ? sc.id : "", action_type: "execute_scene", device_id: "", property: null, value: null, delay_after_sec: 0 };
          } else ed.actions[idx] = makeDefaultAction();
          renderEditor();
          return;
        }
        const fuMinBtn = ev.target.closest("[data-ed-fu-min]");
        if (fuMinBtn) { ed.followup_minutes = Number(fuMinBtn.dataset.edFuMin); renderEditor(); return; }

        // Workflow node operations
        const wfAdd = ev.target.closest("[data-wf-add]");
        if (wfAdd) {
          if (ed.workflow_nodes.length < 24) {
            ed.workflow_nodes.push(makeDefaultWorkflowNode(wfAdd.dataset.wfAdd));
            renderEditor({ scrollToNewNode: true });
          }
          return;
        }
        const wfDel = ev.target.closest("[data-wf-del]");
        if (wfDel) {
          if (ed.workflow_nodes.length > 1) { ed.workflow_nodes.splice(Number(wfDel.dataset.wfDel), 1); renderEditor(); }
          return;
        }
        const wfMove = ev.target.closest("[data-wf-move]");
        if (wfMove) {
          const [iStr, dStr] = wfMove.dataset.wfMove.split(":");
          const i = Number(iStr);
          const t = i + Number(dStr);
          if (t >= 0 && t < ed.workflow_nodes.length) {
            const tmp = ed.workflow_nodes[i];
            ed.workflow_nodes[i] = ed.workflow_nodes[t];
            ed.workflow_nodes[t] = tmp;
            renderEditor();
          }
          return;
        }

        // Branch & Parallel sub-actions
        const brAdd = ev.target.closest("[data-br-add]");
        if (brAdd) {
          const [iStr, side] = brAdd.dataset.brAdd.split(":");
          const node = ed.workflow_nodes[Number(iStr)];
          if (node) {
            const key = side === "then" ? "then_nodes" : "else_nodes";
            node[key] = node[key] || [];
            node[key].push(makeDefaultWorkflowNode("device_action"));
            renderEditor();
          }
          return;
        }
        const brDel = ev.target.closest("[data-br-del]");
        if (brDel) {
          const [iStr, side, sStr] = brDel.dataset.brDel.split(":");
          const node = ed.workflow_nodes[Number(iStr)];
          const key = side === "then" ? "then_nodes" : "else_nodes";
          if (node && node[key]) { node[key].splice(Number(sStr), 1); renderEditor(); }
          return;
        }
        const parAdd = ev.target.closest("[data-par-add]");
        if (parAdd) {
          const node = ed.workflow_nodes[Number(parAdd.dataset.parAdd)];
          if (node && (node.actions || []).length < 4) {
            const used = new Set(node.actions.map((a) => a.device_id));
            const nextDev = (state.catalog.devices || []).find((d) => !used.has(d.device_id));
            node.actions.push({ type: "device_action", device_id: nextDev ? nextDev.device_id : "plug", action_type: "device_off", property: null, value: null });
            renderEditor();
          }
          return;
        }
        const parDel = ev.target.closest("[data-par-del]");
        if (parDel) {
          const [iStr, pStr] = parDel.dataset.parDel.split(":");
          const node = ed.workflow_nodes[Number(iStr)];
          if (node && node.actions && node.actions.length > 2) { node.actions.splice(Number(pStr), 1); renderEditor(); }
          return;
        }

        // Condition group ops
        const cgOp = ev.target.closest("[data-cg-op]");
        if (cgOp) {
          const [gp, op] = cgOp.dataset.cgOp.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g) { g.operator = op; renderEditor(); }
          return;
        }
        const cgAdd = ev.target.closest("[data-cg-add]");
        if (cgAdd) {
          const g = resolveCondGroup(ed, cgAdd.dataset.cgAdd);
          if (g && g.items.length < 10) { g.items.push(makeDefaultCondItem()); renderEditor(); }
          return;
        }
        const cgDel = ev.target.closest("[data-cg-del]");
        if (cgDel) {
          const [gp, idxStr] = cgDel.dataset.cgDel.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g && g.items.length > 1) { g.items.splice(Number(idxStr), 1); renderEditor(); }
          return;
        }

        // Shared action bool & stepper buttons
        const wfBool = ev.target.closest("[data-wf-bool]");
        if (wfBool) {
          const [path, vStr] = wfBool.dataset.wfBool.split(":");
          const target = resolveActionTarget(ed, path);
          if (target) { target.value = vStr === "1"; renderEditor(); }
          return;
        }
        const wfStep = ev.target.closest("[data-wf-step]");
        if (wfStep) {
          const [path, dStr] = wfStep.dataset.wfStep.split(":");
          const target = resolveActionTarget(ed, path);
          if (target) {
            const spec = getDeviceSpec(target.device_id);
            const pdef = spec ? (spec.properties || []).find((p) => p.key === target.property) : null;
            let nv = Number(target.value || 0) + Number(dStr);
            if (pdef && pdef.min != null) nv = Math.max(Number(pdef.min), nv);
            if (pdef && pdef.max != null) nv = Math.min(Number(pdef.max), nv);
            target.value = Math.round(nv * 10) / 10;
            renderEditor();
          }
          return;
        }
      });

      dialog.addEventListener("change", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        const t = ev.target;
        if (t.matches("[data-ed-followup-toggle]")) { ed.followup_enabled = Boolean(t.checked); renderEditor(); return; }
        if (t.matches("[data-ed-entry-cond-toggle]")) { ed.entry_cond_enabled = Boolean(t.checked); renderEditor(); return; }
        if (t.matches("[data-ed-field]")) {
          const f = t.dataset.edField;
          ed[f] = f === "max_retries" ? Number(t.value) : t.value;
          if (f !== "name") renderEditor();
          return;
        }
        if (t.matches("[data-ed-act-scene]")) { ed.actions[Number(t.dataset.edActScene)].scene_id = t.value; renderEditor(); return; }
        if (t.matches("[data-wf-scene]")) {
          const node = resolveActionTarget(ed, t.dataset.wfScene);
          if (node) { node.scene_id = t.value; renderEditor(); }
          return;
        }
        if (t.matches("[data-wf-dev]")) {
          const target = resolveActionTarget(ed, t.dataset.wfDev);
          if (target) {
            const fresh = makeDefaultAction(t.value);
            target.device_id = fresh.device_id;
            target.action_type = fresh.action_type;
            target.property = fresh.property;
            target.value = fresh.value;
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-wf-choice]")) {
          const target = resolveActionTarget(ed, t.dataset.wfChoice);
          if (target) {
            const spec = getDeviceSpec(target.device_id);
            const chosen = buildDeviceActionChoices(spec).find((c) => c.id === t.value);
            if (chosen) {
              target.action_type = chosen.action_type;
              target.property = chosen.property;
              target.value = chosen.propDef ? defaultValueForProp(chosen.propDef) : null;
            }
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-wf-val]")) {
          const target = resolveActionTarget(ed, t.dataset.wfVal);
          if (target) {
            const spec = getDeviceSpec(target.device_id);
            const pdef = spec ? (spec.properties || []).find((p) => p.key === target.property) : null;
            target.value = pdef && (pdef.type === "number" || pdef.type === "int") ? Number(t.value) : t.value;
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-wf-prop]")) {
          const [path, prop] = t.dataset.wfProp.split(":");
          const node = resolveActionTarget(ed, path);
          if (node) {
            node[prop] = (prop === "amount" || prop === "timeout_seconds") ? Number(t.value) : t.value;
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-ws-dev]")) {
          const node = ed.workflow_nodes[Number(t.dataset.wsDev)];
          if (node) {
            const c = makeDefaultCondItem(t.value);
            node.device_id = c.device_id;
            node.property = c.property;
            node.value = c.value;
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-ws-prop]")) {
          const node = ed.workflow_nodes[Number(t.dataset.wsProp)];
          if (node) {
            node.property = t.value;
            const spec = getCondDeviceSpec(node.device_id);
            const pdef = spec ? (spec.properties || []).find((p) => p.key === t.value) : null;
            node.value = defaultValueForProp(pdef);
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-ws-val]")) {
          const node = ed.workflow_nodes[Number(t.dataset.wsVal)];
          if (node) {
            node.value = t.value === "true" ? true : (t.value === "false" ? false : t.value);
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-cg-dev]")) {
          const [gp, idxStr] = t.dataset.cgDev.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g) { g.items[Number(idxStr)] = makeDefaultCondItem(t.value); renderEditor(); }
          return;
        }
        if (t.matches("[data-cg-prop]")) {
          const [gp, idxStr] = t.dataset.cgProp.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g) {
            const it = g.items[Number(idxStr)];
            it.property = t.value;
            const spec = getCondDeviceSpec(it.device_id);
            const pdef = spec ? (spec.properties || []).find((p) => p.key === t.value) : null;
            it.value = defaultValueForProp(pdef);
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-cg-leafop]")) {
          const [gp, idxStr] = t.dataset.cgLeafop.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g) { g.items[Number(idxStr)].operator = t.value; renderEditor(); }
          return;
        }
        if (t.matches("[data-cg-val]")) {
          const [gp, idxStr] = t.dataset.cgVal.split(":");
          const g = resolveCondGroup(ed, gp);
          if (g) {
            const it = g.items[Number(idxStr)];
            if (t.value === "true") it.value = true;
            else if (t.value === "false") it.value = false;
            else if (t.type === "number") it.value = Number(t.value);
            else it.value = t.value;
            renderEditor();
          }
          return;
        }
        if (t.matches("[data-cg-unk]")) {
          const g = resolveCondGroup(ed, t.dataset.cgUnk);
          if (g) { g.unknown_policy = t.value; renderEditor(); }
          return;
        }
      });

      dialog.addEventListener("input", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        const t = ev.target;
        if (t.matches("[data-ed-field='name']")) ed.name = t.value;
      });
    }

    return {
      load,
      openCreate: (preferredDeviceId) => openEditor(null, preferredDeviceId, false),
      openWorkflow: () => openEditor(null, null, true),
    };
  }

  global.createTimerCenterPanel = createTimerCenterPanel;
})(typeof window !== "undefined" ? window : globalThis);
