function purifierOnline(data) {
  return data?.configured === true && data.online === true && data.state === "connected" &&
    !data.stale && !data.error;
}

// A permission to heat is neither appliance power nor a live heating-element reading.
function purifierTelemetry(data, awaiting = false) {
  const online = purifierOnline(data);
  const power = online && typeof data.power === "boolean" ? data.power : null;
  const powerText = power === null ? "电源未知" : power ? "整机开启" : "整机关闭";
  const pending = awaiting || Boolean(data?.control?.pending);
  const heating = online && !pending && typeof data.control?.heating === "boolean"
    ? data.control.heating : null;
  const heatText = pending ? "加热待确认" : heating === null ? "加热未知" : heating ? "允许加热" : "加热关闭";
  const metrics = Array.isArray(data?.metrics) ? data.metrics : [];
  const temp = metrics.find(m => m?.key === "hot_water_temperature")?.value;
  const tds = metrics.find(m => m?.key === "clean_tds")?.value;
  const setpoint = data?.control?.keep_warm?.value;
  const text = !data ? "读取中…" : data.configured === false ? "待授权" :
    !online ? (data.stale ? "数据待更新" : data.online === false ? "离线" : "状态未知") :
    [heatText, powerText, temp != null ? temp + "℃" : setpoint != null ? "设定" + setpoint + "℃" : "",
      tds != null ? "TDS " + tds : ""].filter(Boolean).join(" · ");
  return { online, heating, power, powerText, heatText, text };
}

if (typeof module !== "undefined" && module.exports) module.exports = { purifierTelemetry };

