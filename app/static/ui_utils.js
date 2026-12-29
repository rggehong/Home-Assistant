/* ==========================================================================
   SmartHome Platform — Shared Frontend UI Utilities (Phase P5 + T-07.3)
   Provides XSS-safe escaping, structured API error formatting, status badge
   tone helpers, debounce, unified BackStack layer manager, and reusable
   level-2 subpage header component shared across H5 & Desktop views.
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

  global.SmartHomeUI = {
    escHtml: escHtml,
    escAttr: escAttr,
    formatError: formatError,
    statusTone: statusTone,
    debounce: debounce,
    backStack: backStack,
    createSubpageBar: createSubpageBar,
  };
})(typeof window !== "undefined" ? window : globalThis);
