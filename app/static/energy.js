/* SmartHome H5 Home Energy Center (State Grid read-only view + controlled SMS/password auth) */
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

  function createEnergyPanel({ container, api, headers, showToast, onSummary }) {
    let summary = null;
    let selectedAccountId = null;
    let activeTab = "7d"; // 7d | 30d | bills | tou | devices
    let authModalOpen = false;
    let authStep = "start"; // start | verify
    let authId = "";
    let authMode = "sms";
    let draftPhone = "";
    let busy = false;

    async function load(accountId = selectedAccountId) {
      const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
      try {
        summary = await api(`/api/energy/summary${qs}`, { headers: headers() });
        if (summary && summary.selected_account) {
          selectedAccountId = summary.selected_account.account_id;
        }
        if (typeof onSummary === "function") onSummary(summary);
      } catch (err) {
        if (!summary) summary = { ok: false, authorized: false, accounts: [], error: err?.message || "加载失败" };
      }
      render();
      return summary;
    }

    function renderMiniBars(items, height = 110) {
      if (!items || !items.length) return `<div class="en-empty">暂无已发布日用电数据</div>`;
      const maxVal = Math.max(1, ...items.map((r) => Number(r.total_kwh || 0)));
      const w = 320, padL = 8, padR = 8, padT = 16, padB = 22;
      const pw = w - padL - padR, ph = height - padT - padB;
      const step = pw / items.length;
      const bw = Math.max(4, Math.min(22, step * 0.62));
      const bars = items.map((r, i) => {
        const val = Number(r.total_kwh || 0);
        const h = Math.max(2, (val / maxVal) * ph);
        const x = padL + i * step + (step - bw) / 2;
        const y = padT + ph - h;
        const showLabel = items.length <= 8 || i === 0 || i === items.length - 1 || i === Math.floor(items.length / 2);
        const lbl = String(r.usage_date || "").slice(5);
        return `<g>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="var(--app-accent, #007AFF)" opacity="${i === items.length - 1 ? 1 : 0.72}">
            <title>${esc(r.usage_date)} · ${fmt(val, "kWh")}</title>
          </rect>
          ${items.length <= 7 ? `<text x="${(x + bw / 2).toFixed(1)}" y="${(y - 4).toFixed(1)}" text-anchor="middle" font-size="9.5" fill="var(--app-muted)">${fmt(val, "", 1)}</text>` : ""}
          ${showLabel ? `<text x="${(x + bw / 2).toFixed(1)}" y="${height - 5}" text-anchor="middle" font-size="9.5" fill="var(--app-muted)">${esc(lbl)}</text>` : ""}
        </g>`;
      }).join("");
      return `<svg class="en-svg" viewBox="0 0 ${w} ${height}" role="img" aria-label="日用电趋势">${bars}</svg>`;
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
                <button type="button" class="en-seg-btn${authMode === "sms" ? " is-active" : ""}" data-en-auth-mode="sms">短信验证码登录（推荐）</button>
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
        container.innerHTML = `<div class="en-empty">正在读取家庭用电数据…</div>`;
        return;
      }
      const accounts = summary.accounts || [];
      const sel = summary.selected_account;
      const m = summary.metrics || {};

      if (!summary.authorized && !accounts.length) {
        container.innerHTML = `
          <div class="en-card en-onboarding">
            <strong>连接「网上国网」家庭用电</strong>
            <p class="en-hint">支持多户号（如上海浦东 + 江苏南通）、每日峰谷电量、电费余额、月度正式账单与阶梯进度，仅只读查询。</p>
            <button type="button" class="en-btn-primary" data-en-act="open-auth">开始授权登录</button>
          </div>
          ${renderAuthModal()}
        `;
        bind();
        return;
      }

      const balText = m.balance !== null && m.balance !== undefined
        ? `¥${fmt(m.balance, "", 2)}`
        : (m.amount_due !== null && m.amount_due !== undefined ? `待缴 ¥${fmt(m.amount_due, "", 2)}` : "—");
      const deltaBadge = m.delta_vs_prev_kwh !== null && m.delta_vs_prev_kwh !== undefined
        ? `<span class="en-delta ${m.delta_vs_prev_kwh > 0 ? "is-up" : "is-down"}">${m.delta_vs_prev_kwh > 0 ? "+" : ""}${fmt(m.delta_vs_prev_kwh, "度", 1)}</span>`
        : "";
      const tou = m.tou || {};
      const lad = m.ladder || {};
      const est = m.estimate || {};

      let tabBody = "";
      if (activeTab === "7d") {
        tabBody = renderMiniBars(summary.recent_7d || [], 132);
      } else if (activeTab === "30d") {
        tabBody = renderMiniBars(summary.recent_30d || [], 132);
      } else if (activeTab === "bills") {
        const bills = (summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : (summary.daily_monthly || []);
        const isFormal = Boolean(summary.formal_bills && summary.formal_bills.length);
        tabBody = `
          ${est.projected_cost !== null && est.projected_cost !== undefined ? `
            <div class="en-est-box">
              <span>${esc(est.month)} 预估电费（<em class="en-tag-est">估算</em>）</span>
              <strong>约 ¥${fmt(est.projected_cost, "", 2)} · ${fmt(est.projected_kwh, "kWh", 1)}</strong>
              <small>${esc(est.note || "")}</small>
            </div>
          ` : ""}
          ${bills.length ? `<div class="en-list">${bills.slice().reverse().map((b) => `
            <div class="en-list-row">
              <span><strong>${esc(b.bill_month)}</strong>${isFormal ? "" : " <small>日汇总</small>"}</span>
              <span>${fmt(b.total_kwh, "kWh", 1)}${b.total_cost != null ? ` · <strong>¥${fmt(b.total_cost, "", 2)}</strong>` : ""}</span>
            </div>
          `).join("")}</div>` : `<div class="en-empty">暂无月度账单记录</div>`}
        `;
      } else if (activeTab === "tou") {
        const totalTou = (tou.peak_kwh || 0) + (tou.flat_kwh || 0) + (tou.valley_kwh || 0);
        const pPct = totalTou > 0 ? ((tou.peak_kwh / totalTou) * 100).toFixed(1) : 0;
        const fPct = totalTou > 0 ? ((tou.flat_kwh / totalTou) * 100).toFixed(1) : 0;
        const vPct = totalTou > 0 ? ((tou.valley_kwh / totalTou) * 100).toFixed(1) : 0;
        tabBody = `
          <div class="en-subblock">
            <div class="en-subhead"><strong>分时峰谷占比（${esc(m.active_month || "")}）</strong><span>${tou.valley_share_pct != null ? `谷电 ${tou.valley_share_pct}%` : "暂无分时数据"}</span></div>
            ${totalTou > 0 ? `
              <div class="en-tou-bar">
                <i style="width:${pPct}%;background:#f97316" title="峰 ${tou.peak_kwh} kWh"></i>
                <i style="width:${fPct}%;background:#3b82f6" title="平 ${tou.flat_kwh} kWh"></i>
                <i style="width:${vPct}%;background:#10b981" title="谷 ${tou.valley_kwh} kWh"></i>
              </div>
              <div class="en-tou-legend">
                <span><i style="background:#f97316"></i>峰 ${fmt(tou.peak_kwh, "kWh", 1)}</span>
                <span><i style="background:#3b82f6"></i>平 ${fmt(tou.flat_kwh, "kWh", 1)}</span>
                <span><i style="background:#10b981"></i>谷 ${fmt(tou.valley_kwh, "kWh", 1)}</span>
              </div>
            ` : `<div class="en-empty">当前区间暂无峰谷明细</div>`}
          </div>
          <div class="en-subblock">
            <div class="en-subhead"><strong>阶梯电价进度（${esc(lad.tier_label || "第1档")}）</strong><span>年累计 ${fmt(lad.year_kwh, "kWh", 1)}</span></div>
            <div class="en-progress"><i style="width:${Math.min(100, Number(lad.progress_pct || 0))}%"></i></div>
            <small class="en-hint">距下一档阈值（${fmt(lad.next_limit_kwh, "kWh", 0)}）还剩 ${fmt(lad.remaining_to_next_kwh, "kWh", 1)}</small>
          </div>
        `;
      } else if (activeTab === "devices") {
        const rows = (summary.device_breakdown || []).slice().reverse().slice(0, 7);
        tabBody = `
          <p class="en-hint" style="margin:0 0 8px">将国网全屋日用电与已接入计量的米家智能插座按自然日对齐，估算其他未计量设备用电。</p>
          ${rows.length ? `<div class="en-list">${rows.map((r) => `
            <div class="en-list-row">
              <span>${esc(r.usage_date)}</span>
              <span>全屋 <strong>${fmt(r.grid_kwh, "度", 1)}</strong> · 插座 ${r.metered_plug_kwh != null ? fmt(r.metered_plug_kwh, "度", 2) : "—"} · 其他 ${r.unmetered_estimated_kwh != null ? fmt(r.unmetered_estimated_kwh, "度", 1) : "—"}</span>
            </div>
          `).join("")}</div>` : `<div class="en-empty">暂无可对比数据</div>`}
        `;
      }

      container.innerHTML = `
        <div class="en-top-actions">
          <div class="en-acc-pills">
            ${accounts.map((a) => `<button type="button" class="en-pill${sel && a.account_id === sel.account_id ? " is-active" : ""}" data-en-acc="${esc(a.account_id)}">${esc(a.nickname || a.masked_id)}</button>`).join("")}
          </div>
          <div class="en-btn-group">
            <button type="button" class="en-btn-ghost" data-en-act="sync" ${busy ? "disabled" : ""}>${busy ? "同步中…" : "手动同步"}</button>
            <button type="button" class="en-btn-ghost" data-en-act="open-auth">${summary.authorized ? "重授权" : "授权"}</button>
          </div>
        </div>

        <div class="en-kpi-grid">
          <div class="en-kpi">
            <span>最新日用电（${esc(m.latest_data_date || "—")}）</span>
            <strong>${fmt(m.latest_day_kwh, "kWh", 2)} ${deltaBadge}</strong>
          </div>
          <div class="en-kpi">
            <span>${esc(m.active_month || "本月")} 累计</span>
            <strong>${fmt(m.active_month_kwh, "kWh", 1)}</strong>
          </div>
          <div class="en-kpi">
            <span>电费余额 / 待缴</span>
            <strong>${esc(balText)}</strong>
          </div>
          <div class="en-kpi">
            <span>当前阶梯 · 年累计</span>
            <strong>${esc(lad.tier_label || "—")} · ${fmt(m.year_kwh, "度", 0)}</strong>
          </div>
        </div>

        ${(summary.alerts && summary.alerts.length) ? `
          <div class="en-alert-strip">
            ${summary.alerts.map((al) => `<div class="en-alert-item"><strong>${esc(al.title)}</strong><span>${esc(al.detail)}</span></div>`).join("")}
          </div>
        ` : ""}

        <div class="en-card">
          <div class="en-tabs">
            ${[["7d", "近7天"], ["30d", "近30天"], ["bills", "月账单"], ["tou", "峰谷/阶梯"], ["devices", "设备对比"]].map(([k, lbl]) =>
              `<button type="button" class="en-tab${activeTab === k ? " is-active" : ""}" data-en-tab="${k}">${lbl}</button>`
            ).join("")}
          </div>
          <div class="en-tab-body">${tabBody}</div>
          <div class="en-foot-meta">数据所属日：${esc(m.latest_data_date || "—")} · 最近同步：${esc(String(m.synced_at || "—").replace("T", " ").slice(0, 16))}</div>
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
          load(selectedAccountId);
        });
      });
      container.querySelectorAll("[data-en-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.enTab;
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
          } else if (act === "sync") {
            if (busy) return;
            busy = true;
            render();
            try {
              await api("/api/energy/sync", { method: "POST", headers: headers(true) });
              showToast("网上国网用电数据已同步");
              await load(selectedAccountId);
            } catch (err) {
              showToast(err?.message || "同步失败");
            } finally {
              busy = false;
              render();
            }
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

    return { load, render, getSummary: () => summary };
  }

  global.createEnergyPanel = createEnergyPanel;
})(window);
