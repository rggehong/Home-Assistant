// Smart Home Custom Automation Engine V1.0 — Visual IF/THEN/ELSE Editor & Monitor
// Works seamlessly on both H5 mobile and Desktop, reusing unified Design Tokens.

function createAutomationsPanel({ container, mobile, api, headers, showToast }) {
  if (!container) return { load: async () => {}, render: () => {} };

  let mode = "list"; // 'list' | 'editor' | 'logs'
  let rules = [];
  let capabilities = { devices: [], scenes: [], operators: [] };
  let summary = { total_rules: 0, enabled_rules: 0, pending_tasks: [], ownership: [] };
  let logs = [];
  let logFilter = { automation_id: "", status: "" };
  let draft = null;
  let editingId = null;
  let busy = false;

  const esc = (v) =>
    String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function fmtTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      const p = (n) => String(n).padStart(2, "0");
      return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    } catch {
      return String(iso);
    }
  }

  function fmtRemaining(iso) {
    if (!iso) return "";
    const sec = Math.max(0, Math.ceil((Date.parse(iso) - Date.now()) / 1000));
    if (!Number.isFinite(sec)) return "";
    return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  }

  function deviceName(did) {
    const found = (capabilities.devices || []).find((d) => d.device_id === did);
    return found ? found.name : (did === "clock" ? "定时时钟" : did || "设备");
  }

  function deviceObj(did) {
    return (capabilities.devices || []).find((d) => d.device_id === did) || null;
  }

  function propOptionsFor(did) {
    const d = deviceObj(did);
    return d && Array.isArray(d.properties) ? d.properties : [];
  }

  function parseInputVal(raw, propDef, op) {
    if (op === "IN" || op === "NOT_IN" || op === "BETWEEN") {
      return String(raw)
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
        .map((s) => {
          if (s === "true") return true;
          if (s === "false") return false;
          const n = Number(s);
          return Number.isFinite(n) && s !== "" ? n : s;
        });
    }
    if (propDef?.type === "bool") return raw === "true" || raw === true;
    if (propDef?.type === "number" || propDef?.type === "enum") {
      const n = Number(raw);
      return Number.isFinite(n) && String(raw).trim() !== "" ? n : raw;
    }
    return raw;
  }

  function formatValForInput(val) {
    if (Array.isArray(val)) return val.join(",");
    if (val === undefined || val === null) return "";
    return String(val);
  }

  function makeEmptyDraft() {
    const firstDev = capabilities.devices?.[0]?.device_id || "aupu";
    const firstProp = propOptionsFor(firstDev)[0]?.key || "mode";
    return {
      name: "",
      description: "",
      enabled: true,
      trigger_type: "device_state",
      triggers: [{ type: "device_state", device_id: firstDev, property: firstProp, operator: "EQ", value: 1, on_enter_only: true }],
      conditionLogic: "AND",
      useTimeRange: false,
      startTime: "21:00",
      endTime: "06:00",
      extraConditions: [],
      actions: [
        { type: "device_set_value", device_id: "water-heater", property: "preheat", value: true, skip_if_already_active: true, claim_ownership: true },
      ],
      delayEnabled: false,
      delaySeconds: 300,
      delayDeviceId: "water-heater",
      delayProperty: "preheat",
      delayValue: false,
      exitEnabled: false,
      exitDeviceId: firstDev,
      exitProperty: firstProp,
      exitOperator: "NOT_IN",
      exitValue: [1, 2],
      exitCancelDelayed: true,
      exitActionDeviceId: "water-heater",
      exitActionProperty: "preheat",
      exitActionValue: false,
      cooldownSeconds: 5,
      respectManualOverride: true,
    };
  }

  function ruleToDraft(rule) {
    const conds = rule.conditions || { operator: "AND", children: [] };
    const children = Array.isArray(conds.children) ? conds.children : [];
    const timeCond = children.find((c) => c.operator === "TIME_RANGE");
    const extraConds = children.filter((c) => c.operator !== "TIME_RANGE");

    // Flatten top-level or IF-wrapped actions for approachable visual editing
    const flatActions = [];
    let delayAct = null;
    const walkActs = (list) => {
      for (const a of list || []) {
        if (a.type === "condition" && Array.isArray(a.then_actions)) {
          walkActs(a.then_actions);
        } else if (a.type === "delay") {
          delayAct = a;
        } else {
          flatActions.push({ ...a });
        }
      }
    };
    walkActs(rule.actions);

    const ec = rule.exit_conditions || {};
    const ecTrig = (ec.triggers || [])[0] || {};
    const ecAct = (ec.actions || [])[0] || {};
    const delayFollow = (delayAct?.then_actions || [])[0] || {};

    return {
      name: rule.name || "",
      description: rule.description || "",
      enabled: Boolean(rule.enabled),
      trigger_type: rule.trigger_type || "device_state",
      triggers: (rule.triggers || []).map((t) => ({ ...t })),
      conditionLogic: conds.operator === "OR" ? "OR" : "AND",
      useTimeRange: Boolean(timeCond),
      startTime: timeCond?.start_time || "21:00",
      endTime: timeCond?.end_time || "06:00",
      extraConditions: extraConds.map((c) => ({ ...c })),
      actions: flatActions.length ? flatActions : [{ type: "device_on", device_id: "opple", property: "power", value: true }],
      delayEnabled: Boolean(delayAct),
      delaySeconds: delayAct?.delay_seconds || 300,
      delayDeviceId: delayFollow.device_id || delayAct?.device_id || "water-heater",
      delayProperty: delayFollow.property || delayAct?.property || "preheat",
      delayValue: delayFollow.value ?? false,
      exitEnabled: Boolean(ec.enabled),
      exitDeviceId: ecTrig.device_id || rule.triggers?.[0]?.device_id || "aupu",
      exitProperty: ecTrig.property || rule.triggers?.[0]?.property || "mode",
      exitOperator: ecTrig.operator || "NOT_IN",
      exitValue: ecTrig.value ?? [1, 2],
      exitCancelDelayed: ec.cancel_delayed_tasks !== false,
      exitActionDeviceId: ecAct.device_id || delayFollow.device_id || "water-heater",
      exitActionProperty: ecAct.property || delayFollow.property || "preheat",
      exitActionValue: ecAct.value ?? false,
      cooldownSeconds: rule.execution_policy?.cooldown_seconds ?? 5,
      respectManualOverride: rule.execution_policy?.respect_manual_override !== false,
    };
  }

  function draftToPayload(d) {
    const condChildren = [];
    if (d.useTimeRange) {
      condChildren.push({ operator: "TIME_RANGE", start_time: d.startTime || "21:00", end_time: d.endTime || "06:00" });
    }
    for (const c of d.extraConditions || []) {
      condChildren.push({
        operator: c.operator || "EQ",
        device_id: c.device_id,
        property: c.property,
        value: c.value,
        ...(c.operator === "STATE_DURATION" ? { duration_seconds: Number(c.duration_seconds) || 30 } : {}),
      });
    }

    const actions = (d.actions || []).map((a) => ({
      type: a.type,
      device_id: a.device_id || null,
      property: a.property || null,
      value: a.value,
      scene_id: a.scene_id || null,
      skip_if_already_active: Boolean(a.skip_if_already_active),
      claim_ownership: Boolean(a.claim_ownership || d.delayEnabled || d.exitEnabled),
      require_ownership: Boolean(a.require_ownership),
    }));

    if (d.delayEnabled) {
      actions.push({
        type: "delay",
        device_id: d.delayDeviceId,
        property: d.delayProperty,
        delay_seconds: Math.max(10, Number(d.delaySeconds) || 300),
        then_actions: [
          {
            type: "device_set_value",
            device_id: d.delayDeviceId,
            property: d.delayProperty,
            value: d.delayValue,
            require_ownership: Boolean(d.respectManualOverride),
          },
        ],
      });
    }

    const exit_conditions = d.exitEnabled
      ? {
          enabled: true,
          triggers: [
            {
              type: "device_state",
              device_id: d.exitDeviceId,
              property: d.exitProperty,
              operator: d.exitOperator || "NOT_IN",
              value: d.exitValue,
              on_enter_only: true,
            },
          ],
          conditions: {
            operator: d.exitOperator || "NOT_IN",
            device_id: d.exitDeviceId,
            property: d.exitProperty,
            value: d.exitValue,
          },
          verify_real_state: true,
          cancel_delayed_tasks: Boolean(d.exitCancelDelayed),
          actions: [
            {
              type: "device_set_value",
              device_id: d.exitActionDeviceId,
              property: d.exitActionProperty,
              value: d.exitActionValue,
              require_ownership: Boolean(d.respectManualOverride),
            },
          ],
        }
      : { enabled: false, triggers: [], actions: [] };

    const primaryType = d.triggers?.[0]?.type || "device_state";
    return {
      name: (d.name || "").trim(),
      description: (d.description || "").trim(),
      enabled: Boolean(d.enabled),
      trigger_type: primaryType,
      triggers: d.triggers,
      conditions: condChildren.length ? { operator: d.conditionLogic || "AND", children: condChildren } : null,
      actions,
      exit_conditions,
      execution_policy: {
        cooldown_seconds: Math.max(0, Number(d.cooldownSeconds) || 5),
        timeout_seconds: 15,
        max_retries: 1,
        overlap_policy: "ignore",
        respect_manual_override: Boolean(d.respectManualOverride),
        ownership_tracking: true,
      },
    };
  }

  function renderValueControl(nameAttr, devId, propKey, op, curVal) {
    const pDef = propOptionsFor(devId).find((p) => p.key === propKey);
    if (op === "IN" || op === "NOT_IN" || op === "BETWEEN") {
      const hint = pDef?.options ? pDef.options.map((o) => `${o.value}=${o.label}`).join(" ") : "逗号分隔";
      return `<input class="auto-input" ${nameAttr} value="${esc(formatValForInput(curVal))}" placeholder="${esc(hint)}">`;
    }
    if (pDef?.type === "bool") {
      const b = curVal === true || curVal === "true";
      return `<select class="auto-select" ${nameAttr}><option value="true" ${b ? "selected" : ""}>开启 (true)</option><option value="false" ${!b ? "selected" : ""}>关闭 (false)</option></select>`;
    }
    if (pDef?.type === "enum" && Array.isArray(pDef.options)) {
      return `<select class="auto-select" ${nameAttr}>${pDef.options
        .map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(curVal) ? "selected" : ""}>${esc(o.label)} (${esc(o.value)})</option>`)
        .join("")}</select>`;
    }
    return `<input class="auto-input" ${nameAttr} value="${esc(formatValForInput(curVal))}" placeholder="目标值">`;
  }

  function renderListView() {
    const pending = summary.pending_tasks || [];
    const tasksHtml = pending.length
      ? `
        <div class="auto-tasks-card">
          <div class="auto-tasks-head">
            <span>运行中延时任务 (${pending.length})</span>
            <span>服务端持久化</span>
          </div>
          ${pending
            .map(
              (t) => `
              <div class="auto-task-row">
                <div class="auto-task-info">
                  <strong>${esc(deviceName(t.device_id))} · 剩余 ${esc(fmtRemaining(t.scheduled_at))}</strong>
                  <small>计划于 ${esc(fmtTime(t.scheduled_at))} 执行</small>
                </div>
                <div class="auto-rule-btns">
                  <button type="button" class="auto-btn sm is-soft" data-auto-extend="${esc(t.task_id)}">+5分</button>
                  <button type="button" class="auto-btn sm is-danger" data-auto-cancel-task="${esc(t.task_id)}">取消</button>
                </div>
              </div>`
            )
            .join("")}
        </div>`
      : "";

    const rulesHtml = rules.length
      ? `<div class="auto-rule-list">${rules
          .map((r, idx) => {
            const t0 = (r.triggers || [])[0];
            const trigBadge = t0
              ? (t0.type === "time" || t0.type === "schedule"
                  ? `定时 ${t0.at_time || ""}`
                  : `${deviceName(t0.device_id)} · ${t0.property || t0.type}`)
              : r.trigger_type;
            const hasExit = Boolean(r.exit_conditions?.enabled);
            const pendingCount = (r.pending_tasks || []).length;
            return `
              <article class="auto-rule-card${r.enabled ? "" : " is-disabled"}">
                <div class="auto-rule-head">
                  <div class="auto-rule-title-wrap">
                    <strong>${esc(r.name)}</strong>
                    ${r.description ? `<p>${esc(r.description)}</p>` : ""}
                  </div>
                  <label class="theme-toggle" aria-label="启停${esc(r.name)}">
                    <input type="checkbox" data-auto-toggle="${esc(r.automation_id)}" ${r.enabled ? "checked" : ""}>
                    <span class="theme-toggle-track"></span>
                  </label>
                </div>
                <div class="auto-rule-chips">
                  <span class="auto-chip is-primary">触发：${esc(trigBadge)}</span>
                  ${hasExit ? `<span class="auto-chip">含退出条件</span>` : ""}
                  ${pendingCount ? `<span class="auto-chip is-primary">倒计时任务 ${pendingCount}</span>` : ""}
                  ${r.last_status === "failed" ? `<span class="auto-chip is-error">上次失败</span>` : ""}
                </div>
                <div class="auto-rule-foot">
                  <span class="auto-rule-meta">${r.last_triggered_at ? `最近运行：${esc(fmtTime(r.last_triggered_at))}` : "尚未触发"}</span>
                  <div class="auto-rule-btns">
                    ${idx > 0 ? `<button type="button" class="auto-btn sm" data-auto-move="${esc(r.automation_id)}" data-dir="-1">上移</button>` : ""}
                    <button type="button" class="auto-btn sm is-soft" data-auto-edit="${esc(r.automation_id)}">编辑</button>
                    <button type="button" class="auto-btn sm" data-auto-run="${esc(r.automation_id)}">试运行</button>
                    <button type="button" class="auto-btn sm is-danger" data-auto-del="${esc(r.automation_id)}">删除</button>
                  </div>
                </div>
              </article>`;
          })
          .join("")}</div>`
      : `<div class="auto-empty">尚未创建自动化规则，点击右上角「新建规则」开始配置。</div>`;

    return `
      <div class="auto-wrap">
        <div class="auto-top-strip">
          <div class="auto-top-stats">
            <span class="auto-top-stat"><strong>${summary.enabled_rules}/${summary.total_rules}</strong><span>已启用</span></span>
            <span class="auto-top-stat"><strong>${pending.length}</strong><span>延时中</span></span>
          </div>
          <div class="auto-top-actions">
            <button type="button" class="auto-btn" data-auto-nav="logs">执行日志</button>
            <button type="button" class="auto-btn is-primary" data-auto-new>+ 新建规则</button>
          </div>
        </div>
        ${tasksHtml}
        ${rulesHtml}
      </div>`;
  }

  function renderEditorView() {
    const d = draft;
    const devOpts = (selected) =>
      (capabilities.devices || [])
        .map((dev) => `<option value="${esc(dev.device_id)}" ${dev.device_id === selected ? "selected" : ""}>${esc(dev.name)}</option>`)
        .join("");
    const propOpts = (did, selected) =>
      propOptionsFor(did)
        .map((p) => `<option value="${esc(p.key)}" ${p.key === selected ? "selected" : ""}>${esc(p.label)}</option>`)
        .join("");
    const opOpts = (selected) =>
      ["EQ", "NE", "IN", "NOT_IN", "GT", "GTE", "LT", "LTE", "BETWEEN"]
        .map((o) => {
          const lbl = (capabilities.operators || []).find((x) => x.id === o)?.label || o;
          return `<option value="${o}" ${o === selected ? "selected" : ""}>${esc(lbl)}</option>`;
        })
        .join("");
    const sceneOpts = (selected) =>
      (capabilities.scenes || [])
        .map((s) => `<option value="${esc(s.id)}" ${s.id === selected ? "selected" : ""}>${esc(s.name)}</option>`)
        .join("");

    const triggersHtml = (d.triggers || [])
      .map(
        (t, i) => `
        <div class="auto-sub-item">
          <div class="auto-sub-bar">
            <span>触发器 #${i + 1}</span>
            ${d.triggers.length > 1 ? `<button type="button" class="auto-btn sm is-danger" data-ed-rm-trig="${i}">移除</button>` : ""}
          </div>
          <div class="auto-field-row">
            <div class="auto-field">
              <label>触发类型</label>
              <select class="auto-select" data-ed-trig-type="${i}">
                <option value="device_state" ${t.type === "device_state" ? "selected" : ""}>设备状态变化</option>
                <option value="time" ${t.type === "time" || t.type === "schedule" ? "selected" : ""}>定时时刻</option>
                <option value="device_online" ${t.type === "device_online" ? "selected" : ""}>设备上线</option>
                <option value="device_offline" ${t.type === "device_offline" ? "selected" : ""}>设备离线</option>
              </select>
            </div>
            ${
              t.type === "time" || t.type === "schedule"
                ? `<div class="auto-field"><label>执行时刻</label><input class="auto-input" type="time" data-ed-trig-time="${i}" value="${esc(t.at_time || "21:00")}"></div>`
                : `
                  <div class="auto-field"><label>设备</label><select class="auto-select" data-ed-trig-dev="${i}">${devOpts(t.device_id)}</select></div>
                  ${
                    t.type === "device_state"
                      ? `
                        <div class="auto-field"><label>属性</label><select class="auto-select" data-ed-trig-prop="${i}">${propOpts(t.device_id, t.property)}</select></div>
                        <div class="auto-field"><label>条件</label><select class="auto-select" data-ed-trig-op="${i}">${opOpts(t.operator)}</select></div>
                        <div class="auto-field"><label>目标值</label>${renderValueControl(`data-ed-trig-val="${i}"`, t.device_id, t.property, t.operator, t.value)}</div>`
                      : ""
                  }`
            }
          </div>
        </div>`
      )
      .join("");

    const extraCondHtml = (d.extraConditions || [])
      .map(
        (c, i) => `
        <div class="auto-sub-item">
          <div class="auto-sub-bar">
            <span>附加条件 #${i + 1}</span>
            <button type="button" class="auto-btn sm is-danger" data-ed-rm-cond="${i}">移除</button>
          </div>
          <div class="auto-field-row">
            <div class="auto-field"><label>设备</label><select class="auto-select" data-ed-cond-dev="${i}">${devOpts(c.device_id)}</select></div>
            <div class="auto-field"><label>属性</label><select class="auto-select" data-ed-cond-prop="${i}">${propOpts(c.device_id, c.property)}</select></div>
            <div class="auto-field"><label>运算符</label><select class="auto-select" data-ed-cond-op="${i}">${opOpts(c.operator)}</select></div>
            <div class="auto-field"><label>值</label>${renderValueControl(`data-ed-cond-val="${i}"`, c.device_id, c.property, c.operator, c.value)}</div>
          </div>
        </div>`
      )
      .join("");

    const actionsHtml = (d.actions || [])
      .map(
        (a, i) => `
        <div class="auto-sub-item">
          <div class="auto-sub-bar">
            <span>动作 #${i + 1}</span>
            ${d.actions.length > 1 ? `<button type="button" class="auto-btn sm is-danger" data-ed-rm-act="${i}">移除</button>` : ""}
          </div>
          <div class="auto-field-row">
            <div class="auto-field">
              <label>动作类型</label>
              <select class="auto-select" data-ed-act-type="${i}">
                <option value="device_set_value" ${a.type === "device_set_value" ? "selected" : ""}>设置设备属性</option>
                <option value="device_on" ${a.type === "device_on" ? "selected" : ""}>开启设备</option>
                <option value="device_off" ${a.type === "device_off" ? "selected" : ""}>关闭设备</option>
                <option value="device_set_mode" ${a.type === "device_set_mode" ? "selected" : ""}>切换运行模式</option>
                <option value="execute_scene" ${a.type === "execute_scene" ? "selected" : ""}>执行联动场景</option>
              </select>
            </div>
            ${
              a.type === "execute_scene"
                ? `<div class="auto-field"><label>选择场景</label><select class="auto-select" data-ed-act-scene="${i}">${sceneOpts(a.scene_id)}</select></div>`
                : `
                  <div class="auto-field"><label>目标设备</label><select class="auto-select" data-ed-act-dev="${i}">${devOpts(a.device_id)}</select></div>
                  ${
                    a.type === "device_set_value" || a.type === "device_set_mode"
                      ? `
                        <div class="auto-field"><label>控制属性</label><select class="auto-select" data-ed-act-prop="${i}">${propOpts(a.device_id, a.property)}</select></div>
                        <div class="auto-field"><label>目标值</label>${renderValueControl(`data-ed-act-val="${i}"`, a.device_id, a.property, "EQ", a.value)}</div>`
                      : ""
                  }`
            }
          </div>
          ${
            a.type !== "execute_scene"
              ? `<label class="auto-check-row"><input type="checkbox" data-ed-act-skip="${i}" ${a.skip_if_already_active ? "checked" : ""}>若设备已处于目标状态则跳过（不接管用户手动操作）</label>`
              : ""
          }
        </div>`
      )
      .join("");

    return `
      <div class="auto-editor">
        <div class="auto-ed-card">
          <div class="auto-ed-head">
            <h4>${editingId ? "编辑自动化规则" : "新建自动化规则"}</h4>
            <button type="button" class="auto-btn sm" data-auto-nav="list">返回列表</button>
          </div>
          <div class="auto-field">
            <label>规则名称</label>
            <input class="auto-input" data-ed-name value="${esc(d.name)}" placeholder="例如：夜间浴霸智能热水联动">
          </div>
          <div class="auto-field">
            <label>规则说明</label>
            <input class="auto-input" data-ed-desc value="${esc(d.description)}" placeholder="简短描述触发与联动逻辑">
          </div>
        </div>

        <div class="auto-ed-card">
          <div class="auto-ed-head">
            <h4><span class="auto-ed-badge">WHEN</span> 触发条件</h4>
            <button type="button" class="auto-btn sm is-soft" data-ed-add-trig>+ 添加触发</button>
          </div>
          ${triggersHtml}
        </div>

        <div class="auto-ed-card">
          <div class="auto-ed-head">
            <h4><span class="auto-ed-badge">IF</span> 附加条件与时间范围</h4>
            <button type="button" class="auto-btn sm is-soft" data-ed-add-cond>+ 添加条件</button>
          </div>
          <div class="auto-field-row">
            <div class="auto-field">
              <label>多条件组合逻辑</label>
              <select class="auto-select" data-ed-cond-logic>
                <option value="AND" ${d.conditionLogic === "AND" ? "selected" : ""}>全部满足 (AND)</option>
                <option value="OR" ${d.conditionLogic === "OR" ? "selected" : ""}>任一满足 (OR)</option>
              </select>
            </div>
          </div>
          <label class="auto-check-row"><input type="checkbox" data-ed-use-time ${d.useTimeRange ? "checked" : ""}>限定生效时间段（支持跨午夜，如 21:00 至次日 06:00）</label>
          ${
            d.useTimeRange
              ? `<div class="auto-field-row">
                  <div class="auto-field"><label>开始时间</label><input class="auto-input" type="time" data-ed-start-time value="${esc(d.startTime)}"></div>
                  <div class="auto-field"><label>结束时间</label><input class="auto-input" type="time" data-ed-end-time value="${esc(d.endTime)}"></div>
                </div>`
              : ""
          }
          ${extraCondHtml}
        </div>

        <div class="auto-ed-card">
          <div class="auto-ed-head">
            <h4><span class="auto-ed-badge">THEN</span> 执行动作与延时关闭</h4>
            <button type="button" class="auto-btn sm is-soft" data-ed-add-act>+ 添加动作</button>
          </div>
          ${actionsHtml}
          <label class="auto-check-row"><input type="checkbox" data-ed-delay-en ${d.delayEnabled ? "checked" : ""}>开启后持久化延时自动关闭（服务端执行，重启可恢复）</label>
          ${
            d.delayEnabled
              ? `<div class="auto-sub-item">
                  <div class="auto-field-row">
                    <div class="auto-field"><label>延时时长(秒)</label><input class="auto-input" type="number" min="10" max="86400" data-ed-delay-sec value="${esc(d.delaySeconds)}"></div>
                    <div class="auto-field"><label>延时目标设备</label><select class="auto-select" data-ed-delay-dev>${devOpts(d.delayDeviceId)}</select></div>
                    <div class="auto-field"><label>关闭属性</label><select class="auto-select" data-ed-delay-prop>${propOpts(d.delayDeviceId, d.delayProperty)}</select></div>
                  </div>
                </div>`
              : ""
          }
        </div>

        <div class="auto-ed-card">
          <div class="auto-ed-head">
            <h4><span class="auto-ed-badge">EXIT</span> 退出条件与手动优先保护</h4>
          </div>
          <label class="auto-check-row"><input type="checkbox" data-ed-manual-prio ${d.respectManualOverride ? "checked" : ""}>用户手动操作优先（不关闭用户手动开启或中途接管的设备）</label>
          <label class="auto-check-row"><input type="checkbox" data-ed-exit-en ${d.exitEnabled ? "checked" : ""}>启用退出条件（状态恢复时立即关闭并取消未执行的延时任务）</label>
          ${
            d.exitEnabled
              ? `<div class="auto-sub-item">
                  <div class="auto-field-row">
                    <div class="auto-field"><label>监听退出设备</label><select class="auto-select" data-ed-exit-dev>${devOpts(d.exitDeviceId)}</select></div>
                    <div class="auto-field"><label>属性</label><select class="auto-select" data-ed-exit-prop>${propOpts(d.exitDeviceId, d.exitProperty)}</select></div>
                    <div class="auto-field"><label>退出条件</label><select class="auto-select" data-ed-exit-op>${opOpts(d.exitOperator)}</select></div>
                    <div class="auto-field"><label>退出值</label>${renderValueControl("data-ed-exit-val", d.exitDeviceId, d.exitProperty, d.exitOperator, d.exitValue)}</div>
                  </div>
                  <div class="auto-field-row">
                    <div class="auto-field"><label>退出关闭设备</label><select class="auto-select" data-ed-exit-adev>${devOpts(d.exitActionDeviceId)}</select></div>
                    <div class="auto-field"><label>退出关闭属性</label><select class="auto-select" data-ed-exit-aprop>${propOpts(d.exitActionDeviceId, d.exitActionProperty)}</select></div>
                  </div>
                  <label class="auto-check-row"><input type="checkbox" data-ed-exit-cancel ${d.exitCancelDelayed ? "checked" : ""}>退出时自动取消未执行的延时任务</label>
                </div>`
              : ""
          }
        </div>

        <div class="auto-ed-footer">
          <button type="button" class="auto-btn" data-auto-nav="list">取消</button>
          <button type="button" class="auto-btn is-primary" data-ed-save ${busy ? "disabled" : ""}>${busy ? "保存中…" : "保存规则"}</button>
        </div>
      </div>`;
  }

  function renderLogsView() {
    const ruleOpts = rules
      .map((r) => `<option value="${esc(r.automation_id)}" ${logFilter.automation_id === r.automation_id ? "selected" : ""}>${esc(r.name)}</option>`)
      .join("");
    const rowsHtml = logs.length
      ? `<div class="auto-log-list">${logs
          .map(
            (l) => `
            <div class="auto-log-row">
              <div class="auto-log-top">
                <strong>${esc(l.automation_name)} · <span class="auto-chip ${l.status === "failed" ? "is-error" : (l.status === "ok" ? "is-primary" : "")}">${esc(l.phase)} / ${esc(l.status)}</span></strong>
                <time>${esc(fmtTime(l.created_at))}</time>
              </div>
              <div class="auto-log-msg">${esc(l.summary)}</div>
            </div>`
          )
          .join("")}</div>`
      : `<div class="auto-empty">暂无符合条件的自动化执行日志。</div>`;

    return `
      <div class="auto-wrap">
        <div class="auto-top-strip">
          <strong>自动化执行日志</strong>
          <div class="auto-top-actions">
            <button type="button" class="auto-btn sm" data-auto-reload-logs>刷新</button>
            <button type="button" class="auto-btn sm is-soft" data-auto-nav="list">返回规则</button>
          </div>
        </div>
        <div class="auto-log-filters">
          <select class="auto-select" data-log-filter-auto>
            <option value="">全部规则</option>
            ${ruleOpts}
          </select>
          <select class="auto-select" data-log-filter-status>
            <option value="" ${!logFilter.status ? "selected" : ""}>全部状态</option>
            <option value="ok" ${logFilter.status === "ok" ? "selected" : ""}>成功 (ok)</option>
            <option value="pending" ${logFilter.status === "pending" ? "selected" : ""}>等待中 (pending)</option>
            <option value="skipped" ${logFilter.status === "skipped" ? "selected" : ""}>已跳过 (skipped)</option>
            <option value="cancelled" ${logFilter.status === "cancelled" ? "selected" : ""}>已取消 (cancelled)</option>
            <option value="failed" ${logFilter.status === "failed" ? "selected" : ""}>失败 (failed)</option>
          </select>
        </div>
        ${rowsHtml}
      </div>`;
  }

  function render() {
    if (mode === "editor" && draft) {
      container.innerHTML = renderEditorView();
      bindEditorEvents();
    } else if (mode === "logs") {
      container.innerHTML = renderLogsView();
      bindLogEvents();
    } else {
      container.innerHTML = renderListView();
      bindListEvents();
    }
  }

  function bindListEvents() {
    container.querySelector("[data-auto-new]")?.addEventListener("click", () => {
      editingId = null;
      draft = makeEmptyDraft();
      mode = "editor";
      render();
    });
    container.querySelectorAll("[data-auto-nav]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        mode = btn.dataset.autoNav;
        if (mode === "logs") await loadLogs();
        render();
      });
    });
    container.querySelectorAll("[data-auto-toggle]").forEach((chk) => {
      chk.addEventListener("change", async () => {
        const id = chk.dataset.autoToggle;
        try {
          await api(`/api/automations/${encodeURIComponent(id)}`, {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify({ enabled: chk.checked }),
          });
          showToast(chk.checked ? "自动化规则已启用" : "自动化规则已暂停");
          await load();
        } catch (err) {
          showToast(err?.message || "更新失败");
          await load();
        }
      });
    });
    container.querySelectorAll("[data-auto-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const r = rules.find((x) => x.automation_id === btn.dataset.autoEdit);
        if (!r) return;
        editingId = r.automation_id;
        draft = ruleToDraft(r);
        mode = "editor";
        render();
      });
    });
    container.querySelectorAll("[data-auto-run]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.autoRun;
        try {
          const res = await api(`/api/automations/${encodeURIComponent(id)}/run`, {
            method: "POST",
            headers: headers(true),
          });
          showToast(`试运行结果：${res.status || "已执行"}`);
          await load();
        } catch (err) {
          showToast(err?.message || "试运行失败");
        }
      });
    });
    container.querySelectorAll("[data-auto-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.autoDel;
        if (!window.confirm("确认删除这条自动化规则？关联的待执行延时任务也会被取消。")) return;
        try {
          await api(`/api/automations/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers() });
          showToast("自动化规则已删除");
          await load();
        } catch (err) {
          showToast(err?.message || "删除失败");
        }
      });
    });
    container.querySelectorAll("[data-auto-move]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.autoMove;
        const idx = rules.findIndex((r) => r.automation_id === id);
        if (idx <= 0) return;
        const ids = rules.map((r) => r.automation_id);
        [ids[idx - 1], ids[idx]] = [ids[idx], ids[idx - 1]];
        await api("/api/automations/reorder", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ ordered_ids: ids }),
        });
        await load();
      });
    });
    container.querySelectorAll("[data-auto-cancel-task]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/automations/tasks/${encodeURIComponent(btn.dataset.autoCancelTask)}/cancel`, {
            method: "POST",
            headers: headers(true),
          });
          showToast("延时任务已取消");
          await load();
        } catch (err) {
          showToast(err?.message || "取消失败");
        }
      });
    });
    container.querySelectorAll("[data-auto-extend]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/automations/tasks/${encodeURIComponent(btn.dataset.autoExtend)}/extend`, {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify({ extend_seconds: 300 }),
          });
          showToast("延时任务已延长 5 分钟");
          await load();
        } catch (err) {
          showToast(err?.message || "延长失败");
        }
      });
    });
  }

  function bindEditorEvents() {
    container.querySelectorAll("[data-auto-nav]").forEach((b) => {
      b.addEventListener("click", () => { mode = b.dataset.autoNav; render(); });
    });
    container.querySelector("[data-ed-name]")?.addEventListener("input", (e) => { draft.name = e.target.value; });
    container.querySelector("[data-ed-desc]")?.addEventListener("input", (e) => { draft.description = e.target.value; });

    // Triggers
    container.querySelector("[data-ed-add-trig]")?.addEventListener("click", () => {
      const dev = capabilities.devices?.[0]?.device_id || "aupu";
      draft.triggers.push({ type: "device_state", device_id: dev, property: propOptionsFor(dev)[0]?.key || "mode", operator: "EQ", value: 1, on_enter_only: true });
      render();
    });
    container.querySelectorAll("[data-ed-rm-trig]").forEach((b) => {
      b.addEventListener("click", () => { draft.triggers.splice(Number(b.dataset.edRmTrig), 1); render(); });
    });
    container.querySelectorAll("[data-ed-trig-type]").forEach((el) => {
      el.addEventListener("change", () => { draft.triggers[Number(el.dataset.edTrigType)].type = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-trig-time]").forEach((el) => {
      el.addEventListener("change", () => { draft.triggers[Number(el.dataset.edTrigTime)].at_time = el.value; });
    });
    container.querySelectorAll("[data-ed-trig-dev]").forEach((el) => {
      el.addEventListener("change", () => {
        const t = draft.triggers[Number(el.dataset.edTrigDev)];
        t.device_id = el.value;
        t.property = propOptionsFor(el.value)[0]?.key || "power";
        render();
      });
    });
    container.querySelectorAll("[data-ed-trig-prop]").forEach((el) => {
      el.addEventListener("change", () => { draft.triggers[Number(el.dataset.edTrigProp)].property = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-trig-op]").forEach((el) => {
      el.addEventListener("change", () => { draft.triggers[Number(el.dataset.edTrigOp)].operator = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-trig-val]").forEach((el) => {
      el.addEventListener("change", () => {
        const t = draft.triggers[Number(el.dataset.edTrigVal)];
        const pDef = propOptionsFor(t.device_id).find((p) => p.key === t.property);
        t.value = parseInputVal(el.value, pDef, t.operator);
      });
    });

    // Conditions
    container.querySelector("[data-ed-cond-logic]")?.addEventListener("change", (e) => { draft.conditionLogic = e.target.value; });
    container.querySelector("[data-ed-use-time]")?.addEventListener("change", (e) => { draft.useTimeRange = e.target.checked; render(); });
    container.querySelector("[data-ed-start-time]")?.addEventListener("change", (e) => { draft.startTime = e.target.value; });
    container.querySelector("[data-ed-end-time]")?.addEventListener("change", (e) => { draft.endTime = e.target.value; });
    container.querySelector("[data-ed-add-cond]")?.addEventListener("click", () => {
      const dev = capabilities.devices?.[0]?.device_id || "aupu";
      draft.extraConditions.push({ operator: "EQ", device_id: dev, property: propOptionsFor(dev)[0]?.key || "mode", value: 1 });
      render();
    });
    container.querySelectorAll("[data-ed-rm-cond]").forEach((b) => {
      b.addEventListener("click", () => { draft.extraConditions.splice(Number(b.dataset.edRmCond), 1); render(); });
    });
    container.querySelectorAll("[data-ed-cond-dev]").forEach((el) => {
      el.addEventListener("change", () => {
        const c = draft.extraConditions[Number(el.dataset.edCondDev)];
        c.device_id = el.value;
        c.property = propOptionsFor(el.value)[0]?.key || "power";
        render();
      });
    });
    container.querySelectorAll("[data-ed-cond-prop]").forEach((el) => {
      el.addEventListener("change", () => { draft.extraConditions[Number(el.dataset.edCondProp)].property = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-cond-op]").forEach((el) => {
      el.addEventListener("change", () => { draft.extraConditions[Number(el.dataset.edCondOp)].operator = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-cond-val]").forEach((el) => {
      el.addEventListener("change", () => {
        const c = draft.extraConditions[Number(el.dataset.edCondVal)];
        const pDef = propOptionsFor(c.device_id).find((p) => p.key === c.property);
        c.value = parseInputVal(el.value, pDef, c.operator);
      });
    });

    // Actions
    container.querySelector("[data-ed-add-act]")?.addEventListener("click", () => {
      draft.actions.push({ type: "device_set_value", device_id: "water-heater", property: "preheat", value: true, skip_if_already_active: true, claim_ownership: true });
      render();
    });
    container.querySelectorAll("[data-ed-rm-act]").forEach((b) => {
      b.addEventListener("click", () => { draft.actions.splice(Number(b.dataset.edRmAct), 1); render(); });
    });
    container.querySelectorAll("[data-ed-act-type]").forEach((el) => {
      el.addEventListener("change", () => { draft.actions[Number(el.dataset.edActType)].type = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-act-scene]").forEach((el) => {
      el.addEventListener("change", () => { draft.actions[Number(el.dataset.edActScene)].scene_id = el.value; });
    });
    container.querySelectorAll("[data-ed-act-dev]").forEach((el) => {
      el.addEventListener("change", () => {
        const a = draft.actions[Number(el.dataset.edActDev)];
        a.device_id = el.value;
        a.property = propOptionsFor(el.value)[0]?.key || "power";
        render();
      });
    });
    container.querySelectorAll("[data-ed-act-prop]").forEach((el) => {
      el.addEventListener("change", () => { draft.actions[Number(el.dataset.edActProp)].property = el.value; render(); });
    });
    container.querySelectorAll("[data-ed-act-val]").forEach((el) => {
      el.addEventListener("change", () => {
        const a = draft.actions[Number(el.dataset.edActVal)];
        const pDef = propOptionsFor(a.device_id).find((p) => p.key === a.property);
        a.value = parseInputVal(el.value, pDef, "EQ");
      });
    });
    container.querySelectorAll("[data-ed-act-skip]").forEach((el) => {
      el.addEventListener("change", () => { draft.actions[Number(el.dataset.edActSkip)].skip_if_already_active = el.checked; });
    });

    // Delay & Exit
    container.querySelector("[data-ed-delay-en]")?.addEventListener("change", (e) => { draft.delayEnabled = e.target.checked; render(); });
    container.querySelector("[data-ed-delay-sec]")?.addEventListener("change", (e) => { draft.delaySeconds = Number(e.target.value) || 300; });
    container.querySelector("[data-ed-delay-dev]")?.addEventListener("change", (e) => {
      draft.delayDeviceId = e.target.value;
      draft.delayProperty = propOptionsFor(e.target.value)[0]?.key || "power";
      render();
    });
    container.querySelector("[data-ed-delay-prop]")?.addEventListener("change", (e) => { draft.delayProperty = e.target.value; });

    container.querySelector("[data-ed-manual-prio]")?.addEventListener("change", (e) => { draft.respectManualOverride = e.target.checked; });
    container.querySelector("[data-ed-exit-en]")?.addEventListener("change", (e) => { draft.exitEnabled = e.target.checked; render(); });
    container.querySelector("[data-ed-exit-dev]")?.addEventListener("change", (e) => {
      draft.exitDeviceId = e.target.value;
      draft.exitProperty = propOptionsFor(e.target.value)[0]?.key || "mode";
      render();
    });
    container.querySelector("[data-ed-exit-prop]")?.addEventListener("change", (e) => { draft.exitProperty = e.target.value; render(); });
    container.querySelector("[data-ed-exit-op]")?.addEventListener("change", (e) => { draft.exitOperator = e.target.value; render(); });
    container.querySelector("[data-ed-exit-val]")?.addEventListener("change", (e) => {
      const pDef = propOptionsFor(draft.exitDeviceId).find((p) => p.key === draft.exitProperty);
      draft.exitValue = parseInputVal(e.target.value, pDef, draft.exitOperator);
    });
    container.querySelector("[data-ed-exit-adev]")?.addEventListener("change", (e) => {
      draft.exitActionDeviceId = e.target.value;
      draft.exitActionProperty = propOptionsFor(e.target.value)[0]?.key || "power";
      render();
    });
    container.querySelector("[data-ed-exit-aprop]")?.addEventListener("change", (e) => { draft.exitActionProperty = e.target.value; });
    container.querySelector("[data-ed-exit-cancel]")?.addEventListener("change", (e) => { draft.exitCancelDelayed = e.target.checked; });

    // Save
    container.querySelector("[data-ed-save]")?.addEventListener("click", async () => {
      const payload = draftToPayload(draft);
      if (!payload.name) {
        showToast("请填写自动化规则名称");
        return;
      }
      busy = true;
      render();
      try {
        if (editingId) {
          await api(`/api/automations/${encodeURIComponent(editingId)}`, {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          showToast("自动化规则已更新");
        } else {
          await api("/api/automations", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          showToast("自动化规则已创建");
        }
        mode = "list";
        draft = null;
        editingId = null;
        await load();
      } catch (err) {
        showToast(err?.message || "保存失败");
      } finally {
        busy = false;
        render();
      }
    });
  }

  function bindLogEvents() {
    container.querySelectorAll("[data-auto-nav]").forEach((b) => {
      b.addEventListener("click", () => { mode = b.dataset.autoNav; render(); });
    });
    container.querySelector("[data-auto-reload-logs]")?.addEventListener("click", async () => {
      await loadLogs();
      render();
    });
    container.querySelector("[data-log-filter-auto]")?.addEventListener("change", async (e) => {
      logFilter.automation_id = e.target.value;
      await loadLogs();
      render();
    });
    container.querySelector("[data-log-filter-status]")?.addEventListener("change", async (e) => {
      logFilter.status = e.target.value;
      await loadLogs();
      render();
    });
  }

  async function loadLogs() {
    const qs = new URLSearchParams();
    if (logFilter.automation_id) qs.set("automation_id", logFilter.automation_id);
    if (logFilter.status) qs.set("status", logFilter.status);
    qs.set("limit", "100");
    logs = await api(`/api/automations/logs/list?${qs.toString()}`, { headers: headers() });
  }

  async function load() {
    const [rulesRes, capsRes, sumRes] = await Promise.all([
      api("/api/automations", { headers: headers() }),
      api("/api/automations/capabilities", { headers: headers() }),
      api("/api/automations/status/summary", { headers: headers() }),
    ]);
    rules = Array.isArray(rulesRes) ? rulesRes : [];
    capabilities = capsRes || capabilities;
    summary = sumRes || summary;
    if (mode === "logs") await loadLogs();
    render();
  }

  return { load, render };
}
