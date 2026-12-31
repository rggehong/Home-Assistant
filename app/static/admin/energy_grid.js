/* PC Admin Home Energy Center (State Grid multi-account overview, charts, bills, alerts, sync & auth) */
(() => {
  "use strict";

  async function mount(host, ctx, chartFn) {
    const { esc: e, get, send, toast, badge } = ctx;
    const canManage = ctx.can?.("system.manage") !== false;
    const canExport = ctx.can?.("data.export") !== false;

    let summary = null;
    let syncLogs = [];
    let selectedAccountId = null;
    let subTab = "overview"; // overview | bills | devices | logs | settings
    let authStep = "idle"; // idle | start | verify
    let authMode = "sms";
    let authId = "";
    let busy = false;

    const fmt = (v, unit = "", d = 2) => {
      if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
      const n = Number(v);
      const s = Number.isInteger(n) ? String(n) : n.toFixed(d).replace(/\.?0+$/, "");
      return unit ? `${s} ${unit}` : s;
    };

    async function load(accId = selectedAccountId) {
      const qs = accId ? `?account_id=${encodeURIComponent(accId)}` : "";
      const [sum, logs] = await Promise.all([
        get(`/api/energy/summary${qs}`),
        get("/api/energy/sync/logs?limit=20").catch(() => ({ items: [] })),
      ]);
      if (!ctx.current()) return;
      summary = sum;
      syncLogs = (logs && logs.items) || [];
      if (sum && sum.selected_account) selectedAccountId = sum.selected_account.account_id;
      render();
    }

    function renderAuthBox() {
      if (authStep === "idle") return "";
      return `
        <section class="pc-box pc-stack" style="border-color:var(--pc-brand)">
          <div class="pc-toolbar">
            <strong>网上国网只读授权</strong>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-eg-act="cancel-auth">取消</button>
          </div>
          <p class="pc-muted" style="margin:0">仅用于只读查询家庭电量、电费余额与账单，不涉及缴费或账户变更，凭据本地 0600 加密存储。</p>
          ${authStep === "start" ? `
            <div class="pc-toolbar">
              <button type="button" class="pc-btn${authMode === "sms" ? " pc-primary" : ""}" data-eg-mode="sms">短信验证码登录（推荐）</button>
              <button type="button" class="pc-btn${authMode === "password" ? " pc-primary" : ""}" data-eg-mode="password">手机号 + 密码登录</button>
            </div>
            <div class="pc-toolbar">
              <label class="pc-field"><span>注册手机号</span><input id="egPhone" type="tel" maxlength="11" placeholder="11 位手机号"></label>
              ${authMode === "password" ? `<label class="pc-field"><span>登录密码</span><input id="egPwd" type="password" placeholder="网上国网密码"></label>` : ""}
              <button type="button" class="pc-btn pc-primary" data-eg-act="auth-start" ${busy ? "disabled" : ""}>${busy ? "请求中…" : (authMode === "sms" ? "发送验证码" : "登录并同步")}</button>
            </div>
          ` : `
            <div class="pc-toolbar">
              <label class="pc-field"><span>6 位短信验证码</span><input id="egSms" type="text" maxlength="8" placeholder="请输入短信验证码"></label>
              <button type="button" class="pc-btn pc-primary" data-eg-act="auth-verify" ${busy ? "disabled" : ""}>${busy ? "验证同步中…" : "确认授权并同步"}</button>
            </div>
          `}
        </section>
      `;
    }

    function render() {
      if (!summary) {
        host.innerHTML = `<section class="pc-box"><p class="pc-muted">正在加载家庭电网数据…</p></section>`;
        return;
      }
      const accounts = summary.accounts || [];
      const sel = summary.selected_account;
      const m = summary.metrics || {};
      const tou = m.tou || {};
      const lad = m.ladder || {};
      const est = m.estimate || {};
      const cfg = summary.alert_config || {};

      if (!summary.authorized && !accounts.length) {
        host.innerHTML = `
          <div class="pc-stack">
            <section class="pc-box pc-stack">
              <strong>尚未授权「网上国网」家庭用电账号</strong>
              <p class="pc-muted" style="margin:0">支持上海浦东、江苏南通等国家电网多户号只读接入，每日定时同步 2 次，展示峰谷电量、电费余额、月度账单与阶梯进度。</p>
              ${canManage ? `<div><button type="button" class="pc-btn pc-primary" data-eg-act="open-auth">立即授权登录</button></div>` : ""}
            </section>
            ${renderAuthBox()}
          </div>
        `;
        bind();
        return;
      }

      const balText = m.balance != null ? `¥${fmt(m.balance)}` : (m.amount_due != null ? `待缴 ¥${fmt(m.amount_due)}` : "—");
      const trendSeries = [{
        name: `${sel?.nickname || "家庭总用电"} (日用电)`,
        data: (summary.recent_30d || []).map((r) => ({
          t: Math.floor(Date.parse(`${r.usage_date}T00:00:00+08:00`) / 1000),
          y: r.total_kwh,
          tag: r.valley_kwh != null ? `峰${fmt(r.peak_kwh)}/谷${fmt(r.valley_kwh)}` : "",
        })),
      }];

      let body = "";
      if (subTab === "overview") {
        body = `
          <div class="pc-grid">
            <div class="pc-box"><span class="pc-muted">最新日用电（${e(m.latest_data_date || "—")}）</span><strong>${fmt(m.latest_day_kwh, "kWh")}</strong><p class="pc-muted">${m.delta_vs_prev_kwh != null ? `较前日 ${m.delta_vs_prev_kwh > 0 ? "+" : ""}${fmt(m.delta_vs_prev_kwh, "kWh", 1)}` : "—"}</p></div>
            <div class="pc-box"><span class="pc-muted">${e(m.active_month || "本月")}累计用电</span><strong>${fmt(m.active_month_kwh, "kWh", 1)}</strong><p class="pc-muted">已发布 ${m.active_month_days || 0} 天</p></div>
            <div class="pc-box"><span class="pc-muted">电费余额 / 待缴</span><strong>${e(balText)}</strong><p class="pc-muted">${sel?.billing_type === "prepaid" ? "预付费账户" : (sel?.billing_type === "postpaid" ? "后付费账户" : "国网账单")}</p></div>
            <div class="pc-box"><span class="pc-muted">阶梯进度（${e(lad.tier_label || "第1档")}）</span><strong>${fmt(lad.year_kwh, "kWh", 1)}</strong><p class="pc-muted">距下一档剩 ${fmt(lad.remaining_to_next_kwh, "kWh", 1)}</p></div>
          </div>
          ${est.projected_cost != null ? `<section class="pc-box"><div class="pc-toolbar"><strong>${e(est.month)} 预估电费</strong>${badge("本地估算", "amber")}<span>约 <strong>¥${fmt(est.projected_cost)}</strong>（${fmt(est.projected_kwh, "kWh", 1)}）</span><span class="pc-muted">${e(est.note || "")}</span></div></section>` : ""}
          <section class="pc-box pc-stack">
            <div class="pc-toolbar"><strong>近 30 天日用电趋势</strong><span class="pc-push"></span>${tou.has_data ? `<span class="pc-muted">峰 ${fmt(tou.peak_kwh, "kWh", 1)} · 平 ${fmt(tou.flat_kwh, "kWh", 1)} · 谷 ${fmt(tou.valley_kwh, "kWh", 1)}（谷电 ${fmt(tou.valley_share_pct, "%", 1)}）</span>` : ""}</div>
            ${typeof chartFn === "function" ? chartFn(e, trendSeries, "kWh", false) : ""}
          </section>
        `;
      } else if (subTab === "bills") {
        const bills = (summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : (summary.daily_monthly || []);
        const isFormal = Boolean(summary.formal_bills && summary.formal_bills.length);
        body = `
          <section class="pc-box pc-stack">
            <div class="pc-toolbar"><strong>${isFormal ? "国网正式月度账单" : "月度日用电汇总（正式账单待出账）"}</strong><span class="pc-push"></span>${canExport && sel ? `<a class="pc-btn" href="/api/energy/export.csv?account_id=${encodeURIComponent(sel.account_id)}&days=90">导出日明细 CSV</a>` : ""}</div>
            ${bills.length ? `<div class="pc-table-wrap"><table class="pc-table"><thead><tr><th>月份</th><th>用电量 (kWh)</th><th>电费 (元)</th><th>阶梯</th><th>抄表读数</th></tr></thead><tbody>
              ${bills.slice().reverse().map((b) => `<tr><td>${e(b.bill_month)}</td><td>${fmt(b.total_kwh, "", 2)}</td><td>${b.total_cost != null ? `¥${fmt(b.total_cost)}` : "—"}</td><td>${e(b.ladder_level || "—")}</td><td>${b.meter_reading != null ? fmt(b.meter_reading, "", 2) : "—"}</td></tr>`).join("")}
            </tbody></table></div>` : `<p class="pc-muted">暂无月度账单数据</p>`}
          </section>
        `;
      } else if (subTab === "devices") {
        const rows = (summary.device_breakdown || []).slice().reverse();
        body = `
          <section class="pc-box pc-stack">
            <strong>全屋电网 vs 已计量设备（米家插座）按日对比</strong>
            <p class="pc-muted" style="margin:0">按北京时间自然日对齐，估算其他未独立计量家电的日用电量（仅当双方当日均有数据时计算差值）。</p>
            <div class="pc-table-wrap"><table class="pc-table"><thead><tr><th>日期</th><th>国网全屋用电 (kWh)</th><th>米家插座计量 (kWh)</th><th>其他未计量估算 (kWh)</th></tr></thead><tbody>
              ${rows.map((r) => `<tr><td>${e(r.usage_date)}</td><td>${fmt(r.grid_kwh)}</td><td>${fmt(r.metered_plug_kwh, "", 3)}</td><td>${fmt(r.unmetered_estimated_kwh)}</td></tr>`).join("")}
            </tbody></table></div>
          </section>
        `;
      } else if (subTab === "logs") {
        body = `
          <section class="pc-box pc-stack">
            <strong>最近同步审计记录</strong>
            <div class="pc-table-wrap"><table class="pc-table"><thead><tr><th>时间</th><th>触发方式</th><th>状态</th><th>耗时</th><th>说明</th></tr></thead><tbody>
              ${syncLogs.map((l) => `<tr><td>${e(String(l.started_at || "").replace("T", " ").slice(0, 19))}</td><td>${e(l.trigger_source)}</td><td>${badge(l.status === "ok" ? "成功" : l.status, l.status === "ok" ? "green" : "amber")}</td><td>${fmt(l.duration_ms, "ms", 0)}</td><td>${e(l.error_message || "同步完成")}</td></tr>`).join("")}
            </tbody></table></div>
          </section>
        `;
      } else if (subTab === "settings") {
        body = `
          <section class="pc-box pc-stack">
            <strong>户号备注与提醒阈值设置</strong>
            <div class="pc-toolbar">
              <label class="pc-field"><span>当前户号备注名</span><input id="egNick" type="text" value="${e(sel?.nickname || "")}" placeholder="例如：上海浦东 / 江苏南通"></label>
              <button type="button" class="pc-btn pc-primary" data-eg-act="save-nick">保存户号备注</button>
            </div>
            <div class="pc-toolbar">
              <label class="pc-field"><span>低余额提醒 (元)</span><input id="egLowBal" type="number" step="1" value="${e(cfg.low_balance_yuan ?? 50)}"></label>
              <label class="pc-field"><span>单日异常倍数</span><input id="egAnomRatio" type="number" step="0.1" value="${e(cfg.daily_anomaly_ratio ?? 1.8)}"></label>
              <label class="pc-field"><span>月度预算 (kWh)</span><input id="egBudget" type="number" step="10" value="${e(cfg.monthly_budget_kwh ?? 600)}"></label>
              <button type="button" class="pc-btn pc-primary" data-eg-act="save-alerts">保存提醒设置</button>
            </div>
          </section>
        `;
      }

      host.innerHTML = `
        <div class="pc-stack">
          <section class="pc-box">
            <div class="pc-toolbar">
              <label class="pc-field"><span>当前户号</span>
                <select id="egAccountSelect">
                  ${accounts.map((a) => `<option value="${e(a.account_id)}"${sel && a.account_id === sel.account_id ? " selected" : ""}>${e(a.nickname || a.masked_id)} (${e(a.masked_id)})</option>`).join("")}
                </select>
              </label>
              <div class="pc-toolbar" style="margin-top:16px">
                ${[["overview", "用电总览"], ["bills", "月度账单"], ["devices", "设备能耗对比"], ["logs", "同步记录"], ...(canManage ? [["settings", "户号与提醒设置"]] : [])].map(([k, lbl]) =>
                  `<button type="button" class="pc-btn${subTab === k ? " pc-primary" : ""}" data-eg-sub="${k}">${lbl}</button>`
                ).join("")}
              </div>
              <span class="pc-push"></span>
              ${canManage ? `
                <button type="button" class="pc-btn" data-eg-act="sync" ${busy ? "disabled" : ""}>${busy ? "同步中…" : "手动同步"}</button>
                <button type="button" class="pc-btn" data-eg-act="open-auth">${summary.authorized ? "重新授权" : "授权登录"}</button>
              ` : ""}
            </div>
          </section>
          ${renderAuthBox()}
          ${body}
        </div>
      `;
      bind();
    }

    function bind() {
      const selEl = host.querySelector("#egAccountSelect");
      if (selEl) selEl.onchange = () => { selectedAccountId = selEl.value; load(selectedAccountId); };
      host.querySelectorAll("[data-eg-sub]").forEach((b) => { b.onclick = () => { subTab = b.dataset.egSub; render(); }; });
      host.querySelectorAll("[data-eg-mode]").forEach((b) => { b.onclick = () => { authMode = b.dataset.egMode; render(); }; });
      host.querySelectorAll("[data-eg-act]").forEach((b) => {
        b.onclick = async () => {
          const act = b.dataset.egAct;
          if (act === "open-auth") { authStep = "start"; authId = ""; render(); }
          else if (act === "cancel-auth") { authStep = "idle"; render(); }
          else if (act === "sync") {
            busy = true; render();
            try { await send("/api/energy/sync", { method: "POST" }); toast("网上国网用电数据已同步"); await load(selectedAccountId); }
            catch (err) { toast(err?.message || "同步失败", true); }
            finally { busy = false; render(); }
          } else if (act === "auth-start") {
            const phone = (host.querySelector("#egPhone")?.value || "").trim();
            const password = (host.querySelector("#egPwd")?.value || "").trim();
            busy = true; render();
            try {
              const res = await send("/api/energy/auth/start", { method: "POST", body: { phone, mode: authMode, password } });
              if (res && res.status === "sms_required") { authId = res.auth_id; authStep = "verify"; toast(res.message || "验证码已发送"); }
              else { authStep = "idle"; toast("授权并首次同步成功"); await load(); }
            } catch (err) { toast(err?.message || "授权失败", true); }
            finally { busy = false; render(); }
          } else if (act === "auth-verify") {
            const sms_code = (host.querySelector("#egSms")?.value || "").trim();
            busy = true; render();
            try {
              await send("/api/energy/auth/verify", { method: "POST", body: { auth_id: authId, sms_code } });
              authStep = "idle"; toast("授权成功并已完成首次同步"); await load();
            } catch (err) { toast(err?.message || "验证码验证失败", true); }
            finally { busy = false; render(); }
          } else if (act === "save-nick" && selectedAccountId) {
            const nickname = (host.querySelector("#egNick")?.value || "").trim();
            try { await send(`/api/energy/accounts/${encodeURIComponent(selectedAccountId)}`, { method: "PUT", body: { nickname } }); toast("户号备注已保存"); await load(selectedAccountId); }
            catch (err) { toast(err?.message || "保存失败", true); }
          } else if (act === "save-alerts") {
            const low_balance_yuan = Number(host.querySelector("#egLowBal")?.value);
            const daily_anomaly_ratio = Number(host.querySelector("#egAnomRatio")?.value);
            const monthly_budget_kwh = Number(host.querySelector("#egBudget")?.value);
            try { await send("/api/energy/alerts/config", { method: "PUT", body: { low_balance_yuan, daily_anomaly_ratio, monthly_budget_kwh } }); toast("提醒阈值已保存"); await load(selectedAccountId); }
            catch (err) { toast(err?.message || "保存失败", true); }
          }
        };
      });
    }

    await load();
  }

  window.AdminEnergyGrid = { mount };
})();
