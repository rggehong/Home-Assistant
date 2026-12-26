// Commercial Desktop Smart Home Dashboard & Sidebar Controller (/desktop)
// Mirrors H5's Apple Home x Mi Home x Aqara Home architecture on desktop:
// Persistent left sidebar + Overview tab (env KPIs, 8 quick scenes, room-filtered
// 4-column live device control tiles with 1-tap toggles) + focused device workspaces.

function createDesktopDashboard({ state, api, headers, showToast, onWaterHeaterUpdate }) {
  const overviewRoot = document.querySelector("#desktopOverview");
  if (!overviewRoot || typeof overviewRoot.querySelectorAll !== "function") {
    return { load: async () => {}, render: () => {}, switchTab: () => {}, syncWaterHeater: () => {} };
  }

  const ICONS = {
    home: '<path d="M3 10.5L12 3l9 7.5"/><path d="M5.5 9.5V19a1.5 1.5 0 0 0 1.5 1.5h10A1.5 1.5 0 0 0 18.5 19V9.5"/>',
    ac: '<rect x="3" y="5" width="18" height="8" rx="2.5"/><path d="M6.5 9.5h11"/><path d="M7.5 16c0 1.5-.8 2.5-1.5 3"/><path d="M12 16v3.2"/><path d="M16.5 16c0 1.5.8 2.5 1.5 3"/>',
    light: '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-3.8 10.6c.7.6 1.2 1.4 1.3 2.4h5c.1-1 .6-1.8 1.3-2.4A6 6 0 0 0 12 3Z"/>',
    plug: '<path d="M9 3v4"/><path d="M15 3v4"/><path d="M6 7h12v4a6 6 0 0 1-12 0V7Z"/><path d="M12 17v4"/>',
    bath: '<path d="M4 12h16"/><path d="M6 12v4a4 4 0 0 0 4 4h4a4 4 0 0 0 4-4v-4"/><path d="M8 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M12 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M16 7c0-1.4 1.2-2.2 1.2-3.5"/>',
    purifier: '<path d="M12 3.2C9 7.4 6.5 10.7 6.5 14a5.5 5.5 0 0 0 11 0c0-3.3-2.5-6.6-5.5-10.8Z"/><path d="M9.5 14.5a2.5 2.5 0 0 0 2.5 2.2"/>',
    heater: '<path d="M12 3.5c2.2 2.4 4.5 5.1 4.5 8.5a4.5 4.5 0 1 1-9 0c0-1.8.8-3.4 2-5 .3 1.4 1.1 2.2 2 2.4-.3-2.2.1-4.1.5-5.9Z"/>',
    hood: '<path d="M9 4h6v4l5 4.5V15H4v-2.5L9 8V4Z"/><path d="M8 18.5h8"/><path d="M9.5 15v3.5"/><path d="M14.5 15v3.5"/>',
    oven: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 9h17"/><rect x="7" y="11.5" width="10" height="5" rx="1"/><circle cx="7.5" cy="6.8" r=".7"/><circle cx="11.5" cy="6.8" r=".7"/>',
    tv: '<rect x="3" y="5" width="18" height="12" rx="2.2"/><path d="M8.5 20h7"/><path d="M12 17v3"/>',
    vacuum: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.5"/><path d="M12 4v2.5"/>',
    rack: '<path d="M4 7h16"/><path d="M12 4v3"/><path d="M7 7v4"/><path d="M17 7v4"/><path d="M5.5 14.5h13a1.5 1.5 0 0 1 0 3h-13a1.5 1.5 0 0 1 0-3Z"/>',
    camera: '<rect x="3" y="7" width="13" height="10" rx="2.2"/><path d="M16 10.5l5-2.5v8l-5-2.5"/>',
    speaker: '<rect x="6" y="3.5" width="12" height="17" rx="3"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="7.5" r="1"/>',
    power: '<path d="M12 3.5v7"/><path d="M7.2 6.5a7 7 0 1 0 9.6 0"/>',
    chevron: '<path d="M9.5 6.5L15 12l-5.5 5.5"/>',
    away: '<path d="M9 20H5.5A1.5 1.5 0 0 1 4 18.5v-13A1.5 1.5 0 0 1 5.5 4H9"/><path d="M15 16l4-4-4-4"/><path d="M19 12H9"/>',
    sleep: '<path d="M19.5 14.5A7.5 7.5 0 0 1 9.5 4.5a7.5 7.5 0 1 0 10 10Z"/>',
    cool: '<path d="M12 3v18"/><path d="M4.2 7.5l15.6 9"/><path d="M19.8 7.5l-15.6 9"/>',
    heat: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2.2"/><path d="M12 18.8V21"/><path d="M4.9 4.9l1.6 1.6"/><path d="M17.5 17.5l1.6 1.6"/><path d="M3 12h2.2"/><path d="M18.8 12H21"/><path d="M4.9 19.1l1.6-1.6"/><path d="M17.5 6.5l1.6-1.6"/>',
  };

  const TAB_META = {
    overview: { title: "家庭总览", sub: "全屋实时状态、常用场景与快捷控制" },
    climate: { title: "空调与定时", sub: "分房间精确温控、客厅电视与定时开关机" },
    kitchen: { title: "厨卫家电", sub: "史密斯净水机、燃气热水器、油烟机、蒸烤箱与奥普浴霸" },
    living: { title: "全屋与影音", sub: "照明、智能插座、晾衣机、扫地机、安防摄像头与语音桥接" },
    scenes: { title: "场景与告警", sub: "一键全屋联动执行记录与飞书异常监控" },
  };

  const ROOM_TABS = [
    { id: "all", label: "全部" },
    { id: "living", label: "客厅" },
    { id: "bedroom", label: "卧室" },
    { id: "bath_kitchen", label: "厨卫" },
    { id: "utility", label: "阳台与安防" },
  ];

  const AC_MODE_CN = { auto: "自动", cool: "制冷", dry: "除湿", fan: "送风", heat: "制热" };

  let activeTab = document.body.dataset.deskTab || "overview";
  let activeRoom = "all";
  let loading = true;
  let scenes = [];
  let overview = null;
  let extra = { hood: null, oven: null, tv: null };
  let busyKeys = new Set();
  let runningSceneId = null;
  let whSeq = 0;
  let whFollowUpTimer = null;
  let whCountdownTimer = null;
  let whExpiryRefreshPending = false;

  function formatCountdown(isoAt) {
    if (!isoAt) return "";
    const ms = Date.parse(isoAt) - Date.now();
    if (!Number.isFinite(ms) || ms <= 0) return "";
    const totalSec = Math.ceil(ms / 1000);
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function syncWhCountdownTimer() {
    const wh = state.waterHeater;
    const active = Boolean(wh && (wh.preheat ?? wh.zero_cold) && wh.preheat_auto_off_at);
    if (!active) {
      if (whCountdownTimer) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
      }
      whExpiryRefreshPending = false;
      return;
    }
    if (whCountdownTimer) return;
    whCountdownTimer = setInterval(() => {
      const cur = state.waterHeater;
      const isoAt = cur?.preheat_auto_off_at;
      if (!cur || !(cur.preheat ?? cur.zero_cold) || !isoAt) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
        whExpiryRefreshPending = false;
        return;
      }
      const remMs = Date.parse(isoAt) - Date.now();
      if (remMs <= 0) {
        clearInterval(whCountdownTimer);
        whCountdownTimer = null;
        if (!whExpiryRefreshPending) {
          whExpiryRefreshPending = true;
          const expSeq = whSeq;
          setTimeout(async () => {
            whExpiryRefreshPending = false;
            if (whSeq !== expSeq) return;
            const fresh = await safeGet("/api/water-heater?refresh=1");
            if (fresh && whSeq === expSeq) {
              state.waterHeater = fresh;
              if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(fresh);
              render();
            }
          }, 1800);
        }
      }
      render();
    }, 1000);
  }

  function svg(name, size = 20) {
    return `<svg class="ln-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.home}</svg>`;
  }

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function sceneIcon(id) {
    if (id === "away") return "away";
    if (id === "sleep") return "sleep";
    if (id === "home_cool") return "cool";
    if (id === "home_heat") return "heat";
    if (id === "bath_prep") return "bath";
    if (id === "cinema") return "tv";
    if (id === "cooking") return "hood";
    if (id === "kitchen_clear") return "oven";
    return "home";
  }

  function classifyAcRoom(roomName) {
    const text = String(roomName || "");
    if (text.includes("客")) return "living";
    if (text.includes("卧") || text.includes("房")) return "bedroom";
    return "living";
  }

  function switchTab(tab, focusSelector = null) {
    if (!TAB_META[tab]) tab = "overview";
    activeTab = tab;
    document.body.dataset.deskTab = tab;
    document.querySelectorAll(".desk-nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.deskTab === tab);
    });
    const titleEl = document.querySelector("#deskPageTitle");
    const subEl = document.querySelector("#deskPageSub");
    if (titleEl) titleEl.textContent = TAB_META[tab].title;
    if (subEl) subEl.textContent = TAB_META[tab].sub;
    if (focusSelector) {
      requestAnimationFrame(() => {
        const target = document.querySelector(focusSelector);
        if (target && typeof target.scrollIntoView === "function") {
          target.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      });
    } else {
      window.scrollTo?.({ top: 0, behavior: "smooth" });
    }
  }

  function buildTiles() {
    const tiles = [];

    // 0. Sony TV (pinned first with quick power toggle)
    const tv = extra.tv || state.tv;
    const tvConfigured = tv ? tv.configured !== false : true;
    const tvOnline = Boolean(tv && tv.online);
    const tvOn = tvOnline && Boolean(tv.power);
    tiles.push({
      key: "tv",
      name: "索尼电视",
      roomGroup: "living",
      icon: "tv",
      tone: tvOn ? "sage" : "neutral",
      online: tv ? (tvOnline || tvConfigured) : true,
      on: tvOn,
      stateText: tv ? (tvOn ? "已开机" : (tvOnline ? "待机中" : "已待机")) : "待机中",
      canQuickToggle: tvConfigured,
      targetTab: "climate",
      focusSel: ".desktop-tv",
    });

    // 1. ACs
    for (const dev of (Array.isArray(state.devices) ? state.devices : [])) {
      const online = dev.online !== false;
      const on = online && Boolean(dev.power);
      const modeText = AC_MODE_CN[dev.mode] || "";
      const target = dev.target_temperature != null ? `${dev.target_temperature}°` : "";
      const rawRoom = dev.current_temperature ?? dev.ambient_temperature;
      const roomTemp = rawRoom != null ? `室温 ${rawRoom}°` : "";
      tiles.push({
        key: `ac:${dev.id}`,
        name: `${dev.room || "空调"}空调`,
        roomGroup: classifyAcRoom(dev.room),
        icon: "ac",
        tone: on ? "sage" : "neutral",
        online,
        on,
        stateText: online ? (on ? ([[modeText, target].filter(Boolean).join(" ") || "运行中", roomTemp].filter(Boolean).join(" · ")) : (roomTemp ? `已关闭 · ${roomTemp}` : "已关闭")) : "离线",
        canQuickToggle: online,
        acId: dev.id,
        targetTab: "climate",
        focusSel: "#deviceGrid",
      });
    }

    // 2. Opple Light
    const opple = state.opple;
    const oppleOnline = Boolean(opple && opple.online);
    const oppleOn = oppleOnline && Boolean(opple.power);
    tiles.push({
      key: "opple",
      name: "欧普照明",
      roomGroup: "living",
      icon: "light",
      tone: oppleOn ? "warm" : "neutral",
      online: opple ? oppleOnline : true,
      on: oppleOn,
      stateText: opple ? (oppleOnline ? (oppleOn ? `已开启${opple.brightness != null ? ` · ${opple.brightness}%` : ""}` : "已关闭") : "离线") : "读取中…",
      canQuickToggle: oppleOnline,
      targetTab: "living",
      focusSel: "#desktopOpple",
    });

    // 3. Mijia Plug
    const plug = state.plug;
    const plugOnline = Boolean(plug && plug.online);
    const plugOn = plugOnline && Boolean(plug.on ?? plug.power);
    const watts = plug?.electric_power != null ? `${Number(plug.electric_power)}W` : "";
    tiles.push({
      key: "plug",
      name: "米家智能插座",
      roomGroup: "living",
      icon: "plug",
      tone: plugOn ? "sage" : "neutral",
      online: plug ? plugOnline : true,
      on: plugOn,
      stateText: plug ? (plugOnline ? (plugOn ? (watts ? `通电中 · ${watts}` : "通电中") : "已断电") : "离线") : "读取中…",
      canQuickToggle: plugOnline,
      targetTab: "living",
      focusSel: "#desktopPlug",
    });

    // 4. A.O. Smith Purifier
    const pf = state.purifier;
    const pfOnline = Boolean(pf && pf.online);
    const pfHeating = pfOnline && Boolean(pf.control?.heating ?? pf.heating);
    const pfCanHeat = Boolean(pfOnline && pf?.control?.writable !== false);
    const tds = pf && Array.isArray(pf.metrics) ? pf.metrics.find((m) => m.key === "clean_tds") : null;
    tiles.push({
      key: "purifier",
      name: "史密斯净水机",
      roomGroup: "bath_kitchen",
      icon: "purifier",
      tone: pfHeating ? "warm" : (pfOnline ? "sage" : "neutral"),
      online: pf ? pfOnline : true,
      on: pfHeating,
      quickOn: pfHeating,
      quickLabel: "加热",
      stateText: pf ? (pfOnline ? [pfHeating ? "加热中" : "待机中", tds?.value != null ? `TDS ${tds.value}` : ""].filter(Boolean).join(" · ") : "离线") : "读取中…",
      canQuickToggle: pfCanHeat,
      targetTab: "kitchen",
      focusSel: "#desktopPurifier",
    });

    // 5. A.O. Smith Gas Water Heater
    const wh = state.waterHeater;
    const whOnline = Boolean(wh && (wh.online || wh.reachable));
    const whPre = Boolean(wh && (wh.preheat ?? wh.zero_cold));
    const whBurn = Boolean(wh && wh.burning);
    const whCanPreheat = Boolean(wh && whOnline && wh.control_ready);
    const whTemp = wh?.target_temperature != null ? `${wh.target_temperature}°C` : "";
    const whCountdown = whPre ? formatCountdown(wh?.preheat_auto_off_at) : "";
    const whLabel = whBurn
      ? (whCountdown ? `燃烧中 ${whCountdown}` : "燃烧加热中")
      : (whPre ? (whCountdown ? `零冷水 ${whCountdown}` : "零冷水开启") : "在线");
    tiles.push({
      key: "water-heater",
      name: "燃气热水器",
      roomGroup: "bath_kitchen",
      icon: "heater",
      tone: (whPre || whBurn) ? "warm" : (whOnline ? "sage" : "neutral"),
      online: wh ? whOnline : true,
      on: whPre || whBurn,
      quickOn: whPre,
      quickLabel: "零冷水",
      stateText: wh ? (whOnline ? [whLabel, whTemp].filter(Boolean).join(" · ") : "离线") : "读取中…",
      canQuickToggle: whCanPreheat,
      targetTab: "kitchen",
      focusSel: "#desktopWaterHeater",
    });

    // 6. A.O. Smith Range Hood
    const hood = extra.hood;
    const hoodOnline = Boolean(hood && hood.online);
    const hoodOn = hoodOnline && Boolean(hood.power);
    tiles.push({
      key: "hood",
      name: "史密斯油烟机",
      roomGroup: "bath_kitchen",
      icon: "hood",
      tone: (hoodOn || hood?.light) ? "sage" : "neutral",
      online: hood ? hoodOnline : true,
      on: hoodOn || Boolean(hoodOnline && hood?.light),
      stateText: hood ? (hoodOnline ? (hoodOn ? [hood.wind_label, hood.light ? "照明" : ""].filter(Boolean).join(" · ") : (hood.light ? "照明开启" : "待机中")) : "离线") : "读取中…",
      canQuickToggle: Boolean(hoodOnline && hood?.can_write),
      targetTab: "kitchen",
      focusSel: "#desktopHood",
    });

    // 7. A.O. Smith Steam Oven
    const oven = extra.oven;
    const ovenOnline = Boolean(oven && oven.online);
    const ovenWorking = ovenOnline && oven.device_status === 1;
    tiles.push({
      key: "oven",
      name: "史密斯蒸烤箱",
      roomGroup: "bath_kitchen",
      icon: "oven",
      tone: ovenWorking ? "warm" : (ovenOnline && oven.power ? "sage" : "neutral"),
      online: oven ? ovenOnline : true,
      on: ovenWorking || Boolean(ovenOnline && oven?.power),
      stateText: oven ? (ovenOnline ? (ovenWorking ? `${oven.work_model_name} · ${oven.temperature}°C · 剩${oven.remaining_minutes}分` : (oven.door_open ? "炉门已打开" : (oven.status_label || "待机中"))) : "离线") : "读取中…",
      canQuickToggle: false,
      targetTab: "kitchen",
      focusSel: "#desktopOven",
    });

    // 8. Aupu Bath Heater
    const aupu = state.aupu;
    const aupuOnline = Boolean(aupu && aupu.online);
    const aupuModeOn = aupuOnline && aupu.mode != null && aupu.mode !== 0;
    const aupuLightOn = aupuOnline && Boolean(aupu.light);
    tiles.push({
      key: "aupu",
      name: "奥普浴霸",
      roomGroup: "bath_kitchen",
      icon: "bath",
      tone: (aupuModeOn || aupuLightOn) ? "warm" : "neutral",
      online: aupu ? aupuOnline : true,
      on: aupuModeOn || aupuLightOn,
      stateText: aupu ? (aupuOnline ? (aupuModeOn ? aupu.mode_name || "运行中" : (aupuLightOn ? "照明开启" : "待机中")) : "离线") : "读取中…",
      canQuickToggle: false,
      targetTab: "kitchen",
      focusSel: "#desktopAupu",
    });

    // 10. Hotata Drying Rack
    const hotata = state.hotata;
    tiles.push({
      key: "hotata",
      name: "好太太晾衣机",
      roomGroup: "utility",
      icon: "rack",
      tone: "neutral",
      online: true,
      on: false,
      stateText: hotata && hotata.position != null ? `位置 ${hotata.position}%` : "阳台 · 点击进入",
      canQuickToggle: false,
      targetTab: "living",
      focusSel: "#desktopHotata",
    });

    // 11. Dreame Vacuum
    const dreame = state.dreame;
    const dreameOnline = Boolean(dreame && dreame.online);
    const dText = dreame?.status_text || dreame?.state_text || "在线";
    const dClean = dreameOnline && /清扫|扫拖|拖地|工作/.test(dText);
    tiles.push({
      key: "dreame",
      name: "追觅扫地机",
      roomGroup: "living",
      icon: "vacuum",
      tone: dClean ? "sage" : "neutral",
      online: dreame ? dreameOnline : true,
      on: dClean,
      stateText: dreame ? (dreameOnline ? [dText, dreame.battery != null ? `${dreame.battery}%` : ""].filter(Boolean).join(" · ") : "离线") : "读取中…",
      canQuickToggle: false,
      targetTab: "living",
      focusSel: ".desktop-dreame-card",
    });

    // 12. Ezviz Cameras
    const ez = state.ezviz;
    const ezCount = ez && Array.isArray(ez.cameras) ? ez.cameras.length : 0;
    tiles.push({
      key: "ezviz",
      name: "萤石摄像头",
      roomGroup: "utility",
      icon: "camera",
      tone: ezCount > 0 ? "sage" : "neutral",
      online: true,
      on: ezCount > 0,
      stateText: ezCount > 0 ? `${ezCount} 路画面在线` : "查看安防画面",
      canQuickToggle: false,
      targetTab: "living",
      focusSel: "#desktopEzviz",
    });

    // 13. Tmall Genie
    tiles.push({
      key: "tmall",
      name: "天猫精灵",
      roomGroup: "living",
      icon: "speaker",
      tone: "neutral",
      online: true,
      on: false,
      stateText: "语音桥接与灯控",
      canQuickToggle: false,
      targetTab: "living",
      focusSel: ".desktop-tmall-row",
    });

    return tiles;
  }

  async function quickToggle(tile) {
    if (busyKeys.has(tile.key)) return;
    busyKeys.add(tile.key);
    render();
    try {
      if (tile.key.startsWith("ac:") && tile.acId) {
        const nextPower = !tile.on;
        const updated = await api(`/api/devices/${encodeURIComponent(tile.acId)}/command`, {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        if (updated && Array.isArray(state.devices)) {
          state.devices = state.devices.map((d) => (d.id === tile.acId ? { ...d, ...updated } : d));
        }
        showToast(`${tile.name}${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "opple") {
        const nextPower = !tile.on;
        state.opple = await api("/api/opple/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        showToast(`欧普照明${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "plug") {
        const nextOn = !tile.on;
        state.plug = await api("/api/plug/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ on: nextOn }),
        });
        showToast(`米家插座${nextOn ? "已通电" : "已断电"}`);
      } else if (tile.key === "hood") {
        const nextPower = !tile.on;
        extra.hood = await api("/api/hood/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        showToast(`史密斯油烟机${nextPower ? "已开启" : "已关闭"}`);
      } else if (tile.key === "tv") {
        const nextPower = !tile.on;
        const updated = await api("/api/tv/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ power: nextPower }),
        });
        if (updated) {
          extra.tv = updated;
          state.tv = updated;
        }
        showToast(`索尼电视${nextPower ? "已唤醒开机" : "已切至待机"}`);
      } else if (tile.key === "purifier") {
        const nextHeat = !tile.quickOn;
        const reply = await api("/api/purifier/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ heating: nextHeat }),
        });
        const status = reply?.status || reply;
        if (status && typeof status === "object") state.purifier = status;
        const confirmed = reply?.result === "confirmed" || Boolean(status?.control?.heating) === nextHeat;
        showToast(confirmed ? `净水机加热${nextHeat ? "已开启" : "已关闭"}` : "净水机指令已下发，请以设备回读为准");
      } else if (tile.key === "water-heater") {
        const nextPre = !tile.quickOn;
        if (whFollowUpTimer) {
          clearTimeout(whFollowUpTimer);
          whFollowUpTimer = null;
        }
        const mySeq = ++whSeq;
        const cmdBody = nextPre ? { preheat: true, auto_off_minutes: 5 } : { preheat: false };
        const updated = await api("/api/water-heater/command", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify(cmdBody),
        });
        if (updated && typeof updated === "object") {
          state.waterHeater = updated;
          if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(updated);
        }
        const actualOn = Boolean(updated && (updated.preheat ?? updated.zero_cold));
        if (updated?.command_confirmed === false || actualOn !== nextPre) {
          showToast(nextPre ? "零冷水已下发（5 分钟后自动关闭），同步状态中…" : "零冷水关闭指令已下发，同步状态中…");
          whFollowUpTimer = setTimeout(async () => {
            whFollowUpTimer = null;
            if (whSeq !== mySeq) return;
            const fresh = await safeGet("/api/water-heater?refresh=1");
            if (fresh && whSeq === mySeq) {
              state.waterHeater = fresh;
              if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(fresh);
              render();
            }
          }, 2200);
        } else {
          showToast(actualOn ? "已开启一键零冷水（5 分钟后自动关闭）" : "燃气热水器一键零冷水已关闭");
        }
      }
    } catch (err) {
      showToast(err?.message || `${tile.name}操作失败`);
    } finally {
      busyKeys.delete(tile.key);
      render();
    }
  }

  async function executeScene(scene) {
    if (!scene || runningSceneId) return;
    if (scene.confirm && !window.confirm(scene.confirm)) return;
    runningSceneId = scene.id;
    render();
    try {
      const res = await api(`/api/scenes/${encodeURIComponent(scene.id)}/run`, {
        method: "POST",
        headers: headers(true),
      });
      const failed = Array.isArray(res?.results) ? res.results.filter((r) => r.status === "failed").length : 0;
      showToast(failed > 0 ? `「${scene.name}」完成（${failed} 项未成功）` : `已执行「${scene.name}」`);
      await load();
    } catch (err) {
      showToast(err?.message || `「${scene.name}」执行失败`);
    } finally {
      runningSceneId = null;
      render();
    }
  }

  function render() {
    syncWhCountdownTimer();
    const tiles = buildTiles();
    const acs = Array.isArray(state.devices) ? state.devices : [];
    const temps = acs.map((d) => Number(d.current_temperature ?? d.ambient_temperature)).filter((v) => Number.isFinite(v) && v > -20 && v < 60);
    const avgTemp = temps.length ? `${(temps.reduce((a, b) => a + b, 0) / temps.length).toFixed(1)}°C` : "—";
    const onlineCount = tiles.filter((t) => t.online).length;
    const activeCount = tiles.filter((t) => t.on).length;
    const alertCount = overview && Array.isArray(overview.alerts) ? overview.alerts.length : 0;

    const dot = document.querySelector("#deskScenesDot");
    if (dot) dot.hidden = alertCount === 0;

    const visibleTiles = activeRoom === "all" ? tiles : tiles.filter((t) => t.roomGroup === activeRoom);

    overviewRoot.innerHTML = `
      <section class="do-kpi-grid" aria-label="家庭环境指标">
        <div class="do-kpi"><span>室内均温</span><strong>${esc(avgTemp)}</strong></div>
        <div class="do-kpi"><span>在线设备</span><strong>${onlineCount} <em>/ ${tiles.length}</em></strong></div>
        <div class="do-kpi"><span>运行中</span><strong>${activeCount} <em>台</em></strong></div>
        <button type="button" class="do-kpi do-kpi-btn${alertCount > 0 ? " has-alert" : ""}" data-do-tab="scenes">
          <span>异常提醒</span>
          <strong>${alertCount > 0 ? `${alertCount} 条` : "一切正常"}</strong>
        </button>
      </section>

      <section class="do-section" aria-label="常用智能场景">
        <div class="do-head">
          <h3>常用智能场景</h3>
          <button type="button" class="do-link" data-do-tab="scenes">执行记录与飞书告警</button>
        </div>
        <div class="do-scene-grid">
          ${scenes.length ? scenes.map((sc) => {
            const busy = runningSceneId === sc.id;
            return `
              <button type="button" class="do-scene-card${busy ? " is-busy" : ""}" data-do-scene="${esc(sc.id)}" ${runningSceneId ? "disabled" : ""}>
                <span class="do-scene-ico">${svg(sceneIcon(sc.id), 18)}</span>
                <span class="do-scene-txt">
                  <strong>${esc(sc.name)}</strong>
                  <small>${busy ? "执行中…" : esc(sc.description.slice(0, 26)) + "…"}</small>
                </span>
              </button>
            `;
          }).join("") : `<div class="do-empty">${loading ? "正在加载场景…" : "暂无场景"}</div>`}
        </div>
      </section>

      <section class="do-section" aria-label="全屋设备">
        <div class="do-head">
          <h3>全屋设备</h3>
          <div class="do-room-pills" role="tablist">
            ${ROOM_TABS.map((r) => {
              const cnt = r.id === "all" ? tiles.length : tiles.filter((t) => t.roomGroup === r.id).length;
              return `<button type="button" class="do-room-pill${activeRoom === r.id ? " active" : ""}" data-do-room="${esc(r.id)}">${esc(r.label)}<span>${cnt}</span></button>`;
            }).join("")}
          </div>
        </div>
        <div class="do-tile-grid">
          ${visibleTiles.map((t) => {
            const isBusy = busyKeys.has(t.key);
            const cls = ["do-tile", t.on ? "is-on" : "is-off", !t.online ? "is-offline" : "", isBusy ? "is-busy" : "", `tone-${t.tone}`].filter(Boolean).join(" ");
            const qOn = typeof t.quickOn === "boolean" ? t.quickOn : t.on;
            const right = t.canQuickToggle
              ? (t.quickLabel
                  ? `<button type="button" class="do-tile-power is-labeled${qOn ? " is-on" : ""}" data-do-toggle="${esc(t.key)}" aria-label="开关${esc(t.name)}${esc(t.quickLabel)}" ${isBusy ? "disabled" : ""}>${svg("power", 13)}<span>${esc(t.quickLabel)}</span></button>`
                  : `<button type="button" class="do-tile-power${qOn ? " is-on" : ""}" data-do-toggle="${esc(t.key)}" aria-label="开关${esc(t.name)}" ${isBusy ? "disabled" : ""}>${svg("power", 16)}</button>`)
              : `<span class="do-tile-arrow">${svg("chevron", 15)}</span>`;
            return `
              <article class="${cls}" data-do-open="${esc(t.key)}" tabindex="0" role="button">
                <div class="do-tile-top">
                  <span class="do-tile-ico">${svg(t.icon, 20)}</span>
                  ${right}
                </div>
                <div class="do-tile-body">
                  <strong>${esc(t.name)}</strong>
                  <span class="do-tile-status">
                    <i class="do-dot${t.online ? (t.on ? " is-on" : " is-idle") : " is-off"}"></i>
                    <span>${esc(isBusy ? "执行中…" : t.stateText)}</span>
                  </span>
                </div>
              </article>
            `;
          }).join("")}
        </div>
      </section>
    `;

    overviewRoot.querySelectorAll("[data-do-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.doTab));
    });
    overviewRoot.querySelectorAll("[data-do-room]").forEach((btn) => {
      btn.addEventListener("click", () => { activeRoom = btn.dataset.doRoom; render(); });
    });
    overviewRoot.querySelectorAll("[data-do-scene]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sc = scenes.find((x) => x.id === btn.dataset.doScene);
        if (sc) executeScene(sc);
      });
    });
    overviewRoot.querySelectorAll("[data-do-toggle]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const t = tiles.find((x) => x.key === btn.dataset.doToggle);
        if (t) quickToggle(t);
      });
    });
    overviewRoot.querySelectorAll("[data-do-open]").forEach((card) => {
      const open = () => {
        const t = tiles.find((x) => x.key === card.dataset.doOpen);
        if (t) switchTab(t.targetTab, t.focusSel);
      };
      card.addEventListener("click", open);
      card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    });
  }

  async function safeGet(url) {
    try { return await api(url, { headers: headers() }); } catch { return null; }
  }

  function syncWaterHeater(updated) {
    if (!updated || typeof updated !== "object") return;
    whSeq += 1;
    state.waterHeater = updated;
    render();
  }

  async function load(force = false) {
    render();
    const whLoadSeq = whSeq;
    const [scenesData, whData, hoodData, ovenData, tvData, overviewData] = await Promise.all([
      safeGet("/api/scenes"),
      safeGet(force ? "/api/water-heater?refresh=1" : "/api/water-heater"),
      safeGet("/api/hood"),
      safeGet("/api/oven"),
      safeGet("/api/tv"),
      safeGet("/api/overview"),
    ]);
    loading = false;
    if (Array.isArray(scenesData)) scenes = scenesData;
    if (whData && whLoadSeq === whSeq) {
      state.waterHeater = whData;
      if (typeof onWaterHeaterUpdate === "function") onWaterHeaterUpdate(whData);
    }
    if (hoodData) extra.hood = hoodData;
    if (ovenData) extra.oven = ovenData;
    if (tvData) extra.tv = tvData;
    if (overviewData) overview = overviewData;
    render();
  }

  // Wire sidebar nav buttons and smart plug schedule shortcut
  document.querySelectorAll(".desk-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetTab = btn.dataset.deskTab;
      switchTab(targetTab);
      if (targetTab === "overview") load();
    });
  });
  document.querySelector("#desktopPlugSchedule")?.addEventListener("click", () => {
    switchTab("climate", ".desktop-schedules");
  });
  switchTab(activeTab);

  return { load, render, switchTab, syncWaterHeater };
}
