(function () {
  "use strict";

  const moduleRoot = document.getElementById("adminNotificationModule");
  const bannerContainer = document.getElementById("adminNotifBannerContainer");
  const historyOpenBtn = document.getElementById("adminHistoryOpenBtn");
  const unreadBadge = document.getElementById("adminHistoryUnreadBadge");
  const historyModal = document.getElementById("adminHistoryModal");
  const historyCloseBtn = document.getElementById("adminHistoryCloseBtn");
  const historyFooterCloseBtn = document.getElementById("adminHistoryFooterCloseBtn");
  const historyListEl = document.getElementById("adminHistoryList");
  const historyRefreshBtn = document.getElementById("adminHistoryRefreshBtn");
  const historyClearBtn = document.getElementById("adminHistoryClearBtn");
  const historyAdminFilter = document.getElementById("adminHistoryAdminFilter");
  const historyStatusText = document.getElementById("adminHistoryStatusText");
  const filterBtns = document.querySelectorAll(".admin-history-filter-btn");

  if (!moduleRoot || !bannerContainer) return;

  const POLL_INTERVAL_MS = 5000;
  const BANNER_DURATION_MS = 7000;
  const MAX_VISIBLE_BANNERS = 4;

  let lastSeenId = parseInt(moduleRoot.dataset.latestLogId || "0", 10) || 0;
  let unreadCount = 0;
  let activeCategory = "all";
  let pollInFlight = false;
  let historyInFlight = false;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function isDangerAction(action) {
    const act = String(action || "").toUpperCase();
    return (
      act.includes("DELETE") ||
      act.includes("REJECT") ||
      act.includes("SHUTDOWN") ||
      act.includes("UNVERIFIED") ||
      act.includes("DISABLED")
    );
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    const ts = Date.parse(isoStr);
    if (!Number.isFinite(ts)) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (diffSec < 10) return "Just now";
    if (diffSec < 60) return diffSec + "s ago";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return diffMin + "m ago";
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return diffHr + "h ago";
    const diffDay = Math.floor(diffHr / 24);
    return diffDay + "d ago";
  }

  function updateUnreadBadge() {
    if (!unreadBadge) return;
    if (unreadCount <= 0) {
      unreadBadge.style.display = "none";
      unreadBadge.textContent = "0";
    } else {
      unreadBadge.style.display = "inline-block";
      unreadBadge.textContent = unreadCount > 99 ? "99+" : String(unreadCount);
    }
  }

  function dismissBanner(bannerEl) {
    if (!bannerEl || bannerEl.dataset.closing === "1") return;
    bannerEl.dataset.closing = "1";
    bannerEl.classList.add("closing");
    setTimeout(function () {
      if (bannerEl.parentNode) {
        bannerEl.parentNode.removeChild(bannerEl);
      }
    }, 230);
  }

  function showTopRightNotificationBanner(item) {
    if (!item) return;

    while (bannerContainer.children.length >= MAX_VISIBLE_BANNERS) {
      bannerContainer.removeChild(bannerContainer.firstElementChild);
    }

    const isTeamRequest =
      String(item.action || "").toUpperCase() === "TEAM_REQUEST_SUBMITTED" ||
      String(item.admin_id || item.admin_name || "").trim() === "Team Request";

    const catClass = isDangerAction(item.action)
      ? "cat-danger"
      : item.category === "team"
        ? "cat-team"
        : "cat-important";

    const catLabel = isTeamRequest
      ? "Verification Request"
      : item.category === "team"
        ? "Team Change"
        : "Admin Update";
    const rawActor = String(item.admin_id || item.admin_name || "Admin ID");
    const actor = isTeamRequest
      ? "Team Request"
      : rawActor.toUpperCase().startsWith("ADM-")
        ? "Admin ID: " + escapeHtml(rawActor)
        : "Admin: " + escapeHtml(rawActor);
    const title = escapeHtml(item.title || "Updated");
    const details = escapeHtml(item.details || "");

    const banner = document.createElement("div");
    banner.className = "admin-notif-banner " + catClass;
    banner.setAttribute("role", "status");
    banner.innerHTML =
      '<div class="admin-notif-banner-head">' +
      '  <span class="admin-notif-banner-actor">' +
      '    <span class="admin-notif-dot" aria-hidden="true"></span>' +
      "    <span>" +
      actor +
      " &bull; " +
      catLabel +
      "</span>" +
      "  </span>" +
      '  <button type="button" class="admin-notif-banner-close" aria-label="Dismiss notification">&times;</button>' +
      "</div>" +
      '<div class="admin-notif-banner-title">' +
      title +
      "</div>" +
      (details ? '<div class="admin-notif-banner-details">' + details + "</div>" : "") +
      '<div class="admin-notif-progress" aria-hidden="true"></div>';

    const closeBtn = banner.querySelector(".admin-notif-banner-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        dismissBanner(banner);
      });
    }

    banner.addEventListener("click", function () {
      dismissBanner(banner);
      if (isTeamRequest) {
        window.location.href = "/admin?tab=verification";
        return;
      }
      openHistoryModal();
    });

    bannerContainer.appendChild(banner);

    setTimeout(function () {
      dismissBanner(banner);
    }, BANNER_DURATION_MS);
  }

  function renderHistoryLogs(logs) {
    if (!historyListEl) return;
    if (!Array.isArray(logs) || logs.length === 0) {
      historyListEl.innerHTML =
        '<div style="text-align: center; padding: 28px 16px; color: var(--text-muted); font-size: 0.88rem;">' +
        "No recorded changes match the selected filter yet." +
        "</div>";
      return;
    }

    const html = logs
      .map(function (log) {
        const danger = isDangerAction(log.action);
        const itemCatClass = danger
          ? "cat-danger"
          : log.category === "team"
            ? "cat-team"
            : "cat-important";
        const catBadgeClass = danger
          ? "badge-danger"
          : log.category === "team"
            ? "badge-success"
            : "";
        const catText = log.category === "team" ? "Team Change" : "Important Update";
        const rel = formatRelativeTime(log.created_at_iso);
        const timeStr = escapeHtml(log.created_at_ist || "") + (rel ? " (" + escapeHtml(rel) + ")" : "");
        const targetBadge = log.target_label
          ? '<span class="event-badge" style="font-size: 0.7rem; padding: 2px 7px;">' +
            escapeHtml(log.target_label) +
            "</span>"
          : "";

        const actorDisplay = String(log.admin_id || log.admin_name || "Admin");
        const actorBadgeLabel =
          actorDisplay === "Team Request"
            ? "Team Request"
            : actorDisplay.toUpperCase().startsWith("ADM-")
              ? "Admin ID: " + escapeHtml(actorDisplay)
              : "Admin: " + escapeHtml(actorDisplay);

        return (
          '<div class="admin-history-item ' +
          itemCatClass +
          '">' +
          '  <div class="admin-history-item-meta">' +
          '    <div class="admin-history-item-badges">' +
          '      <span class="event-badge ' +
          catBadgeClass +
          '" style="font-size: 0.7rem; padding: 2px 8px;">' +
          catText +
          "</span>" +
          '      <span class="event-badge" style="font-size: 0.72rem; padding: 2px 8px; font-weight: 700;">' +
          actorBadgeLabel +
          "</span>" +
          targetBadge +
          "    </div>" +
          '    <span class="admin-history-time">' +
          timeStr +
          "</span>" +
          "  </div>" +
          '  <div class="admin-history-item-title">' +
          escapeHtml(log.title || "") +
          "</div>" +
          (log.details
            ? '<div class="admin-history-item-details">' + escapeHtml(log.details) + "</div>"
            : "") +
          "</div>"
        );
      })
      .join("");

    historyListEl.innerHTML = html;
  }

  function syncAdminFilterOptions(seenAdmins) {
    if (!historyAdminFilter || !Array.isArray(seenAdmins)) return;
    const currentVal = historyAdminFilter.value || "all";
    const existing = new Set();
    Array.from(historyAdminFilter.options).forEach(function (opt) {
      existing.add(opt.value);
    });
    seenAdmins.forEach(function (name) {
      if (name && !existing.has(name)) {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent =
          name.toUpperCase().startsWith("ADM-") || name === "Team Request"
            ? name
            : "Admin: " + name;
        historyAdminFilter.appendChild(opt);
      }
    });
    historyAdminFilter.value = currentVal;
  }

  async function fetchHistoryLogs(silent) {
    if (!historyModal || historyInFlight) return;
    historyInFlight = true;
    if (!silent && historyListEl && !historyListEl.children.length) {
      historyListEl.innerHTML =
        '<div style="text-align: center; padding: 24px; color: var(--text-muted); font-size: 0.88rem;">Loading activity logs...</div>';
    }
    try {
      const adminFilterVal = historyAdminFilter ? historyAdminFilter.value : "all";
      const params = new URLSearchParams({
        category: activeCategory,
        admin_id: adminFilterVal,
        limit: "120",
      });
      const resp = await fetch("/admin/api/audit-logs?" + params.toString(), {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.success) return;

      if (data.current_admin_id) {
        const identityBadge = document.getElementById("adminTopbarIdentityBadge");
        if (identityBadge && identityBadge.dataset.isOwner !== "1") {
          const curId = String(data.current_admin_id);
          identityBadge.textContent = curId.toUpperCase().startsWith("ADM-")
            ? "Admin ID: " + curId
            : "Admin: " + curId;
        }
      }

      if (typeof data.pending_count === "number") {
        const pendCnt = data.pending_count;
        const statPendVal = document.getElementById("statPendingCountValue");
        const statPendCard = document.getElementById("statPendingCountCard");
        const tabBtnVerif = document.getElementById("tabBtnVerification");
        if (statPendVal) {
          statPendVal.textContent = String(pendCnt);
          statPendVal.style.color = pendCnt > 0 ? "var(--warning)" : "";
        }
        if (statPendCard) {
          statPendCard.style.borderColor = pendCnt > 0 ? "rgba(245, 158, 11, 0.55)" : "";
        }
        if (tabBtnVerif) {
          tabBtnVerif.textContent = pendCnt > 0 ? "Verification Desk (" + pendCnt + ")" : "Verification Desk";
        }
      }

      if (typeof data.latest_id === "number" && data.latest_id > lastSeenId) {
        lastSeenId = data.latest_id;
      }
      syncAdminFilterOptions(data.admin_ids || data.admin_names);
      renderHistoryLogs(data.logs || []);
      if (historyStatusText) {
        const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        historyStatusText.textContent = "Module synced at " + nowStr + " (5s auto-refresh; page untouched).";
      }
    } catch (_) {
      // Keep UI undisturbed on transient network errors
    } finally {
      historyInFlight = false;
    }
  }

  function openHistoryModal() {
    if (!historyModal) return;
    unreadCount = 0;
    updateUnreadBadge();
    historyModal.classList.add("open");
    fetchHistoryLogs(false);
  }

  function closeHistoryModal() {
    if (!historyModal) return;
    historyModal.classList.remove("open");
  }

  async function pollNotificationsModule() {
    if (pollInFlight) return;
    pollInFlight = true;
    try {
      const resp = await fetch("/admin/api/notifications?since_id=" + encodeURIComponent(lastSeenId), {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (resp.status === 401 || resp.status === 403) {
        const errData = await resp.json().catch(function () { return null; });
        if ((errData && errData.restricted) || resp.status === 401) {
          window.location.href = "/admin/login?restricted=1";
        }
        return;
      }
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.success) return;

      if (data.current_admin_id) {
        const identityBadge = document.getElementById("adminTopbarIdentityBadge");
        if (identityBadge && identityBadge.dataset.isOwner !== "1") {
          const curId = String(data.current_admin_id);
          identityBadge.textContent = curId.toUpperCase().startsWith("ADM-")
            ? "Admin ID: " + curId
            : "Admin: " + curId;
        }
      }

      if (typeof data.online_admins_count === "number") {
        const sessionsBadge = document.getElementById("adminSessionsCountBadge");
        if (sessionsBadge) {
          const onlineCnt = data.online_admins_count;
          if (onlineCnt <= 0) {
            sessionsBadge.style.display = "none";
            sessionsBadge.textContent = "0";
          } else {
            sessionsBadge.style.display = "inline-block";
            sessionsBadge.textContent = onlineCnt > 99 ? "99+" : String(onlineCnt);
          }
        }
      }

      if (typeof data.pending_count === "number") {
        const pendCnt = data.pending_count;
        const statPendVal = document.getElementById("statPendingCountValue");
        const statPendCard = document.getElementById("statPendingCountCard");
        const tabBtnVerif = document.getElementById("tabBtnVerification");
        if (statPendVal) {
          statPendVal.textContent = String(pendCnt);
          statPendVal.style.color = pendCnt > 0 ? "var(--warning)" : "";
        }
        if (statPendCard) {
          statPendCard.style.borderColor = pendCnt > 0 ? "rgba(245, 158, 11, 0.55)" : "";
        }
        if (tabBtnVerif) {
          tabBtnVerif.textContent = pendCnt > 0 ? "Verification Desk (" + pendCnt + ")" : "Verification Desk";
        }
      }

      if (typeof data.latest_id === "number" && data.latest_id > lastSeenId) {
        lastSeenId = data.latest_id;
      }

      const incoming = Array.isArray(data.notifications) ? data.notifications : [];
      if (incoming.length > 0) {
        incoming.forEach(function (item) {
          showTopRightNotificationBanner(item);
        });
        if (!historyModal || !historyModal.classList.contains("open")) {
          unreadCount += incoming.length;
          updateUnreadBadge();
        }
      }

      // If history modal is currently open and new logs arrived (from either admin), refresh ONLY the modal list
      if (historyModal && historyModal.classList.contains("open") && Number(data.new_total_count || 0) > 0) {
        unreadCount = 0;
        updateUnreadBadge();
        fetchHistoryLogs(true);
      }
    } catch (_) {
      // Silent failure so polling never disturbs the admin's current form or view
    } finally {
      pollInFlight = false;
    }
  }

  if (historyOpenBtn) {
    historyOpenBtn.addEventListener("click", openHistoryModal);
  }
  if (historyCloseBtn) {
    historyCloseBtn.addEventListener("click", closeHistoryModal);
  }
  if (historyFooterCloseBtn) {
    historyFooterCloseBtn.addEventListener("click", closeHistoryModal);
  }
  if (historyModal) {
    historyModal.addEventListener("click", function (ev) {
      if (ev.target === historyModal) {
        closeHistoryModal();
      }
    });
  }
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && historyModal && historyModal.classList.contains("open")) {
      closeHistoryModal();
    }
  });

  filterBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      activeCategory = this.dataset.historyCat || "all";
      filterBtns.forEach(function (b) {
        b.classList.toggle("active", (b.dataset.historyCat || "all") === activeCategory);
      });
      fetchHistoryLogs(false);
    });
  });

  if (historyAdminFilter) {
    historyAdminFilter.addEventListener("change", function () {
      fetchHistoryLogs(false);
    });
  }
  function clearHistoryLogs() {
    if (historyInFlight) return;
    if (typeof window.openDoubleDeleteModal !== "function") return;
    window.openDoubleDeleteModal({
      title: "Clear Admin History Logs",
      warningText: "You are about to permanently delete all Admin Change & Activity History logs.",
      detailsHtml: "<div><strong>Target:</strong> All recorded Admin Activity &amp; Audit Logs</div>",
      impactText: "All historical admin change records will be permanently wiped from the audit log table.",
      ackText: "I understand all Admin Change & Activity History logs will be permanently cleared.",
      finalCheckText: "All Admin Change & Activity History logs will be permanently cleared.",
      buttonText: "Permanently Clear History",
      onConfirm: async function (payload) {
        const origText = historyClearBtn ? historyClearBtn.textContent : "";
        if (historyClearBtn) {
          historyClearBtn.disabled = true;
          historyClearBtn.textContent = "Clearing...";
        }
        try {
          const resp = await fetch("/admin/api/audit-logs", {
            method: "DELETE",
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            const errMsg = (data && data.error) || "Could not clear history logs.";
            if (historyStatusText) historyStatusText.textContent = errMsg;
            return { ok: false, error: errMsg };
          }
          unreadCount = 0;
          updateUnreadBadge();
          if (historyAdminFilter) {
            historyAdminFilter.value = "all";
          }
          renderHistoryLogs([]);
          if (historyStatusText) {
            const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
            historyStatusText.textContent = "History cleared at " + nowStr + " (5s auto-refresh; page untouched).";
          }
          return { ok: true };
        } finally {
          if (historyClearBtn) {
            historyClearBtn.disabled = false;
            historyClearBtn.textContent = origText;
          }
        }
      },
    });
  }

  if (historyRefreshBtn) {
    historyRefreshBtn.addEventListener("click", function () {
      fetchHistoryLogs(false);
    });
  }
  if (historyClearBtn) {
    historyClearBtn.addEventListener("click", clearHistoryLogs);
  }

  // Isolated 5-second polling timer for the notification module ONLY
  setInterval(pollNotificationsModule, POLL_INTERVAL_MS);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) {
      pollNotificationsModule();
    }
  });
})();
