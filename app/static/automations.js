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
      return writableOnly ? d.properties.filter((p) => p.writable !== false) : d.properties;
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
      const trigs = isDraft ? ruleOrDraft.triggers : ruleOrDraft.triggers || [];
      const trigStrs = trigs.map((t) => {
        if (t.type === "time" || t.type === "schedule") {
          const wds = Array.isArray(t.weekdays) && t.weekdays.length && t.weekdays.length < 7
            ? `每周${t.weekdays.map((d) => WEEKDAYS_SHORT[d - 1] || "").join("")}`
            : "每天";
          return `${wds} ${t.at_time || "07:00"}`;
        }
        if (t.type === "device_online") return `${deviceName(t.device_id)}恢复在线时`;
        if (t.type === "device_offline") return `${deviceName(t.device_id)}掉线离线时`;
        const dname = deviceName(t.device_id);
        const sem = semProp(t.device_id, t.property);
        const plabel = propLabel(t.device_id, t.property);
        const vlabel = formatValueHuman(t.device_id, t.property, t.value);
        const op = t.operator || "EQ";
        const isStateHold = t.on_enter_only === false;
        if (op === "EQ" && sem && (t.value === true || t.value === "true")) {
          const phrase = isStateHold ? (sem.on_state || `${plabel}已开启`) : (sem.on_event || `开启${plabel}`);
          return `${dname}${phrase}`;
        }
        if (op === "EQ" && sem && (t.value === false || t.value === "false")) {
          const phrase = isStateHold ? (sem.off_state || `${plabel}已关闭`) : (sem.off_event || `关闭${plabel}`);
          return `${dname}${phrase}`;
        }
        if (op === "IN") return `${dname}${isStateHold ? "处于" : "开启或切换为"}${vlabel}`;
        if (op === "NOT_IN") return `${dname}${isStateHold ? "不在" : "退出"}${vlabel}`;
        if (op === "BETWEEN" && Array.isArray(t.value)) return `${dname}${plabel}处于${t.value[0]}~${t.value[1]}`;
        return `${dname}${plabel}${opLabelFor(op, isStateHold ? "state" : "event")}${vlabel}`;
      });

      const timeParts = [];
      const condParts = [];
      const formatCondLeaf = (c) => {
        const dname = deviceName(c.device_id);
        const sem = semProp(c.device_id, c.property);
        if (c.operator === "EQ" && sem && (c.value === true || c.value === "true") && sem.on_state) {
          return `${dname}${sem.on_state}`;
        }
        if (c.operator === "EQ" && sem && (c.value === false || c.value === "false") && sem.off_state) {
          return `${dname}${sem.off_state}`;
        }
        return `${dname}${propLabel(c.device_id, c.property)}${opLabelFor(c.operator, "state")}${formatValueHuman(c.device_id, c.property, c.value)}`;
      };

      if (isDraft) {
        if (ruleOrDraft.useTimeRange) {
          const ws = ruleOrDraft.timeWindows || [];
          const en = ws.filter((w) => w.enabled !== false);
          if (ws.length && !en.length) timeParts.push("所有生效时段均已停用");
          else if (en.length) timeParts.push(en.map(formatWindowShort).join(" 或 "));
        }
        for (const c of ruleOrDraft.extraConditions || []) condParts.push(formatCondLeaf(c));
      } else if (ruleOrDraft.conditions) {
        const walkC = (n) => {
          if (!n) return;
          if (n.operator === "AND" || n.operator === "OR") {
            (n.children || []).forEach(walkC);
            return;
          }
          if (n.operator === "TIME_RANGE") {
            if (Array.isArray(n.time_windows) && n.time_windows.length) {
              const en = n.time_windows.filter((w) => w.enabled !== false);
              if (!en.length) timeParts.push("所有生效时段均已停用");
              else timeParts.push(en.map(formatWindowShort).join(" 或 "));
            } else {
              const cross = (n.start_time || "") > (n.end_time || "") ? "次日" : "";
              timeParts.push(`${n.start_time}–${cross}${n.end_time}`);
            }
            return;
          }
          condParts.push(formatCondLeaf(n));
        };
        walkC(ruleOrDraft.conditions);
      }

      const actParts = [];
      const walkA = (arr) => {
        for (const a of arr || []) {
          if (a.type === "condition") {
            walkA(a.then_actions);
          } else if (a.type === "delay") {
            const mins = Math.round(Number(a.delay_seconds || 0) / 60);
            const tStr = Number(a.delay_seconds || 0) >= 60 && Number(a.delay_seconds) % 60 === 0 ? `${mins}分钟` : `${a.delay_seconds}秒`;
            const sub = (a.then_actions || []).map((sa) => formatActionHuman(sa)).join("、");
            actParts.push(`${tStr}后自动${sub || "执行后续操作"}`);
          } else if (a.type === "parallel") {
            const subs = (a.actions || []).map((sa) => formatActionHuman(sa));
            actParts.push(`同时执行：${subs.join("、")}`);
          } else {
            actParts.push(formatActionHuman(a));
          }
        }
      };
      walkA(ruleOrDraft.actions || []);
      if (isDraft && ruleOrDraft.delayEnabled) {
        const sec = Number(ruleOrDraft.delaySeconds || 300);
        const tStr = sec >= 60 && sec % 60 === 0 ? `${sec / 60}分钟` : `${sec}秒`;
        actParts.push(`${tStr}后自动${formatActionHuman({ type: "device_set_value", device_id: ruleOrDraft.delayDeviceId, property: ruleOrDraft.delayProperty, value: ruleOrDraft.delayValue })}`);
      }

      const logicWord = (isDraft ? ruleOrDraft.conditionLogic : (ruleOrDraft.conditions && ruleOrDraft.conditions.operator)) === "OR" ? " 或 " : " 且 ";
      let text = "";
      if (timeParts.length) text += `在 ${timeParts.join(" / ")} 内，`;
      text += `当${trigStrs.join(" 或 ") || "满足触发条件"}`;
      if (condParts.length) text += `，且${condParts.join(logicWord)}`;
      text += `时，自动${actParts.join("，随后") || "执行设定操作"}`;

      const exitObj = !isDraft ? ruleOrDraft.exit_conditions : null;
      const hasExit = isDraft ? ruleOrDraft.exitEnabled : Boolean(exitObj && exitObj.enabled);
      if (hasExit) {
        const exAct = isDraft
          ? formatActionHuman({ type: "device_set_value", device_id: ruleOrDraft.exitActionDeviceId, property: ruleOrDraft.exitActionProperty, value: ruleOrDraft.exitActionValue })
          : ((exitObj.actions || []).map((ea) => formatActionHuman(ea)).join("、") || "恢复设备状态");
        const ownOnly = isDraft ? Boolean(ruleOrDraft.ownershipTracking) : Boolean((exitObj.actions || []).some((ea) => ea.require_ownership));
        text += `；如提前结束触发状态，则${ownOnly ? "提前结束由本场景开启的" : "自动"}${exAct}`;
      }
      return text + "。";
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
    function makeEmptyDraft() {
      const firstDev = capabilities.devices?.[0]?.device_id || "aupu";
      const firstProp = propsFor(firstDev, false)[0];
      return {
        name: "",
        description: "",
        category: "通用",
        priority: 50,
        enabled: true,
        triggers: [{
          type: "device_state",
          device_id: firstDev,
          property: firstProp ? firstProp.key : "mode",
          operator: firstProp && Array.isArray(firstProp.options) ? "IN" : "EQ",
          value: defaultValForProp(firstProp, firstProp && Array.isArray(firstProp.options) ? "IN" : "EQ"),
          on_enter_only: true,
          at_time: "21:00",
          weekdays: [1, 2, 3, 4, 5, 6, 7],
        }],
        conditionLogic: "AND",
        useTimeRange: false,
        timeWindows: [
          { id: "tw1", name: "夜间时段", enabled: true, start_time: "21:00", end_time: "01:00", weekdays: [1, 2, 3, 4, 5, 6, 7], showCustomDays: false },
        ],
        extraConditions: [],
        actions: [{
          type: "device_set_value",
          device_id: "water-heater",
          property: "preheat",
          value: true,
          skip_if_already_active: true,
          claim_ownership: true,
        }],
        delayEnabled: false,
        delaySeconds: 300,
        delayDeviceId: "water-heater",
        delayProperty: "preheat",
        delayValue: false,
        exitEnabled: false,
        exitDeviceId: firstDev,
        exitProperty: firstProp ? firstProp.key : "mode",
        exitOperator: "NOT_IN",
        exitValue: [1, 2],
        exitCancelDelayed: true,
        exitActionDeviceId: "water-heater",
        exitActionProperty: "preheat",
        exitActionValue: false,
        cooldownSeconds: 5,
        timeoutSeconds: 15,
        maxRetries: 1,
        overlapPolicy: "ignore",
        respectManual: true,
        ownershipTracking: true,
      };
    }

    function ruleToDraft(rule) {
      const d = makeEmptyDraft();
      d.name = rule.name || "";
      d.description = rule.description || "";
      d.category = rule.category || "通用";
      d.priority = Number(rule.priority ?? 50);
      d.enabled = Boolean(rule.enabled);
      d.triggers = (rule.triggers || []).map((t) => ({
        type: t.type || "device_state",
        device_id: t.device_id || "aupu",
        property: t.property || "mode",
        operator: t.operator || "EQ",
        value: t.value !== undefined ? t.value : "",
        on_enter_only: t.on_enter_only !== false,
        at_time: t.at_time || "21:00",
        weekdays: Array.isArray(t.weekdays) && t.weekdays.length ? [...t.weekdays] : [1, 2, 3, 4, 5, 6, 7],
      }));
      if (rule.conditions) {
        d.conditionLogic = rule.conditions.operator === "OR" ? "OR" : "AND";
        const children = rule.conditions.children && rule.conditions.children.length ? rule.conditions.children : [rule.conditions];
        d.extraConditions = [];
        for (const ch of children) {
          if (ch.operator === "TIME_RANGE") {
            d.useTimeRange = true;
            if (Array.isArray(ch.time_windows) && ch.time_windows.length) {
              d.timeWindows = ch.time_windows.map((w, wi) => {
                const wds = Array.isArray(w.weekdays) && w.weekdays.length ? [...w.weekdays] : [1, 2, 3, 4, 5, 6, 7];
                return {
                  id: w.id || `tw_${wi + 1}`,
                  name: w.name || `时段${wi + 1}`,
                  enabled: w.enabled !== false,
                  start_time: w.start_time || "21:00",
                  end_time: w.end_time || "01:00",
                  weekdays: wds,
                  showCustomDays: repeatPresetOf(wds) === "custom",
                };
              });
            } else {
              const wds = Array.isArray(ch.weekdays) && ch.weekdays.length ? [...ch.weekdays] : [1, 2, 3, 4, 5, 6, 7];
              d.timeWindows = [{
                id: "tw_legacy",
                name: "默认时段",
                enabled: true,
                start_time: ch.start_time || "21:00",
                end_time: ch.end_time || "06:00",
                weekdays: wds,
                showCustomDays: repeatPresetOf(wds) === "custom",
              }];
            }
          } else if (ch.device_id) {
            d.extraConditions.push({
              device_id: ch.device_id,
              property: ch.property || "power",
              operator: ch.operator || "EQ",
              value: ch.value,
            });
          }
        }
      }
      // Flatten top-level or branch-wrapped primary actions + delay
      const flat = [];
      const extract = (arr) => {
        for (const a of arr || []) {
          if (a.type === "condition" && Array.isArray(a.then_actions)) {
            extract(a.then_actions);
          } else if (a.type === "delay") {
            d.delayEnabled = true;
            d.delaySeconds = Number(a.delay_seconds || 300);
            const firstThen = (a.then_actions || [])[0];
            if (firstThen) {
              d.delayDeviceId = firstThen.device_id || a.device_id || "water-heater";
              d.delayProperty = firstThen.property || a.property || "preheat";
              d.delayValue = firstThen.value !== undefined ? firstThen.value : false;
            }
          } else {
            flat.push(JSON.parse(JSON.stringify(a)));
          }
        }
      };
      extract(rule.actions || []);
      if (flat.length) d.actions = flat;

      const ex = rule.exit_conditions;
      if (ex && ex.enabled) {
        d.exitEnabled = true;
        d.exitCancelDelayed = ex.cancel_delayed_tasks !== false;
        const et = (ex.triggers || [])[0];
        if (et) {
          d.exitDeviceId = et.device_id || d.exitDeviceId;
          d.exitProperty = et.property || d.exitProperty;
          d.exitOperator = et.operator || "NOT_IN";
          d.exitValue = et.value !== undefined ? et.value : [1, 2];
        }
        const ea = (ex.actions || [])[0];
        if (ea) {
          d.exitActionDeviceId = ea.device_id || d.exitActionDeviceId;
          d.exitActionProperty = ea.property || d.exitActionProperty;
          d.exitActionValue = ea.value !== undefined ? ea.value : false;
        }
      }
      const p = rule.execution_policy || {};
      d.cooldownSeconds = Number(p.cooldown_seconds ?? 5);
      d.timeoutSeconds = Number(p.timeout_seconds ?? 15);
      d.maxRetries = Number(p.max_retries ?? 1);
      d.overlapPolicy = p.overlap_policy || "ignore";
      d.respectManual = p.respect_manual_override !== false;
      d.ownershipTracking = p.ownership_tracking !== false;
      return d;
    }

    function draftToPayload(d) {
      const triggers = d.triggers.map((t) => {
        if (t.type === "time" || t.type === "schedule") {
          return { type: "time", at_time: t.at_time || "07:00", weekdays: t.weekdays && t.weekdays.length ? t.weekdays : [1, 2, 3, 4, 5, 6, 7] };
        }
        if (t.type === "device_online" || t.type === "device_offline") {
          return { type: t.type, device_id: t.device_id, on_enter_only: true };
        }
        return {
          type: "device_state",
          device_id: t.device_id,
          property: t.property,
          operator: t.operator || "EQ",
          value: t.value,
          on_enter_only: Boolean(t.on_enter_only),
        };
      });

      const condChildren = [];
      if (d.useTimeRange && Array.isArray(d.timeWindows) && d.timeWindows.length) {
        condChildren.push({
          operator: "TIME_RANGE",
          time_windows: d.timeWindows.map((w, wi) => ({
            id: w.id || `tw_${wi + 1}`,
            name: (w.name || `时段${wi + 1}`).trim(),
            enabled: w.enabled !== false,
            start_time: w.start_time || "21:00",
            end_time: w.end_time || "01:00",
            weekdays: Array.isArray(w.weekdays) && w.weekdays.length ? w.weekdays : [1, 2, 3, 4, 5, 6, 7],
          })),
        });
      }
      for (const c of d.extraConditions || []) {
        condChildren.push({ operator: c.operator || "EQ", device_id: c.device_id, property: c.property, value: c.value });
      }
      const conditions = condChildren.length ? { operator: d.conditionLogic || "AND", children: condChildren } : null;

      const actions = d.actions.map((a) => {
        if (a.type === "execute_scene") return { type: "execute_scene", scene_id: a.scene_id };
        if (a.type === "notify") return { type: "notify", title: a.title || d.name || "自动化通知", message: a.message || "", notify_event: a.notify_event || "always" };
        if (a.type === "parallel") {
          return {
            type: "parallel",
            actions: (a.actions || []).map((sa) => ({
              type: sa.type || "device_off",
              device_id: sa.device_id,
              property: sa.type === "device_on" || sa.type === "device_off" ? null : sa.property,
              value: sa.type === "device_on" || sa.type === "device_off" ? null : sa.value,
            })),
          };
        }
        if (a.type === "device_on" || a.type === "device_off") {
          return { type: a.type, device_id: a.device_id, skip_if_already_active: Boolean(a.skip_if_already_active), claim_ownership: Boolean(a.claim_ownership) };
        }
        return {
          type: "device_set_value",
          device_id: a.device_id,
          property: a.property,
          value: a.value,
          skip_if_already_active: Boolean(a.skip_if_already_active),
          claim_ownership: Boolean(a.claim_ownership),
        };
      });

      if (d.delayEnabled && Number(d.delaySeconds) >= 1) {
        actions.push({
          type: "delay",
          device_id: d.delayDeviceId,
          property: d.delayProperty,
          delay_seconds: Number(d.delaySeconds),
          then_actions: [{
            type: "device_set_value",
            device_id: d.delayDeviceId,
            property: d.delayProperty,
            value: d.delayValue,
            require_ownership: Boolean(d.ownershipTracking),
          }],
        });
      }

      const exit_conditions = d.exitEnabled
        ? {
            enabled: true,
            triggers: [{
              type: "device_state",
              device_id: d.exitDeviceId,
              property: d.exitProperty,
              operator: d.exitOperator || "NOT_IN",
              value: d.exitValue,
              on_enter_only: true,
            }],
            conditions: {
              operator: d.exitOperator || "NOT_IN",
              device_id: d.exitDeviceId,
              property: d.exitProperty,
              value: d.exitValue,
            },
            verify_real_state: true,
            cancel_delayed_tasks: Boolean(d.exitCancelDelayed),
            actions: [{
              type: "device_set_value",
              device_id: d.exitActionDeviceId,
              property: d.exitActionProperty,
              value: d.exitActionValue,
              require_ownership: Boolean(d.ownershipTracking),
            }],
          }
        : { enabled: false, triggers: [], actions: [] };

      return {
        name: (d.name || "").trim() || describeRuleNatural(d, true).slice(0, 32),
        description: (d.description || "").trim() || describeRuleNatural(d, true),
        category: d.category || "通用",
        priority: Number(d.priority ?? 50),
        enabled: Boolean(d.enabled),
        trigger_type: triggers[0]?.type || "device_state",
        triggers,
        conditions,
        actions,
        exit_conditions,
        execution_policy: {
          cooldown_seconds: Number(d.cooldownSeconds ?? 5),
          timeout_seconds: Number(d.timeoutSeconds ?? 15),
          max_retries: Number(d.maxRetries ?? 1),
          overlap_policy: d.overlapPolicy || "ignore",
          respect_manual_override: Boolean(d.respectManual),
          ownership_tracking: Boolean(d.ownershipTracking),
        },
      };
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
      const devs = (capabilities.devices || []).filter((d) => !writableOnly || (d.properties || []).some((p) => p.writable !== false));
      return `<select class="auto-select" ${dataAttr}>${devs.map((d) => `<option value="${esc(d.device_id)}"${d.device_id === selectedId ? " selected" : ""}>${esc(d.name)}</option>`).join("")}</select>`;
    }

    function propSelectHtml(dataAttr, devId, selectedKey, writableOnly = false) {
      const props = propsFor(devId, writableOnly);
      return `<select class="auto-select" ${dataAttr}>${props.map((p) => `<option value="${esc(p.key)}"${p.key === selectedKey ? " selected" : ""}>${esc(p.label)}</option>`).join("")}</select>`;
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
                <span>最近执行：${esc(fmtTime(r.last_triggered_at))}</span>
                ${(r.pending_tasks || []).length ? `<span class="auto-badge is-warn">延时待执行 ${(r.pending_tasks || []).length}</span>` : ""}
              </div>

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

    function renderEditorView() {
      const d = draft;
      const twOverlapWarn = d.useTimeRange ? detectLocalWindowOverlap(d.timeWindows) : "";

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
            ${esc(describeRuleNatural(d, true))}
          </div>

          ${valBox}

          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title">场景名称与分类</span>
            </div>
            <input type="text" class="auto-input" data-ed-field="name" value="${esc(d.name)}" placeholder="给场景起个生活化名称（如 洗澡前自动准备热水）" maxlength="80">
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
          </div>

          <!-- 3. 自动帮我做什么 -->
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
                  </div>
                `;
              })
              .join("")}
          </div>

          <!-- 4. 什么时候结束或提前停止 -->
          <div class="auto-section">
            <div class="auto-section-head">
              <span class="auto-section-title"><span class="auto-step-tag is-delay">第4步</span>什么时候结束或提前停止（可选）</span>
            </div>
            <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;font-weight:600">
              <span>执行后自动延时关闭/恢复</span>
              <input type="checkbox" data-ed-check="delayEnabled"${d.delayEnabled ? " checked" : ""} style="width:19px;height:19px;accent-color:var(--ds-brand-fill,#0066cc)">
            </label>
            ${
              d.delayEnabled
                ? `<div class="auto-subcard">
                     <div class="auto-enum-pills">
                       ${[60, 300, 600, 1800].map((s) => `<button type="button" class="auto-enum-pill${Number(d.delaySeconds) === s ? " is-active" : ""}" data-ed-delay-sec="${s}">${s / 60}分钟</button>`).join("")}
                     </div>
                     <input type="number" min="5" max="86400" class="auto-input" data-ed-field="delaySeconds" value="${esc(d.delaySeconds)}" placeholder="延时秒数">
                     <div class="auto-row-2">
                       ${deviceSelectHtml('data-ed-field="delayDeviceId"', d.delayDeviceId, true)}
                       ${propSelectHtml('data-ed-field="delayProperty"', d.delayDeviceId, d.delayProperty, true)}
                     </div>
                     ${renderSmartValueControl("delay", d.delayDeviceId, d.delayProperty, "EQ", d.delayValue)}
                   </div>`
                : ""
            }
            <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;font-weight:600">
              <span>触发状态退出时立即恢复并取消延时</span>
              <input type="checkbox" data-ed-check="exitEnabled"${d.exitEnabled ? " checked" : ""} style="width:19px;height:19px;accent-color:var(--ds-brand-fill,#0066cc)">
            </label>
            ${
              d.exitEnabled
                ? `<div class="auto-subcard">
                     <span class="auto-hint">当退出条件成立（如浴霸退出弱暖/强暖）且控制权归属本规则时，自动恢复目标设备并取消未执行的延时任务。</span>
                     <div class="auto-row-2">
                       ${deviceSelectHtml('data-ed-field="exitDeviceId"', d.exitDeviceId, false)}
                       ${propSelectHtml('data-ed-field="exitProperty"', d.exitDeviceId, d.exitProperty, false)}
                     </div>
                     ${renderSmartValueControl("exit", d.exitDeviceId, d.exitProperty, d.exitOperator || "NOT_IN", d.exitValue)}
                   </div>`
                : ""
            }
          </div>

          <!-- 5. 高级设置（折叠） -->
          <details class="auto-details">
            <summary>高级设置（防抖冷却 / 重试 / 手动优先）</summary>
            <div class="auto-details-body">
              <div class="auto-row-2">
                <label class="auto-hint">冷却防抖（秒）<input type="number" min="0" max="3600" class="auto-input" data-ed-field="cooldownSeconds" value="${esc(d.cooldownSeconds)}"></label>
                <label class="auto-hint">失败重试次数<input type="number" min="0" max="3" class="auto-input" data-ed-field="maxRetries" value="${esc(d.maxRetries)}"></label>
              </div>
              <label style="display:flex;align-items:center;justify-content:space-between;font-size:13px">
                <span>尊重用户手动控制优先（推荐）</span>
                <input type="checkbox" data-ed-check="respectManual"${d.respectManual ? " checked" : ""}>
              </label>
            </div>
          </details>

          <div class="auto-editor-bar">
            <button type="button" class="auto-btn-ghost" data-ed-act="cancel">取消</button>
            <button type="button" class="auto-btn-primary" data-ed-act="save"${busy ? " disabled" : ""}>${busy ? "保存中…" : "保存规则"}</button>
          </div>
        </div>
      `;
    }

    function renderLogsView() {
      const filtered = logs.filter((l) => {
        if (logFilter.automation_id && l.automation_id !== logFilter.automation_id) return false;
        if (logFilter.status && l.status !== logFilter.status) return false;
        return true;
      });
      return `
        <div class="auto-row-2">
          <select class="auto-select" data-log-filter="automation_id">
            <option value="">全部规则</option>
            ${rules.map((r) => `<option value="${esc(r.automation_id)}"${logFilter.automation_id === r.automation_id ? " selected" : ""}>${esc(r.name)}</option>`).join("")}
          </select>
          <select class="auto-select" data-log-filter="status">
            <option value="">全部状态</option>
            <option value="ok"${logFilter.status === "ok" ? " selected" : ""}>成功</option>
            <option value="failed"${logFilter.status === "failed" ? " selected" : ""}>失败</option>
            <option value="skipped"${logFilter.status === "skipped" ? " selected" : ""}>已跳过</option>
            <option value="cancelled"${logFilter.status === "cancelled" ? " selected" : ""}>已取消</option>
          </select>
        </div>
        ${
          filtered.length
            ? `<div class="auto-list">${filtered
                .map((l) => {
                  const st = STATUS_META[l.status] || { label: l.status || "记录", cls: "" };
                  const friendly = (l.status === "failed" || l.status === "skipped") ? humanizeFailureText(l.summary) : null;
                  return `
                    <article class="auto-card" style="padding:11px 13px;gap:5px">
                      <div class="auto-card-head">
                        <strong style="font-size:13px">${esc(l.automation_name || l.automation_id)}</strong>
                        <span class="auto-badge ${st.cls}">${esc(st.label)}</span>
                      </div>
                      <div class="auto-badges">
                        <span class="auto-badge">${esc(PHASE_LABELS[l.phase] || l.phase)}</span>
                        ${l.device_id ? `<span class="auto-badge">${esc(deviceName(l.device_id))}</span>` : ""}
                        <span class="auto-hint">${esc(fmtTime(l.created_at))}</span>
                      </div>
                      <div class="auto-nl-summary" style="font-size:12px">
                        ${friendly ? `<strong>${esc(friendly.title)}</strong>：${esc(friendly.reason)}<div class="auto-hint" style="margin-top:3px">建议：${esc(friendly.suggestion)}</div>` : esc(l.summary)}
                      </div>
                      ${friendly ? `<details style="font-size:11px;color:var(--text-secondary,#64748b)"><summary style="cursor:pointer">查看技术诊断原文</summary><div style="margin-top:3px;word-break:break-all">${esc(l.summary)}</div></details>` : ""}
                    </article>
                  `;
                })
                .join("")}</div>`
            : `<div class="auto-empty"><strong>暂无执行日志</strong><span class="auto-hint">规则触发、条件跳过、手动优先移交与设备回读都会完整记录</span></div>`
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
      if (kind === "delay") return { obj: draft, key: "delayValue", devId: draft.delayDeviceId, propKey: draft.delayProperty };
      if (kind === "exit") return { obj: draft, key: "exitValue", devId: draft.exitDeviceId, propKey: draft.exitProperty };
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
            await api(`/api/automations/${encodeURIComponent(id)}`, { method: "PUT", headers: jsonHeaders(), body: JSON.stringify({ enabled: !r.enabled }) });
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
      if (delayPreset) { draft.delaySeconds = Number(delayPreset.dataset.edDelaySec); render(); return; }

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
          const d0 = capabilities.devices?.[0]?.device_id || "aupu";
          const p0 = propsFor(d0, false)[0];
          draft.triggers.push({ type: "device_state", device_id: d0, property: p0 ? p0.key : "mode", operator: "EQ", value: defaultValForProp(p0, "EQ"), on_enter_only: true, at_time: "21:00", weekdays: [1, 2, 3, 4, 5, 6, 7] });
          render();
        } else if (a === "del-trig") { draft.triggers.splice(idx, 1); render(); }
        else if (a === "add-cond") {
          const d0 = capabilities.devices?.[0]?.device_id || "aupu";
          const p0 = propsFor(d0, false)[0];
          draft.extraConditions.push({ device_id: d0, property: p0 ? p0.key : "mode", operator: "EQ", value: defaultValForProp(p0, "EQ") });
          render();
        } else if (a === "del-cond") { draft.extraConditions.splice(idx, 1); render(); }
        else if (a === "add-act") {
          draft.actions.push({ type: "device_off", device_id: "opple", property: "power", value: false });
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
            if (actObj.actions.length < 4) actObj.actions.push({ type: "device_off", device_id: "plug" });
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
      if (t.matches("[data-ed-check]")) { draft[t.dataset.edCheck] = Boolean(t.checked); render(); return; }
      if (t.matches("[data-ed-field]")) {
        const f = t.dataset.edField;
        draft[f] = ["priority", "delaySeconds", "cooldownSeconds", "maxRetries"].includes(f) ? Number(t.value) : t.value;
        if (f === "delayDeviceId") {
          const p0 = propsFor(draft.delayDeviceId, true)[0];
          draft.delayProperty = p0 ? p0.key : "power";
          draft.delayValue = defaultValForProp(p0, "EQ");
        } else if (f === "exitDeviceId") {
          const p0 = propsFor(draft.exitDeviceId, false)[0];
          draft.exitProperty = p0 ? p0.key : "mode";
          draft.exitValue = defaultValForProp(p0, draft.exitOperator);
        }
        render();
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
        a[f] = t.value;
        if (f === "type" && t.value === "parallel" && (!a.actions || a.actions.length < 2)) {
          a.actions = [{ type: "device_off", device_id: "opple" }, { type: "device_off", device_id: "plug" }];
        } else if (f === "type" && t.value === "execute_scene") {
          a.scene_id = capabilities.scenes?.[0]?.id || "";
        } else if (f === "device_id") {
          const p0 = propsFor(a.device_id, true)[0];
          a.property = p0 ? p0.key : "power";
          a.value = defaultValForProp(p0, "EQ");
        } else if (f === "property") {
          a.value = defaultValForProp(propDefFor(a.device_id, a.property), "EQ");
        }
        render();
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
      if (editingId) payload.automation_id = editingId;
      busy = true;
      render();
      try {
        const valRes = await api("/api/automations/validate", {
          method: "POST",
          headers: jsonHeaders(),
          body: JSON.stringify(payload),
        });
        validationFeedback = valRes;
        if (valRes && valRes.valid === false) {
          busy = false;
          render();
          if (showToast) showToast("规则存在冲突或必填项缺失，请查看红色提示");
          return;
        }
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
        logs = await api("/api/automations/logs/list?limit=100", { headers: headers ? headers() : {} });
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
