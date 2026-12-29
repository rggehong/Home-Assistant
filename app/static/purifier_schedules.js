// Standalone recurring heating time-range schedule card for A.O. Smith DR1600HF2 purifier (H5 + Desktop).
function createPurifierSchedulePanel({ mobile, api, headers, showToast, purifierPanel }) {
  const host = document.querySelector(mobile ? "#purifierView .purifier-card" : "#desktopPurifier");
  if (!host || typeof host.querySelector !== "function") return { load: async () => {} };

  let rules = [];
  let saving = false;
  let changing = false;
  let loadVersion = 0;
  let draft = { start_time: "07:00", end_time: "22:30", repeat: "workdays" };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ensureMount() {
    let mount = host.querySelector(".purifier-sched-mount");
    if (!mount) {
      mount = document.createElement("div");
      mount.className = "purifier-sched-mount";
      const setupBtn = host.querySelector("#purifierSetupButton");
      if (mobile && setupBtn && setupBtn.parentNode === host) {
        host.insertBefore(mount, setupBtn);
      } else {
        host.appendChild(mount);
      }
    }
    return mount;
  }

  const STATUS_MAP = {
    ok: { label: "执行成功", cls: "is-ok" },
    running: { label: "执行中", cls: "is-running" },
    failed: { label: "执行失败", cls: "is-fail" },
    offline: { label: "设备离线", cls: "is-fail" },
    unconfirmed: { label: "状态待确认", cls: "is-warn" },
    skipped: { label: "已跳过", cls: "is-skip" },
  };

  function statusLabel(st) {
    return (STATUS_MAP[st] && STATUS_MAP[st].label) || "等待执行";
  }

  function formatNextRun(item) {
    if (!item.enabled) return "已暂停";
    if (!item.next_run_at) return "等待调度";
    const s = String(item.next_run_at).replace("T", " ").slice(5, 16);
    return `下次：${s} ${item.next_action === "off" ? "关闭" : "开启"}`;
  }

  function formatNote(item) {
    const parts = [formatNextRun(item)];
    if (protectedRun(item)) parts.push("保留到期关加热保护");
    if (item.last_on_status) {
      parts.push(`开:${statusLabel(item.last_on_status)}${item.last_on_error ? `(${item.last_on_error})` : ""}`);
    }
    if (item.last_off_status) {
      parts.push(`关:${statusLabel(item.last_off_status)}${item.last_off_error ? `(${item.last_off_error})` : ""}`);
    }
    if (item.last_duration_ms != null) {
      parts.push(`耗时 ${(item.last_duration_ms / 1000).toFixed(1)}s`);
    }
    return parts.join(" · ");
  }

  function protectedRun(item) {
    return item.heating_owned === true || item.protection_pending === true;
  }

  function askAction(item, action) {
    if (!protectedRun(item)) {
      return window.confirm(`确认${action}此时段？${action}定时不会关闭当前加热。`) ? "keep" : "cancel";
    }
    return new Promise(resolve => {
      const dialog = document.createElement("dialog");
      dialog.className = "purifier-stop-dialog";
      const title = document.createElement("strong");
      title.id = "purifierStopTitle";
      title.textContent = `${action} ${item.start_time} ~ ${item.end_time} 定时？`;
      dialog.setAttribute("aria-labelledby", title.id);
      const hint = document.createElement("p");
      hint.textContent = "此时段仍有到期保护。关闭加热只改变加热开关，不关闭整机。";
      dialog.append(title, hint);
      const stack = window.SmartHomeUI?.backStack;
      const layer = "purifier:schedule-choice";
      for (const [choice, label, style] of [
        ["stop", action + "并关闭加热", "danger"],
        ["keep", "仅" + action + "，保留到期保护", ""],
        ["cancel", "取消", "secondary"],
      ]) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "wh-btn " + style;
        btn.textContent = label;
        btn.autofocus = choice === "cancel";
        btn.addEventListener("click", () => dialog.close(choice));
        dialog.append(btn);
      }
      dialog.addEventListener("close", () => {
        stack?.remove(layer);
        dialog.remove();
        resolve(dialog.returnValue || "cancel");
      }, { once: true });
      document.body.append(dialog);
      dialog.showModal();
      stack?.push(layer, () => dialog.close("cancel"));
    });
  }

  function stopResult(stop) {
    const label = stop?.status === "confirmed" ? "设备已确认关闭加热" :
      stop?.status === "skipped" ? "已跳过关闭加热" :
      stop?.status === "failed" ? "关闭加热失败" : "关闭加热未确认";
    return typeof stop?.message === "string" && stop.message ? label + "：" + stop.message : label;
  }

  async function changeRule(id, action) {
    if (saving || changing) return;
    const item = rules.find(rule => String(rule.id) === id);
    if (!item || (action === "暂停" && !item.enabled) || (action === "启用" && item.enabled)) return;
    changing = true;
    ++loadVersion;
    try {
      const enable = action === "启用";
      const choice = enable ? "keep" : await askAction(item, action);
      if (choice !== "stop" && choice !== "keep") return;
      const stop = choice === "stop";
      const route = "/api/purifier/schedules/" + encodeURIComponent(id) + (stop ? "?stop_heating=true" : "");
      const send = () => api(route, action === "删除"
        ? { method: "DELETE", headers: headers() }
        : { method: "PUT", headers: headers(true), body: JSON.stringify({ enabled: enable }) });
      const result = stop && purifierPanel ? await purifierPanel.runScheduledStop(send) : await send();
      const changed = action === "删除" ? result?.deleted === true : result?.enabled === enable;
      const message = stop ? stopResult(result?.heating_stop) : enable || !changed ? "" :
        protectedRun(item) ? "未请求立即关闭加热，保留到期保护" : "未请求关闭加热";
      const summary = changed ? "定时时段已" + action : "定时" + action + "结果未确认，请刷新查看";
      showToast(summary + (message ? " · " + message : ""));
      await load(true);
    } catch (err) {
      showToast(err.message || action + "结果未确认，请刷新查看");
    } finally {
      changing = false;
    }
  }

  function renderHistory(item) {
    const hist = Array.isArray(item.history) ? item.history : [];
    const hasWarn = item.last_on_status === "failed" || item.last_off_status === "failed"
      || item.last_on_status === "unconfirmed" || item.last_off_status === "unconfirmed"
      || Boolean(item.conflict_note);
    if (!hist.length && !hasWarn) return "";
    const rows = hist.slice(0, 6).map((h) => {
      const t = String(h.at || "").replace("T", " ").slice(5, 16);
      const act = h.action === "off" ? "关加热" : "开加热";
      const dur = h.duration_ms != null ? ` (${(h.duration_ms / 1000).toFixed(1)}s)` : "";
      const err = h.error ? ` — ${esc(h.error)}` : "";
      return `<div>${esc(t)} · ${act} · ${esc(statusLabel(h.status))}${dur}${err}</div>`;
    }).join("");
    const warnLine = item.conflict_note ? `<div style="color:#b45309">⚠ ${esc(item.conflict_note)}</div>` : "";
    return `
      <details style="margin-top:6px;font-size:11px;color:var(--text-secondary,#64748b)">
        <summary style="cursor:pointer;font-weight:600">诊断与执行历史${hist.length ? ` (${hist.length})` : ""}</summary>
        <div style="margin-top:4px;display:flex;flex-direction:column;gap:3px">${warnLine}${rows || "<div>暂无历史记录</div>"}</div>
      </details>
    `;
  }

  function render() {
    const mount = ensureMount();
    const active = document.activeElement;
    if (active && mount.contains(active) && active.matches("input, select")) return;

    const listHtml = rules.length
      ? rules.map((item) => `
          <div class="wh-sched-item ${item.enabled ? "" : "is-disabled"}">
            <div class="wh-sched-info">
              <span class="wh-sched-time">${esc(item.start_time)} ~ ${esc(item.end_time)}</span>
              <span class="wh-sched-tag">${esc(item.repeat_label)}</span>
              <span class="wh-sched-sub">${esc(formatNote(item))}</span>
              ${renderHistory(item)}
            </div>
            <div class="wh-sched-actions">
              <button type="button" class="wh-btn secondary sm" data-pf-sched-toggle="${esc(item.id)}" data-pf-sched-next="${item.enabled ? "0" : "1"}">${item.enabled ? "暂停" : "启用"}</button>
              <button type="button" class="wh-btn danger sm" data-pf-sched-del="${esc(item.id)}">删除</button>
            </div>
          </div>
        `).join("")
      : `<p class="wh-sched-empty">尚未设置加热定时时段（可设工作日/周末自动开关加热）</p>`;

    mount.innerHTML = `
      <div class="wh-sched-card">
        <div class="wh-sched-head">
          <strong>加热定时时段</strong>
          <small>到点自动开 · 结束自动关</small>
        </div>
        <form class="wh-sched-form" data-pf-sched-form>
          <div class="wh-sched-time-row">
            <label>
              <span>开启时间</span>
              <input class="wh-time-input" type="time" name="start_time" value="${esc(draft.start_time)}" required>
            </label>
            <span class="wh-sched-sep">~</span>
            <label>
              <span>关闭时间</span>
              <input class="wh-time-input" type="time" name="end_time" value="${esc(draft.end_time)}" required>
            </label>
          </div>
          <div class="wh-sched-submit-row">
            <select class="wh-select" name="repeat" aria-label="重复周期">
              <option value="workdays" ${draft.repeat === "workdays" ? "selected" : ""}>工作日 (周一~五)</option>
              <option value="weekends" ${draft.repeat === "weekends" ? "selected" : ""}>周末 (周六~日)</option>
              <option value="daily" ${draft.repeat === "daily" ? "selected" : ""}>每天</option>
            </select>
            <button type="submit" class="wh-btn" ${saving ? "disabled" : ""}>${saving ? "保存中…" : "添加时段"}</button>
          </div>
        </form>
        <div class="wh-sched-list">${listHtml}</div>
      </div>
    `;

    if (typeof mount.querySelector !== "function" || typeof mount.querySelectorAll !== "function") return;
    const form = mount.querySelector("[data-pf-sched-form]");
    if (form) {
      form.addEventListener("change", () => {
        const fd = new FormData(form);
        draft = {
          start_time: String(fd.get("start_time") || "07:00"),
          end_time: String(fd.get("end_time") || "22:30"),
          repeat: String(fd.get("repeat") || "workdays"),
        };
      });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (saving || changing) return;
        const fd = new FormData(form);
        const payload = {
          start_time: String(fd.get("start_time") || ""),
          end_time: String(fd.get("end_time") || ""),
          repeat: String(fd.get("repeat") || "workdays"),
          enabled: true,
        };
        if (!/^\d{2}:\d{2}$/.test(payload.start_time) || !/^\d{2}:\d{2}$/.test(payload.end_time)) {
          showToast("请选择有效的开启和关闭时间");
          return;
        }
        if (payload.start_time === payload.end_time) {
          showToast("开启时间和关闭时间不能相同");
          return;
        }
        draft = { start_time: payload.start_time, end_time: payload.end_time, repeat: payload.repeat };
        saving = true;
        render();
        try {
          await api("/api/purifier/schedules", {
            method: "POST",
            headers: headers(true),
            body: JSON.stringify(payload),
          });
          await load();
          showToast("净水机加热定时已添加");
        } catch (err) {
          showToast(err.message || "添加定时失败");
        } finally {
          saving = false;
          render();
        }
      });
    }

    mount.querySelectorAll("[data-pf-sched-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-pf-sched-toggle");
        const nextEnabled = btn.getAttribute("data-pf-sched-next") === "1";
        return changeRule(id, nextEnabled ? "启用" : "暂停");
      });
    });

    mount.querySelectorAll("[data-pf-sched-del]").forEach((btn) => {
      btn.addEventListener("click", () => changeRule(btn.getAttribute("data-pf-sched-del"), "删除"));
    });
  }

  async function load(afterChange = false) {
    if (changing && !afterChange) return;
    const version = ++loadVersion;
    try {
      const list = await api("/api/purifier/schedules", { headers: headers() });
      if (version !== loadVersion) return;
      rules = Array.isArray(list) ? list : [];
      render();
    } catch {
      if (version === loadVersion) render();
    }
  }

  return { load, render };
}
