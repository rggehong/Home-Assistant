/* Shared by the admin, desktop and mobile editors. All helpers use the wire tree.
 * Never infer per-action ownership from a global policy switch. */
(function (root) {
  "use strict";
  const choices = {
    protected: "仅恢复由本场景改变的状态（推荐）",
    keep: "保持设备当前状态",
    custom: "按指定条件执行结束动作",
  };
  const manualHelp = "手动操作优先：你接管设备后，场景不会再凭原控制权恢复它。";
  const guidance = {
    protected: "请设好延时或结束条件。设备原本已在目标状态、未确认改变或已被接管时，不恢复。",
    keep: "不执行设备恢复动作。已配置的结束条件将停用，延时步骤需单独确认移除。",
    custom: "请逐项核对结束动作。未勾选「仅恢复本场景改变的状态」的动作可能覆盖手动设置。解除隐私遮蔽始终要求本场景仍有控制权。",
  };
  const writable = ["name","description","enabled","priority","category","sort_order","trigger_type",
    "triggers","conditions","actions","exit_conditions","execution_policy"];
  const isDevice = a => ["device_on","device_off","device_set_mode","device_set_value"].includes(a.type);
  function payload(rule, existing) {
    const result = structuredClone(Object.fromEntries(writable.filter(k => k in rule).map(k => [k,rule[k]])));
    if (!result.trigger_type || existing?.triggers?.[0]?.type !== result.triggers?.[0]?.type) {
      result.trigger_type = result.triggers?.[0]?.type || "device_state";
    }
    if (existing?.version != null) result.expected_version = existing.version;
    return result;
  }

  function nodes(rule, cap) {
    const items = [];
    let complex = false, opaque = false, groupFlags = false;
    function walk(actions, phase, exiting = phase === "exit") {
      for (const a of actions || []) {
        if (!isDevice(a) && (a.claim_ownership || a.require_ownership)) groupFlags = true;
        if (a.type === "execute_scene") opaque = true;
        if (["condition","parallel","wait_until","execute_scene","delay"].includes(a.type)) complex = true;
        if (isDevice(a)) {
          const dev = cap?.devices?.find(d => d.device_id === a.device_id);
          const prop = ["device_on","device_off"].includes(a.type)
            ? dev?.switch_property || "power" : a.property || (a.type === "device_set_mode" ? "mode" : "");
          const privacy = prop === "privacy_mask";
          items.push({a, phase, exiting, privacy, key:a.device_id && prop ? JSON.stringify([a.device_id,prop]) : null});
        }
        if (a.type === "delay") walk(a.then_actions, "delay", exiting);
        if (a.type === "condition" || a.type === "wait_until") {
          walk(a.then_actions, phase, exiting);
          walk(a.else_actions, phase, exiting);
        }
        if (a.type === "parallel" || a.type === "action_group") walk(a.actions, phase, exiting);
      }
    }
    walk(rule.actions, "start");
    if (rule.exit_conditions?.enabled) walk(rule.exit_conditions.actions, "exit");
    return {items, complex, opaque, groupFlags};
  }

  // Invoked only by an explicit request to apply the recommended protection.
  // An unrelated resource never becomes a valid restoration target.
  function protect(rule, cap) {
    const {items} = nodes(rule,cap);
    for (const item of items) {
      if (item.phase === "start") continue;
      if (item.privacy && item.a.value !== false) continue;
      item.a.require_ownership = true;
      item.a.claim_ownership = false;
      for (const candidate of items) {
        if (!item.key || candidate.key !== item.key || candidate.phase !== "start" ||
            candidate.a.require_ownership || (item.privacy && candidate.a.value !== true)) continue;
        candidate.a.claim_ownership = true;
      }
    }
    rule.execution_policy ||= {};
    rule.execution_policy.ownership_tracking = rule.execution_policy.respect_manual_override = true;
    if (rule.exit_conditions?.enabled) rule.exit_conditions.verify_real_state = true;
  }

  function inspect(rule, cap) {
    const {items,complex,opaque,groupFlags} = nodes(rule,cap), policy = rule.execution_policy || {};
    const ends = items.filter(x => x.phase !== "start");
    const exit = rule.exit_conditions;
    const mode = !ends.length && !exit?.enabled ? "keep" :
      ends.length && ends.every(x => x.a.require_ownership) ? "protected" : "custom";
    const errors = new Set(), warnings = new Set();
    if (groupFlags) errors.add("控制权必须设在具体设备动作上，请在 PC 管理后台核对分组和延时步骤。");
    const owners = new Set(items.filter(x => x.key && x.a.claim_ownership && !x.a.require_ownership &&
      (!x.privacy || (!x.exiting && x.a.value === true))).map(x => x.key));
    for (const {a,privacy,key,exiting,phase} of items) {
      if (!key) errors.add("请选择目标设备和属性。");
      if (a.require_ownership && a.claim_ownership) errors.add("同一动作不能同时记录控制权和要求已有控制权。");
      if (a.require_ownership && !owners.has(key) && (privacy || !opaque)) errors.add("恢复动作缺少同一设备、同一属性的开始动作。请核对目标并选择推荐保护。");
      if (a.require_ownership && policy.respect_manual_override === false) errors.add("使用受保护的恢复动作时，必须开启手动操作优先。");
      if ((a.require_ownership || a.claim_ownership) && policy.ownership_tracking === false) errors.add("请开启控制权跟踪，已有保护不会自动取消。");
      if (privacy) {
        if (typeof a.value !== "boolean" || a.type !== "device_set_value") errors.add("请明确选择开启或关闭隐私遮蔽。");
        if (a.value === false && !a.require_ownership) errors.add("禁止无控制权解除隐私遮蔽。请为同一摄像头选择推荐保护，或移除解除动作。");
        if (a.value === false && phase !== "exit") errors.add("只能在满足退出条件时解除隐私遮蔽，不能通过开始或延时动作解除。");
        if (a.value === false && exiting && (!exit.triggers?.length || exit.triggers.some(t =>
          !t.device_id || !["device_online","device_state","sensor_value"].includes(t.type) ||
          (t.type !== "device_online" && (!t.property || t.value == null))))) errors.add("解除隐私遮蔽必须选择能在线复核的设备退出条件。");
        if (a.value === false && exiting && exit?.verify_real_state === false) errors.add("解除隐私遮蔽前必须复核设备状态。");
      }
    }
    if (ends.some(x => !x.a.require_ownership)) warnings.add("结束动作不检查控制权，可能覆盖设备原有状态或手动操作。");
    if (complex && items.some(x => x.a.require_ownership)) warnings.add("分支、延时或联动场景中，未确认取得控制权的步骤会跳过恢复。");
    if (policy.respect_manual_override === false) warnings.add("手动操作优先已关闭，请核对自动操作风险。");
    return {mode, errors:[...errors], warnings:[...warnings]};
  }

  function booleanText(o,cap) {
    if (typeof o?.value !== "boolean" || o.duration_seconds || !["EQ","NE",undefined,null].includes(o.operator)) return "";
    const dev = cap?.devices?.find(d => d.device_id === o.device_id);
    const prop = dev?.properties?.find(p => p.key === o.property);
    if (!prop || !["device_state","sensor_value","device_set_value",undefined].includes(o.type)) return "";
    const on = o.operator === "NE" ? !o.value : o.value;
    const action = o.type === "device_set_value";
    const sem = cap.semantics?.properties?.[dev.device_type+"."+o.property];
    const phrasing = sem?.[(on ? "on" : "off") + (action ? "_action" : o.type && o.on_enter_only !== false ? "_event" : "_state")];
    if (phrasing) return dev.name + phrasing;
    if (o.property === "privacy_mask") return (on ? "开启" : "解除") + dev.name + "的隐私遮蔽";
    const target = dev.name + (o.property === "power" ? "" : "的" + (prop.label || "开关"));
    return action ? (on ? "开启" : "关闭") + target : target + (on ? "开启" : "关闭");
  }

  function preview(rule, say, cap) {
    const list = (xs,sep) => (xs || []).map(say).join(sep);
    const exit = rule.exit_conditions, condition = say(rule.conditions);
    const {mode,errors} = inspect(rule,cap);
    const parts = [
      "当" + (list(rule.triggers," 或 ") || "满足触发条件") + (condition ? "，且" + condition : "") +
        "时，" + (list(rule.actions,"，随后") || "尚未设置动作"),
    ];
    if (exit?.enabled) {
      const matching = exit.triggers?.length === 1 && exit.conditions &&
        ["device_id","property","operator","value","duration_seconds"].every(k =>
          JSON.stringify(exit.triggers[0][k] ?? null) === JSON.stringify(exit.conditions[k] ?? null));
      parts.push("当" + (list(exit.triggers," 或 ") || "满足结束条件") +
        (exit.conditions && !matching ? "，且" + say(exit.conditions) : "") + "时结束" +
        (exit.cancel_delayed_tasks !== false ? "，取消待执行的延时" : "") +
        (exit.actions?.length ? "，" + list(exit.actions,"，随后") : ""));
    }
    if (errors.length) parts.push("配置需要修正：" + errors[0]);
    else if (mode === "protected") parts.push("只恢复本场景实际改变且仍由本场景控制的状态");
    else if (mode === "custom") parts.push("按指定条件执行结束动作，请核对各步骤的控制权");
    else parts.push("结束后保持设备当前状态");
    if (rule.execution_policy?.respect_manual_override === false) parts.push("手动操作优先已关闭");
    else if (mode === "protected") parts.push("你手动操作后不再恢复");
    return parts.join("。") + "。";
  }

  function logText(log) {
    const d = log.detail || {}, labels = [];
    const owners = {manual:"手动接管",automation:"本场景",other:"其他场景",none:"无",invalid:"已失效"};
    const sources = {manual:"手动操作",automation:"自动化",timer:"定时任务",scene:"智能场景",exit:"场景结束",
      delay:"延时任务",api:"手动请求",trigger:"条件触发",schedule:"定时触发",system:"系统",
      poll:"设备状态轮询",restart:"服务重启",webhook:"设备上报"};
    const value = v => v === true ? "开启" : v === false ? "关闭" : typeof v === "number" || typeof v === "string" ? String(v) : "未知";
    if ("before" in d || "after" in d) labels.push("状态：" + value(d.before) + " → " + value(d.after));
    if ("owner_before" in d || "owner_after" in d) labels.push("控制权：" + (owners[d.owner_before] || "未知") + " → " + (owners[d.owner_after] || "未知"));
    if (d.confirmed === false) labels.push("设备未确认");
    if (d.source) labels.push("来源：" + (String(d.source).startsWith("exit:") ? "场景结束" : sources[d.source] || "其他"));
    if (Number.isFinite(d.duration_ms)) labels.push("耗时 " + d.duration_ms + " 毫秒");
    if (d.version != null) labels.push("规则版本 " + d.version);
    if (log.execution_id) labels.push("执行编号 " + log.execution_id);
    if (d.code) labels.push("原因码 " + d.code);
    return labels.join(" · ");
  }
  root.SceneEditor = {choices, guidance, manualHelp, payload, inspect, protect, preview, booleanText, logText};
})(typeof window !== "undefined" ? window : globalThis);
