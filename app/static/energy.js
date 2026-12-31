/* SmartHome H5 Home Energy Center — Lightweight Daily Query View (State Grid Read-Only) */
(function (global) {
  "use strict";

  function esc(v) {
    if (global.SmartHomeUI && global.SmartHomeUI.esc) return global.SmartHomeUI.esc(v);
    return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function fmt(v, unit = "", digits = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    const s = Number.isInteger(n) ? String(n) : n.toFixed(digits).replace(/\.?0+$/, "");
    return unit ? `${s} ${unit}` : s;
  }

  function fmtShortTime(iso) {
    if (!iso) return "—";
    const s = String(iso);
    return s.length >= 16 ? s.slice(5, 16).replace("T", " ") : s;
  }

  function createEnergyPanel({ container, api, headers, showToast, onSummary }) {
    let summary = null;
    let selectedAccountId = null;
    let activeTrend = "7d"; // 7d | 30d | monthly | yearly
    let authModalOpen = false;
    let authStep = "start"; // start | verify
    let authId = "";
    let authMode = "sms";
    let draftPhone = "";
    let busy = false;
    let lastSyncNotice = "";

    async function load(accountId = selectedAccountId) {
      const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
      try {
        const next = await api(`/api/energy/summary${qs}`, { headers: headers() });
        if (next && typeof next === "object") {
          summary = next;
          if (summary.selected_account) {
            selectedAccountId = summary.selected_account.account_id;
          }
          if (typeof onSummary === "function") onSummary(summary);
        }
      } catch (err) {
        const msg = err?.message || "加载能源数据失败";
        if (summary) {
          lastSyncNotice = `${msg}（已保留上次数据）`;
        } else {
          summary = { ok: false, authorized: false, accounts: [], error: msg };
        }
      }
      render();
      return summary;
    }

    async function syncNow() {
      if (busy) return summary;
      if (!summary || !summary.authorized) {
        authModalOpen = true;
        authStep = "start";
        authId = "";
        render();
        return summary;
      }
      busy = true;
      lastSyncNotice = "";
      render();
      try {
        await api("/api/energy/sync", { method: "POST", headers: headers(true) });
        showToast("家庭用电数据已更新");
        await load(selectedAccountId);
      } catch (err) {
        const msg = err?.message || "同步失败";
        const dataDate = summary?.metrics?.latest_data_date;
        lastSyncNotice = dataDate ? `${msg} · 当前展示 ${dataDate} 已同步数据` : msg;
        showToast(msg);
        await load(selectedAccountId);
      } finally {
        busy = false;
        render();
      }
      return summary;
    }

    function renderBarChart(points, { height = 132, showValues = false, labelFmt = (x) => x, unit = "度" } = {}) {
      if (!points || !points.length) {
        return `<div class="en-empty">暂无该维度真实用电数据</div>`;
      }
      const maxVal = Math.max(0.1, ...points.map((p) => Number(p.value || 0)));
      const w = 320;
      const padL = 6;
      const padR = 6;
      const padT = showValues ? 18 : 10;
      const padB = 22;
      const pw = w - padL - padR;
      const ph = height - padT - padB;
      const step = pw / points.length;
      const bw = Math.max(4, Math.min(24, step * 0.58));

      const bars = points.map((p, i) => {
        const val = Number(p.value || 0);
        const h = Math.max(3, (val / maxVal) * ph);
        const x = padL + i * step + (step - bw) / 2;
        const y = padT + ph - h;
        const isLast = i === points.length - 1;
        const showLabel = points.length <= 8
          || i === 0
          || i === points.length - 1
          || (points.length > 8 && i === Math.floor(points.length / 2));
        return `<g>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="${Math.min(4, bw / 2).toFixed(1)}" fill="var(--app-accent, #007AFF)" opacity="${isLast ? "1" : "0.68"}">
            <title>${esc(p.title || p.label)} · ${fmt(val, unit, 2)}</title>
          </rect>
          ${showValues ? `<text x="${(x + bw / 2).toFixed(1)}" y="${Math.max(11, y - 4).toFixed(1)}" text-anchor="middle" font-size="9.5" fill="var(--app-muted)">${fmt(val, "", 1)}</text>` : ""}
          ${showLabel ? `<text x="${(x + bw / 2).toFixed(1)}" y="${height - 5}" text-anchor="middle" font-size="9.5" fill="var(--app-muted)">${esc(labelFmt(p.label))}</text>` : ""}
        </g>`;
      }).join("");

      return `<svg class="en-svg" viewBox="0 0 ${w} ${height}" role="img" aria-label="用电趋势图">${bars}</svg>`;
    }

    function renderTrendBody() {
      if (activeTrend === "7d") {
        const items = summary.recent_7d || [];
        const pts = items.map((r) => ({ label: String(r.usage_date || "").slice(5), title: r.usage_date, value: r.total_kwh }));
        const sum7 = items.reduce((acc, r) => acc + Number(r.total_kwh || 0), 0);
        const avg7 = items.length ? sum7 / items.length : null;
        return `
          ${renderBarChart(pts, { height: 132, showValues: true })}
          ${items.length ? `<div class="en-chart-meta"><span>近 ${items.length} 日合计 ${fmt(sum7, "度", 1)}</span><span>日均 ${fmt(avg7, "度", 1)}</span></div>` : ""}
        `;
      }
      if (activeTrend === "30d") {
        const items = summary.recent_30d || [];
        const pts = items.map((r) => ({ label: String(r.usage_date || "").slice(5), title: r.usage_date, value: r.total_kwh }));
        const sum30 = items.reduce((acc, r) => acc + Number(r.total_kwh || 0), 0);
        const maxRow = items.reduce((best, r) => (!best || Number(r.total_kwh || 0) > Number(best.total_kwh || 0)) ? r : best, null);
        return `
          ${renderBarChart(pts, { height: 132, showValues: false })}
          ${items.length ? `<div class="en-chart-meta"><span>近 ${items.length} 日合计 ${fmt(sum30, "度", 1)}</span><span>峰值 ${maxRow ? `${String(maxRow.usage_date).slice(5)} · ${fmt(maxRow.total_kwh, "度", 1)}` : "—"}</span></div>` : ""}
        `;
      }
      if (activeTrend === "monthly") {
        const items = (summary.monthly_series && summary.monthly_series.length)
          ? summary.monthly_series
          : ((summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : (summary.daily_monthly || []));
        const pts = items.map((b) => ({
          label: `${String(b.bill_month || "").slice(5)}月`,
          title: b.bill_month,
          value: b.total_kwh,
        }));
        return `
          ${renderBarChart(pts, { height: 136, showValues: items.length <= 6 })}
          ${items.length ? `<div class="en-chart-meta"><span>共 ${items.length} 个月真实记录</span><span>最新 ${esc(items[items.length - 1].bill_month)} · ${fmt(items[items.length - 1].total_kwh, "度", 1)}</span></div>` : ""}
        `;
      }
      // yearly
      const years = summary.yearly_stats || [];
      if (!years.length) {
        return `<div class="en-empty">暂无已同步的年度统计数据</div>`;
      }
      const maxYr = Math.max(1, ...years.map((y) => Number(y.total_kwh || 0)));
      return `
        <div class="en-year-list">
          ${years.slice().reverse().map((y) => {
            const pct = Math.max(6, Math.round((Number(y.total_kwh || 0) / maxYr) * 100));
            return `
              <div class="en-year-row">
                <div class="en-year-head">
                  <strong>${esc(y.year)} 年</strong>
                  <span>${fmt(y.total_kwh, "度", 1)}${y.total_cost != null ? ` · ¥${fmt(y.total_cost, "", 2)}` : ""}</span>
                </div>
                <div class="en-progress"><i style="width:${pct}%"></i></div>
                <small class="en-hint">已汇总 ${y.months} 个月${y.formal_months ? `（含 ${y.formal_months} 期正式账单）` : ""}</small>
              </div>
            `;
          }).join("")}
        </div>
      `;
    }

    function renderAuthModal() {
      if (!authModalOpen) return "";
      return `
        <div class="en-modal-backdrop" data-en-backdrop="close-auth">
          <div class="en-modal">
            <div class="en-modal-head">
              <strong>网上国网只读授权</strong>
              <button type="button" class="en-btn-ghost" data-en-act="close-auth">关闭</button>
            </div>
            <p class="en-hint">仅用于只读查询电费余额、日用电与账单，不涉及缴费或账户变更，凭据本地加密保存。</p>
            ${authStep === "start" ? `
              <div class="en-seg">
                <button type="button" class="en-seg-btn${authMode === "sms" ? " is-active" : ""}" data-en-auth-mode="sms">短信验证码（推荐）</button>
                <button type="button" class="en-seg-btn${authMode === "password" ? " is-active" : ""}" data-en-auth-mode="password">密码登录</button>
              </div>
              <label class="en-field">
                <span>注册手机号</span>
                <input id="enPhoneInput" type="tel" inputmode="numeric" maxlength="11" value="${esc(draftPhone)}" placeholder="请输入 11 位手机号" autocomplete="tel">
              </label>
              ${authMode === "password" ? `
                <label class="en-field">
                  <span>登录密码</span>
                  <input id="enPwdInput" type="password" placeholder="请输入网上国网密码" autocomplete="current-password">
                </label>
              ` : ""}
              <button type="button" class="en-btn-primary" data-en-act="auth-start" ${busy ? "disabled" : ""}>${busy ? "请求中…" : (authMode === "sms" ? "发送短信验证码" : "登录并同步")}</button>
            ` : `
              <label class="en-field">
                <span>6 位短信验证码</span>
                <input id="enSmsInput" type="text" inputmode="numeric" maxlength="8" placeholder="请输入收到的短信验证码" autocomplete="one-time-code">
              </label>
              <button type="button" class="en-btn-primary" data-en-act="auth-verify" ${busy ? "disabled" : ""}>${busy ? "验证并同步中…" : "确认授权并同步"}</button>
            `}
          </div>
        </div>
      `;
    }

    function render() {
      if (!container) return;
      if (!summary) {
        container.innerHTML = `<div class="en-empty">正在读取本地已同步的用电数据…</div>`;
        return;
      }

      const accounts = summary.accounts || [];
      const sel = summary.selected_account;
      const m = summary.metrics || {};
      const auth = summary.auth || {};

      if (!summary.authorized && !accounts.length) {
        container.innerHTML = `
          <div class="en-card en-onboarding">
            <div class="en-onboarding-ico">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>
            </div>
            <strong>连接「网上国网」家庭用电</strong>
            <p class="en-hint">只读查询电费余额、日/月/年用电趋势、峰谷占比与阶梯进度，数据本地加密保存。</p>
            <button type="button" class="en-btn-primary" data-en-act="open-auth">开始授权登录</button>
          </div>
          ${renderAuthModal()}
        `;
        bind();
        return;
      }

      // 4 Core KPIs
      const isPostpaid = m.balance === null || m.balance === undefined;
      const balLabel = !isPostpaid ? "电费余额" : (m.amount_due != null ? "待缴电费" : "电费余额");
      const balValue = !isPostpaid
        ? `¥${fmt(m.balance, "", 2)}`
        : (m.amount_due != null ? `¥${fmt(m.amount_due, "", 2)}` : "—");

      const monthTitle = m.active_month_is_current
        ? "本月累计用电"
        : (m.active_month ? `${Number(String(m.active_month).slice(5))}月累计用电` : "本月累计用电");

      const latestDateShort = m.latest_data_date ? String(m.latest_data_date).slice(5) : "—";
      const deltaBadge = m.delta_vs_prev_kwh !== null && m.delta_vs_prev_kwh !== undefined
        ? `<span class="en-delta ${m.delta_vs_prev_kwh > 0 ? "is-up" : "is-down"}">${m.delta_vs_prev_kwh > 0 ? "+" : ""}${fmt(m.delta_vs_prev_kwh, "", 1)}</span>`
        : "";

      const lastBill = m.last_bill;
      const lastBillTitle = lastBill?.bill_month
        ? `上月实际电费（${Number(String(lastBill.bill_month).slice(5))}月）`
        : "上月实际电费";
      const lastBillValue = lastBill && lastBill.total_cost !== null && lastBill.total_cost !== undefined
        ? `¥${fmt(lastBill.total_cost, "", 2)}`
        : "—";

      const tou = m.tou || {};
      const lad = m.ladder || {};
      const est = m.estimate || {};
      const bills = (summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : [];
      const totalTou = Number(tou.peak_kwh || 0) + Number(tou.flat_kwh || 0) + Number(tou.valley_kwh || 0);
      const pPct = totalTou > 0 ? ((tou.peak_kwh / totalTou) * 100).toFixed(1) : 0;
      const fPct = totalTou > 0 ? ((tou.flat_kwh / totalTou) * 100).toFixed(1) : 0;
      const vPct = totalTou > 0 ? ((tou.valley_kwh / totalTou) * 100).toFixed(1) : 0;

      const syncWarn = lastSyncNotice
        || (auth.last_sync_status && auth.last_sync_status !== "ok" && auth.last_sync_error
          ? `上次同步未完成：${auth.last_sync_error}（当前保留 ${m.latest_data_date || "历史"} 数据）`
          : "");

      container.innerHTML = `
        ${accounts.length > 1 ? `
          <div class="en-acc-bar" role="tablist" aria-label="切换户号">
            ${accounts.map((a) => `
              <button type="button" role="tab" aria-selected="${sel && a.account_id === sel.account_id ? "true" : "false"}" class="en-pill${sel && a.account_id === sel.account_id ? " is-active" : ""}" data-en-acc="${esc(a.account_id)}">${esc(a.nickname || a.masked_id)}</button>
            `).join("")}
          </div>
        ` : ""}

        ${busy ? `<div class="en-sync-banner">正在从网上国网同步当前能源数据…</div>` : ""}
        ${syncWarn ? `<div class="en-sync-warn">${esc(syncWarn)}</div>` : ""}

        <div class="en-kpi-grid">
          <div class="en-kpi">
            <span>${esc(balLabel)}</span>
            <strong>${esc(balValue)}</strong>
          </div>
          <div class="en-kpi">
            <span>${esc(monthTitle)}</span>
            <strong>${fmt(m.active_month_kwh, "度", 1)}</strong>
          </div>
          <div class="en-kpi">
            <span>最新日用电（${esc(latestDateShort)}）</span>
            <strong>${fmt(m.latest_day_kwh, "度", 1)} ${deltaBadge}</strong>
          </div>
          <div class="en-kpi">
            <span>${esc(lastBillTitle)}</span>
            <strong>${esc(lastBillValue)}</strong>
          </div>
        </div>

        ${(summary.alerts && summary.alerts.length) ? `
          <div class="en-alert-strip">
            ${summary.alerts.map((al) => `<div class="en-alert-item"><strong>${esc(al.title)}</strong><span>${esc(al.detail)}</span></div>`).join("")}
          </div>
        ` : ""}

        <div class="en-card">
          <div class="en-card-head">
            <strong>用电趋势</strong>
            <div class="en-tabs" role="tablist">
              ${[["7d", "7天"], ["30d", "30天"], ["monthly", "月度"], ["yearly", "年度"]].map(([k, lbl]) =>
                `<button type="button" role="tab" aria-selected="${activeTrend === k ? "true" : "false"}" class="en-tab${activeTrend === k ? " is-active" : ""}" data-en-tab="${k}">${lbl}</button>`
              ).join("")}
            </div>
          </div>
          <div class="en-tab-body">${renderTrendBody()}</div>
        </div>

        ${totalTou > 0 ? `
          <div class="en-card">
            <div class="en-subhead">
              <strong>峰谷用电分析（${esc(m.active_month || "")}）</strong>
              <span class="en-accent-val">${tou.valley_share_pct != null ? `谷电 ${tou.valley_share_pct}%` : ""}</span>
            </div>
            <div class="en-tou-bar">
              <i style="width:${pPct}%;background:#f97316" title="峰 ${tou.peak_kwh} kWh"></i>
              <i style="width:${fPct}%;background:#3b82f6" title="平 ${tou.flat_kwh} kWh"></i>
              <i style="width:${vPct}%;background:#10b981" title="谷 ${tou.valley_kwh} kWh"></i>
            </div>
            <div class="en-tou-legend">
              <span><i style="background:#f97316"></i>峰 ${fmt(tou.peak_kwh, "度", 1)}</span>
              <span><i style="background:#3b82f6"></i>平 ${fmt(tou.flat_kwh, "度", 1)}</span>
              <span><i style="background:#10b981"></i>谷 ${fmt(tou.valley_kwh, "度", 1)}</span>
            </div>
          </div>
        ` : ""}

        <div class="en-card">
          <div class="en-subhead">
            <strong>阶梯电价进度 · ${esc(lad.tier_label || "第1档")}</strong>
            <span>年累计 ${fmt(lad.year_kwh, "度", 0)}</span>
          </div>
          <div class="en-progress"><i style="width:${Math.min(100, Number(lad.progress_pct || 0))}%"></i></div>
          <div class="en-chart-meta">
            <span>当前档位进度 ${fmt(lad.progress_pct, "%", 0)}</span>
            <span>距下一档余 ${fmt(lad.remaining_to_next_kwh, "度", 0)}</span>
          </div>
        </div>

        ${bills.length ? `
          <div class="en-card">
            <div class="en-subhead">
              <strong>历史电费账单</strong>
              <span>共 ${bills.length} 期</span>
            </div>
            ${est.projected_cost != null ? `
              <div class="en-est-row">
                <span>${esc(est.month)} 预估 <em class="en-tag-est">估算</em></span>
                <span>约 ${fmt(est.projected_kwh, "度", 0)} · <strong>¥${fmt(est.projected_cost, "", 2)}</strong></span>
              </div>
            ` : ""}
            <div class="en-list">
              ${bills.slice().reverse().slice(0, 6).map((b) => `
                <div class="en-list-row">
                  <span><strong>${esc(b.bill_month)}</strong>${b.meter_reading != null ? ` <small class="en-muted">表底 ${fmt(b.meter_reading, "", 1)}</small>` : ""}</span>
                  <span>${fmt(b.total_kwh, "度", 1)}${b.total_cost != null ? ` · <strong>¥${fmt(b.total_cost, "", 2)}</strong>` : ""}</span>
                </div>
              `).join("")}
            </div>
          </div>
        ` : ""}

        <div class="en-foot-bar">
          <span>数据截至 ${esc(m.latest_data_date || "—")} · 同步于 ${esc(fmtShortTime(m.synced_at))}</span>
          <button type="button" class="en-link-btn" data-en-act="open-auth">${summary.authorized ? "授权管理" : "重新授权"}</button>
        </div>
        ${renderAuthModal()}
      `;
      bind();
    }

    function bind() {
      if (!container) return;
      const backdrop = container.querySelector("[data-en-backdrop='close-auth']");
      if (backdrop) {
        backdrop.addEventListener("click", (ev) => {
          if (ev.target === backdrop) {
            authModalOpen = false;
            render();
          }
        });
      }
      const phoneInput = container.querySelector("#enPhoneInput");
      if (phoneInput) {
        phoneInput.addEventListener("input", () => {
          draftPhone = phoneInput.value;
        });
      }
      container.querySelectorAll("[data-en-acc]").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedAccountId = btn.dataset.enAcc;
          lastSyncNotice = "";
          load(selectedAccountId);
        });
      });
      container.querySelectorAll("[data-en-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTrend = btn.dataset.enTab;
          render();
        });
      });
      container.querySelectorAll("[data-en-auth-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const inp = container.querySelector("#enPhoneInput");
          if (inp) draftPhone = inp.value;
          authMode = btn.dataset.enAuthMode;
          render();
        });
      });
      container.querySelectorAll("[data-en-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const act = btn.dataset.enAct;
          if (act === "open-auth") {
            authModalOpen = true;
            authStep = "start";
            authId = "";
            render();
          } else if (act === "close-auth") {
            authModalOpen = false;
            render();
          } else if (act === "auth-start") {
            const phone = (container.querySelector("#enPhoneInput")?.value || "").trim();
            const password = (container.querySelector("#enPwdInput")?.value || "").trim();
            if (!phone) { showToast("请输入手机号"); return; }
            busy = true;
            render();
            try {
              const res = await api("/api/energy/auth/start", {
                method: "POST",
                headers: headers(true),
                body: JSON.stringify({ phone, mode: authMode, password }),
              });
              if (res && res.status === "sms_required") {
                authId = res.auth_id;
                authStep = "verify";
                showToast(res.message || "短信验证码已发送");
              } else {
                authModalOpen = false;
                draftPhone = "";
                showToast("授权并首次同步成功");
                await load();
              }
            } catch (err) {
              showToast(err?.message || "授权请求失败");
            } finally {
              busy = false;
              render();
            }
          } else if (act === "auth-verify") {
            const smsCode = (container.querySelector("#enSmsInput")?.value || "").trim();
            if (!smsCode) { showToast("请输入短信验证码"); return; }
            busy = true;
            render();
            try {
              await api("/api/energy/auth/verify", {
                method: "POST",
                headers: headers(true),
                body: JSON.stringify({ auth_id: authId, sms_code: smsCode }),
              });
              authModalOpen = false;
              draftPhone = "";
              showToast("授权成功并已完成数据同步");
              await load();
            } catch (err) {
              showToast(err?.message || "验证码验证失败");
            } finally {
              busy = false;
              render();
            }
          }
        });
      });
    }

    return { load, syncNow, render, getSummary: () => summary };
  }

  global.createEnergyPanel = createEnergyPanel;
})(window);