// Shared by the H5 and desktop pages; cloud authorization is not proof of an online device.
function createPurifierPanel(model, { mobile, api, headers, showToast, onChange }) {
  const part = (name) => document.querySelector((mobile ? "#purifier" : "#desktopPurifier") + name);
  const dialog = part("SetupDialog");
  const setup = part(mobile ? "SetupButton" : "Setup");
  const submit = part("SetupForm").querySelector('[type="submit"]');
  const send = part("SendCaptcha");
  const phone = part("Mobile");
  const code = part("Captcha");
  const error = part("SetupError");
  const heatingButton = part("Heating");
  const settings = [
    { key: "keep_warm", name: "Warm", label: "保温温度", choices: [80, 90, 98],
      format: value => value + "℃", note: "只更改保温温度，不出水。" },
    { key: "refill", name: "Refill", label: "补水模式", choices: ["empty_tank", "smart"],
      format: value => value === "smart" ? "智能补水" : "空胆补水", note: "只更改补水策略，不直接出水。" },
  ].map(setting => ({
    ...setting, field: part(setting.name + "Value"), button: part(setting.name + "Apply"),
    control: part(setting.name + "Control"), state: part(setting.name + "State"),
    draft: undefined, observed: undefined,
  }));
  let pending = null;
  let authorizing = false;
  let writing = false;
  let readbackRequired = false;
  let receivedAt = 0;
  let commandNotice = "";
  let commandKey = "";
  let smsTimer = null;

  const states = {
    unconfigured: ["等待授权", "使用 AI‑LiNK 智慧家绑定的手机号，授权后查看净水机数据。"],
    auth_expired: ["授权已过期", "请重新授权 AI‑LiNK，恢复设备同步。"],
    not_found: ["已授权 · 未匹配设备", "请在 AI‑LiNK 智慧家确认当前家庭中已添加 DR1600HF2。"],
    ambiguous: ["已授权 · 匹配到多台设备", "尚未确定目标净水机，暂不显示读数。"],
    family_required: ["家庭授权不完整", "请在 AI‑LiNK 智慧家确认当前家庭及设备权限。"],
    unavailable: ["暂时无法同步", "未能获取设备状态，稍后将自动重试。"],
    connected: ["已授权 · 设备在线", ""],
    offline: ["已授权 · 设备离线", "请检查净水机电源和网络。"],
    unknown: ["已匹配 · 状态待确认", "云端尚未确认设备在线状态。"],
  };

  function display(name, text) {
    const element = part(name);
    element.textContent = text;
    element.hidden = !text;
  }

  function timestamp(data) {
    if (/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(data.reported_at)) {
      return "设备上报 " + data.reported_at;
    }
    if (!Number.isFinite(data.updated_at) || data.updated_at <= 0) return "";
    return "同步于 " + new Date(data.updated_at * 1000).toLocaleString("zh-CN", { hour12: false });
  }

  function metricCard(metric) {
    const item = document.createElement("div");
    const label = document.createElement("dt");
    const value = document.createElement("dd");
    label.textContent = metric.label;
    value.textContent = String(metric.value);
    if (metric.unit) {
      const unit = document.createElement("small");
      unit.textContent = metric.unit;
      value.append(unit);
    }
    item.append(label, value);
    return item;
  }

  function available(data, setting) {
    if (!purifierOnline(data) || data.power === false || data.control?.pending) return false;
    if (!setting) return typeof data.control?.heating === "boolean" && data.control.can_write === true;
    const option = data.control?.[setting.key];
    return data.control?.heating === true && setting.choices.includes(option?.value) &&
      option.can_write === true && option.pending !== true;
  }

  function freshReadback(data) {
    return purifierOnline(data) && !data.control?.pending && typeof data.control?.heating === "boolean" &&
      !data.control[commandKey]?.pending;
  }

  function actionsLocked() {
    return writing || authorizing || readbackRequired || dialog.open === true;
  }

  function tile() {
    const before = model.purifier;
    const view = purifierTelemetry(before, writing || readbackRequired);
    return {
      online: view.online, on: view.power === true, quickOn: view.heating === true,
      tone: view.heating ? "warm" : view.online ? "sage" : "neutral",
      quickLabel: "加热", stateText: view.text,
      canQuickToggle: available(before) && !actionsLocked(),
      toggle: () => {
        // The original button may still receive a queued tap after a dashboard redraw.
        if (before !== model.purifier || view.heating === null) return;
        return sendCommand(null, mobile ? "home" : "desktop");
      },
    };
  }

  function renderHeating(data) {
    const control = data?.control;
    const supported = data?.configured === true && typeof control?.heating === "boolean";
    part("Control").hidden = !supported;
    heatingButton.disabled = !supported || !available(data) || actionsLocked();
    if (!supported) return;

    const awaiting = writing || readbackRequired || Boolean(control.pending);
    const current = control.heating ? "已开启" : "已关闭";
    const currentKnown = purifierOnline(data);
    const status = awaiting ? "正在确认设备状态" :
      currentKnown ? current : "上次记录：" + current;
    const heatingState = part("HeatingState");
    if (heatingState.textContent !== status) heatingState.textContent = status;
    heatingButton.textContent = control.heating ? "关闭加热" : "开启加热";
    const reason = typeof control.reason === "string" ? control.reason : "";
    const active = commandKey === "heating";
    display("HeatingHint", awaiting ? (active && commandNotice) || reason || "命令结果待确认，请勿重复操作。" :
      !available(data) ? reason || "暂不能远程操作，请刷新确认设备状态。" : (active ? commandNotice : ""));
  }

  function renderControls(data) {
    renderHeating(data);
    for (const setting of settings) {
      const option = data?.control?.[setting.key];
      const value = option?.value;
      const supported = data?.configured === true && setting.choices.includes(value);
      const writable = available(data, setting);
      const disabled = !writable || actionsLocked();
      setting.control.hidden = !supported;
      setting.field.disabled = disabled;
      if (!writable || setting.observed !== value) setting.draft = undefined;
      setting.observed = supported ? value : undefined;
      setting.button.disabled = disabled || setting.draft === undefined || setting.draft === value;
      if (!supported) continue;

      const settingValue = String(setting.draft ?? value);
      if (setting.field.value !== settingValue) setting.field.value = settingValue;
      const active = commandKey === setting.key;
      const awaiting = (active && writing) || data.control.pending === true || option.pending === true;
      setting.state.textContent = awaiting ? "正在确认设备状态" :
        (purifierOnline(data) ? "当前：" : "上次记录：") + setting.format(value);
      let hint = typeof option.reason === "string" ? option.reason : "";
      if (awaiting) hint = (active && commandNotice) || hint || "命令结果待确认，请勿重复操作。";
      else if (!writable) hint ||= data.control.heating === false ? "请先开启加热。" : "暂不能远程操作。";
      else hint = (active && commandNotice) || (setting.key === "refill" ? "只更改补水策略。" : "");
      display(setting.name + "Hint", hint);
    }
  }

  function render(data) {
    model.purifier = data;
    receivedAt = Date.now();
    let state = Object.hasOwn(states, data.state) ? data.state : "unavailable";
    if (state === "connected") {
      if (!data.configured || data.error) state = "unavailable";
      else if (data.online !== true) state = data.online === false ? "offline" : "unknown";
    }
    const matched = ["connected", "unknown", "offline"].includes(state);
    const cached = data.stale === true && (matched || state === "unavailable");
    let [status, hint] = states[state];
    if (cached) {
      status = state === "offline" ? "设备离线 · 缓存数据" : "同步延迟 · 缓存数据";
      hint = "仅显示上次同步的读数。";
    }
    const showData = data.configured && (matched || cached);
    const metrics = showData && Array.isArray(data.metrics) ? data.metrics.filter((item) =>
      typeof item?.label === "string" && item.label.trim() &&
      (Number.isFinite(item.value) || (typeof item.value === "string" && item.value.trim()))
    ) : [];
    const grid = part("Metrics");
    grid.replaceChildren(...metrics.map(metricCard));
    grid.hidden = !metrics.length;
    if (state === "connected" && !cached) {
      if (!metrics.length) hint = "设备已匹配，等待云端上报读数。";
      else if (data.report_delayed) hint = data.reported_at
        ? "设备近期未更新读数，以下次上报为准。"
        : "云端未提供设备上报时间。";
    }
    if (showData) {
      const view = purifierTelemetry(data);
      status += " · " + view.powerText;
      if (typeof data.control?.heating !== "boolean") status += " · " + view.heatText;
    }
    display("Identity", showData ? [data.room, data.device_name].filter(Boolean).join(" · ") : "");
    display("Time", showData ? timestamp(data) : "");
    display("Hint", hint);
    part("Status").dataset.online = String(state === "connected" && !cached);
    if (part("Status").textContent !== status) display("Status", status);
    setup.textContent = data.configured || state === "auth_expired" ? "重新授权 AI‑LiNK" : "连接 AI‑LiNK";
    renderControls(data);
    return status;
  }

  function refresh() {
    if (authorizing || writing) return;
    if (pending) return pending;
    const request = api("/api/purifier", { headers: headers() })
      .then((data) => {
        if (pending === request) {
          if (freshReadback(data)) readbackRequired = false;
          if (!readbackRequired) commandNotice = commandKey = "";
          render(data);
        }
      }, (reason) => {
        if (pending !== request) return;
        if (reason?.isAuthError) {
          commandNotice = "";
          render({ configured: false, state: "unavailable" });
          return;
        }
        const last = model.purifier;
        const previous = last?.updated_at && Date.now() - last.updated_at * 1000 > 300_000 ? null : last;
        render({ ...previous, control: undefined, state: "unavailable", online: null,
          stale: Boolean(previous?.metrics?.length) });
      })
      .finally(() => {
        if (pending === request) {
          pending = null;
          onChange?.();
        }
      });
    pending = request;
    return request;
  }

  async function sendCommand(setting, surface = "detail") {
    const before = model.purifier;
    if (actionsLocked() || !available(before, setting)) return;
    const key = setting?.key || "heating";
    const target = setting ? setting.draft : !before.control.heating;
    if (setting && (!setting.choices.includes(target) || target === setting.observed)) return;
    commandKey = key;
    if (Date.now() - receivedAt > 120_000) {
      commandNotice = "页面数据已过期，请待同步后再操作。";
      renderControls(before);
      await refresh();
      return;
    }
    if (setting) {
      setting.draft = undefined;
    }

    // The in-flight GET may describe the state before this command.
    pending = null;
    writing = setup.disabled = true;
    commandNotice = "";
    renderControls(before);
    onChange?.();
    try {
      const reply = await api("/api/purifier/command", {
        method: "POST", headers: { ...headers(true), "X-Control-Surface": surface },
        body: JSON.stringify({ [key]: target }),
      });
      if (!reply?.status || typeof reply.status !== "object") throw new Error("服务器未返回设备状态");
      const current = reply.status;
      const actual = freshReadback(current) &&
        (setting ? current.control?.[key]?.value : current.control?.heating) === target;
      if (reply.result === "confirmed" && actual) {
        commandNotice = setting ? `设备已确认${setting.label}：${setting.format(target)}。` :
          (target ? "设备已确认开启加热。" : "设备已确认关闭加热。");
      } else if (reply.result === "unchanged" && actual) {
        commandNotice = setting ? `设备原本就是${setting.format(target)}。` :
          (target ? "设备原本已开启加热。" : "设备原本已关闭加热。");
      } else if (reply.result === "rejected") {
        commandNotice = (setting ? current.control?.[key]?.reason : current.control?.reason) ||
          "设备未接受这次操作。";
      } else {
        readbackRequired = true;
        commandNotice = "本次操作结果待确认，请刷新查看净水机状态。";
      }
      render(current);
    } catch (reason) {
      const preflightRejected = [400, 403, 409, 415, 422].includes(reason?.status);
      if (!preflightRejected) readbackRequired = true;
      commandNotice = reason?.isAuthError ? "请先登录家庭。" :
        preflightRejected ? (reason.message || "设备当前不满足操作条件。") :
        "未确认本次操作。正在同步，请以设备状态为准。";
      renderControls(before);
      if (!reason?.isAuthError) {
        try {
          // This is a status check only; never re-send a command after a failure.
          const current = await api("/api/purifier", { headers: headers() });
          if (preflightRejected || freshReadback(current)) readbackRequired = false;
          if (!preflightRejected) commandNotice = "本次操作未确认，已尝试重新同步设备状态。";
          render(current);
        } catch {
          if (!preflightRejected) {
            commandNotice = "暂时无法确认操作结果，请稍后刷新。";
            render({ ...before, control: undefined, state: "unavailable", online: null, stale: true });
          }
        }
      } else {
        render({ configured: false, state: "unavailable" });
      }
    } finally {
      writing = setup.disabled = false;
      renderControls(model.purifier);
      onChange?.();
    }
    showToast(commandNotice);
  }

  // A polling tick can reverse the detail button's action between pointerdown and click.
  let pressedHeating;
  heatingButton.addEventListener("pointerdown", () => { pressedHeating = model.purifier?.control?.heating; });
  heatingButton.addEventListener("pointercancel", () => { pressedHeating = undefined; });
  heatingButton.addEventListener("click", () => {
    const expected = pressedHeating;
    pressedHeating = undefined;
    if (expected !== undefined && expected !== model.purifier?.control?.heating) {
      showToast("加热状态已变化，请重新确认。");
      return;
    }
    return sendCommand();
  });
  for (const setting of settings) {
    setting.field.addEventListener("change", () => {
      if (actionsLocked() || !available(model.purifier, setting)) return;
      setting.draft = setting.choices.find(value => String(value) === setting.field.value);
      renderControls(model.purifier);
    });
    setting.button.addEventListener("click", () => sendCommand(setting));
  }

  // Never send an SMS until the user has completed Tencent's verification.
  async function verify() {
    if (!window.TencentCaptcha) {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "https://turing.captcha.qcloud.com/TCaptcha.js";
        script.onload = resolve;
        script.onerror = () => reject(new Error("安全验证加载失败，请检查网络后重试"));
        document.head.append(script);
      });
    }
    return new Promise((resolve, reject) => {
      const captcha = new window.TencentCaptcha("199886438", (result) => {
        if (result?.ret === 0 && result.ticket && result.randstr) {
          resolve({ ticket: result.ticket, randstr: result.randstr });
        } else {
          reject(new Error("已取消安全验证"));
        }
      }, { userLanguage: "zh-cn" });
      captcha.show();
    });
  }

  setup.addEventListener("click", () => {
    if (writing || authorizing) return;
    error.textContent = "";
    code.value = "";
    if (!dialog.open) dialog.showModal();
    renderControls(model.purifier);
  });
  document.querySelector(mobile ? "#closePurifierSetupDialog" : "#closeDesktopPurifierSetupDialog")
    .addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    code.value = "";
    renderControls(model.purifier);
  });
  send.addEventListener("click", async () => {
    if (send.disabled || authorizing || writing) return;
    error.textContent = "";
    const number = phone.value.trim();
    if (!/^1\d{10}$/.test(number)) {
      error.textContent = "请输入正确的 11 位手机号码";
      return;
    }
    send.disabled = true;
    try {
      const verification = await verify();
      if (!dialog.open || authorizing || writing || number !== phone.value.trim()) {
        send.disabled = false;
        return;
      }
      const result = await api("/api/purifier/captcha", {
        method: "POST", headers: headers(true),
        body: JSON.stringify({ mobile: number, ...verification }),
      });
      if (!result.sent) throw new Error("验证码未发送，请稍后重试");
      showToast("验证码已发送");
      let remaining = 60;
      send.textContent = "60 秒";
      clearInterval(smsTimer);
      smsTimer = setInterval(() => {
        remaining -= 1;
        send.textContent = remaining > 0 ? remaining + " 秒" : "发送验证码";
        if (remaining <= 0) {
          clearInterval(smsTimer);
          smsTimer = null;
          send.disabled = false;
        }
      }, 1000);
    } catch (reason) {
      error.textContent = reason.message;
      send.disabled = false;
    }
  });

  part("SetupForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (authorizing || writing) return;
    if (!/^1\d{10}$/.test(phone.value.trim()) || !/^\d{4,8}$/.test(code.value.trim())) {
      error.textContent = "请检查手机号码和短信验证码";
      return;
    }
    // An in-flight read belongs to the old account, even if it resolves after this login.
    pending = null;
    error.textContent = "";
    authorizing = submit.disabled = setup.disabled = true;
    commandNotice = "";
    commandKey = "";
    for (const setting of settings) setting.draft = undefined;
    renderControls(model.purifier);
    submit.textContent = "正在授权…";
    try {
      const data = await api("/api/purifier/login", {
        method: "POST", headers: headers(true),
        body: JSON.stringify({ mobile: phone.value.trim(), captcha: code.value.trim() }),
      });
      readbackRequired = false;
      dialog.close();
      showToast(render(data));
    } catch (reason) {
      error.textContent = reason.message;
    } finally {
      authorizing = submit.disabled = setup.disabled = false;
      submit.textContent = "授权并查找净水机";
      renderControls(model.purifier);
      onChange?.();
    }
  });
  renderControls(model.purifier);
  async function runScheduledStop(send) {
    if (actionsLocked()) throw new Error("净水机操作待确认，请稍后再试。");
    pending = null;
    writing = setup.disabled = true;
    commandNotice = commandKey = "";
    renderControls(model.purifier);
    onChange?.();
    try {
      return await send();
    } finally {
      writing = setup.disabled = false;
      readbackRequired = true;
      renderControls(model.purifier);
      onChange?.();
      // The schedule response is not a device snapshot; sync even on network failures.
      refresh();
    }
  }
  return { refresh, tile, runScheduledStop };
}
