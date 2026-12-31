/* SmartHome H5 Home Energy Center — 4-Tab Overview + Global Bottom Sheets (State Grid Read-Only) */
(function (global) {
  "use strict";

  function esc(v) {
    if (global.SmartHomeUI && global.SmartHomeUI.esc) return global.SmartHomeUI.esc(v);
    return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
  }

  function isNum(v) {
    return v !== null && v !== undefined && v !== "" && !Number.isNaN(Number(v));
  }

  function fmtNum(v, digits = 1, trim = true) {
    if (!isNum(v)) return "—";
    const n = Number(v);
    if (digits <= 0) return String(Math.round(n));
    const fixed = n.toFixed(digits);
    return trim ? fixed.replace(/\.?0+$/, "") : fixed;
  }

  function fmtKwh(v, digits = 1, trim = false) {
    if (!isNum(v)) return "—";
    return `${fmtNum(v, digits, trim)} 度`;
  }

  function fmtYuan(v) {
    if (!isNum(v)) return "—";
    return `¥${Number(v).toFixed(2)}`;
  }

  function fmtMonthDay(isoDate) {
    if (!isoDate) return "—";
    const parts = String(isoDate).slice(0, 10).split("-");
    if (parts.length === 3) {
      return `${Number(parts[1])}月${Number(parts[2])}日`;
    }
    return String(isoDate);
  }

  function fmtYearMonth(ym) {
    if (!ym) return "—";
    const parts = String(ym).slice(0, 7).split("-");
    if (parts.length === 2) {
      return `${parts[0]}年${Number(parts[1])}月`;
    }
    return String(ym);
  }

  function fmtSyncTime(iso) {
    if (!iso) return "—";
    const s = String(iso);
    if (s.length < 16) return s;
    const datePart = s.slice(0, 10);
    const timePart = s.slice(11, 16);
    try {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      const todayStr = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
      if (datePart === todayStr) return `今天 ${timePart}`;
    } catch (_) {
      // fallback to MM-DD HH:MM
    }
    return `${s.slice(5, 10)} ${timePart}`;
  }

  function fmtAccountShort(acc) {
    if (!acc) return "家庭电表";
    const raw = String(acc.nickname || acc.masked_id || "家庭电表").trim();
    return raw.replace(/\s+(\*{2,})/, " · $1");
  }

  function billingTypeLabel(bt) {
    if (bt === "prepaid") return "预付费账户";
    if (bt === "postpaid") return "后付费账户";
    return "居民用电户号";
  }

  function getPlugIcon(size = 20) {
    if (global.SmartHomeUI && typeof global.SmartHomeUI.getDeviceIcon === "function") {
      return global.SmartHomeUI.getDeviceIcon("plug", size);
    }
    return `<svg class="ln-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 3v4"/><path d="M15 3v4"/><path d="M6 7h12v4a6 6 0 0 1-12 0V7Z"/><path d="M12 17v4"/></svg>`;
  }

  function createEnergyPanel({ container, api, headers, showToast, onSummary }) {
    let summary = null;
    let selectedAccountId = null;
    let activeTab = "trend"; // trend | bills | tou | devices
    let activeTrend = "7d"; // 7d | 30d | monthly | yearly
    let authStep = "start"; // start | verify
    let authId = "";
    let authMode = "sms";
    let draftPhone = "";
    let busy = false;
    let lastSyncNotice = "";
    let authSheetHandle = null;

    function openSheet(opts) {
      if (global.SmartHomeUI && typeof global.SmartHomeUI.openBottomSheet === "function") {
        return global.SmartHomeUI.openBottomSheet(opts);
      }
      return null;
    }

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
        openAuthSheet();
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
        lastSyncNotice = dataDate ? `${msg} · 当前展示 ${fmtMonthDay(dataDate)} 数据` : msg;
        showToast(msg);
        await load(selectedAccountId);
      } finally {
        busy = false;
        render();
      }
      return summary;
    }

    async function togglePlugBinding(bind) {
      const sel = summary?.selected_account;
      if (!sel || busy) return;
      busy = true;
      render();
      try {
        await api(`/api/energy/accounts/${encodeURIComponent(sel.account_id)}`, {
          method: "PUT",
          headers: headers(true),
          body: JSON.stringify({ bind_local_plug: Boolean(bind) }),
        });
        showToast(bind ? "已将本地智能插座绑定至当前户号" : "已解除本地智能插座绑定");
        await load(sel.account_id);
      } catch (err) {
        showToast(err?.message || "更新插座绑定失败");
      } finally {
        busy = false;
        render();
      }
    }

    function openAccountSheet() {
      const accounts = summary?.accounts || [];
      const sel = summary?.selected_account;
      if (!accounts.length) return;
      const html = `
        <div class="sh-sheet-list">
          ${accounts.map((a) => {
            const isSel = Boolean(sel && a.account_id === sel.account_id);
            return `
              <button type="button" class="sh-sheet-row${isSel ? " is-selected" : ""}" data-en-pick-acc="${esc(a.account_id)}">
                <span class="sh-sheet-row-main">
                  <span class="sh-sheet-row-icon">
                    <svg class="ln-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>
                  </span>
                  <span class="sh-sheet-row-copy">
                    <strong>${esc(fmtAccountShort(a))}</strong>
                    <small>${esc(billingTypeLabel(a.billing_type))}${a.is_local_plug_bound ? " · 已绑本地插座" : ""}</small>
                  </span>
                </span>
                <span class="sh-sheet-row-trail">
                  ${isSel ? `<span class="sh-status-pill is-active">当前</span>` : ""}
                </span>
              </button>
            `;
          }).join("")}
        </div>
      `;
      return openSheet({
        id: "energy-accounts",
        title: "切换电表户号",
        subtitle: `共 ${accounts.length} 个已同步国网户号`,
        content: html,
        onMount: (sheetEl, sh) => {
          sheetEl.querySelectorAll("[data-en-pick-acc]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const nextId = btn.dataset.enPickAcc;
              sh.close("select");
              if (nextId && nextId !== selectedAccountId) {
                selectedAccountId = nextId;
                lastSyncNotice = "";
                load(selectedAccountId);
              }
            });
          });
        },
      });
    }

    function openSyncDetailSheet() {
      const m = summary?.metrics || {};
      const sel = summary?.selected_account || {};
      const auth = summary?.auth || {};
      const stText = auth.last_sync_status === "ok"
        ? "正常"
        : (auth.last_sync_status ? `异常（${auth.last_sync_status}）` : "未知");
      const pillCls = auth.last_sync_status === "ok" ? "is-online" : (auth.last_sync_status ? "is-warning" : "is-standby");

      const content = `
        <div class="sh-sheet-list">
          <div class="sh-sheet-row">
            <span class="sh-sheet-row-copy"><small>当前户号</small><strong>${esc(fmtAccountShort(sel))}</strong></span>
            <span class="sh-status-pill ${pillCls}">${esc(stText)}</span>
          </div>
          <div class="sh-sheet-row">
            <span class="sh-sheet-row-copy"><small>计费方式</small><strong>${esc(billingTypeLabel(sel.billing_type))}</strong></span>
            <span class="en-sheet-val">${esc(sel.province || "—")}</span>
          </div>
          <div class="sh-sheet-row">
            <span class="sh-sheet-row-copy"><small>最新数据日期</small><strong>${esc(m.latest_data_date || "—")}</strong></span>
            <span class="en-sheet-val">日用电 ${esc(fmtKwh(m.latest_day_kwh, 2))}</span>
          </div>
          <div class="sh-sheet-row">
            <span class="sh-sheet-row-copy"><small>最近同步时间</small><strong>${esc(m.synced_at ? String(m.synced_at).replace("T", " ").slice(0, 19) : "—")}</strong></span>
          </div>
          ${auth.last_sync_error ? `
            <div class="en-alert-item is-warn">
              <strong>上次同步提示</strong>
              <span>${esc(auth.last_sync_error)}</span>
            </div>
          ` : ""}
        </div>
      `;

      const footer = `<button type="button" class="en-btn-primary" data-en-sheet-sync ${busy ? "disabled" : ""}>${busy ? "正在同步…" : "立即同步国网数据"}</button>`;

      openSheet({
        id: "energy-sync-detail",
        title: "同步详情",
        subtitle: "每日 09:30 / 21:30 自动只读同步",
        content,
        footer,
        onMount: (sheetEl, sh) => {
          const syncBtn = sheetEl.querySelector("[data-en-sheet-sync]");
          if (syncBtn) {
            syncBtn.addEventListener("click", async () => {
              sh.close("sync");
              await syncNow();
            });
          }
        },
      });
    }

    function openMoreSheet() {
      const sel = summary?.selected_account;
      const meta = summary?.device_breakdown_meta || {};
      const isBound = Boolean(meta.bound);
      const bindSub = isBound
        ? "已绑定至当前户号（点击可解除）"
        : (meta.bound_account_nickname ? `当前绑定：${meta.bound_account_nickname}` : "未绑定户号（点击绑定至当前户号）");

      const content = `
        <div class="sh-sheet-list">
          <button type="button" class="sh-sheet-row" data-en-more="auth">
            <span class="sh-sheet-row-main">
              <span class="sh-sheet-row-icon">
                <svg class="ln-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>
              </span>
              <span class="sh-sheet-row-copy">
                <strong>${summary?.authorized ? "重新授权网上国网" : "授权网上国网"}</strong>
                <small>仅只读查询电费与电量，凭据本地加密保存</small>
              </span>
            </span>
            <span class="sh-sheet-row-trail en-chevron">›</span>
          </button>
          ${sel ? `
            <button type="button" class="sh-sheet-row" data-en-more="plug-bind">
              <span class="sh-sheet-row-main">
                <span class="sh-sheet-row-icon">${getPlugIcon(18)}</span>
                <span class="sh-sheet-row-copy">
                  <strong>本地插座户号绑定</strong>
                  <small>${esc(bindSub)}</small>
                </span>
              </span>
              <span class="sh-sheet-row-trail">
                <span class="sh-status-pill ${isBound ? "is-online" : "is-standby"}">${isBound ? "已绑定" : "未绑定"}</span>
              </span>
            </button>
          ` : ""}
          <button type="button" class="sh-sheet-row" data-en-more="sync-detail">
            <span class="sh-sheet-row-main">
              <span class="sh-sheet-row-icon">
                <svg class="ln-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
              </span>
              <span class="sh-sheet-row-copy">
                <strong>同步详情</strong>
                <small>查看同步状态、数据截止日与户号信息</small>
              </span>
            </span>
            <span class="sh-sheet-row-trail en-chevron">›</span>
          </button>
        </div>
      `;

      openSheet({
        id: "energy-more",
        title: "家庭用电设置",
        subtitle: sel ? fmtAccountShort(sel) : "网上国网只读查询",
        content,
        onMount: (sheetEl, sh) => {
          sheetEl.querySelectorAll("[data-en-more]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const act = btn.dataset.enMore;
              sh.close("action");
              if (act === "auth") {
                openAuthSheet();
              } else if (act === "plug-bind") {
                await togglePlugBinding(!isBound);
              } else if (act === "sync-detail") {
                openSyncDetailSheet();
              }
            });
          });
        },
      });
    }

    function buildAuthSheetBody() {
      return `
        <div class="en-auth-form">
          <p class="en-hint">仅用于只读查询电费余额、日用电与账单，不涉及缴费或账户变更，凭据本地加密保存。</p>
          ${authStep === "start" ? `
            <div class="en-seg" role="tablist">
              <button type="button" role="tab" aria-selected="${authMode === "sms" ? "true" : "false"}" class="en-seg-btn${authMode === "sms" ? " is-active" : ""}" data-en-auth-mode="sms">短信验证码（推荐）</button>
              <button type="button" role="tab" aria-selected="${authMode === "password" ? "true" : "false"}" class="en-seg-btn${authMode === "password" ? " is-active" : ""}" data-en-auth-mode="password">密码登录</button>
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
            <button type="button" class="en-btn-primary" data-en-auth-act="start" ${busy ? "disabled" : ""}>${busy ? "请求中…" : (authMode === "sms" ? "发送短信验证码" : "登录并同步")}</button>
          ` : `
            <label class="en-field">
              <span>6 位短信验证码</span>
              <input id="enSmsInput" type="text" inputmode="numeric" maxlength="8" placeholder="请输入收到的短信验证码" autocomplete="one-time-code">
            </label>
            <button type="button" class="en-btn-primary" data-en-auth-act="verify" ${busy ? "disabled" : ""}>${busy ? "验证并同步中…" : "确认授权并同步"}</button>
          `}
        </div>
      `;
    }

    function bindAuthSheet(sheetEl) {
      if (!sheetEl) return;
      const phoneInput = sheetEl.querySelector("#enPhoneInput");
      if (phoneInput) {
        phoneInput.addEventListener("input", () => {
          draftPhone = phoneInput.value;
        });
      }
      sheetEl.querySelectorAll("[data-en-auth-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const inp = sheetEl.querySelector("#enPhoneInput");
          if (inp) draftPhone = inp.value;
          authMode = btn.dataset.enAuthMode;
          refreshAuthSheet();
        });
      });
      sheetEl.querySelectorAll("[data-en-auth-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const act = btn.dataset.enAuthAct;
          if (act === "start") {
            const phone = (sheetEl.querySelector("#enPhoneInput")?.value || "").trim();
            const password = (sheetEl.querySelector("#enPwdInput")?.value || "").trim();
            if (!phone) { showToast("请输入手机号"); return; }
            draftPhone = phone;
            busy = true;
            refreshAuthSheet();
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
                draftPhone = "";
                if (authSheetHandle) authSheetHandle.close("done");
                showToast("授权并首次同步成功");
                await load();
                return;
              }
            } catch (err) {
              showToast(err?.message || "授权请求失败");
            } finally {
              busy = false;
              refreshAuthSheet();
            }
          } else if (act === "verify") {
            const smsCode = (sheetEl.querySelector("#enSmsInput")?.value || "").trim();
            if (!smsCode) { showToast("请输入短信验证码"); return; }
            busy = true;
            refreshAuthSheet();
            try {
              await api("/api/energy/auth/verify", {
                method: "POST",
                headers: headers(true),
                body: JSON.stringify({ auth_id: authId, sms_code: smsCode }),
              });
              draftPhone = "";
              if (authSheetHandle) authSheetHandle.close("done");
              showToast("授权成功并已完成数据同步");
              await load();
              return;
            } catch (err) {
              showToast(err?.message || "验证码验证失败");
            } finally {
              busy = false;
              refreshAuthSheet();
            }
          }
        });
      });
    }

    function refreshAuthSheet() {
      if (!authSheetHandle || !authSheetHandle.el) return;
      authSheetHandle.setContent(buildAuthSheetBody());
      bindAuthSheet(authSheetHandle.el);
    }

    function openAuthSheet() {
      authStep = "start";
      authId = "";
      authSheetHandle = openSheet({
        id: "energy-auth",
        title: "网上国网只读授权",
        subtitle: "安全只读 · 不涉及缴费操作",
        content: buildAuthSheetBody(),
        onMount: (sheetEl) => {
          bindAuthSheet(sheetEl);
        },
        onClose: () => {
          authSheetHandle = null;
        },
      });
    }

    function renderBarChart(points, { height = 136, showValues = false, labelFmt = (x) => x } = {}) {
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
      const bw = Math.max(4, Math.min(24, step * 0.56));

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
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="${Math.min(4, bw / 2).toFixed(1)}" fill="var(--ds-brand, #007aff)" opacity="${isLast ? "1" : "0.62"}">
            <title>${esc(p.title || p.label)} · ${esc(fmtKwh(val, 2))}</title>
          </rect>
          ${showValues ? `<text x="${(x + bw / 2).toFixed(1)}" y="${Math.max(11, y - 4).toFixed(1)}" text-anchor="middle" font-size="9.5" fill="var(--ds-text-muted)">${esc(fmtNum(val, 1, false))}</text>` : ""}
          ${showLabel ? `<text x="${(x + bw / 2).toFixed(1)}" y="${height - 5}" text-anchor="middle" font-size="9.5" fill="var(--ds-text-muted)">${esc(labelFmt(p.label))}</text>` : ""}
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
          ${renderBarChart(pts, { height: 136, showValues: true })}
          ${items.length ? `<div class="en-chart-meta"><span>近 ${items.length} 日合计 ${esc(fmtKwh(sum7, 1))}</span><span>日均 ${esc(fmtKwh(avg7, 1))}</span></div>` : ""}
        `;
      }
      if (activeTrend === "30d") {
        const items = summary.recent_30d || [];
        const pts = items.map((r) => ({ label: String(r.usage_date || "").slice(5), title: r.usage_date, value: r.total_kwh }));
        const sum30 = items.reduce((acc, r) => acc + Number(r.total_kwh || 0), 0);
        const maxRow = items.reduce((best, r) => (!best || Number(r.total_kwh || 0) > Number(best.total_kwh || 0)) ? r : best, null);
        return `
          ${renderBarChart(pts, { height: 136, showValues: false })}
          ${items.length ? `<div class="en-chart-meta"><span>近 ${items.length} 日合计 ${esc(fmtKwh(sum30, 1))}</span><span>峰值 ${maxRow ? `${esc(fmtMonthDay(maxRow.usage_date))} · ${esc(fmtKwh(maxRow.total_kwh, 1))}` : "—"}</span></div>` : ""}
        `;
      }
      if (activeTrend === "monthly") {
        const items = (summary.monthly_series && summary.monthly_series.length)
          ? summary.monthly_series
          : ((summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : (summary.daily_monthly || []));
        const pts = items.map((b) => ({
          label: `${Number(String(b.bill_month || "").slice(5))}月`,
          title: b.bill_month,
          value: b.total_kwh,
        }));
        const latest = items.length ? items[items.length - 1] : null;
        return `
          ${renderBarChart(pts, { height: 138, showValues: items.length <= 6 })}
          ${latest ? `<div class="en-chart-meta"><span>共 ${items.length} 个月真实记录</span><span>最新 ${esc(latest.bill_month)} · ${esc(fmtKwh(latest.total_kwh, 1))}</span></div>` : ""}
        `;
      }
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
                  <span>${esc(fmtKwh(y.total_kwh, 1))}${isNum(y.total_cost) ? ` · ${esc(fmtYuan(y.total_cost))}` : ""}</span>
                </div>
                <div class="en-progress"><i style="width:${pct}%"></i></div>
                <small class="en-hint">已汇总 ${esc(y.months)} 个月${y.formal_months ? `（含 ${esc(y.formal_months)} 期正式账单）` : ""}</small>
              </div>
            `;
          }).join("")}
        </div>
      `;
    }

    function renderBillsTab(m) {
      const est = m.estimate || {};
      const bills = (summary.formal_bills && summary.formal_bills.length) ? summary.formal_bills : [];
      if (!bills.length && !isNum(est.projected_cost)) {
        return `<div class="en-empty">暂无已出账的电费账单</div>`;
      }
      return `
        <div class="en-section-stack">
          ${isNum(est.projected_cost) ? `
            <div class="en-est-row">
              <span class="en-row-left">${esc(fmtYearMonth(est.month))} 预估 <em class="en-tag-est">估算</em></span>
              <span class="en-row-right">约 ${esc(fmtKwh(est.projected_kwh, 0))} · <strong>${esc(fmtYuan(est.projected_cost))}</strong></span>
            </div>
          ` : ""}
          ${bills.length ? `
            <div class="en-bill-list">
              ${bills.slice().reverse().slice(0, 12).map((b) => `
                <div class="en-bill-row">
                  <span class="en-row-left">
                    <strong>${esc(b.bill_month)}</strong>
                    ${isNum(b.meter_reading) ? `<small class="en-muted">表底 ${esc(fmtNum(b.meter_reading, 1, false))}</small>` : ""}
                  </span>
                  <span class="en-row-right">
                    <span class="en-muted">${esc(fmtKwh(b.total_kwh, 1))}</span>
                    <strong>${isNum(b.total_cost) ? esc(fmtYuan(b.total_cost)) : "—"}</strong>
                  </span>
                </div>
              `).join("")}
            </div>
          ` : `<div class="en-empty">暂无正式结算账单</div>`}
        </div>
      `;
    }

    function renderTouLadderTab(m) {
      const tou = m.tou || {};
      const lad = m.ladder || {};
      const segments = [
        { key: "peak", label: "峰", val: Number(tou.peak_kwh || 0), color: "#f97316" },
        { key: "flat", label: "平", val: Number(tou.flat_kwh || 0), color: "#3b82f6" },
        { key: "valley", label: "谷", val: Number(tou.valley_kwh || 0), color: "#10b981" },
      ].filter((s) => s.val > 0);
      const totalTou = segments.reduce((acc, s) => acc + s.val, 0);

      const curTier = Number(lad.current_tier || 1);
      const yearKwh = Number(lad.year_kwh || 0);
      const tier2Max = Number(lad.tier2_max || 4800);
      const overTier2 = Math.max(0, yearKwh - tier2Max);

      return `
        <div class="en-section-stack">
          <div class="en-subpanel">
            <div class="en-subhead">
              <strong>峰谷用电（${esc(m.active_month || "—")}）</strong>
              ${totalTou > 0 && isNum(tou.valley_share_pct) ? `<span class="en-accent-val">谷电 ${esc(fmtNum(tou.valley_share_pct, 1, false))}%</span>` : ""}
            </div>
            ${totalTou > 0 ? `
              <div class="en-tou-bar">
                ${segments.map((s) => {
                  const pct = ((s.val / totalTou) * 100).toFixed(1);
                  return `<i style="width:${pct}%;background:${s.color}" title="${esc(s.label)} ${esc(fmtKwh(s.val, 1))}"></i>`;
                }).join("")}
              </div>
              <div class="en-tou-legend">
                ${segments.map((s) => {
                  const pct = ((s.val / totalTou) * 100).toFixed(0);
                  return `<span><i style="background:${s.color}"></i>${esc(s.label)} ${esc(fmtKwh(s.val, 1))} (${pct}%)</span>`;
                }).join("")}
              </div>
            ` : `<div class="en-empty">当前账期暂无分时峰谷数据</div>`}
          </div>

          <div class="en-subpanel">
            <div class="en-subhead">
              <strong>阶梯电价 · ${esc(lad.tier_label || "第1档")}</strong>
              <span>年度累计 ${esc(fmtKwh(lad.year_kwh, 0))}</span>
            </div>
            <div class="en-progress"><i style="width:${Math.min(100, Number(lad.progress_pct || 0))}%"></i></div>
            <div class="en-chart-meta">
              ${curTier >= 3 ? `
                <span>已进入第3档</span>
                <span>超出二档上限 ${esc(fmtKwh(overTier2, 0))}</span>
              ` : `
                <span>当前档位进度 ${esc(fmtNum(lad.progress_pct, 0, true))}%</span>
                <span>距下一档余 ${esc(fmtKwh(lad.remaining_to_next_kwh, 0))}</span>
              `}
            </div>
          </div>
        </div>
      `;
    }

    function renderDevicesTab() {
      const meta = summary.device_breakdown_meta || {};
      const rows = summary.device_breakdown || [];
      if (!meta.bound) {
        return `
          <div class="en-device-unbound">
            <div class="en-unbound-ico">${getPlugIcon(20)}</div>
            <strong>当前户号未绑定本地智能插座</strong>
            <p class="en-hint">${esc(meta.reason || "当前户号未绑定本地智能插座，不混算其他户号设备用电")}${meta.bound_account_nickname ? `（已绑至 ${esc(meta.bound_account_nickname)}）` : ""}</p>
            <button type="button" class="en-btn-secondary" data-en-act="bind-plug" ${busy ? "disabled" : ""}>绑定至当前户号</button>
          </div>
        `;
      }
      if (!rows.length || meta.has_samples === false) {
        return `<div class="en-empty">已绑定本地米家智能插座，暂无匹配日期的实测用电数据</div>`;
      }
      return `
        <div class="en-section-stack">
          <div class="en-subhead">
            <strong>${esc(meta.device_name || "米家智能插座")}对比</strong>
            <span>单位：度</span>
          </div>
          <div class="en-dev-table" role="table" aria-label="设备能耗对比">
            <div class="en-dev-row is-head" role="row">
              <span role="columnheader">日期</span>
              <span role="columnheader">全屋</span>
              <span role="columnheader">插座</span>
              <span role="columnheader">其他</span>
            </div>
            ${rows.slice().reverse().slice(0, 10).map((r) => `
              <div class="en-dev-row" role="row">
                <span role="cell">${esc(String(r.usage_date || "").slice(5))}</span>
                <span role="cell">${esc(fmtNum(r.grid_kwh, 1, false))}</span>
                <span role="cell">${esc(fmtNum(r.metered_plug_kwh, 2, false))}</span>
                <span role="cell">${esc(fmtNum(r.unmetered_estimated_kwh, 1, false))}</span>
              </div>
            `).join("")}
          </div>
        </div>
      `;
    }

    function renderAlertBanner(m) {
      const alerts = summary.alerts || [];
      if (!alerts.length) return "";
      return `
        <div class="en-alert-strip">
          ${alerts.map((al) => {
            const isArrears = String(al.id || "").startsWith("energy_arrears:");
            const title = isArrears && isNum(m.amount_due)
              ? `待缴电费 ${fmtYuan(m.amount_due)}`
              : al.title;
            const detail = isArrears
              ? "请前往网上国网查看并缴费。"
              : al.detail;
            const toneCls = al.severity === "error" ? "is-error" : "is-warn";
            return `<div class="en-alert-item ${toneCls}"><strong>${esc(title)}</strong><span>${esc(detail)}</span></div>`;
          }).join("")}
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
              <svg class="ln-icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>
            </div>
            <strong>连接「网上国网」家庭用电</strong>
            <p class="en-hint">只读查询电费余额、日/月/年用电趋势、峰谷占比与阶梯进度，数据本地加密保存。</p>
            <button type="button" class="en-btn-primary" data-en-act="open-auth">开始授权登录</button>
          </div>
        `;
        bind();
        return;
      }

      // KPI 1: Latest daily usage
      const latestDayVal = fmtKwh(m.latest_day_kwh, 2);
      let deltaText = "";
      if (isNum(m.delta_vs_prev_kwh)) {
        const d = Number(m.delta_vs_prev_kwh);
        if (Math.abs(d) < 0.05) {
          deltaText = " · 与前日持平";
        } else {
          deltaText = d > 0 ? ` · 较前日增${fmtNum(Math.abs(d), 1, false)}度` : ` · 较前日降${fmtNum(Math.abs(d), 1, false)}度`;
        }
      }
      const latestSub = `${fmtMonthDay(m.latest_data_date)}${deltaText}`;

      // KPI 2: Active month total
      const monthLabel = m.active_month_is_current
        ? "本月累计用电"
        : (m.active_month ? `${Number(String(m.active_month).slice(5))}月累计用电` : "当月累计用电");
      const monthVal = fmtKwh(m.active_month_kwh, 1);
      const monthSub = fmtYearMonth(m.active_month);

      // KPI 3: Balance / Amount due (always fixed 2 decimals)
      const isPostpaid = !isNum(m.balance);
      const balLabel = !isPostpaid ? "电费余额" : (isNum(m.amount_due) ? "待缴电费" : "电费余额");
      const balVal = !isPostpaid ? fmtYuan(m.balance) : (isNum(m.amount_due) ? fmtYuan(m.amount_due) : "—");
      const lastBill = m.last_bill;
      let balSub = billingTypeLabel(sel?.billing_type || (isPostpaid ? "postpaid" : "prepaid"));
      if (!isPostpaid && lastBill && isNum(lastBill.total_cost)) {
        balSub = `上月账单 ${fmtYuan(lastBill.total_cost)}`;
      } else if (isPostpaid && lastBill && isNum(lastBill.total_cost) && isNum(m.amount_due) && Math.abs(Number(lastBill.total_cost) - Number(m.amount_due)) >= 0.01) {
        balSub = `上月账单 ${fmtYuan(lastBill.total_cost)}`;
      }

      // KPI 4: Current ladder tier + real year total
      const lad = m.ladder || {};
      const ladVal = lad.tier_label || "—";
      const ladSub = isNum(lad.year_kwh) ? `年度累计 ${fmtKwh(lad.year_kwh, 0)}` : "年度累计 —";

      const syncWarn = lastSyncNotice
        || (auth.last_sync_status && auth.last_sync_status !== "ok" && auth.last_sync_error
          ? `上次同步未完成：${auth.last_sync_error}（保留 ${fmtMonthDay(m.latest_data_date)} 数据）`
          : "");

      const primaryTabs = [
        ["trend", "用电趋势"],
        ["bills", "电费账单"],
        ["tou", "峰谷阶梯"],
        ["devices", "设备能耗"],
      ];

      let tabBody = "";
      if (activeTab === "trend") {
        tabBody = `
          <div class="en-sub-tabs" role="tablist" aria-label="趋势周期">
            ${[["7d", "近7天"], ["30d", "近30天"], ["monthly", "月度"], ["yearly", "年度"]].map(([k, lbl]) =>
              `<button type="button" role="tab" aria-selected="${activeTrend === k ? "true" : "false"}" class="en-sub-tab${activeTrend === k ? " is-active" : ""}" data-en-trend="${k}">${lbl}</button>`
            ).join("")}
          </div>
          <div class="en-tab-panel">${renderTrendBody()}</div>
        `;
      } else if (activeTab === "bills") {
        tabBody = renderBillsTab(m);
      } else if (activeTab === "tou") {
        tabBody = renderTouLadderTab(m);
      } else {
        tabBody = renderDevicesTab();
      }

      container.innerHTML = `
        <div class="en-head-bar">
          ${accounts.length > 1 ? `
            <button type="button" class="en-acc-trigger" data-en-act="open-accounts" aria-haspopup="dialog">
              <svg class="ln-icon en-acc-ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>
              <span class="en-acc-name">${esc(fmtAccountShort(sel))}</span>
              <svg class="ln-icon en-acc-chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
            </button>
          ` : `
            <div class="en-acc-static">
              <svg class="ln-icon en-acc-ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>
              <span class="en-acc-name">${esc(fmtAccountShort(sel))}</span>
            </div>
          `}
          <div class="en-head-actions">
            <button type="button" class="en-head-btn" data-en-act="sync" ${busy ? "disabled" : ""}>
              <svg class="ln-icon${busy ? " is-spin" : ""}" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>
              <span>${busy ? "同步中" : "同步"}</span>
            </button>
            <button type="button" class="en-head-icon-btn" data-en-act="open-more" aria-label="更多操作">
              <svg class="ln-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/></svg>
            </button>
          </div>
        </div>

        ${busy ? `<div class="en-sync-banner">正在从网上国网同步最新用电数据…</div>` : ""}
        ${syncWarn ? `<div class="en-sync-warn">${esc(syncWarn)}</div>` : ""}

        <div class="en-kpi-grid">
          <div class="en-kpi">
            <span class="en-kpi-label">最新日用电</span>
            <strong class="en-kpi-val">${esc(latestDayVal)}</strong>
            <small class="en-kpi-sub">${esc(latestSub)}</small>
          </div>
          <div class="en-kpi">
            <span class="en-kpi-label">${esc(monthLabel)}</span>
            <strong class="en-kpi-val">${esc(monthVal)}</strong>
            <small class="en-kpi-sub">${esc(monthSub)}</small>
          </div>
          <div class="en-kpi">
            <span class="en-kpi-label">${esc(balLabel)}</span>
            <strong class="en-kpi-val">${esc(balVal)}</strong>
            <small class="en-kpi-sub">${esc(balSub)}</small>
          </div>
          <div class="en-kpi">
            <span class="en-kpi-label">当前阶梯</span>
            <strong class="en-kpi-val">${esc(ladVal)}</strong>
            <small class="en-kpi-sub">${esc(ladSub)}</small>
          </div>
        </div>

        ${renderAlertBanner(m)}

        <div class="en-card en-analysis-card">
          <div class="en-primary-tabs" role="tablist" aria-label="用电分析视图">
            ${primaryTabs.map(([k, lbl]) =>
              `<button type="button" role="tab" aria-selected="${activeTab === k ? "true" : "false"}" class="en-primary-tab${activeTab === k ? " is-active" : ""}" data-en-primary="${k}">${lbl}</button>`
            ).join("")}
          </div>
          <div class="en-analysis-body">${tabBody}</div>
        </div>

        <button type="button" class="en-foot-btn" data-en-act="open-sync-detail">
          <span>数据截至 ${esc(fmtMonthDay(m.latest_data_date))} · 最近同步 ${esc(fmtSyncTime(m.synced_at))}</span>
          <span class="en-chevron" aria-hidden="true">›</span>
        </button>
      `;
      bind();
    }

    function bind() {
      if (!container) return;
      container.querySelectorAll("[data-en-primary]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.enPrimary;
          render();
        });
      });
      container.querySelectorAll("[data-en-trend]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTrend = btn.dataset.enTrend;
          render();
        });
      });
      container.querySelectorAll("[data-en-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const act = btn.dataset.enAct;
          if (act === "open-accounts") {
            openAccountSheet();
          } else if (act === "open-more") {
            openMoreSheet();
          } else if (act === "open-auth") {
            openAuthSheet();
          } else if (act === "open-sync-detail") {
            openSyncDetailSheet();
          } else if (act === "sync") {
            await syncNow();
          } else if (act === "bind-plug") {
            await togglePlugBinding(true);
          }
        });
      });
    }

    return { load, syncNow, render, getSummary: () => summary };
  }

  global.createEnergyPanel = createEnergyPanel;
})(window);
