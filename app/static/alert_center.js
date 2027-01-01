/* ==========================================================================
   SmartHome Platform H5 Unified Message Center (Alert Center Bottom Sheet)
   Mounts via SmartHomeUI.openBottomSheet() directly on document.body.
   Shares persistent server-side read/ack state across H5, Desktop & PC Admin.
   ========================================================================== */
(function (global) {
  "use strict";

  function esc(val) {
    if (global.SmartHomeUI && typeof global.SmartHomeUI.escHtml === "function") {
      return global.SmartHomeUI.escHtml(val);
    }
    return String(val == null ? "" : val).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function iconFor(item) {
    var ui = global.SmartHomeUI;
    var kind = (item && (item.target_view || item.source || item.category)) || "alert";
    if (ui && typeof ui.getDeviceIcon === "function") {
      return ui.getDeviceIcon(kind, 18);
    }
    return "";
  }

  function extractTargetId(item) {
    var id = String((item && item.id) || "");
    if (id.indexOf("ac_long_on:") === 0 || id.indexOf("ac_offline:") === 0) {
      var idx = id.indexOf(":");
      var suffix = idx >= 0 ? id.slice(idx + 1).trim() : "";
      return suffix || null;
    }
    return null;
  }

  function safeThumbUrl(item) {
    if (!item || typeof item !== "object") return "";
    var raw = item.thumb_url || (item.meta && item.meta.thumb_url) || "";
    var url = String(raw || "").trim();
    if (!url) return "";
    if (url.indexOf("/api/") === 0 || url.indexOf("/static/") === 0) {
      return url;
    }
    return "";
  }

  function formatTimestamp(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    var now = new Date();
    var sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    var hh = String(d.getHours()).padStart(2, "0");
    var mm = String(d.getMinutes()).padStart(2, "0");
    if (sameDay) return hh + ":" + mm;
    var mo = String(d.getMonth() + 1).padStart(2, "0");
    var da = String(d.getDate()).padStart(2, "0");
    return mo + "-" + da + " " + hh + ":" + mm;
  }

  function renderStatusPill(item) {
    if (!item) return "";
    if (item.status === "resolved") {
      return '<span class="sh-status-pill is-online">已恢复</span>';
    }
    if (item.acknowledged) {
      return '<span class="sh-status-pill is-online">已知晓</span>';
    }
    if (item.read) {
      return '<span class="sh-status-pill is-standby">已读</span>';
    }
    if (item.severity === "error") {
      return '<span class="sh-status-pill is-error">紧急</span>';
    }
    return '<span class="sh-status-pill is-warning">提醒</span>';
  }

  function createAlertCenter(opts) {
    var o = opts || {};
    var api = o.api;
    var headers = typeof o.headers === "function" ? o.headers : function () { return {}; };
    var showToast = typeof o.showToast === "function" ? o.showToast : function () {};
    var onNavigate = typeof o.onNavigate === "function" ? o.onNavigate : function () {};
    var onUnreadChange = typeof o.onUnreadChange === "function" ? o.onUnreadChange : function () {};

    var activeAlerts = [];
    var resolvedAlerts = [];
    var unreadCount = 0;
    var activeCount = 0;
    var checkedAt = null;
    var activeTab = "active";
    var loading = false;
    var busy = false;
    var sheetHandle = null;
    var fetchSeq = 0;

    function applyBadge(nextUnread, nextActive) {
      var n = Math.max(0, Number(nextUnread) || 0);
      unreadCount = n;
      if (nextActive !== undefined && Number.isFinite(Number(nextActive))) {
        activeCount = Math.max(0, Number(nextActive));
      }
      if (typeof document !== "undefined") {
        var badgeEl = document.querySelector("#alertBellBadge");
        if (badgeEl) {
          badgeEl.hidden = n <= 0;
          badgeEl.textContent = n > 99 ? "99+" : (n > 0 ? String(n) : "");
        }
        var bellBtn = document.querySelector("#alertBellButton");
        if (bellBtn) {
          bellBtn.setAttribute("aria-label", n > 0 ? ("消息中心（" + n + " 条未读）") : "消息中心");
        }
        var scenesDot = document.querySelector("#scenesNavDot");
        if (scenesDot) {
          scenesDot.hidden = true;
        }
      }
      try {
        onUnreadChange(unreadCount, activeCount);
      } catch (_) {}
    }

    function syncFromOverview(overview) {
      if (!overview || typeof overview !== "object") return;
      var list = Array.isArray(overview.alerts) ? overview.alerts : [];
      activeAlerts = list.slice();
      if (overview.checked_at) checkedAt = overview.checked_at;
      var nextUnread =
        overview.summary && Number.isFinite(Number(overview.summary.unread_alert_count))
          ? Number(overview.summary.unread_alert_count)
          : list.filter(function (a) { return !a.read; }).length;
      applyBadge(nextUnread, list.length);
      if (sheetHandle) renderSheet();
    }

    async function refreshBadge() {
      if (typeof api !== "function") return null;
      try {
        var data = await api("/api/alerts", { headers: headers() });
        if (!data || typeof data !== "object") return null;
        if (Array.isArray(data.alerts)) activeAlerts = data.alerts;
        if (data.checked_at) checkedAt = data.checked_at;
        var nextUnread = Number.isFinite(Number(data.unread_count))
          ? Number(data.unread_count)
          : activeAlerts.filter(function (a) { return !a.read; }).length;
        var nextActive = Number.isFinite(Number(data.active_count))
          ? Number(data.active_count)
          : activeAlerts.length;
        applyBadge(nextUnread, nextActive);
        return data;
      } catch (_) {
        return null;
      }
    }

    function findItemById(alertId) {
      for (var i = 0; i < activeAlerts.length; i++) {
        if (activeAlerts[i] && activeAlerts[i].id === alertId) return activeAlerts[i];
      }
      for (var j = 0; j < resolvedAlerts.length; j++) {
        if (resolvedAlerts[j] && resolvedAlerts[j].id === alertId) return resolvedAlerts[j];
      }
      return null;
    }

    function filteredItems() {
      if (activeTab === "unread") {
        return activeAlerts.filter(function (a) { return !a.read; });
      }
      if (activeTab === "resolved") {
        return resolvedAlerts;
      }
      return activeAlerts;
    }

    function renderHeaderAction() {
      var disabledAttr = unreadCount <= 0 || busy ? " disabled" : "";
      return (
        '<button type="button" class="sh-msg-readall-btn" data-msg-read-all="1"' +
        disabledAttr +
        ">全部已读</button>"
      );
    }

    function renderFooter() {
      return (
        '<button type="button" class="sh-sheet-row is-interactive sh-msg-footer-btn" data-msg-feishu="1">' +
          '<span class="sh-sheet-row-main">' +
            '<span class="sh-sheet-row-copy">' +
              "<strong>飞书异常告警配置</strong>" +
              "<small>查看与调整 Webhook 推送和阈值规则</small>" +
            "</span>" +
          "</span>" +
          '<span class="sh-sheet-row-trail">查看 ›</span>' +
        "</button>"
      );
    }

    function renderItemCard(item) {
      var isResolved = item.status === "resolved";
      var isUnread = !isResolved && !item.read;
      var stamp = formatTimestamp(isResolved ? (item.resolved_at || item.last_seen_at) : (item.last_seen_at || item.first_seen_at));
      var metaParts = [];
      if (item.device) metaParts.push(item.device);
      if (stamp) metaParts.push((isResolved ? "已恢复 " : "") + stamp);
      var metaText = metaParts.join(" · ");
      var idAttr = esc(item.id);
      var rowCls = "sh-sheet-row sh-msg-item" + (isUnread ? " is-unread" : "") + (isResolved ? " is-muted" : "");

      var actionBtns = [];
      if (!isResolved && !item.read) {
        actionBtns.push(
          '<button type="button" class="sh-msg-act-btn" data-msg-read="' + idAttr + '">标为已读</button>'
        );
      }
      if (!isResolved && !item.acknowledged) {
        actionBtns.push(
          '<button type="button" class="sh-msg-act-btn is-primary" data-msg-ack="' + idAttr + '">已知晓</button>'
        );
      }
      actionBtns.push(
        '<button type="button" class="sh-msg-act-btn is-link" data-msg-open="' + idAttr + '">查看 ›</button>'
      );

      var thumbUrl = safeThumbUrl(item);
      var thumbHtml = thumbUrl
        ? '<img class="sh-msg-thumb" src="' + esc(thumbUrl) + '" width="48" height="36" loading="lazy" alt="抓拍预览">'
        : "";

      return (
        '<article class="' + rowCls + '" data-msg-id="' + idAttr + '">' +
          '<div class="sh-msg-item-top" data-msg-open="' + idAttr + '" role="button" tabindex="0">' +
            '<span class="sh-sheet-row-icon sh-msg-ico">' +
              iconFor(item) +
              (isUnread ? '<i class="sh-msg-unread-dot" aria-hidden="true"></i>' : "") +
            "</span>" +
            '<div class="sh-msg-content">' +
              '<div class="sh-msg-title-row">' +
                '<strong class="sh-msg-title">' + esc(item.title || "系统提醒") + "</strong>" +
                renderStatusPill(item) +
              "</div>" +
              (item.detail ? '<p class="sh-msg-detail">' + esc(item.detail) + "</p>" : "") +
              (metaText ? '<span class="sh-msg-meta">' + esc(metaText) + "</span>" : "") +
            "</div>" +
            thumbHtml +
          "</div>" +
          '<div class="sh-msg-actions">' + actionBtns.join("") + "</div>" +
        "</article>"
      );
    }

    function renderSheet() {
      if (!sheetHandle) return;
      var subtitle = unreadCount > 0
        ? (unreadCount + " 条未读 · " + activeCount + " 条当前提醒")
        : (activeCount > 0 ? ("全部已读 · " + activeCount + " 条当前提醒") : "全屋状态正常");
      sheetHandle.setSubtitle(subtitle);
      sheetHandle.setHeaderAction(renderHeaderAction());
      sheetHandle.setFooter(renderFooter());

      var unreadActiveCount = activeAlerts.filter(function (a) { return !a.read; }).length;
      var tabs = [
        { id: "active", label: "当前提醒", count: activeAlerts.length },
        { id: "unread", label: "未读", count: unreadActiveCount },
        { id: "resolved", label: "已恢复", count: resolvedAlerts.length },
      ];
      var tabHtml =
        '<div class="sh-msg-tabs" role="tablist" aria-label="消息筛选">' +
        tabs.map(function (t) {
          var active = activeTab === t.id;
          return (
            '<button type="button" role="tab" aria-selected="' + (active ? "true" : "false") + '"' +
            ' class="sh-msg-tab' + (active ? " is-active" : "") + '"' +
            ' data-msg-tab="' + esc(t.id) + '">' +
            esc(t.label) + (t.count > 0 ? (" (" + t.count + ")") : "") +
            "</button>"
          );
        }).join("") +
        "</div>";

      var bodyListHtml = "";
      if (loading && !activeAlerts.length && !resolvedAlerts.length) {
        bodyListHtml = '<div class="sh-sheet-empty">正在读取消息…</div>';
      } else {
        var list = filteredItems();
        if (!list.length) {
          var emptyMsg = activeTab === "unread"
            ? "暂无未读消息"
            : (activeTab === "resolved" ? "近 7 天暂无已恢复提醒" : "全屋状态正常，暂无提醒");
          bodyListHtml = '<div class="sh-sheet-empty">' + esc(emptyMsg) + "</div>";
        } else {
          bodyListHtml = '<div class="sh-sheet-list">' + list.map(renderItemCard).join("") + "</div>";
        }
      }

      sheetHandle.setContent(tabHtml + bodyListHtml);
    }

    async function markSingleRead(alertId, silent) {
      if (!alertId || typeof api !== "function") return;
      var item = findItemById(alertId);
      var wasUnread = Boolean(item && item.status !== "resolved" && !item.read);
      if (item) item.read = true;
      if (wasUnread) {
        applyBadge(Math.max(0, unreadCount - 1), activeAlerts.length);
      }
      if (sheetHandle) renderSheet();
      try {
        var res = await api("/api/alerts/read", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ alert_id: alertId }),
        });
        if (res && Number.isFinite(Number(res.unread_count))) {
          applyBadge(res.unread_count, res.active_count);
        }
        if (!silent) showToast("已标为已读");
      } catch (err) {
        if (item && wasUnread) {
          item.read = false;
          applyBadge(unreadCount + 1, activeAlerts.length);
        }
        if (!silent) showToast((err && err.message) || "标记已读失败");
      } finally {
        if (sheetHandle) renderSheet();
      }
    }

    async function markAllRead() {
      if (busy || unreadCount <= 0 || typeof api !== "function") return;
      busy = true;
      if (sheetHandle) renderSheet();
      try {
        var res = await api("/api/alerts/read-all", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({}),
        });
        activeAlerts = activeAlerts.map(function (a) {
          return Object.assign({}, a, { read: true });
        });
        resolvedAlerts = resolvedAlerts.map(function (a) {
          return Object.assign({}, a, { read: true });
        });
        applyBadge(
          res && Number.isFinite(Number(res.unread_count)) ? res.unread_count : 0,
          res && Number.isFinite(Number(res.active_count)) ? res.active_count : activeAlerts.length
        );
        showToast("已全部标为已读");
      } catch (err) {
        showToast((err && err.message) || "操作失败，请稍后重试");
      } finally {
        busy = false;
        if (sheetHandle) renderSheet();
      }
    }

    async function ackAlert(alertId) {
      if (busy || !alertId || typeof api !== "function") return;
      busy = true;
      if (sheetHandle) renderSheet();
      try {
        var res = await api("/api/alerts/ack", {
          method: "POST",
          headers: headers(true),
          body: JSON.stringify({ alert_id: alertId, acknowledged: true }),
        });
        var item = findItemById(alertId);
        if (item) {
          item.read = true;
          item.acknowledged = true;
        }
        if (res && Number.isFinite(Number(res.unread_count))) {
          applyBadge(res.unread_count, res.active_count);
        } else {
          applyBadge(activeAlerts.filter(function (a) { return !a.read; }).length, activeAlerts.length);
        }
        showToast("已确认知晓");
      } catch (err) {
        showToast((err && err.message) || "确认失败，请稍后重试");
      } finally {
        busy = false;
        if (sheetHandle) renderSheet();
      }
    }

    function openAlertTarget(alertId) {
      var item = findItemById(alertId);
      if (!item) return;
      var targetView = item.target_view || "home";
      var targetId = extractTargetId(item);
      if (item.status !== "resolved" && !item.read) {
        markSingleRead(alertId, true);
      }
      if (sheetHandle) sheetHandle.close("navigate");
      onNavigate(targetView, targetId);
    }

    function handleSheetClick(event) {
      var el = event.target && typeof event.target.closest === "function"
        ? event.target.closest("[data-msg-read-all],[data-msg-tab],[data-msg-read],[data-msg-ack],[data-msg-open],[data-msg-feishu]")
        : null;
      if (!el || !el.dataset) return;
      if (el.dataset.msgReadAll) {
        markAllRead();
        return;
      }
      if (el.dataset.msgTab) {
        activeTab = el.dataset.msgTab;
        renderSheet();
        return;
      }
      if (el.dataset.msgRead) {
        event.stopPropagation();
        markSingleRead(el.dataset.msgRead, false);
        return;
      }
      if (el.dataset.msgAck) {
        event.stopPropagation();
        ackAlert(el.dataset.msgAck);
        return;
      }
      if (el.dataset.msgFeishu) {
        if (sheetHandle) sheetHandle.close("navigate");
        onNavigate("scenes", null);
        return;
      }
      if (el.dataset.msgOpen) {
        openAlertTarget(el.dataset.msgOpen);
      }
    }

    function handleSheetKeydown(event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      var el = event.target && typeof event.target.closest === "function"
        ? event.target.closest("[data-msg-open]")
        : null;
      if (!el || !el.dataset || !el.dataset.msgOpen) return;
      event.preventDefault();
      openAlertTarget(el.dataset.msgOpen);
    }

    async function loadDetailList() {
      if (typeof api !== "function") return;
      var seq = ++fetchSeq;
      loading = true;
      if (sheetHandle) renderSheet();
      try {
        var data = await api("/api/alerts?include_resolved=1", { headers: headers() });
        if (seq !== fetchSeq || !data || typeof data !== "object") return;
        activeAlerts = Array.isArray(data.alerts) ? data.alerts : [];
        resolvedAlerts = Array.isArray(data.resolved_alerts) ? data.resolved_alerts : [];
        if (data.checked_at) checkedAt = data.checked_at;
        var nextUnread = Number.isFinite(Number(data.unread_count))
          ? Number(data.unread_count)
          : activeAlerts.filter(function (a) { return !a.read; }).length;
        var nextActive = Number.isFinite(Number(data.active_count))
          ? Number(data.active_count)
          : activeAlerts.length;
        applyBadge(nextUnread, nextActive);
      } catch (err) {
        if (seq === fetchSeq) showToast((err && err.message) || "消息加载失败");
      } finally {
        if (seq === fetchSeq) {
          loading = false;
          if (sheetHandle) renderSheet();
        }
      }
    }

    function open() {
      var ui = global.SmartHomeUI;
      if (!ui || typeof ui.openBottomSheet !== "function") {
        onNavigate("scenes", null);
        return null;
      }
      if (activeTab === "unread" && unreadCount === 0) {
        activeTab = "active";
      }
      sheetHandle = ui.openBottomSheet({
        id: "alert-center",
        title: "消息中心",
        ariaLabel: "消息中心",
        className: "sh-msg-sheet",
        onClose: function () {
          sheetHandle = null;
        },
      });
      if (sheetHandle && sheetHandle.el && typeof sheetHandle.el.addEventListener === "function") {
        sheetHandle.el.addEventListener("click", handleSheetClick);
        sheetHandle.el.addEventListener("keydown", handleSheetKeydown);
      }
      renderSheet();
      loadDetailList();
      return sheetHandle;
    }

    return {
      open: open,
      refreshBadge: refreshBadge,
      syncFromOverview: syncFromOverview,
      applyBadge: applyBadge,
      getUnreadCount: function () { return unreadCount; },
    };
  }

  global.createAlertCenter = createAlertCenter;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { createAlertCenter: createAlertCenter };
  }
})(typeof window !== "undefined" ? window : globalThis);
