/* ==========================================================================
   Smart Home Timer Center V2.0 (H5) — TIMER-3, TIMER-4, TIMER-5
   Reuses /api/timers/* + /api/schedules (legacy compatibility)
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

  const WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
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
    running: { label: "执行中", cls: "is-brand" },
    pending: { label: "待执行", cls: "is-brand" },
  };

  const SOURCE_LABELS = {
    timer: "定时触发",
    manual_run: "手动执行",
    retry: "失败重试",
    followup: "延时关闭",
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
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

  function createTimerCenterPanel(opts) {
    const { container, dialog, api, headers, showToast } = opts || {};
    if (!container) return null;

    const state = {
      tab: "all", // all | pending | logs
      catalog: { devices: [], scenes: [] },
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
      legacySchedules: [],
      runs: [],
      filterDevice: "",
      logFilterStatus: "",
      logFilterTimerId: "",
      loading: false,
      busyId: "",
      editor: null,
    };

    function getDeviceSpec(deviceId) {
      return (state.catalog.devices || []).find((d) => d.device_id === deviceId) || null;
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
        choices.push({
          id: "__on__",
          label: "开启设备",
          action_type: "device_on",
          property: null,
          propDef: null,
          supports_delay_off: true,
        });
        choices.push({
          id: "__off__",
          label: "关闭设备",
          action_type: "device_off",
          property: null,
          propDef: null,
          supports_delay_off: false,
        });
      }
      for (const p of props) {
        if (p.key === "power" || p.key === "on") continue;
        const actType = p.key === "mode" ? "device_set_mode" : "device_set_value";
        choices.push({
          id: `prop:${p.key}`,
          label: `设置${p.label}`,
          action_type: actType,
          property: p.key,
          propDef: p,
          supports_delay_off: Boolean(p.supports_delay_off),
        });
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
        if (propDef.min != null && propDef.max != null) {
          if (propDef.key === "temperature") return 26;
          return Math.round((Number(propDef.min) + Number(propDef.max)) / 2);
        }
        return propDef.min != null ? Number(propDef.min) : 0;
      }
      return "";
    }

    function describeAction(act) {
      if (!act) return "";
      if (act.kind === "scene" || act.action_type === "execute_scene") {
        const sc = getSceneSpec(act.scene_id);
        return `执行场景 · ${sc ? sc.name : act.scene_id || "未知场景"}`;
      }
      const spec = getDeviceSpec(act.device_id);
      const devName = spec ? spec.name : act.device_id || "设备";
      if (act.action_type === "device_on") return `${devName} · 开启`;
      if (act.action_type === "device_off") return `${devName} · 关闭`;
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
      return `${devName} · ${propLabel}${valStr ? ` ${valStr}` : ""}`;
    }

    function describeSchedule(timer) {
      const kind = timer.schedule_kind || "once";
      if (kind === "daily") return `每天 ${timer.time_of_day || ""}`;
      if (kind === "workdays") return `工作日 ${timer.time_of_day || ""}`;
      if (kind === "weekends") return `周末 ${timer.time_of_day || ""}`;
      if (kind === "weekly") {
        const days = (timer.weekdays || []).map((d) => WEEKDAY_SHORT[d] || "").join("");
        return `每周${days} ${timer.time_of_day || ""}`;
      }
      if (kind === "countdown") return `倒计时 · ${formatDateTime(timer.next_run_at || timer.run_at)}`;
      return `单次 · ${formatDateTime(timer.next_run_at || timer.run_at)}`;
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
        return {
          kind: "device",
          device_id: primaryAct.device_id,
          action_type: "device_off",
          property: null,
          value: null,
        };
      }
      if (primaryAct.action_type === "device_set_value" && primaryAct.property) {
        const spec = getDeviceSpec(primaryAct.device_id);
        const propDef = spec ? (spec.properties || []).find((p) => p.key === primaryAct.property) : null;
        if (propDef && propDef.type === "bool" && primaryAct.value === true) {
          return {
            kind: "device",
            device_id: primaryAct.device_id,
            action_type: "device_set_value",
            property: primaryAct.property,
            value: false,
          };
        }
      }
      return {
        kind: "device",
        device_id: primaryAct.device_id,
        action_type: "device_off",
        property: null,
        value: null,
      };
    }

    /* ---------------- Data Loading ---------------- */
    async function load(silent = false) {
      if (!silent) state.loading = true;
      try {
        const reqOpts = { headers: headers ? headers() : {} };
        const [catalog, summary, timers, followups, runs, legacy] = await Promise.all([
          state.catalog.devices.length
            ? Promise.resolve(state.catalog)
            : api("/api/timers/catalog", reqOpts).catch(() => ({ devices: [], scenes: [] })),
          api("/api/timers/summary", reqOpts).catch(() => state.summary),
          api("/api/timers", reqOpts).catch(() => []),
          api("/api/timers/followups?status=pending", reqOpts).catch(() => []),
          api("/api/timers/runs?limit=60", reqOpts).catch(() => []),
          api("/api/schedules", reqOpts).catch(() => []),
        ]);
        state.catalog = catalog || { devices: [], scenes: [] };
        state.summary = summary || state.summary;
        state.timers = Array.isArray(timers) ? timers : [];
        state.followups = Array.isArray(followups) ? followups : [];
        state.runs = Array.isArray(runs) ? runs : [];
        state.legacySchedules = Array.isArray(legacy)
          ? legacy.filter((s) => s && s.status === "pending")
          : [];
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
          const hit = (t.actions || []).some(
            (a) => a.device_id === state.filterDevice || a.scene_id === state.filterDevice
          );
          if (!hit) return false;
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

      if (state.followups.length > 0) {
        html += `
          <div class="tc-section-card">
            <div class="tc-section-head">
              <span>待执行延时关闭 (${state.followups.length})</span>
              <span class="tc-badge is-brand">服务端持久化</span>
            </div>
            ${state.followups
              .map((fu) => {
                const desc = describeAction(fu.action);
                return `
                  <div class="tc-mini-row">
                    <div class="tc-mini-info">
                      <strong>${esc(desc)}</strong>
                      <small>预计 ${esc(formatDateTime(fu.scheduled_at))} 执行</small>
                    </div>
                    <button type="button" class="tc-btn-ghost is-danger" data-tc-act="cancel-followup" data-id="${esc(fu.id)}">取消</button>
                  </div>
                `;
              })
              .join("")}
          </div>
        `;
      }

      if (visibleTimers.length === 0) {
        const emptyTitle = state.timers.length === 0 ? "还没有定时任务" : "当前筛选下暂无任务";
        const emptyDesc =
          state.timers.length === 0
            ? "支持空调、电视、净水机、热水器、插座、浴霸等设备控制与智能场景定时执行"
            : "可以切换筛选条件或新建一条定时任务";
        html += `
          <div class="tc-empty">
            <div class="tc-empty-icon" aria-hidden="true">⏱</div>
            <h4>${esc(emptyTitle)}</h4>
            <p>${esc(emptyDesc)}</p>
            <button type="button" class="tc-primary-btn" data-tc-act="open-create">创建第一个任务</button>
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
      const actLines = (t.actions || []).map(describeAction);
      const summaryText = actLines.join(" → ") +
        (t.followup && t.followup.delay_minutes ? `（${t.followup.delay_minutes}分钟后自动关闭）` : "");
      const nextText = t.enabled && t.next_run_at ? `下次 ${formatDateTime(t.next_run_at)}` : "已暂停";
      const busy = state.busyId === t.id;
      const isScene = (t.actions || []).some((a) => a.kind === "scene");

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
            ${isScene ? '<span class="tc-badge">智能场景</span>' : ""}
            ${(t.actions || []).length > 1 ? `<span class="tc-badge">${t.actions.length}个动作</span>` : ""}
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
      const filterTimer = state.logFilterTimerId
        ? state.timers.find((t) => t.id === state.logFilterTimerId)
        : null;

      let html = `
        <div class="tc-filters">
          <select class="tc-select-compact" data-tc-filter="log-status" aria-label="按执行状态筛选">
            <option value="">全部状态</option>
            <option value="success"${state.logFilterStatus === "success" ? " selected" : ""}>成功</option>
            <option value="partial_success"${state.logFilterStatus === "partial_success" ? " selected" : ""}>部分成功</option>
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
            <p>定时任务触发、手动执行或延时关闭后，这里会记录完整的设备回执与结果</p>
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
              ${r.planned_at ? `<div class="tc-field-hint">计划时间：${esc(formatDateTime(r.planned_at))}</div>` : ""}
              ${
                results.length > 0
                  ? `<div class="tc-log-steps">${results
                      .map(
                        (step) => `
                      <div class="tc-log-step">
                        <div>
                          <span>${esc(describeAction(step.action || step))}</span>
                          ${step.error ? `<div class="tc-log-step-err">${esc(step.error)}</div>` : ""}
                        </div>
                        <span class="tc-badge ${step.ok ? "is-success" : "is-error"}">${step.ok ? "正常" : "失败"}</span>
                      </div>
                    `
                      )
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

    /* ---------------- Editor Dialog (TIMER-4) ---------------- */
    function makeDefaultAction(preferredDeviceId) {
      const devices = state.catalog.devices || [];
      const spec =
        (preferredDeviceId && getDeviceSpec(preferredDeviceId)) ||
        devices[0] ||
        null;
      if (!spec) {
        const sc = (state.catalog.scenes || [])[0];
        return {
          kind: "scene",
          scene_id: sc ? sc.id : "",
          action_type: "execute_scene",
          device_id: "",
          property: null,
          value: null,
          delay_after_sec: 0,
        };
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

    function openEditor(existingTimer = null, preferredDeviceId = null) {
      if (!dialog) return;
      const dt = todayDateStr(30);
      if (existingTimer) {
        const runDt = existingTimer.run_at ? new Date(existingTimer.run_at) : null;
        const onceDate =
          runDt && !Number.isNaN(runDt.getTime())
            ? `${runDt.getFullYear()}-${pad2(runDt.getMonth() + 1)}-${pad2(runDt.getDate())}`
            : dt.date;
        const onceTime =
          runDt && !Number.isNaN(runDt.getTime())
            ? `${pad2(runDt.getHours())}:${pad2(runDt.getMinutes())}`
            : dt.time;
        state.editor = {
          id: existingTimer.id,
          name: existingTimer.name || "",
          enabled: existingTimer.enabled !== false,
          schedule_kind: existingTimer.schedule_kind || "once",
          countdown_minutes: 30,
          once_date: onceDate,
          once_time: onceTime,
          time_of_day: existingTimer.time_of_day || "07:00",
          weekdays: Array.isArray(existingTimer.weekdays) && existingTimer.weekdays.length
            ? [...existingTimer.weekdays]
            : [0, 1, 2, 3, 4],
          actions: (existingTimer.actions || []).map((a) => ({
            kind: a.kind || (a.scene_id ? "scene" : "device"),
            device_id: a.device_id || "",
            action_type: a.action_type || "device_off",
            property: a.property || null,
            value: a.value !== undefined ? a.value : null,
            scene_id: a.scene_id || "",
            delay_after_sec: Number(a.delay_after_sec || 0),
          })),
          followup_enabled: Boolean(existingTimer.followup),
          followup_minutes: existingTimer.followup ? Number(existingTimer.followup.delay_minutes || 30) : 30,
          misfire_policy: existingTimer.misfire_policy || "skip",
          max_retries: Number(existingTimer.max_retries ?? 1),
          saving: false,
        };
      } else {
        state.editor = {
          id: null,
          name: "",
          enabled: true,
          schedule_kind: "countdown",
          countdown_minutes: 30,
          once_date: dt.date,
          once_time: dt.time,
          time_of_day: "07:00",
          weekdays: [0, 1, 2, 3, 4],
          actions: [makeDefaultAction(preferredDeviceId)],
          followup_enabled: false,
          followup_minutes: 30,
          misfire_policy: "skip",
          max_retries: 1,
          saving: false,
        };
      }
      renderEditor();
      if (typeof dialog.showModal === "function" && !dialog.open) {
        dialog.showModal();
      } else if (typeof dialog.setAttribute === "function") {
        dialog.setAttribute("open", "open");
      }
    }

    function closeEditor() {
      if (!dialog) return;
      if (typeof dialog.close === "function" && dialog.open) {
        dialog.close();
      } else if (typeof dialog.removeAttribute === "function") {
        dialog.removeAttribute("open");
      }
      state.editor = null;
    }

    function editorAutoName(ed) {
      const prefix =
        ed.schedule_kind === "countdown"
          ? `${ed.countdown_minutes}分钟后`
          : ed.schedule_kind === "once"
          ? `${ed.once_time}`
          : `${SCHEDULE_KIND_LABELS[ed.schedule_kind]} ${ed.time_of_day}`;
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
        const ds = ed.weekdays.map((d) => WEEKDAY_SHORT[d]).join("、") || "未选日期";
        when = `每周${ds} ${ed.time_of_day}`;
      } else {
        when = `${SCHEDULE_KIND_LABELS[ed.schedule_kind]} ${ed.time_of_day}`;
      }
      const acts = ed.actions.map(describeAction).join(" → ");
      const fu = ed.followup_enabled ? ` → ${ed.followup_minutes}分钟后自动关闭` : "";
      return `${when} 执行：${acts}${fu}`;
    }

    function buildRoomGroupedDeviceOptions(selectedId) {
      const groups = new Map();
      for (const d of state.catalog.devices || []) {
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

    function renderEditor() {
      const ed = state.editor;
      if (!dialog || !ed) return;

      const kindPills = ["countdown", "once", "daily", "workdays", "weekends", "weekly"]
        .map(
          (k) =>
            `<button type="button" class="tc-pill-btn${ed.schedule_kind === k ? " is-active" : ""}" data-ed-kind="${k}">${SCHEDULE_KIND_LABELS[k]}</button>`
        )
        .join("");

      let timeBlock = "";
      if (ed.schedule_kind === "countdown") {
        const eta = new Date(Date.now() + Number(ed.countdown_minutes || 30) * 60000);
        timeBlock = `
          <div class="tc-field-label">
            <span>选择倒计时</span>
            <span class="tc-field-hint">预计 ${pad2(eta.getHours())}:${pad2(eta.getMinutes())} 执行</span>
          </div>
          <div class="tc-pill-grid is-4">
            ${QUICK_COUNTDOWNS.map(
              (q) =>
                `<button type="button" class="tc-pill-btn${Number(ed.countdown_minutes) === q.minutes ? " is-active" : ""}" data-ed-cd="${q.minutes}">${q.label}</button>`
            ).join("")}
          </div>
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
            <div class="tc-pill-grid is-7">
              ${WEEKDAY_SHORT.map(
                (lbl, idx) =>
                  `<button type="button" class="tc-pill-btn${ed.weekdays.includes(idx) ? " is-active" : ""}" data-ed-wd="${idx}">${lbl}</button>`
              ).join("")}
            </div>
          `;
        }
      }

      const actionsHtml = ed.actions
        .map((act, idx) => {
          const isScene = act.kind === "scene";
          const spec = !isScene ? getDeviceSpec(act.device_id) : null;
          const choices = spec ? buildDeviceActionChoices(spec) : [];
          const currentChoiceId =
            act.action_type === "device_on"
              ? "__on__"
              : act.action_type === "device_off"
              ? "__off__"
              : `prop:${act.property || ""}`;
          const matchedChoice = choices.find((c) => c.id === currentChoiceId) || choices[0] || null;
          const propDef = matchedChoice ? matchedChoice.propDef : null;

          let valueControl = "";
          if (!isScene && propDef) {
            if (propDef.type === "bool") {
              valueControl = `
                <div class="tc-row-2">
                  <button type="button" class="tc-pill-btn${act.value === true ? " is-active" : ""}" data-ed-act-bool="${idx}:1">开启</button>
                  <button type="button" class="tc-pill-btn${act.value === false ? " is-active" : ""}" data-ed-act-bool="${idx}:0">关闭</button>
                </div>
              `;
            } else if (propDef.type === "enum" && Array.isArray(propDef.options)) {
              valueControl = `
                <select class="tc-select" data-ed-act-val="${idx}">
                  ${propDef.options
                    .map(
                      (o) =>
                        `<option value="${esc(o.value)}"${String(o.value) === String(act.value) ? " selected" : ""}>${esc(o.label)}</option>`
                    )
                    .join("")}
                </select>
              `;
            } else if (propDef.type === "number" || propDef.type === "int" || propDef.type === "float") {
              const step = Number(propDef.step || 1);
              valueControl = `
                <div class="tc-stepper">
                  <button type="button" class="tc-stepper-btn" data-ed-step="${idx}:-${step}">−</button>
                  <span class="tc-stepper-val">${esc(act.value)}${esc(propDef.unit || "")}</span>
                  <button type="button" class="tc-stepper-btn" data-ed-step="${idx}:${step}">+</button>
                </div>
              `;
            } else {
              valueControl = `<input type="text" class="tc-input" data-ed-act-val="${idx}" value="${esc(act.value || "")}" placeholder="请输入参数值">`;
            }
          }

          return `
            <div class="tc-action-box">
              <div class="tc-action-box-head">
                <span class="tc-action-box-title">动作 ${idx + 1}</span>
                <div class="tc-action-box-tools">
                  ${idx > 0 ? `<button type="button" class="tc-mini-btn" data-ed-move="${idx}:-1" aria-label="上移">↑</button>` : ""}
                  ${idx < ed.actions.length - 1 ? `<button type="button" class="tc-mini-btn" data-ed-move="${idx}:1" aria-label="下移">↓</button>` : ""}
                  ${ed.actions.length > 1 ? `<button type="button" class="tc-mini-btn" data-ed-del-act="${idx}">删除</button>` : ""}
                </div>
              </div>

              <div class="tc-row-2">
                <button type="button" class="tc-pill-btn${!isScene ? " is-active" : ""}" data-ed-act-kind="${idx}:device">控制设备</button>
                <button type="button" class="tc-pill-btn${isScene ? " is-active" : ""}" data-ed-act-kind="${idx}:scene">执行场景</button>
              </div>

              ${
                isScene
                  ? `<select class="tc-select" data-ed-act-scene="${idx}">
                      ${(state.catalog.scenes || [])
                        .map((sc) => `<option value="${esc(sc.id)}"${sc.id === act.scene_id ? " selected" : ""}>${esc(sc.name)}</option>`)
                        .join("")}
                    </select>`
                  : `<select class="tc-select" data-ed-act-dev="${idx}">
                      ${buildRoomGroupedDeviceOptions(act.device_id)}
                    </select>
                    <select class="tc-select" data-ed-act-choice="${idx}">
                      ${choices
                        .map(
                          (c) =>
                            `<option value="${esc(c.id)}"${matchedChoice && c.id === matchedChoice.id ? " selected" : ""}>${esc(c.label)}</option>`
                        )
                        .join("")}
                    </select>
                    ${valueControl}`
              }
            </div>
          `;
        })
        .join("");

      const primaryAct = ed.actions[0];
      const canFollowup =
        primaryAct &&
        primaryAct.kind === "device" &&
        (primaryAct.action_type === "device_on" ||
          (primaryAct.action_type === "device_set_value" && primaryAct.value === true));

      dialog.innerHTML = `
        <div class="tc-dialog-shell">
          <div class="tc-dialog-head">
            <h3>${ed.id ? "编辑定时任务" : "新建定时任务"}</h3>
            <button type="button" class="tc-dialog-close" data-ed-close aria-label="关闭">×</button>
          </div>
          <div class="tc-dialog-body">
            <div class="tc-field-group">
              <div class="tc-field-label"><span>触发周期</span></div>
              <div class="tc-pill-grid">${kindPills}</div>
            </div>

            <div class="tc-field-group">${timeBlock}</div>

            <div class="tc-field-group">
              <div class="tc-field-label">
                <span>执行动作</span>
                <button type="button" class="tc-mini-btn" data-ed-add-act>+ 添加动作</button>
              </div>
              ${actionsHtml}
            </div>

            ${
              canFollowup
                ? `<div class="tc-field-group">
                    <div class="tc-checkbox-row">
                      <label for="tcFollowupToggle">
                        <strong>执行后自动延时关闭</strong>
                        <small>服务端持久化计时，重启自动恢复</small>
                      </label>
                      <input type="checkbox" id="tcFollowupToggle" data-ed-followup-toggle${ed.followup_enabled ? " checked" : ""} style="width:20px;height:20px;accent-color:var(--ds-brand-fill,#0066cc)">
                    </div>
                    ${
                      ed.followup_enabled
                        ? `<div class="tc-pill-grid">
                            ${FOLLOWUP_DELAYS.map(
                              (m) =>
                                `<button type="button" class="tc-pill-btn${Number(ed.followup_minutes) === m ? " is-active" : ""}" data-ed-fu-min="${m}">${m >= 60 ? `${m / 60}小时后关` : `${m}分钟后关`}</button>`
                            ).join("")}
                          </div>`
                        : ""
                    }
                  </div>`
                : ""
            }

            <div class="tc-field-group">
              <div class="tc-field-label">
                <span>任务名称</span>
                <span class="tc-field-hint">留空自动生成</span>
              </div>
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
    }

    async function saveEditor() {
      const ed = state.editor;
      if (!ed || ed.saving) return;

      const actionsPayload = ed.actions.map((a) => {
        if (a.kind === "scene") {
          return {
            kind: "scene",
            scene_id: a.scene_id,
            action_type: "execute_scene",
            delay_after_sec: Number(a.delay_after_sec || 0),
          };
        }
        const item = {
          kind: "device",
          device_id: a.device_id,
          action_type: a.action_type,
          delay_after_sec: Number(a.delay_after_sec || 0),
        };
        if (a.action_type !== "device_on" && a.action_type !== "device_off") {
          item.property = a.property;
          item.value = a.value;
        }
        return item;
      });

      const payload = {
        name: (ed.name || "").trim() || editorAutoName(ed),
        enabled: ed.enabled !== false,
        schedule_kind: ed.schedule_kind,
        actions: actionsPayload,
        misfire_policy: ed.misfire_policy || "skip",
        max_retries: Number(ed.max_retries ?? 1),
      };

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

      if (ed.followup_enabled && actionsPayload[0] && actionsPayload[0].kind === "device") {
        const offAct = buildFollowupOffAction(actionsPayload[0]);
        if (offAct) {
          payload.followup = {
            delay_minutes: Number(ed.followup_minutes || 30),
            action: offAct,
          };
        }
      }

      ed.saving = true;
      renderEditor();
      try {
        const method = ed.id ? "PUT" : "POST";
        const url = ed.id ? `/api/timers/${encodeURIComponent(ed.id)}` : "/api/timers";
        await api(url, {
          method,
          headers: headers ? headers() : {},
          body: JSON.stringify(payload),
        });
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

      if (act === "open-create") {
        openEditor(null);
      } else if (act === "refresh") {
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
          await api(`/api/timers/${encodeURIComponent(id)}/toggle`, {
            method: "POST",
            headers: headers ? headers() : {},
            body: JSON.stringify({ enabled: !t.enabled }),
          });
          await load(true);
          if (showToast) showToast(!t.enabled ? "已启用定时任务" : "已暂停定时任务");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "切换状态失败");
        }
      } else if (act === "duplicate") {
        try {
          await api(`/api/timers/${encodeURIComponent(id)}/duplicate`, {
            method: "POST",
            headers: headers ? headers() : {},
          });
          await load(true);
          if (showToast) showToast("已复制任务（默认暂停状态）");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "复制失败");
        }
      } else if (act === "run") {
        state.busyId = id;
        render();
        try {
          const rec = await api(`/api/timers/${encodeURIComponent(id)}/run`, {
            method: "POST",
            headers: headers ? headers() : {},
          });
          await load(true);
          if (showToast) {
            showToast(rec && rec.status === "success" ? "已立即执行并确认" : "已触发执行，可在执行记录查看结果");
          }
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "执行失败");
        } finally {
          state.busyId = "";
          render();
        }
      } else if (act === "delete") {
        const t = state.timers.find((x) => x.id === id);
        if (typeof global.confirm === "function" && !global.confirm(`确认删除定时任务「${t ? t.name : ""}」？`)) {
          return;
        }
        try {
          await api(`/api/timers/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers ? headers() : {},
          });
          await load(true);
          if (showToast) showToast("定时任务已删除");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "删除失败");
        }
      } else if (act === "retry-run") {
        state.busyId = id;
        render();
        try {
          await api(`/api/timers/runs/${encodeURIComponent(id)}/retry`, {
            method: "POST",
            headers: headers ? headers() : {},
          });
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
          await api(`/api/timers/followups/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers ? headers() : {},
          });
          await load(true);
          if (showToast) showToast("已取消延时关闭任务");
        } catch (err) {
          if (showToast) showToast(err && err.message ? err.message : "取消失败");
        }
      } else if (act === "cancel-legacy") {
        try {
          await api(`/api/schedules/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers ? headers() : {},
          });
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
      if (f.dataset.tcFilter === "device") {
        state.filterDevice = f.value || "";
      } else if (f.dataset.tcFilter === "log-status") {
        state.logFilterStatus = f.value || "";
      }
      render();
    });

    if (dialog) {
      dialog.addEventListener("click", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        if (ev.target.closest("[data-ed-close]")) {
          closeEditor();
          return;
        }
        if (ev.target.closest("[data-ed-save]")) {
          saveEditor();
          return;
        }
        const kindBtn = ev.target.closest("[data-ed-kind]");
        if (kindBtn) {
          ed.schedule_kind = kindBtn.dataset.edKind;
          renderEditor();
          return;
        }
        const cdBtn = ev.target.closest("[data-ed-cd]");
        if (cdBtn) {
          ed.countdown_minutes = Number(cdBtn.dataset.edCd);
          renderEditor();
          return;
        }
        const wdBtn = ev.target.closest("[data-ed-wd]");
        if (wdBtn) {
          const day = Number(wdBtn.dataset.edWd);
          if (ed.weekdays.includes(day)) {
            if (ed.weekdays.length > 1) ed.weekdays = ed.weekdays.filter((d) => d !== day);
          } else {
            ed.weekdays.push(day);
          }
          renderEditor();
          return;
        }
        if (ev.target.closest("[data-ed-add-act]")) {
          if (ed.actions.length < 12) {
            ed.actions.push(makeDefaultAction());
            renderEditor();
          }
          return;
        }
        const delBtn = ev.target.closest("[data-ed-del-act]");
        if (delBtn) {
          const idx = Number(delBtn.dataset.edDelAct);
          if (ed.actions.length > 1) {
            ed.actions.splice(idx, 1);
            renderEditor();
          }
          return;
        }
        const moveBtn = ev.target.closest("[data-ed-move]");
        if (moveBtn) {
          const [idxStr, dirStr] = moveBtn.dataset.edMove.split(":");
          const idx = Number(idxStr);
          const target = idx + Number(dirStr);
          if (target >= 0 && target < ed.actions.length) {
            const tmp = ed.actions[idx];
            ed.actions[idx] = ed.actions[target];
            ed.actions[target] = tmp;
            renderEditor();
          }
          return;
        }
        const kindActBtn = ev.target.closest("[data-ed-act-kind]");
        if (kindActBtn) {
          const [idxStr, k] = kindActBtn.dataset.edActKind.split(":");
          const idx = Number(idxStr);
          if (k === "scene") {
            const sc = (state.catalog.scenes || [])[0];
            ed.actions[idx] = {
              kind: "scene",
              scene_id: sc ? sc.id : "",
              action_type: "execute_scene",
              device_id: "",
              property: null,
              value: null,
              delay_after_sec: 0,
            };
          } else {
            ed.actions[idx] = makeDefaultAction();
          }
          renderEditor();
          return;
        }
        const boolBtn = ev.target.closest("[data-ed-act-bool]");
        if (boolBtn) {
          const [idxStr, valStr] = boolBtn.dataset.edActBool.split(":");
          ed.actions[Number(idxStr)].value = valStr === "1";
          renderEditor();
          return;
        }
        const stepBtn = ev.target.closest("[data-ed-step]");
        if (stepBtn) {
          const [idxStr, deltaStr] = stepBtn.dataset.edStep.split(":");
          const idx = Number(idxStr);
          const act = ed.actions[idx];
          const spec = getDeviceSpec(act.device_id);
          const propDef = spec ? (spec.properties || []).find((p) => p.key === act.property) : null;
          let nextVal = Number(act.value || 0) + Number(deltaStr);
          if (propDef && propDef.min != null) nextVal = Math.max(Number(propDef.min), nextVal);
          if (propDef && propDef.max != null) nextVal = Math.min(Number(propDef.max), nextVal);
          nextVal = Math.round(nextVal * 10) / 10;
          act.value = nextVal;
          renderEditor();
          return;
        }
        const fuMinBtn = ev.target.closest("[data-ed-fu-min]");
        if (fuMinBtn) {
          ed.followup_minutes = Number(fuMinBtn.dataset.edFuMin);
          renderEditor();
          return;
        }
      });

      dialog.addEventListener("change", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        const t = ev.target;
        if (t.matches("[data-ed-followup-toggle]")) {
          ed.followup_enabled = Boolean(t.checked);
          renderEditor();
          return;
        }
        if (t.matches("[data-ed-field]")) {
          const field = t.dataset.edField;
          ed[field] = field === "max_retries" ? Number(t.value) : t.value;
          if (field !== "name") renderEditor();
          else {
            const pv = dialog.querySelector(".tc-preview-box");
            if (pv) pv.textContent = editorPreviewText(ed);
          }
          return;
        }
        if (t.matches("[data-ed-act-scene]")) {
          const idx = Number(t.dataset.edActScene);
          ed.actions[idx].scene_id = t.value;
          renderEditor();
          return;
        }
        if (t.matches("[data-ed-act-dev]")) {
          const idx = Number(t.dataset.edActDev);
          ed.actions[idx] = makeDefaultAction(t.value);
          renderEditor();
          return;
        }
        if (t.matches("[data-ed-act-choice]")) {
          const idx = Number(t.dataset.edActChoice);
          const act = ed.actions[idx];
          const spec = getDeviceSpec(act.device_id);
          const choices = buildDeviceActionChoices(spec);
          const chosen = choices.find((c) => c.id === t.value);
          if (chosen) {
            act.action_type = chosen.action_type;
            act.property = chosen.property;
            act.value = chosen.propDef ? defaultValueForProp(chosen.propDef) : null;
          }
          renderEditor();
          return;
        }
        if (t.matches("[data-ed-act-val]")) {
          const idx = Number(t.dataset.edActVal);
          const act = ed.actions[idx];
          const spec = getDeviceSpec(act.device_id);
          const propDef = spec ? (spec.properties || []).find((p) => p.key === act.property) : null;
          if (propDef && (propDef.type === "number" || propDef.type === "int")) {
            act.value = Number(t.value);
          } else {
            act.value = t.value;
          }
          renderEditor();
          return;
        }
      });

      dialog.addEventListener("input", (ev) => {
        const ed = state.editor;
        if (!ed) return;
        const t = ev.target;
        if (t.matches("[data-ed-field='name']")) {
          ed.name = t.value;
        }
      });
    }

    return {
      load,
      openCreate: (preferredDeviceId) => openEditor(null, preferredDeviceId),
    };
  }

  global.createTimerCenterPanel = createTimerCenterPanel;
})(typeof window !== "undefined" ? window : globalThis);
