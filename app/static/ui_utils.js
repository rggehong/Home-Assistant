/* ==========================================================================
   SmartHome Platform — Shared Frontend UI Utilities (Phase P5)
   Provides XSS-safe escaping, structured API error formatting, status badge
   tone helpers, and lightweight debounce shared across H5 & Desktop views.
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

  global.SmartHomeUI = {
    escHtml: escHtml,
    escAttr: escAttr,
    formatError: formatError,
    statusTone: statusTone,
    debounce: debounce,
  };
})(typeof window !== "undefined" ? window : globalThis);
