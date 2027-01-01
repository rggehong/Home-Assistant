/* ==========================================================================
   SmartHome Platform — Shared Frontend UI Utilities (Phase P5 + T-07.3 + P2)
   Provides XSS-safe escaping, structured API error formatting, status badge
   tone helpers, debounce, unified BackStack layer manager, linear SVG device
   icon library, reusable level-2 subpage header, and portal-mounted Global
   Bottom Sheet component shared across H5 & Desktop views.
   ========================================================================== */
(function (global) {
  "use strict";

  function escHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escAttr(value) {
    return escHtml(value).replace(/`/g, "&#96;");
  }

  function formatError(err, fallback) {
    var fb = fallback || "操作失败，请稍后重试";
    if (!err) return fb;
    if (typeof err === "string") return err.trim() || fb;
    if (err instanceof Error && err.message) return String(err.message);
    if (typeof err === "object") {
      if (typeof err.detail === "string" && err.detail.trim()) return err.detail;
      if (Array.isArray(err.detail) && err.detail.length) {
        var first = err.detail[0];
        if (first && typeof first.msg === "string") return first.msg;
      }
      if (typeof err.error === "string" && err.error.trim()) return err.error;
      if (typeof err.message === "string" && err.message.trim()) return err.message;
    }
    return fb;
  }

  function statusTone(state) {
    var s = String(state || "").toLowerCase();
    if (s === "ok" || s === "online" || s === "active" || s === "executed" || s === "confirmed") {
      return "success";
    }
    if (s === "pending" || s === "running" || s === "warning" || s === "unconfirmed") {
      return "warning";
    }
    if (s === "failed" || s === "error" || s === "fault" || s === "timeout") {
      return "danger";
    }
    return "neutral";
  }

  function debounce(fn, waitMs) {
    var timer = null;
    var delay = Math.max(0, Number(waitMs) || 0);
    return function () {
      var ctx = this;
      var args = arguments;
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () {
        timer = null;
        fn.apply(ctx, args);
      }, delay);
    };
  }

  // Unified 1.75px linear SVG icon set (viewBox="0 0 24 24", stroke="currentColor")
  var DEVICE_ICONS = {
    ac: '<rect x="3" y="5" width="18" height="8" rx="2.5"/><path d="M6.5 9.5h11"/><path d="M7.5 16c0 1.5-.8 2.5-1.5 3"/><path d="M12 16v3.2"/><path d="M16.5 16c0 1.5.8 2.5 1.5 3"/>',
    tv: '<rect x="3" y="5" width="18" height="12" rx="2.2"/><path d="M8.5 20h7"/><path d="M12 17v3"/>',
    bath: '<path d="M4 12h16"/><path d="M6 12v4a4 4 0 0 0 4 4h4a4 4 0 0 0 4-4v-4"/><path d="M8 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M12 7c0-1.4 1.2-2.2 1.2-3.5"/><path d="M16 7c0-1.4 1.2-2.2 1.2-3.5"/>',
    light: '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-3.8 10.6c.7.6 1.2 1.4 1.3 2.4h5c.1-1 .6-1.8 1.3-2.4A6 6 0 0 0 12 3Z"/>',
    plug: '<path d="M9 3v4"/><path d="M15 3v4"/><path d="M6 7h12v4a6 6 0 0 1-12 0V7Z"/><path d="M12 17v4"/>',
    purifier: '<path d="M12 3.2C9 7.4 6.5 10.7 6.5 14a5.5 5.5 0 0 0 11 0c0-3.3-2.5-6.6-5.5-10.8Z"/><path d="M9.5 14.5a2.5 2.5 0 0 0 2.5 2.2"/>',
    heater: '<path d="M12 3.5c2.2 2.4 4.5 5.1 4.5 8.5a4.5 4.5 0 1 1-9 0c0-1.8.8-3.4 2-5 .3 1.4 1.1 2.2 2 2.4-.3-2.2.1-4.1.5-5.9Z"/>',
    hood: '<path d="M9 4h6v4l5 4.5V15H4v-2.5L9 8V4Z"/><path d="M8 18.5h8"/><path d="M9.5 15v3.5"/><path d="M14.5 15v3.5"/>',
    oven: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 9h17"/><rect x="7" y="11.5" width="10" height="5" rx="1"/><circle cx="7.5" cy="6.8" r=".7"/><circle cx="11.5" cy="6.8" r=".7"/>',
    vacuum: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.5"/><path d="M12 4v2.5"/>',
    rack: '<path d="M4 7h16"/><path d="M12 4v3"/><path d="M7 7v4"/><path d="M17 7v4"/><path d="M5.5 14.5h13a1.5 1.5 0 0 1 0 3h-13a1.5 1.5 0 0 1 0-3Z"/>',
    camera: '<rect x="3" y="7" width="13" height="10" rx="2.2"/><path d="M16 10.5l5-2.5v8l-5-2.5"/>',
    scale: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M8.5 9.5a4.5 4.5 0 0 1 7 0"/><path d="M12 10.5l1.5-2"/>',
    speaker: '<rect x="6" y="3.5" width="12" height="17" rx="3"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="7.5" r="1"/>',
    energy: '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/><circle cx="12" cy="16" r="1"/>',
    lock_open: '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V7.5a4 4 0 0 1 7.6-1.7"/><circle cx="12" cy="16" r="1"/>',
    alert: '<path d="M6.5 15.5h11l-1.3-2.2V10a4.2 4.2 0 1 0-8.4 0v3.3l-1.3 2.2Z"/><path d="M10 18.5a2 2 0 0 0 4 0"/>',
    default: '<path d="M3 10.5L12 3l9 7.5"/><path d="M5.5 9.5V19a1.5 1.5 0 0 0 1.5 1.5h10A1.5 1.5 0 0 0 18.5 19V9.5"/>',
  };

  var DEVICE_ICON_ALIASES = {
    control: "ac",
    gree: "ac",
    aupu: "bath",
    opple: "light",
    "water-heater": "heater",
    water_heater: "heater",
    dreame: "vacuum",
    hotata: "rack",
    ezviz: "camera",
    "xiaomi-scale": "scale",
    xiaomi_scale: "scale",
    "smart-device": "speaker",
    smart_device: "speaker",
    lock: "lock",
    smart_lock: "lock",
    "smart-lock": "lock",
    "lock-open": "lock_open",
    bell: "alert",
    home: "default",
  };

  function getDeviceIcon(kind, size) {
    var raw = String(kind || "default").toLowerCase().trim();
    var key = Object.prototype.hasOwnProperty.call(DEVICE_ICONS, raw)
      ? raw
      : (DEVICE_ICON_ALIASES[raw] || "default");
    var s = Math.max(10, Number(size) || 20);
    var inner = DEVICE_ICONS[key] || DEVICE_ICONS.default;
    return (
      '<svg class="ln-icon" width="' + s + '" height="' + s +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"' +
      ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      inner + "</svg>"
    );
  }

  // Unified LIFO BackStack for modal/fullscreen/lightbox/subpage layered back navigation
  var _layers = [];
  var backStack = {
    push: function (id, onBack) {
      if (!id || typeof onBack !== "function") return;
      _layers = _layers.filter(function (item) { return item.id !== id; });
      _layers.push({ id: id, onBack: onBack });
    },
    remove: function (id) {
      _layers = _layers.filter(function (item) { return item.id !== id; });
    },
    removePrefix: function (prefix) {
      _layers = _layers.filter(function (item) { return item.id.indexOf(prefix) !== 0; });
    },
    has: function (id) {
      return _layers.some(function (item) { return item.id === id; });
    },
    size: function () {
      return _layers.length;
    },
    popTop: function () {
      if (!_layers.length) return false;
      var top = _layers.pop();
      try {
        top.onBack();
      } catch (_) {}
      return true;
    },
  };

  // Unified reusable level-2+ subpage header (>= 44x44px linear left arrow)
  function createSubpageBar(opts) {
    var o = opts || {};
    var bar = document.createElement("div");
    bar.className = "sh-subpage-bar";

    var backBtn = document.createElement("button");
    backBtn.type = "button";
    backBtn.className = "sh-subpage-back";
    backBtn.setAttribute("aria-label", o.backLabel || "返回");
    backBtn.innerHTML =
      '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>';
    if (typeof o.onBack === "function") {
      backBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        o.onBack();
      });
    }

    var title = document.createElement("strong");
    title.className = "sh-subpage-title";
    title.textContent = o.title || "";

    var right = document.createElement("div");
    right.className = "sh-subpage-right";
    if (o.rightEl) right.append(o.rightEl);

    bar.append(backBtn, title, right);
    return bar;
  }

  // ==========================================================================
  // Global Portal Bottom Sheet (#smarthomeSheetPortal directly on document.body)
  // Escapes .app-shell stacking context, covers top & bottom bars, supports
  // swipe-down dismiss, backdrop click, Escape key, body scroll lock & BackStack.
  // ==========================================================================
  var _openSheets = [];
  var _sheetSeq = 0;
  var _escListenerAttached = false;

  function _hasDom() {
    return (
      typeof document !== "undefined" &&
      document &&
      document.body &&
      typeof document.createElement === "function"
    );
  }

  function _ensureSheetPortal() {
    if (!_hasDom()) return null;
    var portal = document.getElementById("smarthomeSheetPortal");
    if (!portal) {
      portal = document.createElement("div");
      portal.id = "smarthomeSheetPortal";
      portal.className = "sh-sheet-portal";
      document.body.appendChild(portal);
    } else if (portal.parentNode !== document.body) {
      document.body.appendChild(portal);
    }
    return portal;
  }

  function _syncBodyScrollLock() {
    if (!_hasDom() || !document.body.classList) return;
    document.body.classList.toggle("sh-sheet-open", _openSheets.length > 0);
  }

  function _onGlobalKeydown(e) {
    if (!e || e.key !== "Escape" || !_openSheets.length) return;
    var top = _openSheets[_openSheets.length - 1];
    if (top && typeof top.close === "function") {
      e.preventDefault();
      top.close("esc");
    }
  }

  function _syncEscListener() {
    if (!_hasDom() || typeof document.addEventListener !== "function") return;
    if (_openSheets.length > 0 && !_escListenerAttached) {
      document.addEventListener("keydown", _onGlobalKeydown);
      _escListenerAttached = true;
    } else if (_openSheets.length === 0 && _escListenerAttached) {
      document.removeEventListener("keydown", _onGlobalKeydown);
      _escListenerAttached = false;
    }
  }

  function _prefersReducedMotion() {
    try {
      return Boolean(
        typeof global.matchMedia === "function" &&
        global.matchMedia("(prefers-reduced-motion: reduce)").matches
      );
    } catch (_) {
      return false;
    }
  }

  function _applySlotContent(el, value) {
    if (!el) return;
    el.innerHTML = "";
    if (value == null || value === false || value === "") return;
    if (typeof value === "string") {
      el.innerHTML = value;
      return;
    }
    if (Array.isArray(value)) {
      value.forEach(function (item) {
        if (item && typeof item === "object" && item.nodeType) {
          el.appendChild(item);
        } else if (item != null) {
          el.appendChild(document.createTextNode(String(item)));
        }
      });
      return;
    }
    if (typeof value === "object" && value.nodeType) {
      el.appendChild(value);
      return;
    }
    el.textContent = String(value);
  }

  function _bindSwipeToClose(sheetEl, backdropEl, dragZoneEl, headEl, bodyEl, onDismiss) {
    var dragging = false;
    var startY = 0;
    var startTime = 0;
    var currentDy = 0;
    var activePointerId = null;

    function canStartFromTarget(target) {
      if (!target || typeof target.closest !== "function") return false;
      if (target.closest("button, a, input, select, textarea, label")) return false;
      if (dragZoneEl && dragZoneEl.contains(target)) return true;
      if (headEl && headEl.contains(target)) return true;
      if (bodyEl && bodyEl.contains(target)) {
        return (bodyEl.scrollTop || 0) <= 0;
      }
      return false;
    }

    function beginDrag(y) {
      dragging = true;
      startY = y;
      startTime = Date.now();
      currentDy = 0;
      sheetEl.classList.add("is-dragging");
    }

    function moveDrag(y, preventDefaultFn) {
      if (!dragging) return;
      var dy = y - startY;
      if (dy <= 0) {
        currentDy = 0;
        sheetEl.style.transform = "";
        backdropEl.style.backgroundColor = "";
        return;
      }
      if (typeof preventDefaultFn === "function") preventDefaultFn();
      currentDy = dy;
      sheetEl.style.transform = "translateY(" + Math.round(dy) + "px)";
      var fade = Math.max(0.08, 0.44 * (1 - Math.min(dy / 320, 0.85)));
      backdropEl.style.backgroundColor = "rgba(15, 23, 42, " + fade.toFixed(3) + ")";
    }

    function endDrag() {
      if (!dragging) return;
      dragging = false;
      activePointerId = null;
      sheetEl.classList.remove("is-dragging");
      var elapsed = Math.max(1, Date.now() - startTime);
      var velocity = currentDy / elapsed;
      if (currentDy > 96 || (currentDy > 36 && velocity > 0.45)) {
        sheetEl.style.transform = "";
        backdropEl.style.backgroundColor = "";
        onDismiss("swipe");
      } else {
        sheetEl.style.transform = "";
        backdropEl.style.backgroundColor = "";
      }
      currentDy = 0;
    }

    // Touch events (reliable on iOS Safari & Android Chrome)
    sheetEl.addEventListener("touchstart", function (e) {
      if (!e.touches || e.touches.length !== 1) return;
      if (!canStartFromTarget(e.target)) return;
      beginDrag(e.touches[0].clientY);
    }, { passive: true });

    sheetEl.addEventListener("touchmove", function (e) {
      if (!dragging || !e.touches || e.touches.length !== 1) return;
      var dy = e.touches[0].clientY - startY;
      if (dy < 0 && bodyEl && bodyEl.contains(e.target)) {
        // User scrolled upward inside body: cancel sheet drag and let body scroll
        dragging = false;
        sheetEl.classList.remove("is-dragging");
        sheetEl.style.transform = "";
        backdropEl.style.backgroundColor = "";
        return;
      }
      moveDrag(e.touches[0].clientY, function () {
        if (e.cancelable) e.preventDefault();
      });
    }, { passive: false });

    sheetEl.addEventListener("touchend", endDrag, { passive: true });
    sheetEl.addEventListener("touchcancel", endDrag, { passive: true });

    // Mouse drag on drag handle zone for desktop/emulator ergonomics
    if (dragZoneEl && typeof dragZoneEl.addEventListener === "function") {
      dragZoneEl.addEventListener("pointerdown", function (e) {
        if (e.pointerType !== "mouse" || e.button !== 0) return;
        activePointerId = e.pointerId;
        if (typeof dragZoneEl.setPointerCapture === "function") {
          try { dragZoneEl.setPointerCapture(e.pointerId); } catch (_) {}
        }
        beginDrag(e.clientY);
      });
      dragZoneEl.addEventListener("pointermove", function (e) {
        if (!dragging || e.pointerId !== activePointerId) return;
        moveDrag(e.clientY);
      });
      dragZoneEl.addEventListener("pointerup", function (e) {
        if (e.pointerId !== activePointerId) return;
        endDrag();
      });
      dragZoneEl.addEventListener("pointercancel", function (e) {
        if (e.pointerId !== activePointerId) return;
        endDrag();
      });
    }
  }

  function openBottomSheet(opts) {
    var o = opts || {};
    var id = o.id ? String(o.id) : ("sheet-" + (++_sheetSeq));

    // Node VM / headless sandbox guard
    if (!_hasDom()) {
      return {
        id: id,
        el: null,
        backdropEl: null,
        bodyEl: null,
        setContent: function () {},
        setSubtitle: function () {},
        setHeaderAction: function () {},
        setFooter: function () {},
        close: function () {},
      };
    }

    // Replace existing sheet with same id cleanly
    for (var i = _openSheets.length - 1; i >= 0; i--) {
      if (_openSheets[i].id === id) {
        _openSheets[i].close("replace", { immediate: true, silent: true });
      }
    }

    var portal = _ensureSheetPortal();
    var closeOnBackdrop = o.closeOnBackdrop !== false;
    var swipeToClose = o.swipeToClose !== false;
    var titleId = "shSheetTitle-" + id.replace(/[^a-zA-Z0-9_-]/g, "_");

    var backdropEl = document.createElement("div");
    backdropEl.className = "sh-sheet-backdrop";
    backdropEl.setAttribute("data-sheet-id", id);
    backdropEl.setAttribute("role", "presentation");
    if (_openSheets.length > 0) {
      backdropEl.style.zIndex = String(1100 + _openSheets.length * 2);
    }

    var sheetEl = document.createElement("div");
    sheetEl.className = "sh-sheet" + (o.className ? (" " + String(o.className).trim()) : "");
    sheetEl.setAttribute("role", "dialog");
    sheetEl.setAttribute("aria-modal", "true");
    if (o.ariaLabel) {
      sheetEl.setAttribute("aria-label", String(o.ariaLabel));
    } else {
      sheetEl.setAttribute("aria-labelledby", titleId);
    }

    var dragZoneEl = document.createElement("div");
    dragZoneEl.className = "sh-sheet-drag-zone";
    dragZoneEl.setAttribute("aria-hidden", "true");
    var handleBar = document.createElement("span");
    handleBar.className = "sh-sheet-handle";
    dragZoneEl.appendChild(handleBar);

    var headEl = document.createElement("header");
    headEl.className = "sh-sheet-head";

    var headTextEl = document.createElement("div");
    headTextEl.className = "sh-sheet-head-text";

    var titleEl = document.createElement("h3");
    titleEl.className = "sh-sheet-title";
    titleEl.id = titleId;
    titleEl.textContent = o.title != null ? String(o.title) : "";

    var subtitleEl = document.createElement("p");
    subtitleEl.className = "sh-sheet-subtitle";
    if (o.subtitle) {
      subtitleEl.textContent = String(o.subtitle);
    } else {
      subtitleEl.hidden = true;
    }

    headTextEl.appendChild(titleEl);
    headTextEl.appendChild(subtitleEl);

    var headActionsEl = document.createElement("div");
    headActionsEl.className = "sh-sheet-head-actions";

    var headerActionSlot = document.createElement("div");
    headerActionSlot.className = "sh-sheet-header-action";
    if (o.headerAction) {
      _applySlotContent(headerActionSlot, o.headerAction);
    } else {
      headerActionSlot.hidden = true;
    }

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "sh-sheet-close";
    closeBtn.setAttribute("aria-label", "关闭");
    closeBtn.innerHTML =
      '<svg class="ln-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>';

    headActionsEl.appendChild(headerActionSlot);
    headActionsEl.appendChild(closeBtn);
    headEl.appendChild(headTextEl);
    headEl.appendChild(headActionsEl);

    var bodyEl = document.createElement("div");
    bodyEl.className = "sh-sheet-body";
    _applySlotContent(bodyEl, o.content);

    var footerEl = document.createElement("footer");
    footerEl.className = "sh-sheet-footer";
    if (o.footer) {
      _applySlotContent(footerEl, o.footer);
      sheetEl.classList.add("has-footer");
    } else {
      footerEl.hidden = true;
    }

    sheetEl.appendChild(dragZoneEl);
    sheetEl.appendChild(headEl);
    sheetEl.appendChild(bodyEl);
    sheetEl.appendChild(footerEl);
    backdropEl.appendChild(sheetEl);

    var closed = false;
    var backKey = "sheet:" + id;

    function close(reason, closeOpts) {
      if (closed) return;
      closed = true;
      var co = closeOpts || {};
      var finalReason = reason || "api";

      _openSheets = _openSheets.filter(function (entry) { return entry.id !== id; });
      backStack.remove(backKey);
      _syncBodyScrollLock();
      _syncEscListener();

      backdropEl.classList.remove("is-open");

      var removeNode = function () {
        if (backdropEl.parentNode) {
          backdropEl.parentNode.removeChild(backdropEl);
        }
      };

      if (co.immediate || _prefersReducedMotion()) {
        removeNode();
      } else {
        setTimeout(removeNode, 220);
      }

      if (!co.silent && typeof o.onClose === "function") {
        try {
          o.onClose(finalReason);
        } catch (_) {}
      }
    }

    // Event bindings (zero inline handlers — CSP strict)
    backdropEl.addEventListener("click", function (e) {
      if (closeOnBackdrop && e.target === backdropEl) {
        close("backdrop");
        return;
      }
      if (e.target && typeof e.target.closest === "function" && e.target.closest(".sh-sheet-close")) {
        e.stopPropagation();
        close("close-btn");
      }
    });

    if (swipeToClose) {
      _bindSwipeToClose(sheetEl, backdropEl, dragZoneEl, headEl, bodyEl, close);
    }

    var handle = {
      id: id,
      el: sheetEl,
      backdropEl: backdropEl,
      bodyEl: bodyEl,
      setContent: function (nextContent) {
        _applySlotContent(bodyEl, nextContent);
      },
      setSubtitle: function (nextSubtitle) {
        if (nextSubtitle) {
          subtitleEl.textContent = String(nextSubtitle);
          subtitleEl.hidden = false;
        } else {
          subtitleEl.textContent = "";
          subtitleEl.hidden = true;
        }
      },
      setHeaderAction: function (nextAction) {
        if (nextAction) {
          _applySlotContent(headerActionSlot, nextAction);
          headerActionSlot.hidden = false;
        } else {
          headerActionSlot.innerHTML = "";
          headerActionSlot.hidden = true;
        }
      },
      setFooter: function (nextFooter) {
        if (nextFooter) {
          _applySlotContent(footerEl, nextFooter);
          footerEl.hidden = false;
          sheetEl.classList.add("has-footer");
        } else {
          footerEl.innerHTML = "";
          footerEl.hidden = true;
          sheetEl.classList.remove("has-footer");
        }
      },
      close: close,
    };

    portal.appendChild(backdropEl);
    _openSheets.push({ id: id, backdropEl: backdropEl, el: sheetEl, close: close });
    backStack.push(backKey, function () { close("back"); });
    _syncBodyScrollLock();
    _syncEscListener();

    if (typeof global.requestAnimationFrame === "function") {
      global.requestAnimationFrame(function () {
        if (!closed) backdropEl.classList.add("is-open");
      });
    } else {
      backdropEl.classList.add("is-open");
    }

    if (typeof o.onMount === "function") {
      try {
        o.onMount(sheetEl, handle);
      } catch (_) {}
    }

    return handle;
  }

  function closeBottomSheet(id) {
    if (!_openSheets.length) return false;
    if (!id) {
      var top = _openSheets[_openSheets.length - 1];
      top.close("api");
      return true;
    }
    var targetId = String(id);
    for (var i = _openSheets.length - 1; i >= 0; i--) {
      if (_openSheets[i].id === targetId) {
        _openSheets[i].close("api");
        return true;
      }
    }
    return false;
  }

  function closeAllBottomSheets() {
    var list = _openSheets.slice();
    for (var i = list.length - 1; i >= 0; i--) {
      list[i].close("api");
    }
  }

  global.SmartHomeUI = {
    escHtml: escHtml,
    esc: escHtml,
    escAttr: escAttr,
    formatError: formatError,
    statusTone: statusTone,
    debounce: debounce,
    DEVICE_ICONS: DEVICE_ICONS,
    getDeviceIcon: getDeviceIcon,
    backStack: backStack,
    createSubpageBar: createSubpageBar,
    openBottomSheet: openBottomSheet,
    closeBottomSheet: closeBottomSheet,
    closeAllBottomSheets: closeAllBottomSheets,
  };
})(typeof window !== "undefined" ? window : globalThis);
