// Unified AppBar & Context-Aware History Navigation System (H5 Mobile)
// Manages:
//  - Unified top AppBar across all 17 views (back chevron, title, status pill, actions)
//  - Real navigation stack + browser History API (iOS swipe-back / Android back / browser back)
//  - Context-aware back visibility: hidden on root bottom-tab entry, visible when pushed
//    from Home/device cards/shortcuts or entered directly via URL
//  - Modal & Bottom Sheet priority dismissal before page back
//  - Per-view scroll position restoration & duplicate/loop navigation prevention
//  - 100% Node VM sandbox-safe (guards window/history/document cleanly)

function createAppNavigation({ onViewActivate }) {
  const win = typeof window !== "undefined" ? window : globalThis;
  const doc = typeof document !== "undefined" ? document : null;

  const ROOT_TABS = new Set(["home", "tv", "scenes", "schedule"]);

  const VIEW_META = {
    home: { title: "我的家", isRoot: true, showStatus: false },
    control: { title: "空调控制", isRoot: false, showStatus: true },
    scenes: { title: "智能场景", isRoot: true, showStatus: false },
    schedule: { title: "定时任务", isRoot: true, showStatus: false },
    tv: { title: "索尼电视", isRoot: true, showStatus: false },
    aupu: { title: "奥普浴霸", isRoot: false, showStatus: false },
    opple: { title: "欧普照明", isRoot: false, showStatus: false },
    plug: { title: "米家智能插座", isRoot: false, showStatus: false },
    purifier: { title: "史密斯净水机", isRoot: false, showStatus: false },
    "water-heater": { title: "燃气热水器", isRoot: false, showStatus: false },
    energy: { title: "家庭用电", isRoot: false, showStatus: false },
    hood: { title: "史密斯油烟机", isRoot: false, showStatus: false },
    oven: { title: "史密斯蒸烤箱", isRoot: false, showStatus: false },
    hotata: { title: "好太太晾衣机", isRoot: false, showStatus: false },
    dreame: { title: "追觅扫地机", isRoot: false, showStatus: false },
    ezviz: { title: "萤石摄像头", isRoot: false, showStatus: false },
    lock: { title: "入户门智能门锁", isRoot: false, showStatus: false },
    "xiaomi-scale": { title: "小米电子秤", isRoot: false, showStatus: false },
    "smart-device": { title: "天猫精灵", isRoot: false, showStatus: false },
  };

  function isValidView(view) {
    return Boolean(view && Object.prototype.hasOwnProperty.call(VIEW_META, view));
  }

  function readInitialViewFromUrl() {
    try {
      const loc = win.location;
      if (!loc) return "home";
      const params = new URLSearchParams(loc.search || "");
      const qView = params.get("view");
      if (isValidView(qView)) return qView;
      const hash = String(loc.hash || "").replace(/^#\/?/, "").trim();
      if (isValidView(hash)) return hash;
    } catch {
      // ignore invalid URL in test sandboxes
    }
    return "home";
  }

  function hasHistoryApi() {
    try {
      return Boolean(
        win.history &&
        typeof win.history.pushState === "function" &&
        typeof win.history.replaceState === "function"
      );
    } catch {
      return false;
    }
  }

  function getScrollTop() {
    if (!doc) return 0;
    const scroller = doc.scrollingElement || doc.documentElement || doc.body;
    const winY = typeof win.scrollY === "number" ? win.scrollY : 0;
    const elY = scroller && typeof scroller.scrollTop === "number" ? scroller.scrollTop : 0;
    return Math.max(winY, elY, 0);
  }

  function restoreScrollTop(y) {
    if (!doc) return;
    const targetY = Math.max(0, Number(y) || 0);
    const apply = () => {
      try {
        if (typeof win.scrollTo === "function") win.scrollTo(0, targetY);
        if (doc.scrollingElement) doc.scrollingElement.scrollTop = targetY;
      } catch {
        // ignore in minimal DOM sandboxes
      }
    };
    if (typeof win.requestAnimationFrame === "function") {
      win.requestAnimationFrame(() => win.requestAnimationFrame(apply));
    } else {
      apply();
    }
  }

  function closeTopOverlay() {
    // 0. Pop topmost registered module sub-layer (confirm -> sheet -> lightbox/fullscreen -> subpage)
    if (win && win.SmartHomeUI && win.SmartHomeUI.backStack && win.SmartHomeUI.backStack.popTop()) {
      return true;
    }
    if (!doc || typeof doc.querySelectorAll !== "function") return false;

    // 1. Close topmost open native <dialog>
    const openDialogs = Array.from(doc.querySelectorAll("dialog[open]"));
    if (openDialogs.length > 0) {
      const topDialog = openDialogs[openDialogs.length - 1];
      if (typeof topDialog.close === "function") {
        topDialog.close();
        return true;
      }
    }

    // 2. Close active Smart Scenes bottom sheet if open
    const sheetCloseBtn = doc.querySelector(".sa-v2-sheet-backdrop [data-sa-sheet-close]");
    if (sheetCloseBtn && typeof sheetCloseBtn.click === "function") {
      sheetCloseBtn.click();
      return true;
    }

    // 3. Close Energy auth modal if open
    const energyCloseBtn = doc.querySelector(".en-modal-backdrop [data-en-act='close-auth']");
    if (energyCloseBtn && typeof energyCloseBtn.click === "function") {
      energyCloseBtn.click();
      return true;
    }

    return false;
  }

  const initialView = readInitialViewFromUrl();
  const stack = [
    {
      view: initialView,
      targetId: null,
      scrollTop: 0,
      source: initialView === "home" ? "tab" : "direct",
    },
  ];
  let historyDepth = 0;
  let handlingPopstate = false;

  function currentEntry() {
    return stack[stack.length - 1];
  }

  function canGoBack() {
    const cur = currentEntry();
    if (!cur) return false;
    if (stack.length > 1) return true;
    // Direct URL entry to a non-home subpage still gets a fallback Back -> Home
    return cur.view !== "home" && (!ROOT_TABS.has(cur.view) || cur.source === "direct");
  }

  function previousLabel() {
    if (stack.length > 1) {
      const prev = stack[stack.length - 2];
      return VIEW_META[prev.view]?.title || "上一页";
    }
    return "首页";
  }

  function syncHistoryState(mode, entry, index) {
    if (!hasHistoryApi()) return;
    try {
      const loc = win.location;
      const basePath = (loc && loc.pathname) ? loc.pathname : "/h5";
      const search = (loc && loc.search) ? loc.search : "";
      const hash = entry.view === "home" ? "" : `#${entry.view}`;
      const url = `${basePath}${search}${hash}`;
      const stateObj = {
        appNav: true,
        index,
        view: entry.view,
        targetId: entry.targetId || null,
      };
      if (mode === "push") {
        win.history.pushState(stateObj, "", url);
        historyDepth += 1;
      } else {
        win.history.replaceState(stateObj, "", url);
      }
    } catch {
      // ignore security/sandbox history restrictions
    }
  }

  // Unified AppBar renderer: single source of truth for header chrome & bottom nav highlight
  function renderAppBar() {
    if (!doc || !doc.body) return;
    const cur = currentEntry();
    const view = cur ? cur.view : "home";
    const meta = VIEW_META[view] || { title: "", isRoot: false, showStatus: false };
    const showBack = canGoBack();
    const isSubpage = !meta.isRoot;

    doc.body.dataset.view = view;
    doc.body.dataset.subpage = isSubpage ? "true" : "false";
    doc.body.dataset.canBack = showBack ? "true" : "false";
    doc.body.dataset.hasStatus = meta.showStatus ? "true" : "false";

    const backBtn = doc.querySelector("#subpageBackBtn");
    if (backBtn) {
      backBtn.hidden = !showBack;
      if (typeof backBtn.setAttribute === "function") backBtn.setAttribute("aria-label", `返回${previousLabel()}`);
    }

    const subTitle = doc.querySelector("#subpageTitle");
    if (subTitle) {
      subTitle.textContent = isSubpage ? meta.title : "";
    }

    const todayEl = doc.querySelector("#today");
    if (todayEl && meta.isRoot && view !== "home") {
      todayEl.textContent = meta.title;
    }

    // Bottom nav highlights current root tab, or the root tab at the base of the stack.
    // Standalone profile/utility views (e.g. energy) do not belong to any bottom tab.
    const navKey = view === "energy"
      ? ""
      : (ROOT_TABS.has(view) ? view : (stack[0] && ROOT_TABS.has(stack[0].view) ? stack[0].view : "home"));
    if (typeof doc.querySelectorAll === "function") {
      doc.querySelectorAll(".view-nav button").forEach((item) => {
        item.classList.toggle("active", item.dataset.view === navKey);
      });
    }
  }

  async function navigate(view, options = {}) {
    const targetView = isValidView(view) ? view : "home";
    const targetId = options.targetId ?? null;
    const source = options.source || "push";
    const replace = Boolean(options.replace);

    const cur = currentEntry();

    // Prevent duplicate consecutive navigation to the exact same view/target
    if (cur && cur.view === targetView && cur.targetId === targetId) {
      if (source === "tab" && stack.length > 1) {
        // Clicking the active root tab collapses back to root tab cleanly
        stack.splice(0, stack.length, { view: targetView, targetId: null, scrollTop: 0, source: "tab" });
        syncHistoryState("replace", stack[0], 0);
        renderAppBar();
        return;
      }
      renderAppBar();
      return;
    }

    // Save current page scroll position before leaving
    if (cur) {
      cur.scrollTop = getScrollTop();
    }

    if (source === "tab" && ROOT_TABS.has(targetView)) {
      // Bottom tab switch: reset stack to this root tab (no meaningless back arrow)
      stack.splice(0, stack.length, {
        view: targetView,
        targetId: null,
        scrollTop: 0,
        source: "tab",
      });
      syncHistoryState("replace", stack[0], 0);
    } else if (replace) {
      const next = { view: targetView, targetId, scrollTop: 0, source };
      stack[stack.length - 1] = next;
      syncHistoryState("replace", next, stack.length - 1);
    } else {
      // Anti-loop: if targetView is immediately below current top and same targetId, pop instead
      if (stack.length >= 2) {
        const prev = stack[stack.length - 2];
        if (prev.view === targetView && prev.targetId === targetId) {
          return goBack();
        }
      }
      const next = { view: targetView, targetId, scrollTop: 0, source };
      stack.push(next);
      syncHistoryState("push", next, stack.length - 1);
    }

    renderAppBar();
    restoreScrollTop(0);
    if (typeof onViewActivate === "function") {
      await onViewActivate(targetView, { targetId, isBack: false, source });
    }
  }

  async function applyPopTo(targetIndex) {
    const clamped = Math.max(0, Math.min(targetIndex, stack.length - 1));
    if (clamped < stack.length - 1) {
      stack.splice(clamped + 1);
    }
    const target = currentEntry();
    if (!target) return;
    renderAppBar();
    if (typeof onViewActivate === "function") {
      await onViewActivate(target.view, {
        targetId: target.targetId,
        isBack: true,
        source: "back",
      });
    }
    restoreScrollTop(target.scrollTop || 0);
  }

  async function goBack() {
    // 1. Always dismiss open dialog or bottom sheet first
    if (closeTopOverlay()) {
      return true;
    }

    // 2. Pop in-app navigation stack
    if (stack.length > 1) {
      if (hasHistoryApi() && historyDepth > 0 && !handlingPopstate) {
        historyDepth = Math.max(0, historyDepth - 1);
        win.history.back();
        return true;
      }
      await applyPopTo(stack.length - 2);
      return true;
    }

    // 3. Direct URL fallback -> Home
    const cur = currentEntry();
    if (cur && cur.view !== "home") {
      stack.splice(0, stack.length, { view: "home", targetId: null, scrollTop: 0, source: "tab" });
      syncHistoryState("replace", stack[0], 0);
      renderAppBar();
      restoreScrollTop(0);
      if (typeof onViewActivate === "function") {
        await onViewActivate("home", { targetId: null, isBack: true, source: "fallback" });
      }
      return true;
    }

    return false;
  }

  // Listen to browser / iOS swipe-back / Android back button
  if (typeof win.addEventListener === "function") {
    win.addEventListener("popstate", (event) => {
      // If a modal or bottom sheet is open, close it and stay on current page
      if (closeTopOverlay()) {
        const cur = currentEntry();
        if (cur) syncHistoryState("push", cur, stack.length - 1);
        return;
      }

      handlingPopstate = true;
      historyDepth = Math.max(0, historyDepth - 1);
      const st = event.state;
      let targetIdx = stack.length - 2;
      if (st && st.appNav && typeof st.index === "number" && st.index >= 0 && st.index < stack.length) {
        targetIdx = st.index;
      }

      if (targetIdx >= 0 && targetIdx < stack.length - 1) {
        Promise.resolve(applyPopTo(targetIdx)).finally(() => {
          handlingPopstate = false;
        });
      } else {
        // Direct URL entry popped or unknown state: fall back safely to home
        handlingPopstate = false;
        const cur = currentEntry();
        if (cur && cur.view !== "home") {
          stack.splice(0, stack.length, { view: "home", targetId: null, scrollTop: 0, source: "tab" });
          renderAppBar();
          if (typeof onViewActivate === "function") {
            onViewActivate("home", { targetId: null, isBack: true, source: "fallback" });
          }
        }
      }
    });
  }

  // Also sync if user edits #hash directly in the browser address bar
  if (typeof win.addEventListener === "function") {
    win.addEventListener("hashchange", () => {
      if (handlingPopstate) return;
      const hashView = readInitialViewFromUrl();
      const cur = currentEntry();
      if (hashView && cur && cur.view !== hashView) {
        navigate(hashView, { source: "direct" });
      }
    });
  }

  // Seed initial History entry
  syncHistoryState("replace", stack[0], 0);
  renderAppBar();

  return {
    VIEW_META,
    ROOT_TABS,
    getInitialView: () => initialView,
    getStack: () => stack.map((e) => ({ ...e })),
    canGoBack,
    navigate,
    goBack,
    renderAppBar,
    closeTopOverlay,
  };
}
