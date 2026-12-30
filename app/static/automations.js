/* ==========================================================================
   Smart Home Automation System V2.0 (H5 & Desktop)
   Natural-language Chinese editor · Business-name multi-select · Dry-run simulation
   ========================================================================== */
(function (global) {
  "use strict";

  const DEFAULT_RULE_CATEGORIES = [
    "回家", "离家", "起床", "睡眠", "洗澡", "观影",
    "饮水", "舒适环境", "节能", "家庭安防", "设备维护", "自定义场景",
  ];
  const LEGACY_CAT_MAP = {
    "卫浴": "洗澡",
    "温控": "舒适环境",
    "照明": "回家",
    "影音": "观影",
    "安防": "家庭安防",
    "通用": "自定义场景",
  };
  const WEEKDAYS_SHORT = ["一", "二", "三", "四", "五", "六", "日"];

  const STATUS_META = {
    success: { label: "执行成功", cls: "is-ok" },
    ok: { label: "执行成功", cls: "is-ok" },
    completed: { label: "执行成功", cls: "is-ok" },
    exited: { label: "已提前结束", cls: "is-ok" },
    waiting_delay: { label: "延时等待中", cls: "is-brand" },
    partial_success: { label: "部分完成", cls: "is-warn" },
    failed: { label: "执行失败", cls: "is-err" },
    error: { label: "执行失败", cls: "is-err" },
    skipped: { label: "已跳过", cls: "" },
    cancelled: { label: "已取消", cls: "" },
    running: { label: "执行中", cls: "is-brand" },
    unconfirmed: { label:"未确认", cls:"is-warn" },
    pending: { label: "等待执行", cls: "is-brand" },
  };

  const PHASE_LABELS = {
    trigger: "场景触发",
    condition: "条件检查",
    action: "设备操作",
    readback: "结果确认",
    delay: "延时任务",
    delay_create: "创建延时",
    delay_fire: "延时到期",
    delay_cancel: "取消延时",
    exit: "提前结束",
    manual_override: "保留手动",
    ownership: "控制权",
    notify: "消息提醒",
  };

  const OP_EVENT_LABELS = {
    EQ: "变为",
    NE: "变为不是",
    GT: "升高超过",
    GTE: "达到或超过",
    LT: "降低低于",
    LTE: "降至不超过",
    IN: "切换为以下任一",
    NOT_IN: "退出以下状态",
    BETWEEN: "进入区间",
    STATE_DURATION: "持续保持超过",
  };

  const OP_STATE_LABELS = {
    EQ: "当前是",
    NE: "当前不是",
    GT: "当前高于",
    GTE: "当前不低于",
    LT: "当前低于",
    LTE: "当前不高于",
    IN: "当前处于以下任一",
    NOT_IN: "当前不处于以下状态",
    BETWEEN: "当前位于区间",
    STATE_DURATION: "已持续保持",
  };

  const OP_LABELS = OP_EVENT_LABELS;

  function esc(v) {
    if (window.SmartHomeUI && typeof window.SmartHomeUI.escHtml === "function") {
      return window.SmartHomeUI.escHtml(v);
    }
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso);
      const p = (n) => String(n).padStart(2, "0");
      return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
    } catch {
      return String(iso);
    }
  }

  function fmtRemaining(iso) {
    if (!iso) return "";
    const sec = Math.max(0, Math.ceil((Date.parse(iso) - Date.now()) / 1000));
    if (!Number.isFinite(sec)) return "";
    return `${Math.floor(sec / 60)}分${String(sec % 60).padStart(2, "0")}秒`;
  }

  function createAutomationsPanel({ container, mobile, api, headers, showToast }) {
    if (!container) return { load: async () => {}, render: () => {} };

    let mode = "list"; // 'list' | 'editor' | 'logs'
    let rules = [];
    let capabilities = { devices: [], scenes: [], operators: [] };
    let summary = { total_rules: 0, enabled_rules: 0, pending_tasks: [], ownership: [] };
    let logs = [];
    let searchQuery = "";
    let filterCategory = "全部";
    let logFilter = { automation_id: "", status: "" };
    let simResults = {}; // automation_id -> simulation response
    let merges = [];
    let mergePreview = null; // { rule_ids, preview, customName }
    let draft = null;
    let editingId = null;
    let validationFeedback = null;
    let busy = false;

    const jsonHeaders = () => ({ ...(headers ? headers(true) : {}), "Content-Type": "application/json" });

    function errMsg(e, fallback) {
      if (!e) return fallback;
      if (typeof e.message === "string" && e.message && e.message !== "[object Object]") return e.message;
      if (Array.isArray(e.detail)) return e.detail.map((x) => x.msg || String(x)).join("；");
      return fallback;
    }

    function deviceObj(did) {
      return (capabilities.devices || []).find((d) => d.device_id === did) || null;
    }

    function deviceName(did) {
      if (did === "clock") return "定时时钟";
      if (did === "manual") return "手动触发";
      const d = deviceObj(did);
      return d ? d.name : did || "设备";
    }

    function propsFor(did, writableOnly = false) {
      const d = deviceObj(did);
      if (!d || !Array.isArray(d.properties)) return [];
      return writableOnly ? d.properties.filter(p => p.writable && p.action_supported !== false &&
        p.unattended_safe !== false && !["unsupported","unverified"].includes(p.availability)) : d.properties;
    }

    function propDefFor(did, key) {
      return propsFor(did, false).find((p) => p.key === key) || null;
    }

    function sceneName(sid) {
      const s = (capabilities.scenes || []).find((x) => x.id === sid);
      return s ? s.name : sid || "场景";
    }

    function ruleCategories() {
      const fromApi = capabilities.semantics && Array.isArray(capabilities.semantics.categories)
        ? capabilities.semantics.categories : DEFAULT_RULE_CATEGORIES;
      return fromApi;
    }

    function normalizeCategory(cat) {
      if (!cat) return "自定义场景";
      const map = (capabilities.semantics && capabilities.semantics.legacy_category_map) || LEGACY_CAT_MAP;
      return map[cat] || cat;
    }

    function semProp(did, propKey) {
      const propsDict = (capabilities.semantics && capabilities.semantics.properties) || {};
      const dev = deviceObj(did);
      const dtype = dev ? dev.device_type : (
        String(did || "").startsWith("ac:") ? "ac" : (
          String(did || "").startsWith("ezviz") ? "camera" : (
            did === "water-heater" ? "water_heater" : (did === "aupu" ? "bath_heater" : (did === "opple" ? "light" : ""))
          )
        )
      );
      return propsDict[`${dtype}.${propKey}`] || propsDict[`*.${propKey}`] || null;
    }

    function propLabel(did, propKey) {
      const sem = semProp(did, propKey);
      if (sem && sem.label) return sem.label;
      const pdef = propDefFor(did, propKey);
      return pdef ? pdef.label : propKey || "状态";
    }

    function opLabelFor(op, kind = "event") {
      const apiOps = (capabilities.semantics && capabilities.semantics.operators) || {};
      if (apiOps[op]) {
        return kind === "state" ? (apiOps[op].state_label || OP_STATE_LABELS[op] || op) : (apiOps[op].event_label || OP_EVENT_LABELS[op] || op);
      }
      return kind === "state" ? (OP_STATE_LABELS[op] || op) : (OP_EVENT_LABELS[op] || op);
    }

    function formatActionHuman(a) {
      if (!a) return "执行操作";
      if (a.type === "execute_scene") return `启动场景「${sceneName(a.scene_id)}」`;
      if (a.type === "notify") return `发送提醒「${a.title || "智能家居提醒"}」`;
      if (a.type === "device_on") return `打开${deviceName(a.device_id)}`;
      if (a.type === "device_off") return `关闭${deviceName(a.device_id)}`;
      const sem = semProp(a.device_id, a.property);
      const dname = deviceName(a.device_id);
      if (sem && (a.value === true || a.value === "true") && sem.on_action) return `${dname}${sem.on_action}`;
      if (sem && (a.value === false || a.value === "false") && sem.off_action) return `${dname}${sem.off_action}`;
      const verb = (sem && sem.set_verb) || "调至";
      return `${dname}${propLabel(a.device_id, a.property)}${verb}${formatValueHuman(a.device_id, a.property, a.value)}`;
    }

    function humanizeFailureText(summaryText) {
      const errs = (capabilities.semantics && Array.isArray(capabilities.semantics.errors)) ? capabilities.semantics.errors : [];
      const low = String(summaryText || "").toLowerCase();
      for (const item of errs) {
        if ((item.keywords || []).some((kw) => low.includes(String(kw).toLowerCase()))) {
          return { title: item.title, reason: item.reason, suggestion: item.suggestion };
        }
      }
      return null;
    }

    function formatValueHuman(did, propKey, val) {
      const pdef = propDefFor(did, propKey);
      if (Array.isArray(val)) {
        return val.map((v) => formatValueHuman(did, propKey, v)).join("、");
      }
      if (pdef && pdef.type === "bool") return val ? "开启" : "关闭";
      if (pdef && Array.isArray(pdef.options)) {
        const hit = pdef.options.find((o) => String(o.value) === String(val));
        if (hit) return hit.label;
      }
      if (pdef && pdef.unit && val !== "" && val != null) return `${val}${pdef.unit}`;
      return String(val == null ? "" : val);
    }

    function defaultValForProp(pdef, op) {
      if (!pdef) return op === "IN" || op === "NOT_IN" ? [] : "";
      if (op === "IN" || op === "NOT_IN") {
        if (Array.isArray(pdef.options) && pdef.options.length) return [pdef.options[0].value];
        return [];
      }
      if (op === "BETWEEN") {
        const lo = pdef.min != null ? Number(pdef.min) : 18;
        const hi = pdef.max != null ? Math.min(Number(pdef.max), lo + 8) : 26;
        return [lo, hi];
      }
      if (pdef.type === "bool") return true;
      if (Array.isArray(pdef.options) && pdef.options.length) return pdef.options[0].value;
      if (pdef.type === "number" || pdef.type === "int" || pdef.type === "float") {
        return pdef.min != null ? Number(pdef.min) : 20;
      }
      return "";
    }

    function operatorsForProp(pdef) {
      if (!pdef) return ["EQ", "NE"];
      if (pdef.type === "bool") return ["EQ", "NE"];
      if (Array.isArray(pdef.options) && pdef.options.length) return ["EQ", "NE", "IN", "NOT_IN"];
      if (pdef.type === "number" || pdef.type === "int" || pdef.type === "float") {
        return ["LT", "LTE", "GT", "GTE", "EQ", "BETWEEN"];
      }
      return ["EQ", "NE"];
    }

    function hhmmToMin(s) {
      const [h, m] = String(s || "00:00").split(":").map(Number);
      return (Number.isFinite(h) ? h : 0) * 60 + (Number.isFinite(m) ? m : 0);
    }

    function render24hTimeline(windows) {
      const enabled = (windows || []).filter((w) => w && w.enabled !== false);
      const segs = [];
      for (const w of enabled) {
        const s = hhmmToMin(w.start_time);
        const e = hhmmToMin(w.end_time);
        if (s === e) {
          segs.push([0, 1440]);
        } else if (e > s) {
          segs.push([s, e]);
        } else {
          segs.push([s, 1440]);
          segs.push([0, e]);
        }
      }
      return `
        <div class="auto-timeline-wrap" aria-label="24小时生效时间轴">
          <div class="auto-timeline-bar">
            ${segs
              .map(([s, e]) => `<span class="auto-timeline-seg" style="left:${((s / 1440) * 100).toFixed(2)}%;width:${(((e - s) / 1440) * 100).toFixed(2)}%"></span>`)
              .join("")}
          </div>
          <div class="auto-timeline-ticks"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>
        </div>
      `;
    }

    function detectLocalWindowOverlap(windows) {
      const enabled = (windows || []).filter((w) => w && w.enabled !== false);
      if ((windows || []).length > 0 && enabled.length === 0) return "所有生效时段均已停用，规则当前不会触发";
      const toSegs = (w) => {
        const s = hhmmToMin(w.start_time), e = hhmmToMin(w.end_time);
        return s === e ? [[0, 1440]] : e > s ? [[s, e]] : [[s, 1440], [0, e]];
      };
      for (let i = 0; i < enabled.length; i++) {
        const a = toSegs(enabled[i]);
        const da = new Set(enabled[i].weekdays || [1, 2, 3, 4, 5, 6, 7]);
        for (let j = i + 1; j < enabled.length; j++) {
          const db = enabled[j].weekdays || [1, 2, 3, 4, 5, 6, 7];
          if (!db.some((d) => da.has(d))) continue;
          const b = toSegs(enabled[j]);
          const hit = a.some(([s1, e1]) => b.some(([s2, e2]) => s1 < e2 && s2 < e1));
          if (hit) {
            return `时段「${enabled[i].name || `时段${i + 1}`}」与「${enabled[j].name || `时段${j + 1}`}」存在重叠（重叠期内同一设备事件仅触发一次）`;
          }
        }
      }
      return "";
    }

    function formatWindowShort(w) {
      const st = w.start_time || "00:00";
      const et = w.end_time || "23:59";
      const span = st === et ? "全天24h" : st > et ? `${st}–次日${et}` : `${st}–${et}`;
      return w.name ? `${w.name}(${span})` : span;
    }

    function repeatPresetOf(wds) {
      const arr = Array.isArray(wds) && wds.length ? [...new Set(wds)].sort((a, b) => a - b) : [1, 2, 3, 4, 5, 6, 7];
      const s = arr.join(",");
      if (s === "1,2,3,4,5,6,7") return "daily";
      if (s === "1,2,3,4,5") return "workdays";
      if (s === "6,7") return "weekends";
      return "custom";
    }

    /* ---------------- Natural Language Summary Builder (Deterministic & Life-Oriented) ---------------- */
    function describeRuleNatural(ruleOrDraft, isDraft = false) {
      const rule = isDraft ? draftToPayload(ruleOrDraft) : ruleOrDraft;
      function say(o) {
        if (!o) return "";
        const phrase = global.SceneEditor.booleanText(o,capabilities);
        if (phrase) return phrase;
        const seq = actions => (actions || []).map(say).join("，随后");
        if (o.type === "time" || o.type === "schedule") {
          const days = o.weekdays?.length && o.weekdays.length < 7
            ? "每周" + o.weekdays.map(d => WEEKDAYS_SHORT[d - 1]).join("") : "每天";
          return days + " " + (o.at_time || "待设时间");
        }
        if (o.type === "device_online" || o.type === "device_offline") {
          return deviceName(o.device_id) + (o.type === "device_online" ? "恢复在线" : "离线");
        }
        if (o.type === "condition" || o.type === "wait_until") {
          return (o.type === "condition" ? "若" : "等待") + say(o.wait_condition || o.condition) +
            "，则" + seq(o.then_actions) + (o.else_actions?.length ? "，否则" + seq(o.else_actions) : "");
        }
        if (o.type === "action_group" || o.type === "parallel") {
          return (o.type === "parallel" ? "并行执行" : "依次执行") + "（" + seq(o.actions) + "）";
        }
        if (o.type === "delay") return o.delay_seconds + " 秒后" + seq(o.then_actions);
        if (o.type === "cancel_task") return "取消延时任务";
        if (o.type && !["device_state","sensor_value"].includes(o.type)) return formatActionHuman(o);
        if (["AND","OR","NOT"].includes(o.operator)) return o.children?.length
          ? (o.operator === "NOT" ? "不满足" : "") + "（" + o.children.map(say).join(o.operator === "OR" ? " 或 " : " 且 ") + "）" : "";
        if (o.operator === "TIME_RANGE") {
          const windows = o.time_windows?.length ? o.time_windows : [o];
          return windows.filter(w => w.enabled !== false).map(formatWindowShort).join(" 或 ") || "所有时段均停用";
        }
        const event = o.type && o.on_enter_only !== false;
        const sem = semProp(o.device_id, o.property), name = deviceName(o.device_id);
        if (o.operator === "EQ" && sem && typeof o.value === "boolean") {
          const phrase = sem[(o.value ? "on" : "off") + (event ? "_event" : "_state")];
          if (phrase) return name + phrase;
        }
        return name + propLabel(o.device_id,o.property) + opLabelFor(o.operator || "EQ",event ? "event" : "state") +
          formatValueHuman(o.device_id,o.property,o.value) + (o.duration_seconds ? " 持续 " + o.duration_seconds + " 秒" : "");
      }
      return global.SceneEditor.preview(rule, say, capabilities);
    }

    function collectInvolvedDevices(rule) {
      const set = new Set();
      (rule.triggers || []).forEach((t) => t.device_id && set.add(t.device_id));
      const walkA = (arr) => {
        for (const a of arr || []) {
          if (a.device_id) set.add(a.device_id);
          walkA(a.then_actions);
          walkA(a.else_actions);
          walkA(a.actions);
        }
      };
      walkA(rule.actions);
      return Array.from(set).map(deviceName);
    }

    /* ---------------- Draft Conversion ---------------- */
    function newAction() {
      const dev = capabilities.devices.find(d => propsFor(d.device_id,true).length);
      const props = propsFor(dev?.device_id,true);
      const prop = props.length === 1 ? props[0] : null;
      return {type:"device_set_value", device_id:dev?.device_id || "", property:prop?.key || "",
        value:defaultValForProp(prop,"EQ"), skip_if_already_active:true};
    }

    function makeEmptyDraft() {
      const firstDev = capabilities.devices[0]?.device_id || "";
      const prop = propsFor(firstDev)[0];
      return ruleToDraft({
        name:"", description:"", category:"通用", priority:50, enabled:false,
        triggers:[{type:"device_state",device_id:firstDev,property:prop?.key || "",operator:"EQ",
          value:defaultValForProp(prop,"EQ"),on_enter_only:true}],
        conditions:null, actions:[newAction()],
        execution_policy:{cooldown_seconds:5, timeout_seconds:15, max_retries:1, overlap_policy:"ignore",
          respect_manual_override:true,ownership_tracking:true},
      }, true);
    }

    function simpleAction(a) {
      return ["device_set_value","device_on","device_off","notify","execute_scene"].includes(a.type) ||
        (a.type === "parallel" && a.actions?.every(x => ["device_on","device_off"].includes(x.type)));
    }

    function endingFor(d) {
      const start = d.actions.find(a => a.type === "device_set_value") || newAction();
      return {type:"device_set_value", device_id:start.device_id, property:start.property,
        value:typeof start.value === "boolean" ? !start.value : start.value,
        require_ownership:d.endMode === "protected"};
    }

    function newExit(d) {
      const t = d.triggers.find(t => t.type === "device_state" || t.type === "sensor_value");
      const first = t || {device_id:capabilities.devices[0]?.device_id};
      const prop = propDefFor(first.device_id,first.property) || propsFor(first.device_id)[0];
      const operator = ({EQ:"NE",NE:"EQ",IN:"NOT_IN",NOT_IN:"IN",GT:"LTE",GTE:"LT",LT:"GTE",LTE:"GT"})[first.operator] || "EQ";
      const trigger = {type:"device_state", device_id:first.device_id, property:prop?.key,
        value:t && t.operator !== "BETWEEN" ? t.value : defaultValForProp(prop,operator), operator, on_enter_only:true};
      return {enabled:true,triggers:[trigger],actions:[endingFor(d)],verify_real_state:true,cancel_delayed_tasks:true};
    }

    // Mobile edits supported nodes in place, keeping the complete tree behind any
    // read-only section. Never pull actions out of a conditional or delayed branch.
    function ruleToDraft(rule, blank = false) {
      const d = structuredClone(rule);
      d.original = rule;
      d.execution_policy ||= {};
      d.triggers ||= [];
      d.actions ||= [];
      d.endMode = blank ? "protected" : global.SceneEditor.inspect(d,capabilities).mode;
      const c = d.conditions;
      const kids = c?.children || [];
      d.conditionLogic = c?.operator || "AND";
      d.timeNode = kids.find(x => x.operator === "TIME_RANGE");
      d.lockConditions = !!c && (!["AND","OR"].includes(c.operator) ||
        kids.some(x => x.operator === "TIME_RANGE" ? !x.time_windows?.length || x !== d.timeNode
          : !x.device_id || !operatorsForProp(propDefFor(x.device_id,x.property)).includes(x.operator)));
      d.extraConditions = kids.filter(x => x !== d.timeNode);
      d.useTimeRange = !!d.timeNode;
      d.timeWindows = d.timeNode?.time_windows || [{name:"生效时段",enabled:true,start_time:"21:00",end_time:"01:00",weekdays:[1,2,3,4,5,6,7]}];
      const last = d.actions[d.actions.length - 1];
      if (last?.type === "delay" && d.actions.length > 1 && last.then_actions?.length === 1 &&
          last.then_actions[0].type === "device_set_value" && !last.else_actions?.length) {
        d.delay = d.actions.pop();
      }
      d.delayEnabled = !!d.delay;
      d.lockActions = d.actions.some(a => !simpleAction(a));
      const ex = d.exit_conditions;
      const et = ex?.triggers?.[0], ec = ex?.conditions;
      d.lockExit = !!ex && (!!ex.enabled || ex.actions?.length || ex.triggers?.length || ec) &&
        (ex.triggers?.length !== 1 || ex.actions?.length !== 1 || et.type !== "device_state" ||
        ex.actions[0].type !== "device_set_value" || ec && (ec.children?.length ||
          ["device_id","property","operator","value","duration_seconds"].some(k => JSON.stringify(et[k] ?? null) !== JSON.stringify(ec[k] ?? null))));
      return d;
    }

    function wireDraft(d) {
      const actions = d.delayEnabled ? [...d.actions,d.delay] : d.actions;
      const result = {...d, actions};
      const ex = d.exit_conditions;
      // In a simple exit the visible trigger and matching real-state check
      // represent one condition. Only mirror fields the user actually changed.
      if (ex?.conditions && !d.lockExit) {
        const before = d.original.exit_conditions.triggers[0], now = ex.triggers[0];
        const conditions = {...ex.conditions};
        for (const key of ["device_id","property","operator","value"]) {
          if (JSON.stringify(before[key]) !== JSON.stringify(now[key])) conditions[key] = now[key];
        }
        result.exit_conditions = {...ex,conditions};
      }
      if (!d.lockConditions) {
        const kids = [...d.extraConditions];
        if (d.useTimeRange) {
          const time_windows = d.timeWindows.map(({showCustomDays,...w}) => w);
          const index = d.timeNode ? d.conditions.children.indexOf(d.timeNode) : 0;
          kids.splice(index,0,{operator:"TIME_RANGE",...d.timeNode,time_windows});
        }
        if (d.conditions?.children?.length && !kids.length) result.conditions = null;
        else if (d.conditions || kids.length) result.conditions = {...d.conditions,operator:d.conditionLogic,children:kids};
      }
      return result;
    }

    function draftToPayload(d) {
      const result = global.SceneEditor.payload(wireDraft(d),editingId ? d.original : null);
      if (!result.name?.trim()) result.name = describeRuleNatural(result).slice(0,32);
      return result;
    }

    function protectDraft() {
      global.SceneEditor.protect(wireDraft(draft),capabilities);
      if (draft.exit_conditions?.enabled) draft.exit_conditions.verify_real_state = true;
    }

    function applyEndMode(mode) {
      const ex = draft.exit_conditions;
      if (draft.lockActions || draft.lockExit) {
        showToast?.("复杂流程请在 PC 管理后台逐项调整，未修改结束动作");
        return;
      }
      if (mode === "keep") {
        if (draft.delayEnabled && !global.confirm("保持当前状态将移除延时步骤。确认移除？")) return;
        draft.delayEnabled = false;
        if (ex) ex.enabled = false;
      } else if (mode === "protected") {
        protectDraft();
      }
      draft.endMode = mode;
      render();
    }

    /* ---------------- Smart Parameter Value Controls (Zero Raw Protocol Values) ---------------- */
    function renderSmartValueControl(path, devId, propKey, op, curVal) {
      const pdef = propDefFor(devId, propKey);
      if ((op === "IN" || op === "NOT_IN") && pdef && Array.isArray(pdef.options) && pdef.options.length) {
        const selected = Array.isArray(curVal) ? curVal.map(String) : (curVal !== "" && curVal != null ? [String(curVal)] : []);
        return `
          <div class="auto-enum-pills" aria-label="多选业务选项">
            ${pdef.options
              .map((o) => {
                const active = selected.includes(String(o.value));
                return `<button type="button" class="auto-enum-pill${active ? " is-active" : ""}" data-auto-multi="${esc(path)}::${esc(o.value)}">${active ? "✓ " : ""}${esc(o.label)}</button>`;
              })
              .join("")}
          </div>
        `;
      }
      if (op === "BETWEEN") {
        const arr = Array.isArray(curVal) ? curVal : [18, 26];
        const unit = pdef && pdef.unit ? ` (${pdef.unit})` : "";
        return `
          <div class="auto-row-2">
            <input type="number" step="${pdef?.step || 1}" class="auto-input" data-auto-between="${esc(path)}:0" value="${esc(arr[0] ?? "")}" placeholder="最小值${unit}">
            <input type="number" step="${pdef?.step || 1}" class="auto-input" data-auto-between="${esc(path)}:1" value="${esc(arr[1] ?? "")}" placeholder="最大值${unit}">
          </div>
        `;
      }
      if (pdef && pdef.type === "bool") {
        const isTrue = curVal === true || curVal === "true";
        return `
          <div class="auto-row-2">
            <button type="button" class="auto-enum-pill${isTrue ? " is-active" : ""}" data-auto-bool="${esc(path)}:1">开启</button>
            <button type="button" class="auto-enum-pill${!isTrue ? " is-active" : ""}" data-auto-bool="${esc(path)}:0">关闭</button>
          </div>
        `;
      }
      if (pdef && Array.isArray(pdef.options) && pdef.options.length) {
        return `
          <select class="auto-select" data-auto-val="${esc(path)}">
            ${pdef.options.map((o) => `<option value="${esc(o.value)}"${String(o.value) === String(curVal) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}
          </select>
        `;
      }
      if (pdef && (pdef.type === "number" || pdef.type === "int" || pdef.type === "float")) {
        return `
          <div style="display:flex;align-items:center;gap:6px">
            <input type="number" class="auto-input" data-auto-val="${esc(path)}" min="${pdef.min ?? ""}" max="${pdef.max ?? ""}" step="${pdef.step || 1}" value="${esc(curVal ?? "")}">
            ${pdef.unit ? `<span class="auto-hint" style="white-space:nowrap;font-weight:700">${esc(pdef.unit)}</span>` : ""}
          </div>
        `;
      }
      return `<input type="text" class="auto-input" data-auto-val="${esc(path)}" value="${esc(Array.isArray(curVal) ? curVal.join(",") : (curVal ?? ""))}" placeholder="参数值">`;
    }

    function deviceSelectHtml(dataAttr, selectedId, writableOnly = false) {
      const devs = (capabilities.devices || []).filter(d => !writableOnly || propsFor(d.device_id,true).length);
      const absent = devs.some(d => d.device_id === selectedId) ? "" : '<option value="" selected disabled>设备不可用，请核对</option>';
      return `<select class="auto-select" ${dataAttr}>${absent}${devs.map((d) => `<option value="${esc(d.device_id)}"${d.device_id === selectedId ? " selected" : ""}>${esc(d.name)}</option>`).join("")}</select>`;
    }

    function propSelectHtml(dataAttr, devId, selectedKey, writableOnly = false) {
      const props = propsFor(devId, writableOnly);
      const absent = props.some(p => p.key === selectedKey) ? "" : '<option value="" selected disabled>请选择可用属性</option>';
      return `<select class="auto-select" ${dataAttr}>${absent}${props.map((p) => `<option value="${esc(p.key)}"${p.key === selectedKey ? " selected" : ""}>${esc(p.label)}</option>`).join("")}</select>`;
    }

    /* ---------------- Views ---------------- */
    function renderListView() {
      const q = searchQuery.trim().toLowerCase();
      const allCats = ["全部", ...ruleCategories()];
      const filtered = rules.filter((r) => {
        if (filterCategory !== "全部" && normalizeCategory(r.category) !== filterCategory) return false;
        if (q) {
          const hay = `${r.name} ${r.description} ${collectInvolvedDevices(r).join(" ")}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      const pendingTasks = summary.pending_tasks || [];
      const lifeTemplates = (capabilities.semantics && Array.isArray(capabilities.semantics.templates))
        ? capabilities.semantics.templates : [];

      let html = `
        <div class="auto-stats-strip">
          <div class="auto-stat"><strong>${summary.total_rules || rules.length}</strong><span>全部场景</span></div>
          <div class="auto-stat"><strong class="is-brand">${summary.enabled_rules ?? rules.filter((r) => r.enabled).length}</strong><span>已启用</span></div>
          <div class="auto-stat"><strong>${pendingTasks.length}</strong><span>运行中延时</span></div>
        </div>

        <div class="auto-search-row">
          <input type="search" class="auto-input" data-auto-search value="${esc(searchQuery)}" placeholder="搜索场景名称或设备...">
          <button type="button" class="auto-btn-ghost" data-auto-act="refresh" style="min-height:40px">刷新</button>
        </div>

        <div class="auto-cat-strip">
          ${allCats.map((c) => `<button type="button" class="auto-cat-pill${filterCategory === c ? " is-active" : ""}" data-auto-cat="${esc(c)}">${esc(c)}</button>`).join("")}
        </div>
      `;

      if (lifeTemplates.length > 0) {
        html += `
          <details class="auto-details" style="margin-bottom:8px">
            <summary>生活场景模板推荐（点击套用编辑，默认不启用）</summary>
            <div class="auto-details-body" style="display:flex;flex-direction:column;gap:8px">
              ${lifeTemplates.map((tpl) => `
                <div class="auto-subcard" style="display:flex;align-items:center;justify-content:space-between;gap:10px">
                  <div style="min-width:0;flex:1">
                    <div style="font-size:13px;font-weight:700">${esc(tpl.name)} <span class="auto-badge">${esc(tpl.category || "推荐")}</span></div>
                    <div class="auto-hint" style="margin-top:2px">${esc(tpl.summary || "")}</div>
                  </div>
                  <button type="button" class="auto-btn-ghost is-brand" data-auto-tpl="${esc(tpl.id)}" style="white-space:nowrap">套用</button>
                </div>
              `).join("")}
            </div>
          </details>
        `;
      }

      if (merges.length > 0) {
        html += `
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag">已合并</span>最近合并记录（可一键撤销）</span>
            </div>
            ${merges
              .slice(0, 3)
              .map(
                (m) => `
                <div class="auto-subcard">
                  <div class="auto-card-head">
                    <div>
                      <strong style="font-size:13px">${esc(m.merged_rule_name)}</strong>
                      <div class="auto-hint">原 ${(m.source_rule_ids || []).length} 条规则已停用并保留历史日志</div>
                    </div>
                    <button type="button" class="auto-btn-ghost is-danger" data-auto-act="revert-merge" data-id="${esc(m.merge_id)}">撤销合并</button>
                  </div>
                </div>
              `
              )
              .join("")}
          </div>
        `;
      }

      if (mergePreview && mergePreview.preview) {
        const pv = mergePreview.preview;
        html += `
          <div class="auto-merge-box">
            <div class="auto-card-head">
              <strong style="font-size:14px">规则合并前后对比</strong>
              <button type="button" class="auto-btn-ghost" data-auto-act="close-merge">关闭</button>
            </div>
            ${
              pv.eligible
                ? `<div><strong>待合并原规则：</strong>${(pv.source_rules || []).map((s) => esc(s.name)).join(" + ")}</div>
                   <div><strong>合并后时段（${(pv.merged_windows || []).length}个 · OR逻辑）：</strong>${(pv.merged_windows || []).map(formatWindowShort).map(esc).join(" 或 ")}</div>
                   ${render24hTimeline(pv.merged_windows || [])}
                   <input type="text" class="auto-input" data-merge-name value="${esc(mergePreview.customName || pv.merged_rule?.name || "")}" placeholder="合并后的规则名称">
                   <span class="auto-hint">确认后将创建新的多时段规则，原规则自动停用并保留全部历史执行日志，支持随时一键撤销。</span>
                   <div class="auto-row-2">
                     <button type="button" class="auto-btn-ghost" data-auto-act="close-merge">取消</button>
                     <button type="button" class="auto-btn-primary" data-auto-act="confirm-merge">确认合并</button>
                   </div>`
                : `<div class="auto-error-box"><strong>以下差异导致不可直接合并为多时段规则：</strong><br>${(pv.reasons || []).map((x) => `• ${esc(x)}`).join("<br>")}</div>`
            }
          </div>
        `;
      }

      if (pendingTasks.length > 0) {
        html += `
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag is-delay">延时中</span>待执行延时任务 (${pendingTasks.length})</span>
            </div>
            ${pendingTasks
              .map(
                (t) => `
                <div class="auto-subcard">
                  <div class="auto-card-head">
                    <div>
                      <strong style="font-size:13px">${esc(deviceName(t.device_id))}</strong>
                      <div class="auto-hint">剩余 ${esc(fmtRemaining(t.scheduled_at))} · 计划 ${esc(fmtTime(t.scheduled_at))}</div>
                    </div>
                    <div style="display:flex;gap:5px">
                      <button type="button" class="auto-btn-ghost" data-auto-act="extend-task" data-id="${esc(t.task_id)}">+5分</button>
                      <button type="button" class="auto-btn-ghost is-danger" data-auto-act="cancel-task" data-id="${esc(t.task_id)}">取消</button>
                    </div>
                  </div>
                </div>
              `
              )
              .join("")}
          </div>
        `;
      }

      if (!filtered.length) {
        html += `
          <div class="auto-empty">
            <strong style="font-size:15px">${rules.length ? "未找到匹配的自动化规则" : "还没有自动化规则"}</strong>
            <span class="auto-hint">支持设备状态联动、跨午夜时间条件、并行执行、延时关闭与只读模拟推演</span>
            <button type="button" class="auto-btn-primary" data-auto-act="new-rule">+ 新建第一条规则</button>
          </div>
        `;
        return html;
      }

      html += `<div class="auto-list">${filtered
        .map((r) => {
          const aid = r.automation_id;
          const st = STATUS_META[r.last_status] || null;
          const stats = r.stats || {};
          const devs = collectInvolvedDevices(r);
          const conflicts = r.conflicts || [];
          const sim = simResults[aid];
          return `
            <article class="auto-card${r.enabled ? "" : " is-disabled"}">
              <div class="auto-card-head">
                <div style="min-width:0;display:flex;flex-direction:column;gap:4px">
                  <h4 class="auto-card-title">${esc(r.name)}</h4>
                  <div class="auto-badges">
                    <span class="auto-badge is-brand">${esc(r.category || "通用")}</span>
                    ${Number(r.priority ?? 50) !== 50 ? `<span class="auto-badge">优先级 ${r.priority}</span>` : ""}
                    ${st ? `<span class="auto-badge ${st.cls}">上次${esc(st.label)}</span>` : ""}
                    ${stats.run_count > 0 ? `<span class="auto-badge">成功率 ${stats.success_rate}% (${stats.run_count}次)</span>` : ""}
                  </div>
                </div>
                <button type="button" class="auto-switch${r.enabled ? " is-on" : ""}" data-auto-act="toggle" data-id="${esc(aid)}" aria-label="启用或停用规则"></button>
              </div>

              <div class="auto-nl-summary">${esc(describeRuleNatural(r, false))}</div>

              ${devs.length ? `<div class="auto-badges">${devs.map((dn) => `<span class="auto-badge">${esc(dn)}</span>`).join("")}</div>` : ""}

              ${renderRelationshipsHtml(r)}

              <div class="auto-meta-row">
                <span>最近触发：${esc(fmtTime(r.last_triggered_at))}</span>
                ${r.diagnostics && r.diagnostics.last_exited_at ? `<span>最近退出：${esc(fmtTime(r.diagnostics.last_exited_at))}</span>` : ""}
                ${(r.pending_tasks || []).length ? `<span class="auto-badge is-warn">延时待执行 ${(r.pending_tasks || []).length}</span>` : ""}
              </div>
              ${
                r.diagnostics
                  ? `<div class="auto-diag-strip">
                      <div class="auto-diag-row">
                        <span class="auto-badge ${r.diagnostics.is_active_linkage ? "is-ok" : (r.diagnostics.manual_takeover ? "is-warn" : "")}">${esc(r.diagnostics.ownership_text || "未联动")}</span>
                        ${r.diagnostics.last_result_text ? `<span class="auto-diag-text">${esc(r.diagnostics.last_result_text)}</span>` : ""}
                      </div>
                      ${r.diagnostics.restore_failure_reason ? `<div class="auto-diag-note is-err">异常提示：${esc(r.diagnostics.restore_failure_reason)}</div>` : ""}
                      ${!r.diagnostics.restore_failure_reason && r.diagnostics.skip_reason ? `<div class="auto-diag-note">未执行说明：${esc(r.diagnostics.skip_reason)}</div>` : ""}
                    </div>`
                  : ""
              }

              ${
                sim
                  ? `<div class="auto-sim-box">
                      <div style="display:flex;justify-content:space-between;align-items:center">
                        <strong>模拟执行推演（只读·未控设备）</strong>
                        <button type="button" class="auto-btn-ghost" data-auto-act="close-sim" data-id="${esc(aid)}" style="min-height:26px;padding:0 7px">收起</button>
                      </div>
                      <div>触发判断：<span class="auto-badge ${sim.triggers_matched ? "is-ok" : ""}">${sim.triggers_matched ? "当前满足" : "当前未触发"}</span> · 附加条件：<span class="auto-badge ${sim.conditions_matched ? "is-ok" : "is-warn"}">${sim.conditions_matched ? "满足" : "未满足"}</span>（${esc(sim.condition_trace || "无")}）</div>
                      <div>预期动作：${(sim.planned_steps || []).map((s) => esc(s.summary)).join(" → ") || "无"}</div>
                      <span class="auto-hint">${esc(sim.note || "")}</span>
                    </div>`
                  : ""
              }

              <div class="auto-card-actions">
                <button type="button" class="auto-btn-ghost is-brand" data-auto-act="simulate" data-id="${esc(aid)}">模拟执行</button>
                <button type="button" class="auto-btn-ghost" data-auto-act="run" data-id="${esc(aid)}">试运行</button>
                <button type="button" class="auto-btn-ghost" data-auto-act="edit" data-id="${esc(aid)}">编辑</button>
                <button type="button" class="auto-btn-ghost" data-auto-act="duplicate" data-id="${esc(aid)}">复制</button>
                <button type="button" class="auto-btn-ghost" data-auto-act="logs" data-id="${esc(aid)}">日志</button>
                <button type="button" class="auto-btn-ghost is-danger" data-auto-act="delete" data-id="${esc(aid)}">删除</button>
              </div>
            </article>
          `;
        })
        .join("")}</div>`;

      return html;
    }

    function renderRelationshipsHtml(rule) {
      const rels = Array.isArray(rule.relationships) ? rule.relationships : [];
      if (!rels.length) return "";
      const aid = rule.automation_id;
      return rels
        .slice(0, 2)
        .map((rel) => {
          if (rel.type === "non_interfering") {
            return `<div class="auto-rel-info">ℹ <strong>互不干扰</strong>：${esc(rel.message)}</div>`;
          }
          if (rel.type === "merge_suggested" || rel.type === "duplicate") {
            const label = rel.type === "merge_suggested" ? "建议合并" : "重复规则";
            return `
              <div class="auto-rel-merge">
                <div><strong>${label}</strong>：${esc(rel.message)}</div>
                <div><button type="button" class="auto-btn-ghost is-brand" data-auto-act="preview-merge" data-ids="${esc(aid)},${esc(rel.other_id)}">查看合并对比</button></div>
              </div>
            `;
          }
          if (rel.type === "hard_conflict") {
            return `<div class="auto-error-box">⛔ <strong>明确冲突</strong>：${esc(rel.message)}</div>`;
          }
          return `<div class="auto-conflict-box">⚠ <strong>潜在冲突</strong>：${esc(rel.message)}</div>`;
        })
        .join("");
    }

    function endControls(d) {
      const {choices,guidance,manualHelp,inspect} = global.SceneEditor;
      const ex = d.exit_conditions, trigger = ex?.triggers?.[0], policy = d.execution_policy;
      const check = (key,label,value) => `<label class="auto-policy-check"><input type="checkbox" data-ed-check="${key}"${value ? " checked" : ""}>${esc(label)}</label>`;
      const target = (kind,a,write) => `<div class="auto-row-2">
        ${deviceSelectHtml(`data-end-field="${kind}:device_id"`,a.device_id,write)}
        ${propSelectHtml(`data-end-field="${kind}:property"`,a.device_id,a.property,write)}
        </div>
        ${write ? "" : `<select class="auto-select" data-end-field="trigger:operator">
          ${[...new Set([a.operator || "EQ",...operatorsForProp(propDefFor(a.device_id,a.property))])]
            .map(op => `<option value="${esc(op)}">${esc(opLabelFor(op))}</option>`).join("")}</select>`}
        ${renderSmartValueControl(kind,a.device_id,a.property,write ? "EQ" : a.operator,a.value)}
        ${write && d.endMode === "custom" ? check(kind+"Guard","仅恢复本场景改变的状态",a.require_ownership) : ""}`;
      const risk = inspect(wireDraft(d),capabilities);
      return `<div class="auto-section" data-ending>
        <span class="auto-section-title"><span class="auto-step-tag is-delay">第4步</span>场景结束后如何处理</span>
        <div class="auto-strategy" role="group" aria-label="场景结束后如何处理">
          ${Object.entries(choices).map(([key,label]) => `<button type="button" data-end-mode="${key}" aria-pressed="${d.endMode === key}">${esc(label)}</button>`).join("")}
        </div>
        <span class="auto-hint">${esc(guidance[d.endMode])}</span>
        ${check("respectManual","手动操作优先（推荐）",policy.respect_manual_override !== false)}
        <span class="auto-hint">${esc(manualHelp)}</span>
        ${risk.errors.length ? `<div class="auto-error-box" role="alert">${esc(risk.errors.join("；"))}</div>` : ""}
        ${risk.warnings.length ? `<div class="auto-conflict-box">${esc(risk.warnings.join("；"))}</div>` : ""}
        ${d.endMode !== "keep" && !d.lockActions ? check("delayEnabled","延时执行结束动作",d.delayEnabled) : ""}
        ${d.delayEnabled && !d.lockActions ? `<div class="auto-subcard">
          <div class="auto-enum-pills">${[60,300,600,1800].map(s => `<button type="button" class="auto-enum-pill${d.delay.delay_seconds === s ? " is-active" : ""}" data-ed-delay-sec="${s}">${s / 60}分钟</button>`).join("")}</div>
          <label class="auto-hint">延时（秒）<input type="number" min="1" max="86400" class="auto-input" data-ed-field="delaySeconds" value="${esc(d.delay.delay_seconds)}"></label>
          ${target("delay",d.delay.then_actions[0],true)}
        </div>` : ""}
        ${d.endMode !== "keep" && !d.lockExit ? check("exitEnabled","满足退出条件时结束",ex?.enabled) : ""}
        ${ex?.enabled && !d.lockExit ? `<div class="auto-subcard">
          <strong>退出条件</strong>${target("trigger",trigger,false)}
          <strong>结束动作</strong>${target("exit",ex.actions[0],true)}
          ${check("verify","结束前复核设备状态",ex.verify_real_state !== false)}
          ${check("cancelDelayed","取消尚未执行的延时",ex.cancel_delayed_tasks !== false)}
        </div>` : ""}
      </div>`;
    }

    function renderEditorView() {
      const d = draft;
      const policy = d.execution_policy;
      const twOverlapWarn = !d.lockConditions && d.useTimeRange ? detectLocalWindowOverlap(d.timeWindows) : "";
      const locked = [d.lockConditions && "附加条件",d.lockActions && "动作流程",d.lockExit && "退出条件"].filter(Boolean);

      let valBox = "";
      if (validationFeedback) {
        const errs = validationFeedback.errors || [];
        const warns = validationFeedback.warnings || [];
        if (errs.length) {
          valBox += `<div class="auto-error-box"><strong>请先修正以下问题：</strong><br>${errs.map((e) => `• ${esc(e.message)}`).join("<br>")}</div>`;
        }
        if (warns.length) {
          valBox += `<div class="auto-conflict-box"><strong>规则提醒：</strong><br>${warns.map((w) => `• ${esc(w.message)}`).join("<br>")}</div>`;
        }
      }

      return `
        <div class="auto-editor">
          <div class="auto-preview-banner">
            <div style="font-size:11px;opacity:0.8;margin-bottom:3px">规则自然语言预览（实时更新）</div>
            <span data-preview>${esc(describeRuleNatural(d, true))}</span>
          </div>
          ${locked.length ? `<div class="auto-conflict-box">${esc(locked.join("、"))}含高级配置，将原样保留。请在 PC 管理后台编辑这些步骤；此处可改名并保存。</div>` : ""}

          ${valBox}

          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title">场景名称与分类</span>
            </div>
            <input type="text" class="auto-input" data-ed-field="name" value="${esc(d.name)}" placeholder="给场景起个生活化名称（如 洗澡前自动准备热水）" maxlength="80">
            <label class="auto-policy-check"><input type="checkbox" data-ed-check="enabled"${d.enabled ? " checked" : ""}>启用规则</label>
            <div class="auto-row-2">
              <select class="auto-select" data-ed-field="category">
                ${ruleCategories().map((c) => `<option value="${esc(c)}"${normalizeCategory(d.category) === c ? " selected" : ""}>场景分类：${esc(c)}</option>`).join("")}
              </select>
              <select class="auto-select" data-ed-field="priority">
                <option value="90"${Number(d.priority) >= 80 ? " selected" : ""}>优先级：高</option>
                <option value="50"${Number(d.priority) >= 30 && Number(d.priority) < 80 ? " selected" : ""}>优先级：普通</option>
                <option value="10"${Number(d.priority) < 30 ? " selected" : ""}>优先级：低</option>
              </select>
            </div>
          </div>

          <!-- 1. 什么时候执行 -->
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag">第1步</span>什么时候执行</span>
              <button type="button" class="auto-btn-ghost" data-ed-act="add-trig">+ 添加触发</button>
            </div>
            ${d.triggers
              .map((t, idx) => {
                const pdef = propDefFor(t.device_id, t.property);
                const sem = semProp(t.device_id, t.property);
                const ops = operatorsForProp(pdef);
                return `
                  <div class="auto-subcard">
                    <div class="auto-card-head">
                      <select class="auto-select" data-trig-field="${idx}:type" style="flex:1">
                        <option value="device_state"${t.type === "device_state" ? " selected" : ""}>当设备状态或模式变化时</option>
                        <option value="sensor_value"${t.type === "sensor_value" ? " selected" : ""}>当传感器数值变化时</option>
                        <option value="time"${t.type === "time" || t.type === "schedule" ? " selected" : ""}>到指定时间点时</option>
                        <option value="device_online"${t.type === "device_online" ? " selected" : ""}>当设备恢复在线时</option>
                        <option value="device_offline"${t.type === "device_offline" ? " selected" : ""}>当设备掉线离线时</option>
                      </select>
                      ${d.triggers.length > 1 ? `<button type="button" class="auto-btn-ghost is-danger" data-ed-act="del-trig" data-idx="${idx}">删除</button>` : ""}
                    </div>
                    ${
                      t.type === "time" || t.type === "schedule"
                        ? `<input type="time" class="auto-input" data-trig-field="${idx}:at_time" value="${esc(t.at_time || "21:00")}">
                           <div class="auto-enum-pills">
                             ${WEEKDAYS_SHORT.map((lbl, wi) => {
                               const iso = wi + 1;
                               const on = (t.weekdays || []).includes(iso);
                               return `<button type="button" class="auto-enum-pill${on ? " is-active" : ""}" data-trig-wd="${idx}:${iso}">周${lbl}</button>`;
                             }).join("")}
                           </div>`
                        : t.type === "device_online" || t.type === "device_offline"
                        ? deviceSelectHtml(`data-trig-field="${idx}:device_id"`, t.device_id, false)
                        : `<div class="auto-row-2">
                             ${deviceSelectHtml(`data-trig-field="${idx}:device_id"`, t.device_id, false)}
                             ${propSelectHtml(`data-trig-field="${idx}:property"`, t.device_id, t.property, false)}
                           </div>
                           <div class="auto-row-2">
                             <select class="auto-select" data-trig-field="${idx}:operator">
                               ${ops.map((op) => `<option value="${op}"${t.operator === op ? " selected" : ""}>${esc(opLabelFor(op, t.on_enter_only === false ? "state" : "event"))}</option>`).join("")}
                             </select>
                             <select class="auto-select" data-trig-field="${idx}:on_enter_only">
                               <option value="true"${t.on_enter_only !== false ? " selected" : ""}>刚变为该状态时触发（推荐）</option>
                               <option value="false"${t.on_enter_only === false ? " selected" : ""}>只要处于该状态就触发</option>
                             </select>
                           </div>
                           ${renderSmartValueControl(`trig.${idx}`, t.device_id, t.property, t.operator, t.value)}
                           ${sem && sem.hint ? `<span class="auto-hint">💡 ${esc(sem.hint)}</span>` : ""}`
                    }
                  </div>
                `;
              })
              .join("")}
          </div>

          <!-- 2. 在哪些时间生效 & 还需要满足什么条件 -->
          ${d.lockConditions ? "" : `
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag is-cond">第2步</span>生效时间与附加条件（可选）</span>
              <div style="display:flex;gap:5px">
                <button type="button" class="auto-enum-pill${d.conditionLogic === "AND" ? " is-active" : ""}" data-ed-logic="AND" style="min-height:30px;padding:0 8px">全部满足</button>
                <button type="button" class="auto-enum-pill${d.conditionLogic === "OR" ? " is-active" : ""}" data-ed-logic="OR" style="min-height:30px;padding:0 8px">满足任一</button>
              </div>
            </div>
            <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;font-weight:600">
              <span>仅在指定时间段内生效（支持多时段）</span>
              <input type="checkbox" data-ed-check="useTimeRange"${d.useTimeRange ? " checked" : ""} style="width:19px;height:19px;accent-color:var(--ds-brand-fill,#0066cc)">
            </label>
            ${
              d.useTimeRange
                ? `${render24hTimeline(d.timeWindows)}
                   ${twOverlapWarn ? `<div class="auto-conflict-box">⚠ ${esc(twOverlapWarn)}</div>` : ""}
                   ${(d.timeWindows || [])
                     .map((w, wi) => {
                       const isCross = w.start_time > w.end_time;
                       const isAllDay = w.start_time === w.end_time;
                       const preset = w.showCustomDays ? "custom" : repeatPresetOf(w.weekdays);
                       return `
                         <div class="auto-tw-card${w.enabled === false ? " is-off" : ""}">
                           <div class="auto-card-head" style="align-items:center">
                             <input type="text" class="auto-input" data-tw-field="${wi}:name" value="${esc(w.name || "")}" placeholder="时段名称（如 夜间洗浴）" maxlength="40" style="flex:1;min-height:36px">
                             <button type="button" class="auto-switch${w.enabled !== false ? " is-on" : ""}" data-tw-toggle="${wi}" aria-label="启停时间段"></button>
                           </div>
                           <div class="auto-row-2">
                             <input type="time" class="auto-input" data-tw-field="${wi}:start_time" value="${esc(w.start_time || "21:00")}">
                             <input type="time" class="auto-input" data-tw-field="${wi}:end_time" value="${esc(w.end_time || "01:00")}">
                           </div>
                           <div class="auto-badges">
                             ${isAllDay ? '<span class="auto-badge is-brand">全天 24 小时</span>' : isCross ? `<span class="auto-badge is-brand">跨午夜 · 次日 ${esc(w.end_time)} 结束</span>` : '<span class="auto-badge">当日时段（含开始、不含结束）</span>'}
                           </div>
                           <div class="auto-enum-pills">
                             <button type="button" class="auto-enum-pill${preset === "daily" ? " is-active" : ""}" data-tw-preset="${wi}:daily">每天</button>
                             <button type="button" class="auto-enum-pill${preset === "workdays" ? " is-active" : ""}" data-tw-preset="${wi}:workdays">工作日</button>
                             <button type="button" class="auto-enum-pill${preset === "weekends" ? " is-active" : ""}" data-tw-preset="${wi}:weekends">周末</button>
                             <button type="button" class="auto-enum-pill${preset === "custom" ? " is-active" : ""}" data-tw-preset="${wi}:custom">自定义</button>
                           </div>
                           ${
                             preset === "custom"
                               ? `<div class="auto-enum-pills">
                                    ${WEEKDAYS_SHORT.map((lbl, di) => {
                                      const iso = di + 1;
                                      const on = (w.weekdays || []).includes(iso);
                                      return `<button type="button" class="auto-enum-pill${on ? " is-active" : ""}" data-tw-wd="${wi}:${iso}">周${lbl}</button>`;
                                    }).join("")}
                                  </div>`
                               : ""
                           }
                           <div style="display:flex;gap:6px;justify-content:flex-end">
                             <button type="button" class="auto-btn-ghost" data-tw-act="dup" data-idx="${wi}">复制时段</button>
                             ${(d.timeWindows || []).length > 1 ? `<button type="button" class="auto-btn-ghost is-danger" data-tw-act="del" data-idx="${wi}">删除</button>` : ""}
                           </div>
                         </div>
                       `;
                     })
                     .join("")}
                   <button type="button" class="auto-btn-ghost is-brand" data-tw-act="add">+ 添加生效时间段</button>`
                : ""
            }
            ${(d.extraConditions || [])
              .map((c, cidx) => {
                const pdef = propDefFor(c.device_id, c.property);
                const ops = operatorsForProp(pdef);
                return `
                  <div class="auto-subcard">
                    <div class="auto-row-2">
                      ${deviceSelectHtml(`data-cond-field="${cidx}:device_id"`, c.device_id, false)}
                      ${propSelectHtml(`data-cond-field="${cidx}:property"`, c.device_id, c.property, false)}
                    </div>
                    <div class="auto-card-head">
                      <select class="auto-select" data-cond-field="${cidx}:operator" style="flex:1">
                        ${ops.map((op) => `<option value="${op}"${c.operator === op ? " selected" : ""}>${esc(opLabelFor(op, "state"))}</option>`).join("")}
                      </select>
                      <button type="button" class="auto-btn-ghost is-danger" data-ed-act="del-cond" data-idx="${cidx}">删除</button>
                    </div>
                    ${renderSmartValueControl(`cond.${cidx}`, c.device_id, c.property, c.operator, c.value)}
                  </div>
                `;
              })
              .join("")}
            <button type="button" class="auto-btn-ghost" data-ed-act="add-cond">+ 添加设备状态条件</button>
          </div>`}

          <!-- 3. 自动帮我做什么 -->
          ${d.lockActions ? "" : `
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag">第3步</span>自动帮我做什么</span>
              <button type="button" class="auto-btn-ghost" data-ed-act="add-act">+ 添加动作</button>
            </div>
            ${d.actions
              .map((a, aidx) => {
                const isScene = a.type === "execute_scene";
                const isNotify = a.type === "notify";
                const isPar = a.type === "parallel";
                const isSimplePow = a.type === "device_on" || a.type === "device_off";
                return `
                  <div class="auto-subcard">
                    <div class="auto-card-head">
                      <select class="auto-select" data-act-field="${aidx}:type" style="flex:1">
                        <option value="device_set_value"${a.type === "device_set_value" || a.type === "device_set_mode" ? " selected" : ""}>设置设备参数</option>
                        <option value="device_on"${a.type === "device_on" ? " selected" : ""}>开启设备</option>
                        <option value="device_off"${a.type === "device_off" ? " selected" : ""}>关闭设备</option>
                        <option value="parallel"${isPar ? " selected" : ""}>并行控制多设备</option>
                        <option value="execute_scene"${isScene ? " selected" : ""}>执行智能场景</option>
                        <option value="notify"${isNotify ? " selected" : ""}>发送飞书通知</option>
                      </select>
                      ${aidx > 0 ? `<button type="button" class="auto-btn-ghost" data-ed-act="move-act" data-idx="${aidx}:-1">↑</button>` : ""}
                      ${d.actions.length > 1 ? `<button type="button" class="auto-btn-ghost is-danger" data-ed-act="del-act" data-idx="${aidx}">删</button>` : ""}
                    </div>
                    ${
                      isScene
                        ? `<select class="auto-select" data-act-field="${aidx}:scene_id">${(capabilities.scenes || []).map((s) => `<option value="${esc(s.id)}"${s.id === a.scene_id ? " selected" : ""}>${esc(s.name)}</option>`).join("")}</select>`
                        : isNotify
                        ? `<input type="text" class="auto-input" data-act-field="${aidx}:title" value="${esc(a.title || "")}" placeholder="通知标题">
                           <input type="text" class="auto-input" data-act-field="${aidx}:message" value="${esc(a.message || "")}" placeholder="通知正文内容">`
                        : isPar
                        ? `${(a.actions || []).map((sa, sidx) => `<div class="auto-row-2">${deviceSelectHtml(`data-par-field="${aidx}:${sidx}:device_id"`, sa.device_id, true)}<select class="auto-select" data-par-field="${aidx}:${sidx}:type"><option value="device_off"${sa.type === "device_off" ? " selected" : ""}>关闭</option><option value="device_on"${sa.type === "device_on" ? " selected" : ""}>开启</option></select></div>`).join("")}
                           <button type="button" class="auto-btn-ghost" data-ed-act="add-par-sub" data-idx="${aidx}">+ 添加并行设备</button>`
                        : isSimplePow
                        ? deviceSelectHtml(`data-act-field="${aidx}:device_id"`, a.device_id, true)
                        : `<div class="auto-row-2">
                             ${deviceSelectHtml(`data-act-field="${aidx}:device_id"`, a.device_id, true)}
                             ${propSelectHtml(`data-act-field="${aidx}:property"`, a.device_id, a.property, true)}
                           </div>
                           ${renderSmartValueControl(`act.${aidx}`, a.device_id, a.property, "EQ", a.value)}`
                    }
                    ${!isScene && !isNotify && !isPar ? `<label class="auto-policy-check"><input type="checkbox" data-claim="${aidx}"${a.claim_ownership ? " checked" : ""}>记录本场景改变的状态</label>` : ""}
                  </div>
                `;
              })
              .join("")}
          </div>`}

          ${endControls(d)}
          <details class="auto-details">
            <summary>高级设置（防抖冷却 / 重试 / 控制权）</summary>
            <div class="auto-details-body">
              <div class="auto-row-2">
                <label class="auto-hint">冷却防抖（秒）<input type="number" min="0" max="3600" class="auto-input" data-ed-field="cooldown_seconds" value="${esc(policy.cooldown_seconds ?? 5)}"></label>
                <label class="auto-hint">失败重试次数<input type="number" min="0" max="3" class="auto-input" data-ed-field="max_retries" value="${esc(policy.max_retries ?? 1)}"></label>
              </div>
              <label class="auto-policy-check"><input type="checkbox" data-ed-check="tracking"${policy.ownership_tracking !== false ? " checked" : ""}>跟踪设备控制权</label>
            </div>
          </details>

          <div class="auto-editor-bar">
            <button type="button" class="auto-btn-ghost" data-ed-act="cancel">取消</button>
            <button type="button" class="auto-btn-primary" data-ed-act="save"${busy ? " disabled" : ""}>${busy ? "保存中…" : "保存规则"}</button>
          </div>
        </div>
      `;
    }

    const RUN_RESULT_META = {
      running: { label: "执行中", cls: "info" },
      waiting: { label: "等待执行", cls: "info" },
      completed: { label: "正常完成", cls: "ok" },
      early_completed: { label: "提前完成", cls: "ok" },
      noop: { label: "无需操作", cls: "" },
      manual_override: { label: "手动接管", cls: "warn" },
      partial_failed: { label: "部分失败", cls: "warn" },
      failed: { label: "执行失败", cls: "err" },
    };

    function fmtDuration(sec) {
      if (typeof sec !== "number" || !isFinite(sec)) return "";
      if (sec < 60) return `${Math.round(sec)}秒`;
      const m = Math.floor(sec / 60);
      const s = Math.round(sec % 60);
      return s > 0 ? `${m}分${s}秒` : `${m}分钟`;
    }

    function renderLogsView() {
      const filtered = logs.filter((r) => {
        if (logFilter.automation_id && r.automation_id !== logFilter.automation_id) return false;
        if (logFilter.status && (r.result_code || r.status) !== logFilter.status) return false;
        return true;
      });
      return `
        <div class="auto-row-2">
          <select class="auto-select" data-log-filter="automation_id">
            <option value="">全部规则</option>
            ${rules.map((r) => `<option value="${esc(r.automation_id)}"${logFilter.automation_id === r.automation_id ? " selected" : ""}>${esc(r.name)}</option>`).join("")}
          </select>
          <select class="auto-select" data-log-filter="status">
            <option value="">全部结果</option>
            <option value="completed"${logFilter.status === "completed" ? " selected" : ""}>正常完成</option>
            <option value="early_completed"${logFilter.status === "early_completed" ? " selected" : ""}>提前完成</option>
            <option value="waiting"${logFilter.status === "waiting" ? " selected" : ""}>等待执行</option>
            <option value="noop"${logFilter.status === "noop" ? " selected" : ""}>无需操作</option>
            <option value="manual_override"${logFilter.status === "manual_override" ? " selected" : ""}>手动接管</option>
            <option value="partial_failed"${logFilter.status === "partial_failed" ? " selected" : ""}>部分失败</option>
            <option value="failed"${logFilter.status === "failed" ? " selected" : ""}>执行失败</option>
          </select>
        </div>
        ${
          filtered.length
            ? `<div class="auto-list">${filtered
                .map((r) => {
                  const rcode = r.result_code || "completed";
                  const st = RUN_RESULT_META[rcode] || { label: r.result_label || rcode, cls: "" };
                  const dur = fmtDuration(r.duration_seconds);
                  const steps = Array.isArray(r.steps) ? r.steps : [];
                  const det = r.details || {};
                  const rawLogs = Array.isArray(det.raw_logs) ? det.raw_logs : [];
                  return `
                    <article class="auto-card" style="padding:11px 13px;gap:6px">
                      <div class="auto-card-head">
                        <strong style="font-size:13px">${esc(r.automation_name || r.automation_id)}</strong>
                        <span class="auto-badge ${st.cls}">${esc(r.result_label || st.label)}</span>
                      </div>
                      <div class="auto-badges">
                        <span class="auto-hint">${esc(fmtTime(r.started_at))}</span>
                        ${dur ? `<span class="auto-badge">耗时 ${esc(dur)}</span>` : ""}
                      </div>
                      <div class="auto-nl-summary" style="font-size:12px">
                        ${steps.map((s) => `<div>• ${esc(s)}</div>`).join("")}
                        ${r.issue_reason ? `<div class="auto-hint" style="margin-top:3px;color:var(--warn,#d97706)">提示：${esc(r.issue_reason)}</div>` : ""}
                      </div>
                      <details class="auto-details">
                        <summary class="auto-hint" style="cursor:pointer;font-size:11px">展开执行详情（${esc(r.run_id || "")} · v${esc(r.rule_version || 1)}）</summary>
                        <div class="auto-hint auto-log-detail" style="margin-top:4px;font-size:11px;line-height:1.5">
                          <div>执行编号：${esc(det.execution_id || r.run_id || "-")} · 规则版本：v${esc(det.rule_version || r.rule_version || 1)}</div>
                          ${det.reason_codes && det.reason_codes.length ? `<div>原因码：${esc(det.reason_codes.join(", "))}</div>` : ""}
                          ${det.owned_resources && det.owned_resources.length ? `<div>控制权资源：${esc(det.owned_resources.join(", "))}</div>` : ""}
                          ${rawLogs.map((lg) => `<div>[${esc(fmtTime(lg.created_at))}] ${esc(PHASE_LABELS[lg.phase] || lg.phase)} · ${esc(lg.summary || "")}</div>`).join("")}
                        </div>
                      </details>
                    </article>
                  `;
                })
                .join("")}</div>`
            : `<div class="auto-empty"><strong>暂无执行记录</strong><span class="auto-hint">每次场景触发、延时恢复、提前结束与手动接管都会按完整轮次聚合记录</span></div>`
        }
      `;
    }

    function render() {
      const prevScrollY = typeof global.scrollY === "number" ? global.scrollY : 0;
      const prevDetails = Array.from(container.querySelectorAll("details.auto-details")).map((x) => x.open);
      container.innerHTML = `
        <div class="auto-panel">
          <div class="auto-topbar">
            <div class="auto-subtabs" role="tablist">
              <button type="button" class="auto-subtab${mode !== "logs" ? " is-active" : ""}" data-auto-mode="list">规则列表</button>
              <button type="button" class="auto-subtab${mode === "logs" ? " is-active" : ""}" data-auto-mode="logs">执行日志</button>
            </div>
            ${mode === "editor" ? `<button type="button" class="auto-btn-ghost" data-ed-act="cancel">返回列表</button>` : `<button type="button" class="auto-btn-primary" data-auto-act="new-rule">+ 新建规则</button>`}
          </div>
          ${mode === "editor" ? renderEditorView() : mode === "logs" ? renderLogsView() : renderListView()}
        </div>
      `;
      const nextDetails = container.querySelectorAll("details.auto-details");
      prevDetails.forEach((wasOpen, i) => {
        if (nextDetails[i] && wasOpen) nextDetails[i].open = true;
      });
      if (mode === "editor" && prevScrollY > 0 && typeof global.scrollTo === "function") {
        global.scrollTo(0, prevScrollY);
      }
    }

    /* ---------------- Event Delegation (Bound Once) ---------------- */
    function resolvePathTarget(path) {
      if (!draft) return null;
      const [kind, idxStr] = path.split(".");
      const idx = Number(idxStr);
      if (kind === "trig") return { obj: draft.triggers[idx], key: "value", devId: draft.triggers[idx]?.device_id, propKey: draft.triggers[idx]?.property };
      if (kind === "cond") return { obj: draft.extraConditions[idx], key: "value", devId: draft.extraConditions[idx]?.device_id, propKey: draft.extraConditions[idx]?.property };
      if (kind === "act") return { obj: draft.actions[idx], key: "value", devId: draft.actions[idx]?.device_id, propKey: draft.actions[idx]?.property };
      const obj = kind === "delay" ? draft.delay?.then_actions[0] : kind === "trigger"
        ? draft.exit_conditions?.triggers[0] : kind === "exit" ? draft.exit_conditions?.actions[0] : null;
      if (obj) return {obj,key:"value",devId:obj.device_id,propKey:obj.property};
      return null;
    }

    function coerceVal(raw, pdef) {
      if (pdef && pdef.type === "bool") return raw === true || raw === "true" || raw === "1";
      if (pdef && (pdef.type === "number" || pdef.type === "int" || pdef.type === "float" || pdef.type === "enum")) {
        const n = Number(raw);
        if (Number.isFinite(n) && String(raw).trim() !== "") return n;
      }
      return raw;
    }

    container.addEventListener("click", async (ev) => {
      const modeBtn = ev.target.closest("[data-auto-mode]");
      if (modeBtn) {
        mode = modeBtn.dataset.autoMode;
        if (mode === "logs") await loadLogs();
        render();
        return;
      }
      const catBtn = ev.target.closest("[data-auto-cat]");
      if (catBtn) { filterCategory = catBtn.dataset.autoCat; render(); return; }

      const tplBtn = ev.target.closest("[data-auto-tpl]");
      if (tplBtn) {
        const tid = tplBtn.dataset.autoTpl;
        const list = (capabilities.semantics && Array.isArray(capabilities.semantics.templates)) ? capabilities.semantics.templates : [];
        const tpl = list.find((x) => x.id === tid);
        if (tpl && tpl.rule) {
          editingId = null;
          validationFeedback = null;
          draft = ruleToDraft(tpl.rule);
          draft.enabled = false;
          mode = "editor";
          render();
          if (showToast) showToast(`已套用「${tpl.name}」模板（默认停用，请确认后保存）`);
        }
        return;
      }

      const actBtn = ev.target.closest("[data-auto-act]");
      if (actBtn) {
        const act = actBtn.dataset.autoAct;
        const id = actBtn.dataset.id || "";
        if (act === "new-rule") {
          editingId = null;
          validationFeedback = null;
          draft = makeEmptyDraft();
          mode = "editor";
          render();
        } else if (act === "refresh") {
          await load();
          if (showToast) showToast("已刷新自动化规则");
        } else if (act === "edit") {
          const r = rules.find((x) => x.automation_id === id);
          if (r) { editingId = id; validationFeedback = null; draft = ruleToDraft(r); mode = "editor"; render(); }
        } else if (act === "logs") {
          logFilter.automation_id = id;
          mode = "logs";
          await loadLogs();
          render();
        } else if (act === "close-sim") {
          delete simResults[id];
          render();
        } else if (act === "simulate") {
          try {
            const res = await api(`/api/automations/${encodeURIComponent(id)}/simulate`, { method: "POST", headers: headers ? headers() : {} });
            simResults[id] = res;
            render();
          } catch (e) {
            if (showToast) showToast(e?.message || "模拟执行失败");
          }
        } else if (act === "run") {
          try {
            await api(`/api/automations/${encodeURIComponent(id)}/run`, { method: "POST", headers: headers ? headers() : {} });
            if (showToast) showToast("已触发试运行");
            await load();
          } catch (e) {
            if (showToast) showToast(e?.message || "试运行失败");
          }
        } else if (act === "toggle") {
          const r = rules.find((x) => x.automation_id === id);
          if (!r) return;
          try {
            await api(`/api/automations/${encodeURIComponent(id)}`, { method: "PUT", headers: jsonHeaders(), body: JSON.stringify({enabled:!r.enabled,expected_version:r.version}) });
            await load();
            if (showToast) showToast(!r.enabled ? "规则已启用" : "规则已停用");
          } catch (e) {
            if (showToast) showToast(errMsg(e, "切换失败"));
          }
        } else if (act === "duplicate") {
          try {
            await api(`/api/automations/${encodeURIComponent(id)}/duplicate`, { method: "POST", headers: headers ? headers() : {} });
            await load();
            if (showToast) showToast("已复制规则（默认停用）");
          } catch (e) {
            if (showToast) showToast(e?.message || "复制失败");
          }
        } else if (act === "delete") {
          const r = rules.find((x) => x.automation_id === id);
          if (typeof global.confirm === "function" && !global.confirm(`确认删除自动化规则「${r ? r.name : ""}」？`)) return;
          try {
            await api(`/api/automations/${encodeURIComponent(id)}`, { method: "DELETE", headers: headers ? headers() : {} });
            await load();
            if (showToast) showToast("规则已删除");
          } catch (e) {
            if (showToast) showToast(e?.message || "删除失败");
          }
        } else if (act === "cancel-task") {
          await api(`/api/automations/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST", headers: headers ? headers() : {} });
          await load();
          if (showToast) showToast("已取消延时任务");
        } else if (act === "extend-task") {
          await api(`/api/automations/tasks/${encodeURIComponent(id)}/extend`, { method: "POST", headers: jsonHeaders(), body: JSON.stringify({ extend_seconds: 300 }) });
          await load();
          if (showToast) showToast("延时任务已延长 5 分钟");
        } else if (act === "preview-merge") {
          const ids = (actBtn.dataset.ids || "").split(",").filter(Boolean);
          if (ids.length >= 2) {
            try {
              const pv = await api("/api/automations/merge/preview", {
                method: "POST",
                headers: jsonHeaders(),
                body: JSON.stringify({ rule_ids: ids }),
              });
              mergePreview = { rule_ids: ids, preview: pv, customName: pv?.merged_rule?.name || "" };
              render();
            } catch (e) {
              if (showToast) showToast(errMsg(e, "生成合并预览失败"));
            }
          }
        } else if (act === "close-merge") {
          mergePreview = null;
          render();
        } else if (act === "confirm-merge") {
          if (!mergePreview) return;
          try {
            await api("/api/automations/merge/apply", {
              method: "POST",
              headers: jsonHeaders(),
              body: JSON.stringify({ rule_ids: mergePreview.rule_ids, name: mergePreview.customName || undefined }),
            });
            mergePreview = null;
            if (showToast) showToast("已合并为多时段规则，原规则已保留历史并可随时撤销");
            await load();
          } catch (e) {
            if (showToast) showToast(errMsg(e, "合并失败"));
          }
        } else if (act === "revert-merge") {
          if (typeof global.confirm === "function" && !global.confirm("确认撤销本次合并并恢复原规则？")) return;
          try {
            await api(`/api/automations/merge/${encodeURIComponent(id)}/revert`, { method: "POST", headers: headers ? headers() : {} });
            if (showToast) showToast("已撤销合并并恢复原规则");
            await load();
          } catch (e) {
            if (showToast) showToast(e?.message || "撤销失败");
          }
        }
        return;
      }

      if (!draft) return;

      const endMode = ev.target.closest("[data-end-mode]");
      if (endMode) { applyEndMode(endMode.dataset.endMode); return; }

      // Multi-time-window controls
      const twToggle = ev.target.closest("[data-tw-toggle]");
      if (twToggle) {
        const w = draft.timeWindows[Number(twToggle.dataset.twToggle)];
        if (w) { w.enabled = w.enabled === false ? true : false; render(); }
        return;
      }
      const twPreset = ev.target.closest("[data-tw-preset]");
      if (twPreset) {
        const [iStr, preset] = twPreset.dataset.twPreset.split(":");
        const w = draft.timeWindows[Number(iStr)];
        if (w) {
          if (preset === "daily") { w.weekdays = [1, 2, 3, 4, 5, 6, 7]; w.showCustomDays = false; }
          else if (preset === "workdays") { w.weekdays = [1, 2, 3, 4, 5]; w.showCustomDays = false; }
          else if (preset === "weekends") { w.weekdays = [6, 7]; w.showCustomDays = false; }
          else { w.showCustomDays = true; }
          render();
        }
        return;
      }
      const twWd = ev.target.closest("[data-tw-wd]");
      if (twWd) {
        const [iStr, isoStr] = twWd.dataset.twWd.split(":");
        const w = draft.timeWindows[Number(iStr)];
        const iso = Number(isoStr);
        if (w) {
          w.weekdays = w.weekdays || [];
          if (w.weekdays.includes(iso)) {
            if (w.weekdays.length > 1) w.weekdays = w.weekdays.filter((x) => x !== iso);
          } else w.weekdays.push(iso);
          w.showCustomDays = true;
          render();
        }
        return;
      }
      const twAct = ev.target.closest("[data-tw-act]");
      if (twAct) {
        const a = twAct.dataset.twAct;
        const idx = Number(twAct.dataset.idx);
        if (a === "add") {
          draft.timeWindows.push({
            id: `tw_${Date.now().toString(36)}`,
            name: `时段${draft.timeWindows.length + 1}`,
            enabled: true,
            start_time: "06:30",
            end_time: "08:30",
            weekdays: [1, 2, 3, 4, 5, 6, 7],
            showCustomDays: false,
          });
          render();
        } else if (a === "dup") {
          const src = draft.timeWindows[idx];
          if (src) {
            draft.timeWindows.splice(idx + 1, 0, {
              ...src,
              id: `tw_${Date.now().toString(36)}`,
              name: `${src.name || "时段"}（副本）`,
              weekdays: [...(src.weekdays || [1, 2, 3, 4, 5, 6, 7])],
            });
            render();
          }
        } else if (a === "del" && draft.timeWindows.length > 1) {
          draft.timeWindows.splice(idx, 1);
          render();
        }
        return;
      }

      // Editor button actions
      const logicBtn = ev.target.closest("[data-ed-logic]");
      if (logicBtn) { draft.conditionLogic = logicBtn.dataset.edLogic; render(); return; }

      const delayPreset = ev.target.closest("[data-ed-delay-sec]");
      if (delayPreset) { draft.delay.delay_seconds = Number(delayPreset.dataset.edDelaySec); render(); return; }

      const wdBtn = ev.target.closest("[data-trig-wd]");
      if (wdBtn) {
        const [idxStr, isoStr] = wdBtn.dataset.trigWd.split(":");
        const trig = draft.triggers[Number(idxStr)];
        const iso = Number(isoStr);
        trig.weekdays = trig.weekdays || [];
        if (trig.weekdays.includes(iso)) {
          if (trig.weekdays.length > 1) trig.weekdays = trig.weekdays.filter((x) => x !== iso);
        } else trig.weekdays.push(iso);
        render();
        return;
      }

      const multiBtn = ev.target.closest("[data-auto-multi]");
      if (multiBtn) {
        const [path, rawVal] = multiBtn.dataset.autoMulti.split("::");
        const target = resolvePathTarget(path);
        if (target && target.obj) {
          const pdef = propDefFor(target.devId, target.propKey);
          const v = coerceVal(rawVal, pdef);
          const cur = Array.isArray(target.obj[target.key]) ? [...target.obj[target.key]] : [];
          const existsIdx = cur.findIndex((x) => String(x) === String(v));
          if (existsIdx >= 0) cur.splice(existsIdx, 1);
          else cur.push(v);
          target.obj[target.key] = cur;
          render();
        }
        return;
      }

      const boolBtn = ev.target.closest("[data-auto-bool]");
      if (boolBtn) {
        const [path, vStr] = boolBtn.dataset.autoBool.split(":");
        const target = resolvePathTarget(path);
        if (target && target.obj) { target.obj[target.key] = vStr === "1"; render(); }
        return;
      }

      const edAct = ev.target.closest("[data-ed-act]");
      if (edAct) {
        const a = edAct.dataset.edAct;
        const idx = Number(edAct.dataset.idx);
        if (a === "cancel") { mode = "list"; draft = null; editingId = null; validationFeedback = null; render(); }
        else if (a === "add-trig") {
          const d0 = capabilities.devices?.[0]?.device_id || "";
          const p0 = propsFor(d0, false)[0];
          draft.triggers.push({ type: "device_state", device_id: d0, property: p0 ? p0.key : "mode", operator: "EQ", value: defaultValForProp(p0, "EQ"), on_enter_only: true, at_time: "21:00", weekdays: [1, 2, 3, 4, 5, 6, 7] });
          render();
        } else if (a === "del-trig") { draft.triggers.splice(idx, 1); render(); }
        else if (a === "add-cond") {
          const d0 = capabilities.devices?.[0]?.device_id || "";
          const p0 = propsFor(d0, false)[0];
          draft.extraConditions.push({ device_id: d0, property: p0 ? p0.key : "mode", operator: "EQ", value: defaultValForProp(p0, "EQ") });
          render();
        } else if (a === "del-cond") { draft.extraConditions.splice(idx, 1); render(); }
        else if (a === "add-act") {
          draft.actions.push(newAction());
          render();
        } else if (a === "del-act") { draft.actions.splice(idx, 1); render(); }
        else if (a === "move-act") {
          const [iStr, dirStr] = edAct.dataset.idx.split(":");
          const i = Number(iStr), t = i + Number(dirStr);
          if (t >= 0 && t < draft.actions.length) {
            const tmp = draft.actions[i]; draft.actions[i] = draft.actions[t]; draft.actions[t] = tmp; render();
          }
        } else if (a === "add-par-sub") {
          const actObj = draft.actions[idx];
          if (actObj) {
            actObj.actions = actObj.actions || [];
            if (actObj.actions.length < 4) actObj.actions.push({type:"device_off",device_id:""});
            render();
          }
        } else if (a === "save") {
          await saveDraft();
        }
      }
    });

    container.addEventListener("change", (ev) => {
      const t = ev.target;
      if (t.matches("[data-log-filter]")) {
        logFilter[t.dataset.logFilter] = t.value;
        render();
        return;
      }
      if (!draft) return;

      if (t.matches("[data-tw-field]")) {
        const [iStr, f] = t.dataset.twField.split(":");
        const w = draft.timeWindows[Number(iStr)];
        if (w) { w[f] = t.value; render(); }
        return;
      }
      if (t.matches("[data-claim]")) {
        draft.actions[Number(t.dataset.claim)].claim_ownership = t.checked;
        render(); return;
      }
      if (t.matches("[data-ed-check]")) {
        const key = t.dataset.edCheck, on = t.checked;
        if (key === "respectManual") draft.execution_policy.respect_manual_override = on;
        else if (key === "tracking") draft.execution_policy.ownership_tracking = on;
        else if (key === "verify") draft.exit_conditions.verify_real_state = on;
        else if (key === "cancelDelayed") draft.exit_conditions.cancel_delayed_tasks = on;
        else if (key === "exitGuard") draft.exit_conditions.actions[0].require_ownership = on;
        else if (key === "delayGuard") draft.delay.then_actions[0].require_ownership = on;
        else if (key === "exitEnabled" || key === "delayEnabled") {
          if (key === "exitEnabled") {
            if (!draft.exit_conditions?.actions?.length) draft.exit_conditions = newExit(draft);
            draft.exit_conditions.enabled = on;
          } else {
            draft.delayEnabled = on;
            if (!draft.delay) {
              const a = endingFor(draft);
              draft.delay = {type:"delay",delay_seconds:300,device_id:a.device_id,property:a.property,then_actions:[a]};
            }
          }
          if (on && draft.endMode === "protected") protectDraft();
        } else draft[key] = on;
        render(); return;
      }
      if (t.matches("[data-end-field]")) {
        const [path,field] = t.dataset.endField.split(":");
        const {obj} = resolvePathTarget(path);
        obj[field] = t.value;
        if (field === "device_id") {
          const options = propsFor(obj.device_id,path !== "trigger");
          obj.property = options.length === 1 ? options[0].key : "";
        }
        const prop = propDefFor(obj.device_id,obj.property);
        if (path === "trigger" && field !== "operator") obj.operator = "EQ";
        obj.value = defaultValForProp(prop,obj.operator || "EQ");
        if (path === "delay") Object.assign(draft.delay,{device_id:obj.device_id,property:obj.property});
        render(); return;
      }
      if (t.matches("[data-ed-field]")) {
        const f = t.dataset.edField;
        if (f === "name") { draft.name = t.value; return; }
        if (f === "delaySeconds") draft.delay.delay_seconds = Number(t.value);
        else if (["cooldown_seconds","max_retries"].includes(f)) draft.execution_policy[f] = Number(t.value);
        else draft[f] = f === "priority" ? Number(t.value) : t.value;
        if (t.tagName === "INPUT") {
          container.querySelector("[data-preview]").textContent = describeRuleNatural(draft,true);
        } else render();
        return;
      }
      if (t.matches("[data-trig-field]")) {
        const [idxStr, f] = t.dataset.trigField.split(":");
        const trig = draft.triggers[Number(idxStr)];
        if (!trig) return;
        trig[f] = f === "on_enter_only" ? t.value === "true" : t.value;
        if (f === "device_id") {
          const p0 = propsFor(trig.device_id, false)[0];
          trig.property = p0 ? p0.key : "mode";
          trig.operator = p0 && Array.isArray(p0.options) ? "IN" : "EQ";
          trig.value = defaultValForProp(p0, trig.operator);
        } else if (f === "property" || f === "operator") {
          const pdef = propDefFor(trig.device_id, trig.property);
          trig.value = defaultValForProp(pdef, trig.operator);
        }
        render();
        return;
      }
      if (t.matches("[data-cond-field]")) {
        const [idxStr, f] = t.dataset.condField.split(":");
        const c = draft.extraConditions[Number(idxStr)];
        if (!c) return;
        c[f] = t.value;
        if (f === "device_id") {
          const p0 = propsFor(c.device_id, false)[0];
          c.property = p0 ? p0.key : "power";
          c.value = defaultValForProp(p0, c.operator);
        } else if (f === "property" || f === "operator") {
          c.value = defaultValForProp(propDefFor(c.device_id, c.property), c.operator);
        }
        render();
        return;
      }
      if (t.matches("[data-act-field]")) {
        const [idxStr, f] = t.dataset.actField.split(":");
        const a = draft.actions[Number(idxStr)];
        if (!a) return;
        if (f === "type") {
          // Changing the action type replaces its parameters; never leave
          // ownership flags on groups, notifications or scene calls.
          const next = {type:t.value,id:a.id};
          if (t.value === "parallel") next.actions = [{type:"device_off",device_id:""},{type:"device_off",device_id:""}];
          else if (t.value === "execute_scene") next.scene_id = capabilities.scenes?.[0]?.id || "";
          else if (t.value.startsWith("device_")) {
            next.device_id = a.device_id || "";
            for (const k of ["claim_ownership","require_ownership","skip_if_already_active"]) if (k in a) next[k] = a[k];
          }
          draft.actions[Number(idxStr)] = next;
          render(); return;
        }
        a[f] = t.value;
        if (f === "device_id") {
          const options = propsFor(a.device_id,true);
          const p0 = options.length === 1 ? options[0] : null;
          a.property = a.type === "device_set_value" ? p0?.key || "" : null;
          a.value = a.property ? defaultValForProp(p0,"EQ") : null;
        } else if (f === "property") {
          a.value = defaultValForProp(propDefFor(a.device_id, a.property), "EQ");
        }
        if (t.tagName === "INPUT") {
          container.querySelector("[data-preview]").textContent = describeRuleNatural(draft,true);
        } else render();
        return;
      }
      if (t.matches("[data-par-field]")) {
        const [aStr, sStr, f] = t.dataset.parField.split(":");
        const sub = draft.actions[Number(aStr)]?.actions?.[Number(sStr)];
        if (sub) { sub[f] = t.value; render(); }
        return;
      }
      if (t.matches("[data-auto-val]")) {
        const target = resolvePathTarget(t.dataset.autoVal);
        if (target && target.obj) {
          target.obj[target.key] = coerceVal(t.value, propDefFor(target.devId, target.propKey));
          render();
        }
        return;
      }
      if (t.matches("[data-auto-between]")) {
        const [path, slotStr] = t.dataset.autoBetween.split(":");
        const target = resolvePathTarget(path);
        if (target && target.obj) {
          const arr = Array.isArray(target.obj[target.key]) ? [...target.obj[target.key]] : [0, 0];
          arr[Number(slotStr)] = Number(t.value);
          target.obj[target.key] = arr;
          render();
        }
      }
    });

    container.addEventListener("input", (ev) => {
      const t = ev.target;
      if (t.matches("[data-auto-search]")) { searchQuery = t.value; render(); return; }
      if (t.matches("[data-merge-name]") && mergePreview) { mergePreview.customName = t.value; return; }
      if (draft && t.matches("[data-ed-field='name']")) { draft.name = t.value; }
      if (draft && t.matches("[data-tw-field]")) {
        const [iStr, f] = t.dataset.twField.split(":");
        if (f === "name" && draft.timeWindows[Number(iStr)]) draft.timeWindows[Number(iStr)].name = t.value;
      }
    });

    async function saveDraft() {
      if (busy || !draft) return;
      const payload = draftToPayload(draft);
      const risk = global.SceneEditor.inspect(payload,capabilities);
      if (risk.errors.length) {
        showToast?.(risk.errors[0]);
        container.querySelector?.("[data-ending]")?.scrollIntoView({block:"center"});
        return;
      }
      busy = true;
      render();
      try {
        const valRes = await api("/api/automations/validate", {
          method: "POST",
          headers: jsonHeaders(),
          body: JSON.stringify({...payload,automation_id:editingId || undefined}),
        });
        validationFeedback = valRes;
        if (valRes?.valid !== true) {
          busy = false;
          render();
          if (showToast) showToast("规则存在冲突或必填项缺失，请查看红色提示");
          return;
        }
        const warnings = [...new Set([...risk.warnings,...(valRes.warnings || []).map(x => x.message)])];
        if (warnings.length && global.confirm && !global.confirm(warnings.join("；")+"。确认保存？")) return;
        const url = editingId ? `/api/automations/${encodeURIComponent(editingId)}` : "/api/automations";
        const method = editingId ? "PUT" : "POST";
        await api(url, { method, headers: jsonHeaders(), body: JSON.stringify(payload) });
        mode = "list";
        draft = null;
        editingId = null;
        validationFeedback = null;
        if (showToast) showToast("自动化规则已保存");
        await load();
      } catch (e) {
        if (showToast) showToast(errMsg(e, "保存规则失败"));
      } finally {
        busy = false;
        render();
      }
    }

    async function loadLogs() {
      try {
        logs = await api("/api/automations/runs?limit=40", { headers: headers ? headers() : {} });
      } catch {
        logs = [];
      }
    }

    async function load() {
      try {
        const reqOpts = { headers: headers ? headers() : {} };
        const [caps, ruleList, sum, mergeList] = await Promise.all([
          capabilities.devices.length ? Promise.resolve(capabilities) : api("/api/automations/capabilities", reqOpts).catch(() => capabilities),
          api("/api/automations", reqOpts).catch(() => []),
          api("/api/automations/status/summary", reqOpts).catch(() => summary),
          api("/api/automations/merges", reqOpts).catch(() => []),
        ]);
        capabilities = caps || capabilities;
        rules = Array.isArray(ruleList) ? ruleList : [];
        summary = sum || summary;
        merges = Array.isArray(mergeList) ? mergeList : [];
        if (mode === "logs") await loadLogs();
      } finally {
        render();
      }
    }

    return { load, render };
  }

  global.createAutomationsPanel = createAutomationsPanel;
})(typeof window !== "undefined" ? window : globalThis);
