/* PC Admin Smart Lock Center (LOCK-P2/P3 native read-only monitor, events, local member mapping & WS health) */
(() => {
  "use strict";

  const pages = (window.AdminPages = window.AdminPages || {});
  const esc = (...args) => SmartHomeUI.escHtml(...args);

  const TABS = [
    ["overview", "门锁总览"],
    ["events", "开锁与访客记录"],
    ["members", "家庭成员映射"],
    ["auth", "账号授权与连接状态"],
    ["security", "远程开锁与联动安全策略"],
  ];
  const VALID_TABS = new Set(TABS.map(([k]) => k));
  const PAGE_SIZE = 20;

  const EVENT_FILTERS = [
    ["", "全部事件"],
    ["lock_unlocked", "开锁"],
    ["doorbell_ring", "门铃"],
    ["human_wandering", "门口徘徊"],
    ["active_monitor", "查看猫眼"],
    ["__alarms__", "安全告警"],
  ];

  const AUTH_METHOD_LABELS = {
    FINGERPRINT: "指纹",
    FACE: "人脸识别",
    PALM_VEIN: "掌静脉",
    PASSWORD: "密码",
    TEMP_PASSWORD: "临时密码",
    CARD: "门禁卡",
    KEY: "机械钥匙",
    INDOOR: "室内按钮/把手",
    INDOOR_BUTTON: "门内按键",
    INDOOR_LEVER: "门内把手",
    MECHANICAL_KEY: "机械钥匙",
    REMOTE: "远程开锁",
    PHONE: "手机蓝牙/App",
    DEFAULT: "默认凭证",
    UNKNOWN: "未区分",
  };

  const DIRECTION_LABELS = {
    outside: "门外",
    inside: "门内",
    remote: "远程",
    unknown: "未知",
  };

  const CONNECTION_MAP = {
    online: ["在线", "green", "设备在线，可正常上报"],
    sleeping: ["休眠", "blue", "低功耗门锁正常休眠，非离线"],
    offline: ["离线", "red", "设备上报离线，请检查网络或电量"],
    unknown: ["未知", "gray", "等待首次同步或事件上报"],
  };

  const LOCK_STATE_MAP = {
    locked: ["已上锁", "green"],
    unlocked: ["已开锁", "amber"],
    deadbolted: ["已反锁", "blue"],
    unknown: ["未知", "gray"],
  };

  const DOOR_STATE_MAP = {
    open: ["门已开启", "amber"],
    closed: ["门已关闭", "green"],
    unknown: ["未上报", "gray"],
  };

  const WS_HEALTH_EVENT_MAP = {
    connected: ["连接建立", "green"],
    disconnected: ["连接断开", "amber"],
    reconnecting: ["退避重连", "amber"],
    auth_refreshed: ["令牌续签", "blue"],
    auth_failed: ["鉴权失败", "red"],
    heartbeat_timeout: ["心跳超时", "red"],
    error: ["连接异常", "red"],
    stopped: ["已停止监听", "gray"],
  };

  function badge(text, tone = "gray") {
    return `<span class="pc-badge ${esc(tone)}">${esc(text)}</span>`;
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return String(iso);
    const shifted = new Date(dt.getTime() + 8 * 3600 * 1000);
    return shifted.toISOString().slice(0, 19).replace("T", " ");
  }

  function authMethodLabel(method) {
    const key = String(method || "").toUpperCase();
    return Object.hasOwn(AUTH_METHOD_LABELS, key) ? AUTH_METHOD_LABELS[key] : (key ? "其他凭证" : "未区分");
  }

  function directionLabel(dir) {
    const key = String(dir || "").toLowerCase();
    return Object.hasOwn(DIRECTION_LABELS, key) ? DIRECTION_LABELS[key] : "未知";
  }

  function eventTypeMeta(normalizedType) {
    const t = String(normalizedType || "");
    switch (t) {
      case "lock_unlocked": return ["开锁", "green"];
      case "lock_locked": return ["上锁", "blue"];
      case "lock_deadbolted": return ["反锁", "blue"];
      case "doorbell_ring": return ["按门铃", "purple"];
      case "human_wandering": return ["门口徘徊", "amber"];
      case "active_monitor": return ["查看猫眼", "blue"];
      case "door_open": return ["门被打开", "amber"];
      case "door_closed": return ["门已关闭", "gray"];
      case "door_ajar": return ["门未关好告警", "red"];
      case "alarm_low_battery": return ["低电量告警", "amber"];
      case "alarm_tamper_alarm":
      case "alarm_lock_tamper":
      case "alarm_pry_alarm": return ["防撬告警", "red"];
      case "alarm_try_and_error_alarm":
      case "alarm_wrong_password_alarm": return ["试错告警", "red"];
      case "alarm_hijack_alarm":
      case "alarm_duress_unlock": return ["挟持告警", "red"];
      case "device_online": return ["设备上线", "green"];
      case "device_sleeping": return ["进入休眠", "blue"];
      case "device_offline": return ["设备离线", "red"];
      default:
        if (t.startsWith("alarm_")) return ["安全告警", "red"];
        return ["门锁事件", "gray"];
    }
  }

  function isAlarmEvent(ev) {
    const t = String(ev?.normalized_type || "");
    return t.startsWith("alarm_") || t === "door_ajar" || String(ev?.vendor_level || "").toUpperCase() === "CRITICAL";
  }

  function batteryDisplay(dev) {
    if (!dev) return { text: "设备未上报", tone: "gray", sub: "暂无设备电量信息" };
    if (dev.battery_pct !== null && dev.battery_pct !== undefined && !Number.isNaN(Number(dev.battery_pct))) {
      const pct = Number(dev.battery_pct);
      const tone = pct <= 10 ? "red" : (pct <= 20 || dev.low_battery ? "amber" : "green");
      const sub = pct <= 20 || dev.low_battery ? "电量偏低，请及时更换或充电" : "电量状态正常";
      return { text: `${pct}%`, tone, sub };
    }
    if (dev.low_battery === true) {
      return { text: "电量偏低", tone: "amber", sub: "设备触发低电量提醒（未上报精确百分比）" };
    }
    return { text: "设备未上报", tone: "gray", sub: "云端接口未返回电量百分比，不臆测数值" };
  }

  function wsDisplay(ws, authorized) {
    if (!authorized) return ["未绑定", "gray", "绑定账号后自动建立实时推送长连"];
    if (ws?.connected) {
      const sub = `心跳 ${ws.pong_received ?? 0}/${ws.ping_sent ?? 0} · 推送 ${ws.event_notify_count ?? 0} 条`;
      return ["长连正常", "green", sub];
    }
    if (ws?.running) {
      const sub = ws.last_error ? `最近异常：${ws.last_error}` : `已重连 ${ws.reconnect_count ?? 0} 次`;
      return ["重连中", "amber", sub];
    }
    return ["未连接", "red", ws?.last_error || "WebSocket 监听未运行"];
  }

  function readTabFromUrl() {
    const tab = new URLSearchParams(location.search).get("tab");
    return tab && VALID_TABS.has(tab) ? tab : "overview";
  }

  function syncTabUrl(tab) {
    const url = new URL(location.href);
    url.searchParams.set("tab", tab);
    if (url.search !== location.search) {
      history.replaceState(history.state, "", url.pathname + url.search);
    }
  }

  pages.locks = async (ctx) => {
    const { root, get, send, toast, confirm, on, principal, can } = ctx;
    const canManage = can("lock.manage") && principal?.all_devices === true;
    const canAuth = can("system.manage") && canManage;
    const canRemote = can("lock.remote_unlock");

    const state = {
      tab: readTabFromUrl(),
      status: null,
      selectedDeviceId: "",
      deviceDetail: null,
      totalStoredEventsLabel: "—",
      events: [],
      eventsHasMore: false,
      eventsOffset: 0,
      eventsFilterType: "",
      eventsIncludeBackfill: true,
      eventsLoading: false,
      eventsError: "",
      users: [],
      usersLoading: false,
      usersError: "",
      wsHealth: null,
      wsLoading: false,
      wsError: "",
      syncing: false,
      authBusy: false,
      savingUserKey: "",
      loadError: "",
    };

    let renderSeq = 0;

    function currentDevice() {
      const list = state.status?.devices || [];
      if (!list.length) return null;
      return list.find((d) => d.device_id === state.selectedDeviceId) || list[0];
    }

    function isEditingInput() {
      const active = document.activeElement;
      return !!(active && root.contains(active) && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName));
    }

    async function loadBase(background = false, signal = null) {
      try {
        const status = await (background && ctx.live ? ctx.live.read("/api/lock/status", signal ? { signal } : undefined) : get("/api/lock/status"));
        if (!ctx.current()) return false;
        state.status = status;
        state.loadError = "";
        const devices = status?.devices || [];
        if (devices.length) {
          if (!devices.some((d) => d.device_id === state.selectedDeviceId)) {
            state.selectedDeviceId = devices[0].device_id;
          }
        } else {
          state.selectedDeviceId = "";
          state.deviceDetail = null;
          state.totalStoredEventsLabel = "0 条";
        }
        return true;
      } catch (err) {
        if (!ctx.current()) return false;
        if (!background) {
          state.loadError = err?.message || "无法获取智能门锁状态";
        }
        return false;
      }
    }

    async function loadOverviewData(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
        state.deviceDetail = null;
        state.totalStoredEventsLabel = "0 条";
        return;
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      const [detailRes, countRes] = await Promise.all([
        readFn(`/api/lock/devices/${did}`).catch(() => null),
        readFn(`/api/lock/devices/${did}/events?limit=200&offset=0&include_backfill=true`).catch(() => null),
      ]);
      if (!ctx.current()) return;
      if (detailRes?.device) state.deviceDetail = detailRes.device;
      if (countRes && Array.isArray(countRes.items)) {
        const n = countRes.items.length;
        state.totalStoredEventsLabel = n >= 200 ? "200+ 条" : `${n} 条`;
      } else if (state.deviceDetail?.recent_events) {
        state.totalStoredEventsLabel = `${state.deviceDetail.recent_events.length} 条`;
      }
    }

    async function loadEventsData(background = false, signal = null) {
      const dev = currentDevice();
      if (!dev) {
        state.events = [];
        state.eventsHasMore = false;
        return;
      }
      if (!background) {
        state.eventsLoading = true;
        state.eventsError = "";
        render();
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p, signal ? { signal } : undefined) : get(p));
      try {
        if (state.eventsFilterType === "__alarms__") {
          const qs = new URLSearchParams({
            limit: "200",
            offset: "0",
            include_backfill: String(state.eventsIncludeBackfill),
          });
          const res = await readFn(`/api/lock/devices/${did}/events?${qs}`);
          if (!ctx.current()) return;
          const allAlarms = (res?.items || []).filter(isAlarmEvent);
          const slice = allAlarms.slice(state.eventsOffset, state.eventsOffset + PAGE_SIZE + 1);
          state.eventsHasMore = slice.length > PAGE_SIZE;
          state.events = slice.slice(0, PAGE_SIZE);
        } else {
          const qs = new URLSearchParams({
            limit: String(PAGE_SIZE + 1),
            offset: String(state.eventsOffset),
            include_backfill: String(state.eventsIncludeBackfill),
          });
          if (state.eventsFilterType) qs.set("event_type", state.eventsFilterType);
          const res = await readFn(`/api/lock/devices/${did}/events?${qs}`);
          if (!ctx.current()) return;
          const items = res?.items || [];
          state.eventsHasMore = items.length > PAGE_SIZE;
          state.events = items.slice(0, PAGE_SIZE);
        }
        state.eventsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.eventsError = err?.message || "加载事件记录失败";
      } finally {
        if (ctx.current()) state.eventsLoading = false;
      }
    }

    async function loadUsersData(background = false) {
      const dev = currentDevice();
      if (!dev) {
        state.users = [];
        return;
      }
      if (!background) {
        state.usersLoading = true;
        state.usersError = "";
        render();
      }
      const did = encodeURIComponent(dev.device_id);
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p) : get(p));
      try {
        const res = await readFn(`/api/lock/devices/${did}/users`);
        if (!ctx.current()) return;
        state.users = res?.items || [];
        state.usersError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.usersError = err?.message || "加载家庭成员槽位失败";
      } finally {
        if (ctx.current()) state.usersLoading = false;
      }
    }

    async function loadWsHealthData(background = false) {
      if (!background) {
        state.wsLoading = true;
        state.wsError = "";
        render();
      }
      const readFn = (p) => (background && ctx.live ? ctx.live.read(p) : get(p));
      try {
        const res = await readFn("/api/lock/health/ws?limit=50");
        if (!ctx.current()) return;
        state.wsHealth = res;
        state.wsError = "";
      } catch (err) {
        if (!ctx.current()) return;
        if (!background) state.wsError = err?.message || "加载 WebSocket 健康日志失败";
      } finally {
        if (ctx.current()) state.wsLoading = false;
      }
    }

    async function loadActiveTab(background = false, signal = null) {
      const seq = ++renderSeq;
      if (state.tab === "overview") {
        await loadOverviewData(background, signal);
      } else if (state.tab === "events") {
        await loadEventsData(background, signal);
      } else if (state.tab === "members") {
        await loadUsersData(background);
      } else if (state.tab === "auth") {
        await loadWsHealthData(background);
      }
      if (!ctx.current() || seq !== renderSeq || signal?.aborted) return;
      render();
    }

    async function reloadAll(background = false, signal = null) {
      const ok = await loadBase(background, signal);
      if (!ctx.current() || signal?.aborted) return;
      if (!ok) {
        if (!background) render();
        return;
      }
      await loadActiveTab(background, signal);
    }

    function renderEventRows(items) {
      return items
        .map((ev) => {
          const [typeLabel, typeTone] = eventTypeMeta(ev.normalized_type);
          const memberText = ev.user_display_name || (ev.user_slot_id ? `槽位 #${ev.user_slot_id}` : "—");
          const sourceHtml = ev.is_backfill
            ? badge("历史补发", "gray")
            : badge("实时", "green") + (ev.is_out_of_order ? ` ${badge("乱序", "amber")}` : "");
          const mediaHtml = ev.has_image
            ? badge("含图", "blue")
            : (ev.has_media ? badge("含媒体", "gray") : `<span class="pc-muted">—</span>`);
          return `<tr>
            <td>${esc(fmtTime(ev.event_created_at || ev.platform_received_at))}</td>
            <td>${badge(typeLabel, typeTone)}</td>
            <td>${esc(authMethodLabel(ev.auth_method))}</td>
            <td>${esc(directionLabel(ev.direction))}</td>
            <td class="lock-wrap-cell">${esc(memberText)}</td>
            <td>${sourceHtml}</td>
            <td>${mediaHtml}</td>
          </tr>`;
        })
        .join("");
    }

    function renderTopBar() {
      const status = state.status;
      const devices = status?.devices || [];
      const dev = currentDevice();
      const deviceControl =
        devices.length > 1
          ? `<label class="lock-device-pill"><span>当前门锁</span><select data-lock-device aria-label="选择智能门锁">
              ${devices.map((d) => `<option value="${esc(d.device_id)}"${d.device_id === dev?.device_id ? " selected" : ""}>${esc(d.name || d.device_id)}</option>`).join("")}
            </select></label>`
          : dev
            ? `<span class="lock-device-pill"><strong>${esc(dev.name || "智能门锁")}</strong>${badge("只读监控", "blue")}</span>`
            : `<span class="lock-device-pill">${badge("只读监控", "gray")}</span>`;

      return `<section class="pc-box">
        <div class="lock-head-bar">
          <div class="pc-tabs lock-tabs" role="tablist" aria-label="智能门锁功能视图">
            ${TABS.map(([k, label]) =>
              `<button type="button" role="tab" aria-pressed="${state.tab === k ? "true" : "false"}" data-lock-tab="${esc(k)}">${esc(label)}</button>`
            ).join("")}
          </div>
          <span class="pc-push"></span>
          ${deviceControl}
          ${canManage && status?.authorized ? `<button type="button" class="pc-btn primary" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "手动同步"}</button>` : ""}
          <button type="button" class="pc-btn" data-lock-act="reload">刷新</button>
        </div>
      </section>`;
    }

    function renderUnboundPrompt() {
      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>尚未绑定智能门锁账号</h2>
          ${badge("未授权", "gray")}
        </div>
        <p class="pc-muted">请先前往「账号授权与连接状态」绑定优智云家（KiwiOT）只读账号（强烈推荐使用独立的家庭共享子账号）。绑定成功后将自动同步门锁台账、历史开锁记录与实时 WebSocket 事件推送。</p>
        <div>
          <button type="button" class="pc-btn primary" data-lock-tab="auth">前往账号授权</button>
        </div>
      </section>`;
    }

    function renderOverviewTab() {
      const status = state.status;
      const dev = state.deviceDetail || currentDevice();
      if (!status?.authorized && !dev) {
        return renderUnboundPrompt();
      }
      if (!dev) {
        return `<section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>未发现门锁设备</h2>
            ${canManage ? `<button type="button" class="pc-btn primary" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "立即同步"}</button>` : ""}
          </div>
          <p class="pc-muted">当前已授权账号下暂未同步到门锁设备，请确认该账号在「优智云家」App 中已具备门锁家庭共享权限，然后点击「立即同步」。</p>
        </section>`;
      }

      const [lockLabel, lockTone] = LOCK_STATE_MAP[dev.lock_state] || LOCK_STATE_MAP.unknown;
      const lockSourceText = dev.lock_state_source === "event_inferred" ? "事件推断" : (dev.lock_state_source || "事件推断");
      const [connLabel, connTone, connHint] = CONNECTION_MAP[dev.connection_state] || CONNECTION_MAP.unknown;
      const [doorLabel, doorTone] = DOOR_STATE_MAP[dev.door_state] || DOOR_STATE_MAP.unknown;
      const batt = batteryDisplay(dev);
      const [wsLabel, wsTone, wsSub] = wsDisplay(status?.ws, status?.authorized);
      const recentEvents = state.deviceDetail?.recent_events || [];
      const userCount = state.deviceDetail?.user_count ?? (state.deviceDetail?.users?.length ?? 0);
      const alerts = status?.alerts || [];

      const alertBox = alerts.length
        ? `<section class="pc-box pc-stack">
            <div class="pc-toolbar">
              <h2>当前门锁提醒</h2>
              ${badge(`${alerts.length} 条`, "amber")}
            </div>
            <div class="lock-alert-list">
              ${alerts.map((a) => {
                const sevTone = a.severity === "error" ? "red" : (a.severity === "warning" ? "amber" : "blue");
                return `<div class="lock-alert-item">
                  <span>${badge(a.severity === "error" ? "告警" : (a.severity === "warning" ? "提醒" : "通知"), sevTone)} <strong>${esc(a.title)}</strong></span>
                  <span class="pc-muted">${esc(a.detail || "")}</span>
                </div>`;
              }).join("")}
            </div>
          </section>`
        : "";

      const syncErrBox = status?.last_sync_error
        ? `<div class="lock-notice lock-notice-warn">
            <span>最近一次同步异常：${esc(status.last_sync_error)}</span>
          </div>`
        : "";

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>实时状态总览</h2>
            <span class="pc-muted">以下状态基于云端只读同步与实时推送事件聚合</span>
          </div>
          <div class="pc-facts">
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">锁状态（${esc(lockSourceText)}）</span>
              <div class="lock-kpi-value">${badge(lockLabel, lockTone)}</div>
              <span class="lock-kpi-sub">来源：${esc(lockSourceText)} · 门状态：${esc(doorLabel)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">连接状态</span>
              <div class="lock-kpi-value">${badge(connLabel, connTone)}</div>
              <span class="lock-kpi-sub">${esc(connHint)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">电池电量</span>
              <div class="lock-kpi-value">${badge(batt.text, batt.tone)}</div>
              <span class="lock-kpi-sub">${esc(batt.sub)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">WebSocket 长连状态</span>
              <div class="lock-kpi-value">${badge(wsLabel, wsTone)}</div>
              <span class="lock-kpi-sub">${esc(wsSub)}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">历史事件数</span>
              <div class="lock-kpi-value">${esc(state.totalStoredEventsLabel)}</div>
              <span class="lock-kpi-sub">已识别凭证槽位 ${esc(String(userCount))} 个</span>
            </div>
          </div>
          ${syncErrBox}
        </section>
        ${alertBox}
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>设备台账详情</h2>
            <span class="pc-push"></span>
            ${canManage && status?.authorized ? `<button type="button" class="pc-btn" data-lock-act="sync"${state.syncing ? " disabled" : ""}>${state.syncing ? "同步中…" : "手动同步台账"}</button>` : ""}
          </div>
          <dl class="lock-meta-grid">
            <div><dt>设备名称</dt><dd>${esc(dev.name || "—")}</dd></div>
            <div><dt>设备型号 / 产品 ID</dt><dd>${esc(dev.model || dev.product_id || "—")}</dd></div>
            <div><dt>产品标识（pk）</dt><dd class="lock-mono">${esc(dev.product_key || "—")}</dd></div>
            <div><dt>固件版本</dt><dd>${esc(dev.firmware_version || "未上报")}</dd></div>
            <div><dt>所属家庭分组</dt><dd>${esc(dev.group_name || "—")}</dd></div>
            <div><dt>门磁状态</dt><dd>${badge(doorLabel, doorTone)}</dd></div>
            <div><dt>最近同步时间</dt><dd>${esc(fmtTime(status?.last_sync_at || dev.updated_at))}</dd></div>
            <div><dt>最近事件时间</dt><dd>${esc(fmtTime(dev.last_event_at))}</dd></div>
          </dl>
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>最近 10 条事件速览</h2>
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-tab="events">查看全部记录</button>
          </div>
          ${recentEvents.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>发生时间</th>
                      <th>事件类型</th>
                      <th>开锁方式</th>
                      <th>方向</th>
                      <th>家庭成员备注</th>
                      <th>来源</th>
                      <th>含图标记</th>
                    </tr>
                  </thead>
                  <tbody>${renderEventRows(recentEvents)}</tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂无门锁事件记录，可点击「手动同步」拉取历史日志。</div>`}
        </section>
      `;
    }

    function renderEventsTab() {
      const dev = currentDevice();
      if (!state.status?.authorized && !dev) return renderUnboundPrompt();
      if (!dev) {
        return `<section class="pc-box"><div class="pc-empty">当前暂无可用门锁设备</div></section>`;
      }
      const pageNum = Math.floor(state.eventsOffset / PAGE_SIZE) + 1;
      const body = state.eventsLoading
        ? `<div class="pc-empty">正在读取开锁与访客记录…</div>`
        : state.eventsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.eventsError)}</span></div>`
          : state.events.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>发生时间</th>
                      <th>事件类型</th>
                      <th>开锁方式</th>
                      <th>方向</th>
                      <th>家庭成员备注</th>
                      <th>来源</th>
                      <th>含图标记</th>
                    </tr>
                  </thead>
                  <tbody>${renderEventRows(state.events)}</tbody>
                </table>
              </div>
              <div class="pc-pages">
                <span class="pc-muted">第 ${esc(String(pageNum))} 页 · 当前显示 ${esc(String(state.events.length))} 条</span>
                <button type="button" class="pc-btn" data-lock-page="prev"${state.eventsOffset <= 0 ? " disabled" : ""}>上一页</button>
                <button type="button" class="pc-btn" data-lock-page="next"${!state.eventsHasMore ? " disabled" : ""}>下一页</button>
              </div>`
            : `<div class="pc-empty">当前筛选条件下暂无记录</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>开锁与访客记录</h2>
          <span class="pc-muted">北京时间 · 实时推送与历史补发分明标识</span>
        </div>
        <div class="pc-toolbar">
          <label class="pc-field">
            <span>事件类型</span>
            <select data-lock-filter="type">
              ${EVENT_FILTERS.map(([val, label]) =>
                `<option value="${esc(val)}"${state.eventsFilterType === val ? " selected" : ""}>${esc(label)}</option>`
              ).join("")}
            </select>
          </label>
          <label class="lock-check">
            <input type="checkbox" data-lock-filter="backfill"${state.eventsIncludeBackfill ? " checked" : ""}>
            <span>包含历史补发</span>
          </label>
          <span class="pc-push"></span>
          <button type="button" class="pc-btn" data-lock-act="reset-events">重置筛选</button>
          <button type="button" class="pc-btn" data-lock-act="reload-events">刷新列表</button>
        </div>
        ${body}
      </section>`;
    }

    function renderMembersTab() {
      const dev = currentDevice();
      if (!state.status?.authorized && !dev) return renderUnboundPrompt();
      if (!dev) {
        return `<section class="pc-box"><div class="pc-empty">当前暂无可用门锁设备</div></section>`;
      }

      const body = state.usersLoading
        ? `<div class="pc-empty">正在读取门锁凭证槽位…</div>`
        : state.usersError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.usersError)}</span></div>`
          : state.users.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>开锁方式</th>
                      <th>槽位编号</th>
                      <th>云端原别名</th>
                      <th>本地家庭成员备注</th>
                      <th>更新时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${state.users.map((u) => {
                      const key = `${u.auth_method}:${u.user_slot_id}`;
                      const saving = state.savingUserKey === key;
                      const editCell = canManage
                        ? `<div class="lock-inline-edit">
                            <input type="text" maxlength="40" value="${esc(u.local_nickname || "")}" placeholder="如：爸爸、妈妈、阿姨" data-lock-nick-input="${esc(key)}" aria-label="本地家庭成员备注">
                            <button type="button" class="pc-btn primary" data-lock-save-user="${esc(key)}" data-auth-method="${esc(u.auth_method)}" data-slot-id="${esc(u.user_slot_id)}"${saving ? " disabled" : ""}>${saving ? "保存中…" : "保存"}</button>
                          </div>`
                        : esc(u.local_nickname || "未设置");
                      return `<tr>
                        <td>${esc(authMethodLabel(u.auth_method))}</td>
                        <td class="lock-mono">#${esc(u.user_slot_id)}</td>
                        <td class="lock-wrap-cell">${esc(u.vendor_alias || "—")}</td>
                        <td>${editCell}</td>
                        <td>${esc(fmtTime(u.updated_at))}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂未同步到门锁凭证槽位，请在「门锁总览」执行一次手动同步。</div>`;

      return `<section class="pc-box pc-stack">
        <div class="pc-toolbar">
          <h2>家庭成员映射</h2>
          <span class="pc-push"></span>
          <button type="button" class="pc-btn" data-lock-act="reload-users">刷新列表</button>
        </div>
        <div class="lock-notice">
          <span><strong>本地映射说明：</strong>成员备注仅保存于 SmartHome 本地数据库，不修改门锁云端配置。设置后，后续开锁记录与提醒将优先展示此本地备注名。</span>
          ${canManage ? badge("可编辑", "green") : badge("只读", "gray")}
        </div>
        ${body}
      </section>`;
    }

    function renderAuthTab() {
      const status = state.status || {};
      const authorized = Boolean(status.authorized);
      const maskedPhone = status.masked_phone || "—";
      const wsStat = state.wsHealth?.status || status.ws || {};
      const wsHistory = state.wsHealth?.history || [];
      const [wsLabel, wsTone] = wsDisplay(wsStat, authorized);

      const authFormHtml = canAuth
        ? `<form class="lock-auth-form" data-lock-login-form autocomplete="off">
            <label class="pc-field">
              <span>优智云家手机号（11位或带 +86）</span>
              <input type="tel" name="phone" maxlength="20" required autocomplete="off" placeholder="例如 13800138000 或 +8613800138000">
            </label>
            <label class="pc-field">
              <span>登录密码</span>
              <input type="password" name="password" maxlength="128" required autocomplete="new-password" placeholder="请输入子账号登录密码">
            </label>
            <div class="lock-auth-actions">
              <button type="submit" class="pc-btn primary"${state.authBusy ? " disabled" : ""}>${state.authBusy ? "授权同步中…" : (authorized ? "重新授权并同步" : "只读授权并同步")}</button>
              ${authorized ? `<button type="button" class="pc-btn danger" data-lock-act="logout"${state.authBusy ? " disabled" : ""}>登出解绑</button>` : ""}
            </div>
          </form>`
        : `<div class="lock-notice lock-notice-info">
            <span>当前账号无权变更云端绑定凭据（需要系统运维与门锁管理权限）。</span>
          </div>`;

      const wsTableHtml = state.wsLoading
        ? `<div class="pc-empty">正在读取 WebSocket 健康日志…</div>`
        : state.wsError
          ? `<div class="lock-notice lock-notice-warn"><span>${esc(state.wsError)}</span></div>`
          : wsHistory.length
            ? `<div class="pc-scroll lock-table-wrap">
                <table class="pc-table">
                  <thead>
                    <tr>
                      <th>记录时间</th>
                      <th>连接事件</th>
                      <th>关闭码</th>
                      <th>退避等待</th>
                      <th>详情</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${wsHistory.map((row) => {
                      const [evLabel, evTone] = WS_HEALTH_EVENT_MAP[row.event] || [row.event || "状态变更", "gray"];
                      const backoffText = row.backoff_sec && Number(row.backoff_sec) > 0 ? `${Number(row.backoff_sec).toFixed(1)} s` : "—";
                      return `<tr>
                        <td>${esc(fmtTime(row.occurred_at))}</td>
                        <td>${badge(evLabel, evTone)}</td>
                        <td class="lock-mono">${esc(row.close_code || "—")}</td>
                        <td>${esc(backoffText)}</td>
                        <td class="lock-wrap-cell">${esc(row.detail || "—")}</td>
                      </tr>`;
                    }).join("")}
                  </tbody>
                </table>
              </div>`
            : `<div class="pc-empty">暂无 WebSocket 重连与心跳健康日志</div>`;

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>优智云家账号授权</h2>
            ${authorized ? badge("已授权绑定", "green") : badge("未绑定", "gray")}
            ${badge("受控只读模式", "blue")}
          </div>
          <dl class="lock-meta-grid">
            <div><dt>当前绑定手机号</dt><dd class="lock-mono">${esc(maskedPhone)}</dd></div>
            <div><dt>接入权限范围</dt><dd>仅只读查询台账、同步历史记录与订阅实时推送</dd></div>
            <div><dt>凭据保护方式</dt><dd>服务端本地 0600 权限 Fernet 加密存储，不入库、不打印</dd></div>
            <div><dt>最近同步时间</dt><dd>${esc(fmtTime(status.last_sync_at))}</dd></div>
          </dl>
          <div class="lock-notice">
            <span><strong>安全建议：</strong>推荐使用独立的「优智云家」家庭共享子账号进行只读接入，避免与主账号在手机 App 端发生会话互踢，同时便于随时在原厂 App 中单独撤销共享权限。提交后页面将立即清空输入框内容。</span>
          </div>
          ${authFormHtml}
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>WebSocket 长连健康与重连日志</h2>
            ${badge(wsLabel, wsTone)}
            <span class="pc-push"></span>
            <button type="button" class="pc-btn" data-lock-act="reload-ws">刷新健康日志</button>
          </div>
          <div class="pc-facts">
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">连接状态</span>
              <div class="lock-kpi-value">${badge(wsLabel, wsTone)}</div>
              <span class="lock-kpi-sub">监听任务：${wsStat.running ? "运行中" : "未启动"}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">建连 / 重连次数</span>
              <div class="lock-kpi-value">${esc(String(wsStat.connect_successes ?? 0))} / ${esc(String(wsStat.reconnect_count ?? 0))}</div>
              <span class="lock-kpi-sub">累计尝试 ${esc(String(wsStat.connect_attempts ?? 0))} 次</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">心跳保活（Pong / Ping）</span>
              <div class="lock-kpi-value">${esc(String(wsStat.pong_received ?? 0))} / ${esc(String(wsStat.ping_sent ?? 0))}</div>
              <span class="lock-kpi-sub">最近心跳：${esc(fmtTime(wsStat.last_pong_at))}</span>
            </div>
            <div class="lock-kpi-card">
              <span class="lock-kpi-label">实时事件推送</span>
              <div class="lock-kpi-value">${esc(String(wsStat.event_notify_count ?? 0))} 条</div>
              <span class="lock-kpi-sub">最近推送：${esc(fmtTime(wsStat.last_event_at))}</span>
            </div>
          </div>
          ${wsStat.last_error || wsStat.last_close_code
            ? `<div class="lock-notice lock-notice-info">
                <span>最近断开码：<strong>${esc(wsStat.last_close_code || "—")}</strong> · 最近异常说明：${esc(wsStat.last_error || "无")}</span>
              </div>`
            : ""}
          ${wsTableHtml}
        </section>
      `;
    }

    function renderSecurityTab() {
      const currentRights = [
        ["lock.view", "查看智能门锁", can("lock.view")],
        ["lock.manage", "管理智能门锁", canManage],
        ["lock.remote_unlock", "远程授权开锁", canRemote],
      ];

      const roleMatrix = [
        ["超级管理员", "super", "默认拥有", "默认拥有", "允许授予（P5 前硬禁止执行）"],
        ["家庭管理员", "manager", "默认拥有", "默认拥有", "默认关闭，可按需授予（P5 后生效）"],
        ["普通家庭成员", "member", "默认拥有", "禁止授予", "默认关闭，可按需授予（P5 后生效）"],
        ["只读用户", "viewer", "默认关闭，可按需授予", "禁止授予", "禁止授予"],
        ["访客", "guest", "禁止授予", "禁止授予", "禁止授予"],
      ];

      return `
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>当前阶段安全边界（LOCK-P2 / P3 只读基线）</h2>
            ${badge("严禁自动开锁", "green")}
            ${badge("远程开锁已关闭", "amber")}
          </div>
          <div class="lock-policy-grid">
            <article class="lock-policy-card">
              <h3><span>通用执行器与自动化硬禁止开锁</span>${badge("已强制拦截", "green")}</h3>
              <p>服务端通用设备执行器与策略守卫对所有门锁目标无条件拒绝写控制指令。智能场景、自动化规则、定时任务与工作流严禁配置或触发任何开锁动作；门锁仅可作为只读事件触发源（且历史补发与乱序事件不会触发自动化）。</p>
            </article>
            <article class="lock-policy-card">
              <h3><span>远程授权开锁默认关闭</span>${badge("待 LOCK-P5 启用", "amber")}</h3>
              <p>当前 LOCK-P2/P3 阶段全链路为严格只读模式，WebSocket 仅发送 Ping 心跳并被动接收事件通知，不向云端发送任何控制帧。远程授权开锁默认关闭，待 LOCK-P5 完成二次验证、强审计与风控门禁后再按需启用。</p>
            </article>
            <article class="lock-policy-card">
              <h3><span>猫眼实时视频与语音对讲</span>${badge("原厂 App 接力", "blue")}</h3>
              <p>门锁猫眼实时音视频流与双向语音对讲由原厂加密媒体通道承载。SmartHome 不劫持、不转存门锁猫眼音视频；收到按门铃或门口徘徊提醒后，请直接打开原厂「优智云家」App 查看实时画面与远程应答。</p>
            </article>
          </div>
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>当前账户门锁权限核验</h2>
            <span class="pc-muted">实时权限以后端 RBAC 策略为准</span>
          </div>
          <div class="pc-toolbar">
            ${currentRights.map(([code, label, ok]) =>
              badge(`${label}（${code}）：${ok ? "已授权" : "未授权"}`, ok ? "green" : "gray")
            ).join("")}
          </div>
        </section>
        <section class="pc-box pc-stack">
          <div class="pc-toolbar">
            <h2>角色权限矩阵说明</h2>
            <span class="pc-muted">可在「系统管理 → 角色权限」中按需细粒度调整</span>
          </div>
          <div class="pc-scroll lock-table-wrap">
            <table class="pc-table">
              <thead>
                <tr>
                  <th>角色</th>
                  <th>查看智能门锁（lock.view）</th>
                  <th>管理智能门锁（lock.manage）</th>
                  <th>远程授权开锁（lock.remote_unlock）</th>
                </tr>
              </thead>
              <tbody>
                ${roleMatrix.map(([name, code, v, m, r]) => `<tr>
                  <td><strong>${esc(name)}</strong> <span class="pc-muted lock-mono">(${esc(code)})</span></td>
                  <td>${esc(v)}</td>
                  <td>${esc(m)}</td>
                  <td>${esc(r)}</td>
                </tr>`).join("")}
              </tbody>
            </table>
          </div>
          <p class="pc-muted">说明：账号绑定与登出解绑同时要求具备「系统运维（system.manage）」与全局「管理智能门锁（lock.manage）」权限；家庭成员本地备注修改与手动同步要求全局「管理智能门锁（lock.manage）」权限。</p>
        </section>
      `;
    }

    function render() {
      if (!ctx.current()) return;
      if (state.loadError && !state.status) {
        root.innerHTML = `<div class="pc-stack lock-view">
          <section class="pc-box pc-stack" role="alert">
            <p>${esc(state.loadError)}</p>
            <div><button type="button" class="pc-btn primary" data-lock-act="reload">重新加载</button></div>
          </section>
        </div>`;
        return;
      }

      let tabContent = "";
      if (state.tab === "overview") tabContent = renderOverviewTab();
      else if (state.tab === "events") tabContent = renderEventsTab();
      else if (state.tab === "members") tabContent = renderMembersTab();
      else if (state.tab === "auth") tabContent = renderAuthTab();
      else tabContent = renderSecurityTab();

      root.innerHTML = `<div class="pc-stack lock-view">
        ${renderTopBar()}
        ${tabContent}
      </div>`;
    }

    async function handleSync() {
      if (!canManage || state.syncing) return;
      state.syncing = true;
      render();
      try {
        const res = await send("/api/lock/sync", {}, "POST");
        if (!ctx.current()) return;
        const added = res?.backfill_inserted ?? 0;
        toast(added > 0 ? `同步完成，新增 ${added} 条历史记录` : "门锁台账与事件同步完成");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "同步失败，请稍后重试", true);
      } finally {
        if (ctx.current()) {
          state.syncing = false;
          render();
        }
      }
    }

    async function handleLogout() {
      if (!canAuth || state.authBusy) return;
      const ok = await confirm("确认登出并解绑当前优智云家账号？解绑将停止 WebSocket 实时推送并清除本地加密凭据（已采集的历史记录仍会保留在本地数据库）。");
      if (!ok || !ctx.current()) return;
      state.authBusy = true;
      render();
      try {
        await send("/api/lock/auth/logout", {}, "POST");
        if (!ctx.current()) return;
        toast("已解绑优智云家账号并停止长连监听");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "解绑失败", true);
      } finally {
        if (ctx.current()) {
          state.authBusy = false;
          render();
        }
      }
    }

    async function handleSaveUser(btn) {
      if (!canManage) return;
      const dev = currentDevice();
      if (!dev) return;
      const key = btn.dataset.lockSaveUser || "";
      const authMethod = btn.dataset.authMethod || "";
      const slotId = btn.dataset.slotId || "";
      const input = btn.closest(".lock-inline-edit")?.querySelector("input");
      const local_nickname = (input?.value || "").trim();
      state.savingUserKey = key;
      render();
      try {
        const path = `/api/lock/devices/${encodeURIComponent(dev.device_id)}/users/${encodeURIComponent(authMethod)}/${encodeURIComponent(slotId)}`;
        await send(path, { local_nickname }, "PUT");
        if (!ctx.current()) return;
        toast("本地家庭成员备注已保存");
        await loadUsersData(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "保存成员备注失败", true);
      } finally {
        if (ctx.current()) {
          state.savingUserKey = "";
          render();
        }
      }
    }

    async function handleLoginSubmit(formEl) {
      if (!canAuth || state.authBusy) return;
      const phoneInput = formEl.querySelector('input[name="phone"]');
      const pwdInput = formEl.querySelector('input[name="password"]');
      const phone = (phoneInput?.value || "").trim();
      const password = pwdInput?.value || "";
      if (!/^(?:\+?86)?1[3-9]\d{9}$/.test(phone)) {
        toast("请输入有效的 11 位或带 +86 前缀的中国大陆手机号", true);
        return;
      }
      if (!password) {
        toast("请输入登录密码", true);
        return;
      }
      if (phoneInput) phoneInput.value = "";
      if (pwdInput) pwdInput.value = "";
      state.authBusy = true;
      render();
      try {
        await send("/api/lock/auth/login", { phone, password }, "POST");
        if (!ctx.current()) return;
        toast("优智云家只读授权成功，已完成首次同步");
        await reloadAll(false);
      } catch (err) {
        if (ctx.current()) toast(err?.message || "授权登录失败，请核对手机号与密码", true);
      } finally {
        if (ctx.current()) {
          state.authBusy = false;
          render();
          const curForm = root.querySelector("[data-lock-login-form]");
          if (curForm) curForm.reset();
        }
      }
    }

    function switchTab(nextTab) {
      if (!VALID_TABS.has(nextTab) || state.tab === nextTab) return;
      state.tab = nextTab;
      syncTabUrl(nextTab);
      render();
      loadActiveTab(false);
    }

    on(root, "click", async (ev) => {
      const tabBtn = ev.target.closest("[data-lock-tab]");
      if (tabBtn) {
        switchTab(tabBtn.dataset.lockTab);
        return;
      }

      const actBtn = ev.target.closest("[data-lock-act]");
      if (actBtn && !actBtn.disabled) {
        const act = actBtn.dataset.lockAct;
        if (act === "reload") {
          await reloadAll(false);
        } else if (act === "sync") {
          await handleSync();
        } else if (act === "logout") {
          await handleLogout();
        } else if (act === "reset-events") {
          state.eventsFilterType = "";
          state.eventsIncludeBackfill = true;
          state.eventsOffset = 0;
          await loadEventsData(false);
          render();
        } else if (act === "reload-events") {
          await loadEventsData(false);
          render();
        } else if (act === "reload-users") {
          await loadUsersData(false);
          render();
        } else if (act === "reload-ws") {
          await loadWsHealthData(false);
          render();
        }
        return;
      }

      const pageBtn = ev.target.closest("[data-lock-page]");
      if (pageBtn && !pageBtn.disabled) {
        const dir = pageBtn.dataset.lockPage;
        if (dir === "prev") state.eventsOffset = Math.max(0, state.eventsOffset - PAGE_SIZE);
        else if (dir === "next" && state.eventsHasMore) state.eventsOffset += PAGE_SIZE;
        await loadEventsData(false);
        render();
        return;
      }

      const saveUserBtn = ev.target.closest("[data-lock-save-user]");
      if (saveUserBtn && !saveUserBtn.disabled) {
        await handleSaveUser(saveUserBtn);
      }
    });

    on(root, "change", async (ev) => {
      const target = ev.target;
      if (target.matches("[data-lock-device]")) {
        state.selectedDeviceId = target.value;
        state.eventsOffset = 0;
        await loadActiveTab(false);
        return;
      }
      if (target.matches('[data-lock-filter="type"]')) {
        state.eventsFilterType = target.value;
        state.eventsOffset = 0;
        await loadEventsData(false);
        render();
        return;
      }
      if (target.matches('[data-lock-filter="backfill"]')) {
        state.eventsIncludeBackfill = Boolean(target.checked);
        state.eventsOffset = 0;
        await loadEventsData(false);
        render();
      }
    });

    on(root, "submit", async (ev) => {
      const formEl = ev.target.closest("[data-lock-login-form]");
      if (!formEl) return;
      ev.preventDefault();
      await handleLoginSubmit(formEl);
    });

    on(root, "keydown", async (ev) => {
      if (ev.key !== "Enter") return;
      const input = ev.target.closest("[data-lock-nick-input]");
      if (!input) return;
      ev.preventDefault();
      const btn = input.closest(".lock-inline-edit")?.querySelector("[data-lock-save-user]");
      if (btn && !btn.disabled) await handleSaveUser(btn);
    });

    on(window, "popstate", () => {
      const urlTab = readTabFromUrl();
      if (urlTab !== state.tab) {
        state.tab = urlTab;
        render();
        loadActiveTab(false);
      }
    });

    await reloadAll(false);

    ctx.live?.watch({
      events: ["lock.*"],
      seconds: 60,
      run: async ({ initial, events, manual, signal }) => {
        if (initial && !events.length && !manual) return;
        if (isEditingInput() || state.syncing || state.authBusy || state.savingUserKey) return;
        if (state.tab === "auth" || state.tab === "members" || state.tab === "security") return;
        await reloadAll(true, signal);
      },
    });
  };
})();

