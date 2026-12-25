// Standalone UI panels for A.O. Smith Range Hood (CXW-350-Q2CAi/Wi) and Steam Oven (KZQ45-M1Wi).
// Works in both H5 (#hoodView / #ovenView) and Desktop (#desktopHood / #desktopOven).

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
  let ovenSchedDraft = { start_time: "07:15", repeat: "once" };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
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
      showToast(okMsg || "油烟机指令已执行");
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
      showToast(okMsg || "蒸烤箱指令已执行");
    } catch (err) {
      showToast(err?.message || "蒸烤箱操作失败");
    } finally {
      ovenBusy = false;
      renderOven();
    }
  }

  function renderHood() {
    if (!hoodRoot || typeof hoodRoot.querySelectorAll !== "function") return;
    const d = hoodState;
    if (!d) {
      hoodRoot.innerHTML = `<article class="purifier-card ka-card"><p class="ka-empty">正在读取史密斯油烟机状态…</p></article>`;
      return;
    }
    const disabled = hoodBusy || !d.can_write;
    const gears = [
      { v: 0, label: "关闭" },
      { v: 1, label: "低速" },
      { v: 2, label: "中速" },
      { v: 3, label: "高速" },
      { v: 4, label: "爆炒" },
    ];
    const delays = [
      { v: 0, label: "取消" },
      { v: 1, label: "1分" },
      { v: 3, label: "3分" },
      { v: 5, label: "5分" },
      { v: 9, label: "9分" },
    ];
    hoodRoot.innerHTML = `
      <article class="purifier-card ka-card${hoodBusy ? " is-busy" : ""}">
        <header class="ka-head">
          <div>
            <span class="micro-label">A.O. SMITH · ${esc(d.model)}</span>
            <h2>${esc(d.name || "史密斯油烟机")}</h2>
            <p class="ka-sub">${d.online ? `AI-LiNK 在线 · ${esc(d.wind_label)}` : esc(d.error || "当前离线")}</p>
          </div>
          <button type="button" class="ka-power${d.power ? " is-on" : ""}" data-hood-power ${disabled ? "disabled" : ""} aria-label="油烟机电源">
            ${d.power ? "运行中" : "已关机"}
          </button>
        </header>

        <div class="ka-metrics">
          <div><span>当前风速</span><strong>${esc(d.wind_label)}</strong></div>
          <div><span>照明灯</span><strong>${d.light ? "开启" : "关闭"}</strong></div>
          <div><span>累计运行</span><strong>${d.run_hours ?? 0}h</strong></div>
        </div>

        <div class="ka-block">
          <div class="ka-block-head"><strong>风速档位</strong><small>支持 4 档调速与爆炒</small></div>
          <div class="ka-pill-row">
            ${gears.map((g) => `<button type="button" class="ka-pill${d.wind_speed === g.v ? " active" : ""}" data-hood-wind="${g.v}" ${disabled ? "disabled" : ""}>${g.label}</button>`).join("")}
          </div>
        </div>

        <div class="ka-block">
          <div class="ka-block-head"><strong>延时关机</strong><small>${d.delay_minutes > 0 ? `当前 ${d.delay_minutes} 分钟` : "未设置"}</small></div>
          <div class="ka-pill-row">
            ${delays.map((dl) => `<button type="button" class="ka-pill${d.delay_minutes === dl.v ? " active" : ""}" data-hood-delay="${dl.v}" ${disabled ? "disabled" : ""}>${dl.label}</button>`).join("")}
          </div>
        </div>

        <div class="ka-toggles">
          <button type="button" class="ka-toggle-btn${d.light ? " active" : ""}" data-hood-toggle="light" ${disabled ? "disabled" : ""}><span>照明灯</span><b>${d.light ? "开" : "关"}</b></button>
          <button type="button" class="ka-toggle-btn${d.linkage ? " active" : ""}" data-hood-toggle="linkage" ${disabled ? "disabled" : ""}><span>烟灶联动</span><b>${d.linkage ? "开" : "关"}</b></button>
          <button type="button" class="ka-toggle-btn${d.change_air ? " active" : ""}" data-hood-toggle="change_air" ${disabled ? "disabled" : ""}><span>新风换气</span><b>${d.change_air ? "开" : "关"}</b></button>
          <button type="button" class="ka-toggle-btn${d.cleaning_lock ? " active" : ""}" data-hood-toggle="cleaning_lock" ${disabled ? "disabled" : ""}><span>清洁锁屏</span><b>${d.cleaning_lock ? "开" : "关"}</b></button>
        </div>
        ${d.reported_at ? `<p class="ka-foot">上次上报：${esc(d.reported_at)}</p>` : ""}
      </article>
    `;

    hoodRoot.querySelector("[data-hood-power]")?.addEventListener("click", () => {
      sendHood({ power: !d.power }, !d.power ? "油烟机已开启" : "油烟机已关闭");
    });
    hoodRoot.querySelectorAll("[data-hood-wind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = Number(btn.dataset.hoodWind);
        sendHood({ wind_speed: v }, `油烟机已切至${gears.find((g) => g.v === v)?.label || v + "档"}`);
      });
    });
    hoodRoot.querySelectorAll("[data-hood-delay]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = Number(btn.dataset.hoodDelay);
        sendHood({ delay_minutes: v }, v ? `已设置 ${v} 分钟延时关机` : "已取消延时关机");
      });
    });
    hoodRoot.querySelectorAll("[data-hood-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.hoodToggle;
        const next = !d[key];
        sendHood({ [key]: next }, "油烟机设置已更新");
      });
    });
  }

  function renderOven() {
    if (!ovenRoot || typeof ovenRoot.querySelectorAll !== "function") return;
    const d = ovenState;
    if (!d) {
      ovenRoot.innerHTML = `<article class="purifier-card ka-card"><p class="ka-empty">正在读取史密斯蒸烤箱状态…</p></article>`;
      return;
    }
    const disabled = ovenBusy || !d.can_write;
    const modes = Array.isArray(d.modes) && d.modes.length ? d.modes : [];
    const activeMode = modes.find((m) => m.id === ovenDraft.work_model) || modes[0];
    if (activeMode) {
      ovenDraft.work_model = activeMode.id;
      if (ovenDraft.temperature < activeMode.min_temp || ovenDraft.temperature > activeMode.max_temp) {
        ovenDraft.temperature = activeMode.default_temp;
      }
    }
    const working = d.device_status === 1;
    const paused = d.device_status === 2;

    ovenRoot.innerHTML = `
      <article class="purifier-card ka-card${ovenBusy ? " is-busy" : ""}">
        <header class="ka-head">
          <div>
            <span class="micro-label">A.O. SMITH · ${esc(d.model)}</span>
            <h2>${esc(d.name || "史密斯蒸烤箱")}</h2>
            <p class="ka-sub">${d.online ? `AI-LiNK 在线 · ${esc(d.status_label)}${d.work_model > 0 ? ` · ${esc(d.work_model_name)}` : ""}` : esc(d.error || "当前离线")}</p>
          </div>
          <button type="button" class="ka-power${d.power ? " is-on" : ""}" data-oven-power ${disabled ? "disabled" : ""}>
            ${d.power ? "已开机" : "已关机"}
          </button>
        </header>

        ${d.door_open ? `<div class="ka-warn">炉门处于打开状态，为保障安全已锁定远程启动烹饪</div>` : ""}
        ${d.descaling_needed ? `<div class="ka-warn">提示：蒸烤箱建议执行除垢保养</div>` : ""}

        <div class="ka-metrics">
          <div><span>工作状态</span><strong>${esc(d.status_label)}</strong></div>
          <div><span>设定温度</span><strong>${d.temperature ? `${d.temperature}°C` : "—"}</strong></div>
          <div><span>剩余时间</span><strong>${d.remaining_minutes ? `${d.remaining_minutes}分` : "—"}</strong></div>
        </div>

        <div class="ka-toggles">
          <button type="button" class="ka-toggle-btn${d.light ? " active" : ""}" data-oven-light ${disabled ? "disabled" : ""}><span>炉内照明</span><b>${d.light ? "开" : "关"}</b></button>
          ${working
            ? `<button type="button" class="ka-toggle-btn" data-oven-action="pause" ${disabled ? "disabled" : ""}><span>暂停烹饪</span><b>暂停</b></button>`
            : (paused
                ? `<button type="button" class="ka-toggle-btn active" data-oven-action="resume" ${disabled || d.door_open ? "disabled" : ""}><span>继续烹饪</span><b>继续</b></button>`
                : `<div class="ka-toggle-btn is-static"><span>炉门状态</span><b>${d.door_open ? "打开" : "已闭合"}</b></div>`)}
          ${(working || paused)
            ? `<button type="button" class="ka-toggle-btn is-danger" data-oven-action="stop" ${disabled ? "disabled" : ""}><span>结束烹饪</span><b>停止</b></button>`
            : `<div class="ka-toggle-btn is-static"><span>水箱状态</span><b>${d.water_tank_open ? "弹出" : "正常"}</b></div>`}
        </div>

        ${modes.length ? `
        <div class="ka-block">
          <div class="ka-block-head"><strong>快捷烹饪启动</strong><small>关门状态下确认后启动</small></div>
          <div class="ka-pill-row ka-pill-wrap">
            ${modes.map((m) => `<button type="button" class="ka-pill${ovenDraft.work_model === m.id ? " active" : ""}" data-oven-mode="${m.id}">${esc(m.name)}</button>`).join("")}
          </div>
          <div class="ka-oven-inputs">
            <label>
              <span>温度 (${activeMode ? `${activeMode.min_temp}–${activeMode.max_temp}°C` : "°C"})</span>
              <input type="number" data-oven-temp min="${activeMode?.min_temp ?? 35}" max="${activeMode?.max_temp ?? 230}" value="${ovenDraft.temperature}" ${activeMode && activeMode.min_temp === activeMode.max_temp ? "readonly" : ""}>
            </label>
            <label>
              <span>时长 (分钟)</span>
              <input type="number" data-oven-min min="1" max="180" value="${ovenDraft.minutes}">
            </label>
          </div>
          <button type="button" class="primary-button ka-start-btn" data-oven-start ${disabled || d.door_open ? "disabled" : ""}>
            启动${esc(activeMode?.name || "烹饪")}（${ovenDraft.temperature}°C · ${ovenDraft.minutes}分钟）
          </button>
        </div>` : ""}
        <div class="ka-block">
          <div class="ka-block-head"><strong>定时烹饪任务</strong><small>到达时间自动按下方所选模式启动</small></div>
          <form class="wh-sched-form" data-oven-sched-form>
            <div class="wh-sched-submit-row">
              <input class="wh-time-input" type="time" data-oven-sched-time value="${esc(ovenSchedDraft.start_time)}" required>
              <select class="wh-select" data-oven-sched-repeat>
                <option value="once" ${ovenSchedDraft.repeat === "once" ? "selected" : ""}>仅一次</option>
                <option value="workdays" ${ovenSchedDraft.repeat === "workdays" ? "selected" : ""}>工作日（周一~五）</option>
                <option value="weekends" ${ovenSchedDraft.repeat === "weekends" ? "selected" : ""}>周末（周六~日）</option>
                <option value="daily" ${ovenSchedDraft.repeat === "daily" ? "selected" : ""}>每天</option>
              </select>
              <button type="submit" class="wh-btn primary" ${ovenSchedBusy ? "disabled" : ""}>添加定时</button>
            </div>
          </form>
          <div class="wh-sched-list">
            ${ovenSchedules.length ? ovenSchedules.map((r) => {
              const note = !r.enabled
                ? (r.repeat === "once" && r.last_status === "ok" ? "单次已执行完成" : "已暂停")
                : (r.last_status === "ok" ? `上次成功 (${r.last_run_date || ""})` : (r.last_status === "failed" ? `上次失败：${r.last_error || "请检查炉门"}` : "等待触发"));
              return `
                <div class="wh-sched-item${r.enabled ? "" : " is-off"}">
                  <div class="wh-sched-info">
                    <div class="wh-sched-time">
                      <span>${esc(r.start_time)} · ${esc(r.mode_name)} ${r.temperature}°C/${r.minutes}分</span>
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
            }).join("") : `<div class="wh-sched-empty">暂无蒸烤箱定时任务（使用上方所选模式、温度与时长）</div>`}
          </div>
        </div>
        ${d.reported_at ? `<p class="ka-foot">上次上报：${esc(d.reported_at)}</p>` : ""}
      </article>
    `;

    ovenRoot.querySelector("[data-oven-power]")?.addEventListener("click", () => {
      const nextAction = d.power ? "power_off" : "power_on";
      const confirmMsg = d.power ? "确认关闭史密斯蒸烤箱并停止当前运行？" : null;
      sendOven({ action: nextAction }, d.power ? "蒸烤箱已关机" : "蒸烤箱已开机待命", confirmMsg);
    });
    ovenRoot.querySelector("[data-oven-light]")?.addEventListener("click", () => {
      sendOven({ action: d.light ? "light_off" : "light_on" }, d.light ? "已关闭炉灯" : "已开启炉灯");
    });
    ovenRoot.querySelectorAll("[data-oven-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.ovenAction;
        const confirmMsg = act === "stop" ? "确认提前结束当前烹饪程序？" : null;
        sendOven({ action: act }, act === "pause" ? "已暂停烹饪" : (act === "resume" ? "已继续烹饪" : "已结束烹饪"), confirmMsg);
      });
    });
    ovenRoot.querySelectorAll("[data-oven-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.ovenMode);
        const found = modes.find((m) => m.id === id);
        if (found) {
          ovenDraft = { work_model: found.id, temperature: found.default_temp, minutes: found.default_min };
          renderOven();
        }
      });
    });
    ovenRoot.querySelector("[data-oven-temp]")?.addEventListener("change", (e) => {
      const val = Number(e.target.value);
      if (Number.isFinite(val)) { ovenDraft.temperature = val; renderOven(); }
    });
    ovenRoot.querySelector("[data-oven-min]")?.addEventListener("change", (e) => {
      const val = Number(e.target.value);
      if (Number.isFinite(val) && val >= 1 && val <= 180) { ovenDraft.minutes = val; renderOven(); }
    });
    ovenRoot.querySelector("[data-oven-start]")?.addEventListener("click", () => {
      const m = modes.find((x) => x.id === ovenDraft.work_model);
      sendOven(
        { action: "start", work_model: ovenDraft.work_model, temperature: ovenDraft.temperature, minutes: ovenDraft.minutes },
        `已启动${m?.name || "烹饪"}`,
        `确认远程启动蒸烤箱「${m?.name || "烹饪"}」（${ovenDraft.temperature}℃，${ovenDraft.minutes} 分钟）？请确认炉腔内已放好食材且炉门闭合。`,
      );
    });
    ovenRoot.querySelector("[data-oven-sched-time]")?.addEventListener("change", (e) => {
      ovenSchedDraft.start_time = e.target.value || "07:15";
    });
    ovenRoot.querySelector("[data-oven-sched-repeat]")?.addEventListener("change", (e) => {
      ovenSchedDraft.repeat = e.target.value || "once";
    });
    ovenRoot.querySelector("[data-oven-sched-form]")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (ovenSchedBusy) return;
      const tVal = ovenRoot.querySelector("[data-oven-sched-time]")?.value || ovenSchedDraft.start_time;
      const rVal = ovenRoot.querySelector("[data-oven-sched-repeat]")?.value || ovenSchedDraft.repeat;
      ovenSchedDraft = { start_time: tVal, repeat: rVal };
      ovenSchedBusy = true;
      renderOven();
      try {
        await api("/api/oven/schedules", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({
            start_time: tVal,
            repeat: rVal,
            work_model: ovenDraft.work_model,
            temperature: ovenDraft.temperature,
            minutes: ovenDraft.minutes,
            enabled: true,
          }),
        });
        showToast("蒸烤箱定时任务已添加");
        await loadOvenSchedules();
      } catch (err) {
        showToast(err?.message || "添加蒸烤箱定时失败");
      } finally {
        ovenSchedBusy = false;
        renderOven();
      }
    });
    ovenRoot.querySelectorAll("[data-oven-sched-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (ovenSchedBusy) return;
        const rule = ovenSchedules.find((x) => x.id === btn.dataset.ovenSchedToggle);
        if (!rule) return;
        ovenSchedBusy = true;
        renderOven();
        try {
          await api(`/api/oven/schedules/${encodeURIComponent(rule.id)}`, {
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
        if (ovenSchedBusy) return;
        const id = btn.dataset.ovenSchedDel;
        if (!window.confirm("确认删除这条蒸烤箱定时任务？")) return;
        ovenSchedBusy = true;
        renderOven();
        try {
          await api(`/api/oven/schedules/${encodeURIComponent(id)}`, {
            method: "DELETE",
            headers: headers(true),
          });
          showToast("已删除定时任务");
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
    try {
      const list = await api("/api/oven/schedules", { headers: headers() });
      ovenSchedules = Array.isArray(list) ? list : [];
    } catch {
      ovenSchedules = [];
    }
  }

  async function refreshHood(force = false) {
    if (!hoodRoot) return;
    try {
      hoodState = await api(`/api/hood${force ? "?refresh=1" : ""}`, { headers: headers() });
    } catch (err) {
      hoodState = { configured: true, online: false, error: err?.message || "读取失败", name: "史密斯油烟机", model: "CXW-350-Q2CAi/Wi", wind_label: "—", wind_speed: 0 };
    }
    renderHood();
  }

  async function refreshOven(force = false) {
    if (!ovenRoot) return;
    try {
      const [st] = await Promise.all([
        api(`/api/oven${force ? "?refresh=1" : ""}`, { headers: headers() }),
        loadOvenSchedules(),
      ]);
      ovenState = st;
    } catch (err) {
      ovenState = { configured: true, online: false, error: err?.message || "读取失败", name: "史密斯蒸烤箱", model: "KZQ45-M1Wi", status_label: "—", modes: [] };
    }
    renderOven();
  }

  return { refreshHood, refreshOven, renderHood, renderOven };
}
