/* ==========================================================================
   A.O. Smith AI-LiNK Kitchen Appliances (Round-2 Elevated Consoles):
   - Range Hood (CXW-350-Q2CAi/Wi) -> Airflow & Suction Console
   - Steam Oven (KZQ45-M1Wi)       -> Culinary Cavity Console (aligned with live device_status / temperature / modes)
   ========================================================================== */

function createKitchenPanels({ mobile, api, headers, showToast }) {
  const hoodRoot = document.querySelector(mobile ? "#hoodView" : "#desktopHood");
  const ovenRoot = document.querySelector(mobile ? "#ovenView" : "#desktopOven");

  let hoodState = null;
  let ovenState = null;
  let ovenSchedules = [];
  let hoodBusy = false;
  let ovenBusy = false;
  let ovenSchedBusy = false;
  let ovenDraft = { work_model: 4, temperature: 100, minutes: 20 };
  let ovenSchedDraft = { start_time: "18:00", repeat: "once" };

  const ICON_POWER = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.77.04"/></svg>`;
  const ICON_LIGHT = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2Z"/></svg>`;
  const ICON_LINK = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`;
  const ICON_LOCK = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>`;

  function esc(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function sendHood(payload, okMsg) {
    if (hoodBusy) return;
    hoodBusy = true;
    renderHood();
    try {
      hoodState = await api("/api/hood/command", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify(payload),
      });
      showToast(okMsg || "油烟机指令已下发");
    } catch (err) {
      showToast(err?.message || "油烟机操作失败");
    } finally {
      hoodBusy = false;
      renderHood();
    }
  }

  async function sendOven(payload, okMsg, confirmText = null) {
    if (ovenBusy) return;
    if (confirmText && !window.confirm(confirmText)) return;
    ovenBusy = true;
    renderOven();
    try {
      ovenState = await api("/api/oven/command", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify(payload),
      });
      showToast(okMsg || "蒸烤箱指令已下发");
    } catch (err) {
      showToast(err?.message || "蒸烤箱操作失败");
    } finally {
      ovenBusy = false;
      renderOven();
    }
  }

  function renderHood() {
    if (!hoodRoot) return;
    const d = hoodState;
    if (!d) {
      hoodRoot.innerHTML = `<article class="purifier-card hood-card ka-card"><p class="ka-empty">正在读取史密斯油烟机状态…</p></article>`;
      return;
    }
    const disabled = hoodBusy || !d.online;
    const needPower = disabled || !d.power;
    const speed = Number(d.wind_speed || 0);
    const gears = [
      { v: 0, label: "关风" },
      { v: 1, label: "低档" },
      { v: 2, label: "中档" },
      { v: 3, label: "高档" },
      { v: 4, label: "爆炒" },
    ];
    const delays = [
      { v: 0, label: "关闭" },
      { v: 1, label: "1 分" },
      { v: 2, label: "2 分" },
      { v: 3, label: "3 分" },
    ];
    const stageCls = d.power ? (speed >= 4 ? " is-turbo" : " is-active") : "";
    const statusText = d.online
      ? (d.power ? `运行中 · ${esc(d.wind_label)}` : "在线待机")
      : esc(d.error || "当前离线");
    const delayHint = !d.power
      ? (d.delay_minutes > 0 ? `已预设 ${d.delay_minutes} 分钟（开机生效）` : "开机后可设")
      : (d.delay_minutes > 0 ? `将在 ${d.delay_minutes} 分钟后自动关机` : "未设置");

    hoodRoot.innerHTML = `
      <article class="purifier-card hood-card ka-card${hoodBusy ? " is-busy" : ""}">
        <div class="dev-surface-card">
          <header class="ka-head">
            <div>
              <span class="micro-label">A.O. SMITH · ${esc(d.model)}</span>
              <h2>史密斯油烟机</h2>
              <p class="ka-sub">${statusText}</p>
            </div>
            <span class="dev-pill-badge${d.online ? (d.power ? " is-warm" : " is-online") : " is-danger"}">
              ${d.online ? (d.power ? "运行中" : "在线") : "离线"}
            </span>
          </header>

          <div class="hood-stage${stageCls}">
            <div class="hood-airflow-bars" aria-hidden="true">
              <i class="${speed >= 1 ? "lit" : ""}"></i>
              <i class="${speed >= 2 ? "lit" : ""}"></i>
              <i class="${speed >= 3 ? "lit" : ""}"></i>
              <i class="${speed >= 4 ? "lit" : ""}"></i>
            </div>
            <div class="hood-stage-copy">
              <span>当前风速吸力</span>
              <strong>${esc(d.wind_label || (d.power ? "运行中" : "已关闭"))}</strong>
            </div>
            <button type="button" class="hood-power-circle${d.power ? " is-on" : ""}" data-hood-power ${disabled ? "disabled" : ""} aria-label="油烟机电源">
              ${ICON_POWER}
            </button>
          </div>
        </div>

        <div class="ka-block dev-surface-card">
          <div class="ka-block-head"><strong>吸力风速</strong><small>支持 4 档调速与强力爆炒</small></div>
          <div class="hood-speed-grid">
            ${gears.map((g) => `<button type="button" class="ka-pill${speed === g.v ? " active" : ""}" data-hood-wind="${g.v}" ${disabled ? "disabled" : ""}>${g.label}</button>`).join("")}
          </div>
        </div>

        <div class="ka-block dev-surface-card">
          <div class="ka-block-head"><strong>延时关机</strong><small>${esc(delayHint)}</small></div>
          <div class="ka-pill-row hood-delay-row">
            ${delays.map((dl) => `<button type="button" class="ka-pill${d.power && d.delay_minutes === dl.v ? " active" : ""}${!d.power && d.delay_minutes === dl.v ? " is-preset" : ""}" data-hood-delay="${dl.v}" ${needPower ? "disabled" : ""}>${dl.label}</button>`).join("")}
          </div>
        </div>

        <div class="hood-feature-grid">
          <button type="button" class="hood-feature-tile${d.light ? " active" : ""}" data-hood-toggle="light" ${disabled ? "disabled" : ""}>
            <div class="hf-top"><span class="hf-ico">${ICON_LIGHT}</span><strong>灶台照明</strong></div>
            <b>${d.light ? "已开启" : "已关闭"}</b>
          </button>
          <button type="button" class="hood-feature-tile${d.linkage ? " active" : ""}" data-hood-toggle="linkage" ${needPower ? "disabled" : ""}>
            <div class="hf-top"><span class="hf-ico">${ICON_LINK}</span><strong>烟灶联动</strong></div>
            <b>${!d.power ? "开机可调" : (d.linkage ? "已开启" : "已关闭")}</b>
          </button>
          <button type="button" class="hood-feature-tile is-full${d.cleaning_lock ? " active" : ""}" data-hood-toggle="cleaning_lock" ${needPower ? "disabled" : ""}>
            <div class="hf-top"><span class="hf-ico">${ICON_LOCK}</span><strong>清洁锁屏</strong></div>
            <b>${!d.power ? "开机可用" : (d.cleaning_lock ? "已锁屏" : "未锁屏")}</b>
          </button>
        </div>

        ${d.reported_at ? `<p class="ka-foot">上次上报：${esc(d.reported_at)}</p>` : ""}
      </article>
    `;

    if (typeof hoodRoot.querySelectorAll !== "function") return;
    hoodRoot.querySelector("[data-hood-power]")?.addEventListener("click", () => {
      sendHood({ power: !d.power }, d.power ? "油烟机已关闭" : "油烟机已开启");
    });
    hoodRoot.querySelectorAll("[data-hood-wind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const speedVal = Number(btn.dataset.hoodWind);
        sendHood({ wind_speed: speedVal }, speedVal === 0 ? "已关闭油烟机风机" : `已切换至${btn.textContent}`);
      });
    });
    hoodRoot.querySelectorAll("[data-hood-delay]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mins = Number(btn.dataset.hoodDelay);
        sendHood({ delay_minutes: mins }, mins === 0 ? "已取消延时关机" : `已设置 ${mins} 分钟后延时关机`);
      });
    });
    hoodRoot.querySelectorAll("[data-hood-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.hoodToggle;
        const next = !d[key];
        const names = { light: "灶台照明", linkage: "烟灶联动", cleaning_lock: "清洁锁屏" };
        sendHood({ [key]: next }, `${names[key] || key}${next ? "已开启" : "已关闭"}`);
      });
    });
  }

  function renderOven() {
    if (!ovenRoot) return;
    const d = ovenState;
    if (!d) {
      ovenRoot.innerHTML = `<article class="purifier-card oven-card ka-card"><p class="ka-empty">正在读取史密斯蒸烤箱状态…</p></article>`;
      return;
    }
    const disabled = ovenBusy || !d.online;
    const rawModes = Array.isArray(d.modes) && d.modes.length
      ? d.modes
      : (Array.isArray(d.available_modes) && d.available_modes.length ? d.available_modes : null);
    const modes = rawModes || [
      { id: 4, name: "营养蒸", default_temp: 100, default_minutes: 20, min_temp: 40, max_temp: 100 },
      { id: 5, name: "高温蒸", default_temp: 120, default_minutes: 20, min_temp: 105, max_temp: 130 },
      { id: 2, name: "风焙烤", default_temp: 180, default_minutes: 25, min_temp: 40, max_temp: 230 },
      { id: 6, name: "热风烧烤", default_temp: 190, default_minutes: 20, min_temp: 40, max_temp: 230 },
      { id: 10, name: "空气炸", default_temp: 200, default_minutes: 18, min_temp: 40, max_temp: 230 },
      { id: 12, name: "发酵", default_temp: 38, default_minutes: 40, min_temp: 30, max_temp: 50 },
    ];
    const curMode = modes.find((m) => m.id === ovenDraft.work_model) || modes[0];
    const devStatus = Number(d.device_status ?? d.work_status ?? 0);
    const isWorking = devStatus === 1 || devStatus === 3 || devStatus === 4 || String(d.status_label || "").includes("工作");
    const isPaused = devStatus === 2 || devStatus === 5 || String(d.status_label || "").includes("暂停");
    const liveTemp = d.temperature > 0 ? d.temperature : (d.current_temp > 0 ? d.current_temp : null);
    const ovenStatusText = d.online
      ? `${esc(d.status_label)}${d.work_model > 0 && d.work_model_name && d.work_model_name !== "未选择" ? ` · ${esc(d.work_model_name)}` : ""}`
      : esc(d.error || "当前离线");

    ovenRoot.innerHTML = `
      <article class="purifier-card oven-card ka-card${ovenBusy ? " is-busy" : ""}">
        <div class="dev-surface-card">
          <header class="ka-head">
            <div>
              <span class="micro-label">A.O. SMITH · ${esc(d.model)}</span>
              <h2>史密斯蒸烤箱</h2>
              <p class="ka-sub">${ovenStatusText}</p>
            </div>
            <button type="button" class="hood-power-circle${d.power ? " is-on" : ""}" data-oven-power ${disabled ? "disabled" : ""} aria-label="蒸烤箱电源">
              ${ICON_POWER}
            </button>
          </header>

          ${d.door_open ? `<div class="ka-warn">炉门处于打开状态，为保障烹饪安全已锁定远程启动</div>` : ""}
          ${d.descaling_needed ? `<div class="ka-warn">提示：蒸烤箱累计运行已达周期，建议执行除垢保养</div>` : ""}

          <div class="oven-cavity-hero${isWorking ? " is-cooking" : ""}">
            <div class="oven-hero-cell">
              <span>${isWorking || isPaused ? "烹饪温度" : "腔体温度"}</span>
              <strong>${liveTemp != null ? `${liveTemp}℃` : "—"}</strong>
            </div>
            <div class="oven-hero-cell">
              <span>${isWorking || isPaused ? "剩余烹饪时间" : "当前模式"}</span>
              <strong>${d.remaining_minutes > 0 ? `${d.remaining_minutes} 分` : (isWorking ? "运行中" : "待机")}</strong>
            </div>
            <div class="oven-safety-strip">
              <span>安全监测</span>
              <div class="oven-safety-pills">
                <span class="dev-pill-badge${d.door_open ? " is-warm" : " is-online"}">炉门：${d.door_open ? "已打开" : "已闭合"}</span>
                <span class="dev-pill-badge${d.water_tank_open ? " is-warm" : " is-online"}">水箱：${d.water_tank_open ? "已弹出" : "正常"}</span>
              </div>
            </div>
          </div>

          <div class="ka-toggles">
            <button type="button" class="ka-toggle-btn${d.light ? " active" : ""}" data-oven-light ${disabled ? "disabled" : ""}>
              <span>炉内照明</span><b>${d.light ? "已开启" : "已关闭"}</b>
            </button>
            ${isWorking
              ? `<button type="button" class="ka-toggle-btn" data-oven-action="pause" ${disabled ? "disabled" : ""}><span>烹饪控制</span><b>暂停</b></button>`
              : (isPaused
                  ? `<button type="button" class="ka-toggle-btn active" data-oven-action="resume" ${disabled || d.door_open ? "disabled" : ""}><span>烹饪控制</span><b>继续</b></button>`
                  : `<button type="button" class="ka-toggle-btn is-static" disabled><span>当前状态</span><b>${esc(d.status_label || "待机")}</b></button>`)}
            ${(isWorking || isPaused)
              ? `<button type="button" class="ka-toggle-btn is-danger" data-oven-action="stop" ${disabled ? "disabled" : ""} style="grid-column:1/-1"><span>结束当前烹饪</span><b>立即停止</b></button>`
              : ""}
          </div>
        </div>

        <div class="ka-block dev-surface-card">
          <div class="ka-block-head"><strong>快捷烹饪启动</strong><small>选定模式后关门确认启动</small></div>
          <div class="ka-pill-row ka-pill-wrap">
            ${modes.map((m) => `<button type="button" class="ka-pill${ovenDraft.work_model === m.id ? " active" : ""}" data-oven-mode="${m.id}">${esc(m.name)}</button>`).join("")}
          </div>
          <div class="ka-stepper-grid">
            <div class="ka-stepper-box">
              <span>设定温度（${curMode.min_temp}–${curMode.max_temp}℃）</span>
              <div class="ka-stepper-ctrl">
                <button type="button" class="ka-step-btn" data-oven-temp-step="-5" aria-label="降低温度">−</button>
                <input type="number" min="${curMode.min_temp}" max="${curMode.max_temp}" step="5" value="${ovenDraft.temperature}" data-oven-temp aria-label="设定温度">
                <button type="button" class="ka-step-btn" data-oven-temp-step="5" aria-label="升高温度">＋</button>
              </div>
            </div>
            <div class="ka-stepper-box">
              <span>烹饪时长（分钟）</span>
              <div class="ka-stepper-ctrl">
                <button type="button" class="ka-step-btn" data-oven-min-step="-5" aria-label="减少时间">−</button>
                <input type="number" min="1" max="180" step="1" value="${ovenDraft.minutes}" data-oven-minutes aria-label="烹饪时长">
                <button type="button" class="ka-step-btn" data-oven-min-step="5" aria-label="增加时间">＋</button>
              </div>
            </div>
          </div>
          <button type="button" class="primary-button ka-start-btn" data-oven-start ${disabled || d.door_open ? "disabled" : ""}>
            启动 ${esc(curMode.name)} · ${ovenDraft.temperature}℃ / ${ovenDraft.minutes} 分钟
          </button>
        </div>

        ${mobile ? `
        <details class="dev-fold">
          <summary><span><strong>定时烹饪任务（${ovenSchedules.length}）</strong><small>到点按上方所选参数自动启动</small></span><i aria-hidden="true">›</i></summary>
          <div class="dev-fold-body">
            <form class="wh-sched-form oven-sched-form" data-oven-sched-form>
              <div class="oven-sched-inputs">
                <input class="wh-time-input" type="time" data-oven-sched-time value="${esc(ovenSchedDraft.start_time)}" required>
                <select class="wh-select" data-oven-sched-repeat>
                  <option value="once" ${ovenSchedDraft.repeat === "once" ? "selected" : ""}>仅一次</option>
                  <option value="daily" ${ovenSchedDraft.repeat === "daily" ? "selected" : ""}>每天</option>
                  <option value="workdays" ${ovenSchedDraft.repeat === "workdays" ? "selected" : ""}>工作日</option>
                  <option value="weekends" ${ovenSchedDraft.repeat === "weekends" ? "selected" : ""}>周末</option>
                </select>
              </div>
              <button type="submit" class="wh-btn primary oven-sched-submit" ${ovenSchedBusy ? "disabled" : ""}>添加定时烹饪</button>
            </form>
            <div class="wh-sched-list">
              ${ovenSchedules.length ? ovenSchedules.map((r) => {
                const note = r.last_status === "ok"
                  ? `上次成功 ${r.last_run_at || ""}`
                  : (r.last_status === "error" ? `上次失败：${r.last_error || "请检查炉门"}` : "等待触发");
                return `
                  <div class="wh-sched-item${r.enabled ? "" : " is-off"}">
                    <div class="wh-sched-info">
                      <div class="wh-sched-time">
                        <span>${esc(r.start_time)} · ${esc(r.work_model_name)} ${r.temperature}℃/${r.minutes}分</span>
                        <span class="wh-sched-tag">${esc(r.repeat_label || r.repeat)}</span>
                      </div>
                      <div class="wh-sched-sub">${esc(note)}</div>
                    </div>
                    <div class="wh-sched-actions">
                      <button type="button" class="wh-btn" data-oven-sched-toggle="${esc(r.id)}" ${ovenSchedBusy ? "disabled" : ""}>${r.enabled ? "暂停" : "启用"}</button>
                      <button type="button" class="wh-btn danger" data-oven-sched-del="${esc(r.id)}" ${ovenSchedBusy ? "disabled" : ""}>删除</button>
                    </div>
                  </div>
                `;
              }).join("") : `<div class="wh-sched-empty">暂无定时任务，将沿用上方选定的模式、温度与时长</div>`}
            </div>
          </div>
        </details>` : `
        <div class="ka-block dev-surface-card">
          <div class="ka-block-head"><strong>定时烹饪任务</strong><small>到点按上方所选参数自动启动</small></div>
          <form class="wh-sched-form oven-sched-form" data-oven-sched-form>
            <div class="oven-sched-inputs">
              <input class="wh-time-input" type="time" data-oven-sched-time value="${esc(ovenSchedDraft.start_time)}" required>
              <select class="wh-select" data-oven-sched-repeat>
                <option value="once" ${ovenSchedDraft.repeat === "once" ? "selected" : ""}>仅一次</option>
                <option value="daily" ${ovenSchedDraft.repeat === "daily" ? "selected" : ""}>每天</option>
                <option value="workdays" ${ovenSchedDraft.repeat === "workdays" ? "selected" : ""}>工作日</option>
                <option value="weekends" ${ovenSchedDraft.repeat === "weekends" ? "selected" : ""}>周末</option>
              </select>
            </div>
            <button type="submit" class="wh-btn primary oven-sched-submit" ${ovenSchedBusy ? "disabled" : ""}>添加定时烹饪</button>
          </form>
          <div class="wh-sched-list">
            ${ovenSchedules.length ? ovenSchedules.map((r) => {
              const note = r.last_status === "ok"
                ? `上次成功 ${r.last_run_at || ""}`
                : (r.last_status === "error" ? `上次失败：${r.last_error || "请检查炉门"}` : "等待触发");
              return `
                <div class="wh-sched-item${r.enabled ? "" : " is-off"}">
                  <div class="wh-sched-info">
                    <div class="wh-sched-time">
                      <span>${esc(r.start_time)} · ${esc(r.work_model_name)} ${r.temperature}℃/${r.minutes}分</span>
                      <span class="wh-sched-tag">${esc(r.repeat_label || r.repeat)}</span>
                    </div>
                    <div class="wh-sched-sub">${esc(note)}</div>
                  </div>
                  <div class="wh-sched-actions">
                    <button type="button" class="wh-btn" data-oven-sched-toggle="${esc(r.id)}" ${ovenSchedBusy ? "disabled" : ""}>${r.enabled ? "暂停" : "启用"}</button>
                    <button type="button" class="wh-btn danger" data-oven-sched-del="${esc(r.id)}" ${ovenSchedBusy ? "disabled" : ""}>删除</button>
                  </div>
                </div>
              `;
            }).join("") : `<div class="wh-sched-empty">暂无定时任务，将沿用上方选定的模式、温度与时长</div>`}
          </div>
        </div>`}

        ${d.reported_at ? `<p class="ka-foot">上次上报：${esc(d.reported_at)}</p>` : ""}
      </article>
    `;

    if (typeof ovenRoot.querySelectorAll !== "function") return;
    ovenRoot.querySelector("[data-oven-power]")?.addEventListener("click", () => {
      sendOven({ action: "power", power: !d.power }, d.power ? "蒸烤箱已关闭" : "蒸烤箱已开启");
    });
    ovenRoot.querySelector("[data-oven-light]")?.addEventListener("click", () => {
      sendOven({ action: "light", light: !d.light }, d.light ? "炉内照明已关闭" : "炉内照明已开启");
    });
    ovenRoot.querySelectorAll("[data-oven-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.ovenAction;
        const msg = act === "pause" ? "已暂停烹饪" : (act === "resume" ? "已继续烹饪" : "已结束当前烹饪");
        sendOven({ action: act }, msg);
      });
    });
    ovenRoot.querySelectorAll("[data-oven-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.ovenMode);
        const m = modes.find((item) => item.id === id);
        if (m) {
          ovenDraft = {
            work_model: m.id,
            temperature: m.default_temp ?? 100,
            minutes: m.default_min ?? m.default_minutes ?? 20,
          };
          renderOven();
        }
      });
    });
    ovenRoot.querySelectorAll("[data-oven-temp-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const delta = Number(btn.dataset.ovenTempStep);
        const next = Math.max(curMode.min_temp, Math.min(curMode.max_temp, ovenDraft.temperature + delta));
        ovenDraft.temperature = next;
        renderOven();
      });
    });
    ovenRoot.querySelectorAll("[data-oven-min-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const delta = Number(btn.dataset.ovenMinStep);
        const next = Math.max(1, Math.min(180, ovenDraft.minutes + delta));
        ovenDraft.minutes = next;
        renderOven();
      });
    });
    ovenRoot.querySelector("[data-oven-temp]")?.addEventListener("change", (e) => {
      const val = Number(e.target.value);
      if (Number.isFinite(val)) {
        ovenDraft.temperature = Math.max(curMode.min_temp, Math.min(curMode.max_temp, val));
        renderOven();
      }
    });
    ovenRoot.querySelector("[data-oven-minutes]")?.addEventListener("change", (e) => {
      const val = Number(e.target.value);
      if (Number.isFinite(val) && val >= 1 && val <= 180) {
        ovenDraft.minutes = val;
        renderOven();
      }
    });
    ovenRoot.querySelector("[data-oven-start]")?.addEventListener("click", () => {
      sendOven(
        {
          action: "start",
          work_model: ovenDraft.work_model,
          temperature: ovenDraft.temperature,
          minutes: ovenDraft.minutes,
        },
        `已启动 ${curMode.name}`,
        `确认远程启动蒸烤箱「${curMode.name}」（${ovenDraft.temperature}℃，${ovenDraft.minutes} 分钟）？请确保炉内已就绪且炉门闭合。`
      );
    });
    ovenRoot.querySelector("[data-oven-sched-time]")?.addEventListener("change", (e) => {
      ovenSchedDraft.start_time = e.target.value || "18:00";
    });
    ovenRoot.querySelector("[data-oven-sched-repeat]")?.addEventListener("change", (e) => {
      ovenSchedDraft.repeat = e.target.value || "once";
    });
    ovenRoot.querySelector("[data-oven-sched-form]")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (ovenSchedBusy) return;
      ovenSchedBusy = true;
      renderOven();
      try {
        await api("/api/oven/schedules", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({
            start_time: ovenSchedDraft.start_time,
            repeat: ovenSchedDraft.repeat,
            work_model: ovenDraft.work_model,
            temperature: ovenDraft.temperature,
            minutes: ovenDraft.minutes,
            enabled: true,
          }),
        });
        showToast("已添加蒸烤箱定时任务");
        await loadOvenSchedules();
      } catch (err) {
        showToast(err?.message || "添加定时失败");
      } finally {
        ovenSchedBusy = false;
        renderOven();
      }
    });
    ovenRoot.querySelectorAll("[data-oven-sched-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.ovenSchedToggle;
        const rule = ovenSchedules.find((r) => r.id === id);
        if (!rule || ovenSchedBusy) return;
        ovenSchedBusy = true;
        renderOven();
        try {
          await api(`/api/oven/schedules/${encodeURIComponent(id)}`, {
            method: "PUT",
            headers: headers(true),
            body: JSON.stringify({ enabled: !rule.enabled }),
          });
          showToast(rule.enabled ? "已暂停该定时" : "已启用该定时");
          await loadOvenSchedules();
        } catch (err) {
          showToast(err?.message || "更新定时失败");
        } finally {
          ovenSchedBusy = false;
          renderOven();
        }
      });
    });
    ovenRoot.querySelectorAll("[data-oven-sched-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.ovenSchedDel;
        if (!id || ovenSchedBusy) return;
        ovenSchedBusy = true;
        renderOven();
        try {
          await api(`/api/oven/schedules/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers(false),
          });
          showToast("已删除该定时");
          await loadOvenSchedules();
        } catch (err) {
          showToast(err?.message || "删除定时失败");
        } finally {
          ovenSchedBusy = false;
          renderOven();
        }
      });
    });
  }

  async function loadOvenSchedules() {
    if (!ovenRoot) return;
    try {
      const data = await api("/api/oven/schedules", { headers: headers() });
      ovenSchedules = Array.isArray(data?.schedules) ? data.schedules : [];
    } catch {
      // Keep previous list on transient error
    }
  }

  async function loadHood() {
    if (!hoodRoot) return;
    try {
      hoodState = await api("/api/hood", { headers: headers() });
    } catch (err) {
      hoodState = { online: false, error: err?.message || "读取失败", model: "CXW-350-Q2CAi/Wi" };
    }
    renderHood();
  }

  async function loadOven() {
    if (!ovenRoot) return;
    try {
      const [statusData] = await Promise.all([
        api("/api/oven", { headers: headers() }),
        loadOvenSchedules(),
      ]);
      ovenState = statusData;
    } catch (err) {
      ovenState = { online: false, error: err?.message || "读取失败", model: "KZQ45-M1Wi" };
    }
    renderOven();
  }

  async function refreshAll() {
    await Promise.all([loadHood(), loadOven()]);
  }

  return {
    refreshHood: loadHood,
    refreshOven: loadOven,
    refreshAll,
    loadHood,
    loadOven,
    renderHood,
    renderOven,
  };
}

