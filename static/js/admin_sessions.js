(function () {
  "use strict";

  const openBtn = document.getElementById("adminSessionsOpenBtn");
  const countBadge = document.getElementById("adminSessionsCountBadge");
  const modal = document.getElementById("adminSessionsModal");
  const closeBtn = document.getElementById("adminSessionsCloseBtn");
  const footerCloseBtn = document.getElementById("adminSessionsFooterCloseBtn");
  const listEl = document.getElementById("adminSessionsList");
  const filterTabsEl = document.getElementById("adminSessionsFilterTabs");
  const searchInput = document.getElementById("adminSessionsSearchInput");
  const refreshBtn = document.getElementById("adminSessionsRefreshBtn");
  const clearBtn = document.getElementById("adminSessionsClearBtn");
  const toggleLockBtn = document.getElementById("adminSessionsToggleLockBtn");
  const lockBadgeEl = document.getElementById("adminSessionsLockBadge");
  const restrictAllBtn = document.getElementById("adminSessionsRestrictAllBtn");
  const statusText = document.getElementById("adminSessionsStatusText");

  const statOnlineEl = document.getElementById("adminSessionStatOnline");
  const statActiveEl = document.getElementById("adminSessionStatActive");
  const statRestrictedEl = document.getElementById("adminSessionStatRestricted");
  const statTotalEl = document.getElementById("adminSessionStatTotal");

  if (!openBtn || !modal) return;

  const REFRESH_INTERVAL_MS = 10000;
  let activeStatusFilter = "all";
  let currentLockState = false;
  let inFlight = false;
  let editingSessionId = null;
  let searchTimer = null;
  let refreshTimer = null;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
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

  function updateSummaryAndLock(data) {
    if (!data) return;
    const summary = data.summary || {};
    const onlineNow = Number(summary.online_now || 0);
    const activeSessions = Number(summary.active_sessions || 0);
    const restrictedCount = Number(summary.restricted_count || 0);
    const totalSessions = Number(summary.total_sessions || 0);

    if (statOnlineEl) statOnlineEl.textContent = String(onlineNow);
    if (statActiveEl) statActiveEl.textContent = String(activeSessions);
    if (statRestrictedEl) statRestrictedEl.textContent = String(restrictedCount);
    if (statTotalEl) statTotalEl.textContent = String(totalSessions);

    if (countBadge) {
      if (onlineNow <= 0) {
        countBadge.style.display = "none";
        countBadge.textContent = "0";
      } else {
        countBadge.style.display = "inline-block";
        countBadge.textContent = onlineNow > 99 ? "99+" : String(onlineNow);
      }
    }

    currentLockState = Boolean(data.restrict_other_admin_logins);
    const ownerLabel = String(data.owner_admin_name || "Sundar").toUpperCase();
    if (lockBadgeEl) {
      lockBadgeEl.className = "event-badge " + (currentLockState ? "badge-danger" : "badge-success");
      lockBadgeEl.textContent = currentLockState ? "RESTRICTED (" + ownerLabel + " ONLY)" : "ALLOWED";
    }
    if (toggleLockBtn) {
      toggleLockBtn.className = "btn btn-sm " + (currentLockState ? "btn-secondary" : "btn-danger");
      toggleLockBtn.textContent = currentLockState ? "Allow Other Admin Logins" : "Restrict All Other Logins";
    }
  }

  function getStatusMeta(displayStatus) {
    const st = String(displayStatus || "").toUpperCase();
    if (st === "ONLINE") {
      return {
        itemClass: "is-online",
        badgeClass: "badge-success",
        label: '<span class="admin-session-dot" aria-hidden="true"></span>Online',
      };
    }
    if (st === "IDLE") {
      return {
        itemClass: "is-idle",
        badgeClass: "badge-warning",
        label: "Idle / Inactive",
      };
    }
    if (st === "RESTRICTED") {
      return {
        itemClass: "is-restricted",
        badgeClass: "badge-danger",
        label: "Restricted",
      };
    }
    return {
      itemClass: "is-logged-out",
      badgeClass: "",
      label: "Logged Out",
    };
  }

  function renderSessions(sessions) {
    if (!listEl) return;
    if (!Array.isArray(sessions) || sessions.length === 0) {
      listEl.innerHTML =
        '<div style="text-align: center; padding: 28px 16px; color: var(--text-muted); font-size: 0.88rem;">' +
        "No admin login sessions match the selected filter." +
        "</div>";
      return;
    }

    listEl.innerHTML = sessions
      .map(function (s) {
        const meta = getStatusMeta(s.display_status);
        const loginRel = formatRelativeTime(s.logged_in_at_iso);
        const lastRel = formatRelativeTime(s.last_seen_at_iso);
        const loggedInStr =
          escapeHtml(s.logged_in_at_ist || "—") + (loginRel ? " (" + escapeHtml(loginRel) + ")" : "");
        const lastSeenStr =
          escapeHtml(s.last_seen_at_ist || "—") + (lastRel ? " (" + escapeHtml(lastRel) + ")" : "");

        const rawAdminId = String(s.admin_id || "Admin");
        const adminBadgeText = rawAdminId.toUpperCase().startsWith("ADM-")
          ? "Admin ID: " + escapeHtml(rawAdminId)
          : "Admin: " + escapeHtml(rawAdminId);
        const adminBadgeClass = s.is_owner ? "badge-success" : "";

        const currentBadge = s.is_current
          ? '<span class="event-badge badge-success" style="font-size: 0.7rem; padding: 2px 8px;">This Device</span>'
          : "";
        const deviceBadge =
          '<span class="event-badge" style="font-size: 0.7rem; padding: 2px 8px;">' +
          escapeHtml(s.device_type || "Desktop") +
          "</span>";
        const durationLabel =
          s.display_status === "ONLINE" || s.display_status === "IDLE"
            ? "Logged in for " + escapeHtml(s.duration_text || "0s")
            : "Duration: " + escapeHtml(s.duration_text || "0s");

        let extraTimeHtml = "";
        if (s.logged_out_at_ist) {
          const outRel = formatRelativeTime(s.logged_out_at_iso);
          extraTimeHtml +=
            "<div><strong>Logged Out:</strong> " +
            escapeHtml(s.logged_out_at_ist) +
            (outRel ? " (" + escapeHtml(outRel) + ")" : "") +
            "</div>";
        }
        if (s.restricted_at_ist) {
          const resRel = formatRelativeTime(s.restricted_at_iso);
          extraTimeHtml +=
            '<div style="color: var(--danger);"><strong>Restricted At:</strong> ' +
            escapeHtml(s.restricted_at_ist) +
            (resRel ? " (" + escapeHtml(resRel) + ")" : "") +
            (s.restricted_by ? " by " + escapeHtml(s.restricted_by) : "") +
            "</div>";
        }

        const reasonHtml = s.restricted_reason
          ? '<div style="margin-top: 5px; font-size: 0.78rem; color: var(--danger);"><strong>Restriction Note:</strong> ' +
            escapeHtml(s.restricted_reason) +
            "</div>"
          : "";

        let actionHtml = "";
        let renameHtml = "";
        if (s.is_current) {
          actionHtml = '<span style="font-size: 0.76rem; color: var(--text-accent); font-weight: 600;">Active Session</span>';
        } else if (s.is_owner) {
          actionHtml = '<span style="font-size: 0.76rem; color: var(--text-muted);">Protected Admin Device</span>';
        } else {
          const rowIdNum = Number(s.id);
          const editBtnHtml =
            '<button type="button" class="btn btn-secondary btn-sm js-admin-session-edit-name" data-session-id="' +
            rowIdNum +
            '" data-current-name="' +
            escapeHtml(rawAdminId) +
            '" style="padding: 4px 10px; font-size: 0.76rem; display: inline-flex; align-items: center; gap: 4px;">' +
            '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
            '<path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path>' +
            "</svg>" +
            "Edit Name</button>";

          const restrictBtnHtml = s.is_restricted
            ? '<button type="button" class="btn btn-secondary btn-sm js-admin-session-unrestrict" data-session-id="' +
              rowIdNum +
              '" data-admin-label="' +
              escapeHtml(rawAdminId) +
              '" style="padding: 4px 10px; font-size: 0.76rem;">Allow / Unrestrict</button>'
            : '<button type="button" class="btn btn-danger btn-sm js-admin-session-restrict" data-session-id="' +
              rowIdNum +
              '" data-admin-label="' +
              escapeHtml(rawAdminId) +
              '" style="padding: 4px 10px; font-size: 0.76rem;">Restrict</button>';

          actionHtml =
            '<div style="display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center;">' +
            editBtnHtml +
            restrictBtnHtml +
            "</div>";

          if (editingSessionId === rowIdNum) {
            renameHtml =
              '<div class="admin-session-rename-row" data-rename-row="' +
              rowIdNum +
              '">' +
              '  <input type="text" class="form-control js-admin-session-name-input" value="' +
              escapeHtml(rawAdminId) +
              '" maxlength="60" placeholder="Enter admin name (2-60 chars)" aria-label="Edit admin name" />' +
              '  <button type="button" class="btn btn-primary btn-sm js-admin-session-name-save" data-session-id="' +
              rowIdNum +
              '" style="padding: 4px 10px; font-size: 0.76rem;">Save</button>' +
              '  <button type="button" class="btn btn-secondary btn-sm js-admin-session-name-cancel" style="padding: 4px 10px; font-size: 0.76rem;">Cancel</button>' +
              "</div>";
          }
        }

        return (
          '<div class="admin-session-item ' +
          meta.itemClass +
          '">' +
          '  <div class="admin-history-item-meta">' +
          '    <div class="admin-history-item-badges">' +
          '      <span class="event-badge ' +
          meta.badgeClass +
          '" style="font-size: 0.72rem; padding: 2px 8px; font-weight: 700;">' +
          meta.label +
          "</span>" +
          '      <span class="event-badge ' +
          adminBadgeClass +
          '" style="font-size: 0.72rem; padding: 2px 8px; font-weight: 700;">' +
          adminBadgeText +
          "</span>" +
          currentBadge +
          deviceBadge +
          "    </div>" +
          '    <span class="admin-history-time" style="font-weight: 600;">' +
          durationLabel +
          "</span>" +
          "  </div>" +
          renameHtml +
          '  <div class="admin-session-time-grid">' +
          "    <div><strong>Logged In:</strong> " +
          loggedInStr +
          "</div>" +
          "    <div><strong>Last Active:</strong> " +
          lastSeenStr +
          "</div>" +
          extraTimeHtml +
          "  </div>" +
          reasonHtml +
          '  <div class="admin-session-footer-row">' +
          '    <div style="display: flex; flex-wrap: wrap; gap: 6px 14px;">' +
          "      <span><strong>IP:</strong> " +
          escapeHtml(s.ip_address || "Unknown") +
          "</span>" +
          "      <span><strong>Client:</strong> " +
          escapeHtml(s.browser_os || "Browser") +
          "</span>" +
          "      <span><strong>Session:</strong> <code>#" +
          escapeHtml(s.session_short || "ADMIN") +
          "</code></span>" +
          "    </div>" +
          "    <div>" +
          actionHtml +
          "    </div>" +
          "  </div>" +
          "</div>"
        );
      })
      .join("");

    listEl.querySelectorAll(".js-admin-session-restrict").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const sid = Number(this.dataset.sessionId);
        const label = this.dataset.adminLabel || "Admin";
        handleSessionRestrictAction(sid, label, "restrict", this);
      });
    });

    listEl.querySelectorAll(".js-admin-session-unrestrict").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const sid = Number(this.dataset.sessionId);
        const label = this.dataset.adminLabel || "Admin";
        handleSessionRestrictAction(sid, label, "unrestrict", this);
      });
    });

    listEl.querySelectorAll(".js-admin-session-edit-name").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const sid = Number(this.dataset.sessionId);
        if (editingSessionId === sid) {
          editingSessionId = null;
          renderSessions(lastRenderedSessions);
          startAutoRefresh();
        } else {
          editingSessionId = sid;
          stopAutoRefresh();
          renderSessions(lastRenderedSessions);
          const inputEl = listEl.querySelector('.admin-session-rename-row[data-rename-row="' + sid + '"] .js-admin-session-name-input');
          if (inputEl) {
            inputEl.focus();
            inputEl.select();
          }
        }
      });
    });

    listEl.querySelectorAll(".js-admin-session-name-cancel").forEach(function (btn) {
      btn.addEventListener("click", function () {
        editingSessionId = null;
        renderSessions(lastRenderedSessions);
        startAutoRefresh();
      });
    });

    listEl.querySelectorAll(".js-admin-session-name-save").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const sid = Number(this.dataset.sessionId);
        const rowEl = listEl.querySelector('.admin-session-rename-row[data-rename-row="' + sid + '"]');
        const inputEl = rowEl ? rowEl.querySelector(".js-admin-session-name-input") : null;
        const newName = inputEl ? inputEl.value.trim() : "";
        handleSessionRenameAction(sid, newName, this);
      });
    });

    listEl.querySelectorAll(".js-admin-session-name-input").forEach(function (inp) {
      inp.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") {
          ev.preventDefault();
          const rowEl = this.closest(".admin-session-rename-row");
          const saveBtn = rowEl ? rowEl.querySelector(".js-admin-session-name-save") : null;
          if (saveBtn) saveBtn.click();
        } else if (ev.key === "Escape") {
          ev.preventDefault();
          ev.stopPropagation();
          editingSessionId = null;
          renderSessions(lastRenderedSessions);
          startAutoRefresh();
        }
      });
    });
  }

  let lastRenderedSessions = [];

  async function fetchAdminSessions(silent) {
    if (inFlight) return;
    inFlight = true;
    if (!silent && listEl && !listEl.children.length) {
      listEl.innerHTML =
        '<div style="text-align: center; padding: 24px; color: var(--text-muted); font-size: 0.88rem;">Loading admin login sessions...</div>';
    }
    try {
      const qVal = searchInput ? searchInput.value.trim() : "";
      const params = new URLSearchParams({
        status: activeStatusFilter,
        q: qVal,
        limit: "150",
      });
      const resp = await fetch("/admin/api/admin-sessions?" + params.toString(), {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.success) return;

      updateSummaryAndLock(data);
      lastRenderedSessions = data.sessions || [];
      renderSessions(lastRenderedSessions);

      if (statusText) {
        const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        statusText.textContent = "Synced at " + nowStr + " (updates every 10s while open).";
      }
    } catch (_) {
      // Keep UI undisturbed on transient errors
    } finally {
      inFlight = false;
    }
  }

  async function handleSessionRenameAction(rowId, newName, btnEl) {
    if (!rowId) return;
    const cleaned = (newName || "").replace(/\s+/g, " ").trim();
    if (cleaned.length < 2 || cleaned.length > 60) {
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Admin name must be between 2 and 60 characters.", true);
      }
      return;
    }
    const origText = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "Saving...";
    }
    try {
      const resp = await fetch("/admin/api/admin-sessions/" + encodeURIComponent(rowId) + "/rename", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ admin_name: cleaned }),
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok || !data.success) {
        if (typeof window.showAdminToast === "function") {
          window.showAdminToast(data.error || "Could not update admin name.", true);
        }
        return;
      }
      editingSessionId = null;
      updateSummaryAndLock(data);
      lastRenderedSessions = data.sessions || [];
      renderSessions(lastRenderedSessions);
      startAutoRefresh();
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Updated admin name to " + (data.new_name || cleaned) + ".");
      }
    } catch (_) {
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Network error while updating admin name.", true);
      }
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origText;
      }
    }
  }

  async function handleSessionRestrictAction(rowId, adminLabel, action, btnEl) {
    if (!rowId) return;
    if (action === "restrict") {
      if (
        !confirm(
          "Restrict " +
            adminLabel +
            "? This will immediately block their admin session and sign them out."
        )
      ) {
        return;
      }
    }
    const origText = btnEl ? btnEl.textContent : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = action === "restrict" ? "Restricting..." : "Allowing...";
    }
    try {
      const resp = await fetch("/admin/api/admin-sessions/" + encodeURIComponent(rowId) + "/restrict", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: action }),
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok || !data.success) {
        if (typeof window.showAdminToast === "function") {
          window.showAdminToast(data.error || "Could not update admin session status.", true);
        }
        return;
      }
      updateSummaryAndLock(data);
      await fetchAdminSessions(true);
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast(
          action === "restrict"
            ? adminLabel + " has been restricted and logged out."
            : "Restriction removed for " + adminLabel + "."
        );
      }
    } catch (_) {
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Network error while updating admin session.", true);
      }
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = origText;
      }
    }
  }

  async function handleRestrictAllOthers() {
    if (
      !confirm(
        "Restrict ALL currently active other admin sessions? They will be signed out immediately."
      )
    ) {
      return;
    }
    const origText = restrictAllBtn ? restrictAllBtn.textContent : "";
    if (restrictAllBtn) {
      restrictAllBtn.disabled = true;
      restrictAllBtn.textContent = "Restricting...";
    }
    try {
      const resp = await fetch("/admin/api/admin-sessions/restrict-all-others", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok || !data.success) {
        if (typeof window.showAdminToast === "function") {
          window.showAdminToast(data.error || "Could not restrict other admin sessions.", true);
        }
        return;
      }
      updateSummaryAndLock(data);
      await fetchAdminSessions(true);
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast(
          "Restricted " + Number(data.affected_count || 0) + " active other admin session(s)."
        );
      }
    } catch (_) {
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Network error while restricting sessions.", true);
      }
    } finally {
      if (restrictAllBtn) {
        restrictAllBtn.disabled = false;
        restrictAllBtn.textContent = origText;
      }
    }
  }

  async function handleToggleOtherLoginsLock() {
    const confirmMsg = currentLockState
      ? "Allow other admins to sign in to the Admin Panel again?"
      : "Restrict ALL other admin logins? This will block new other admin logins and restrict any currently active other admin sessions.";
    if (!confirm(confirmMsg)) return;

    const origText = toggleLockBtn ? toggleLockBtn.textContent : "";
    if (toggleLockBtn) {
      toggleLockBtn.disabled = true;
      toggleLockBtn.textContent = "Updating...";
    }
    try {
      const resp = await fetch("/admin/api/admin-sessions/toggle-lock", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
      });
      const data = await resp.json().catch(function () { return {}; });
      if (!resp.ok || !data.success) {
        if (typeof window.showAdminToast === "function") {
          window.showAdminToast(data.error || "Could not toggle admin login restriction.", true);
        }
        return;
      }
      updateSummaryAndLock(data);
      await fetchAdminSessions(true);
      if (typeof window.showAdminToast === "function") {
        const ownerName = String(data.owner_admin_name || "Sundar");
        window.showAdminToast(
          data.restrict_other_admin_logins
            ? "Other admin logins are now RESTRICTED (" + ownerName + " Only)."
            : "Other admin logins are now ALLOWED."
        );
      }
    } catch (_) {
      if (typeof window.showAdminToast === "function") {
        window.showAdminToast("Network error while toggling admin login lock.", true);
      }
    } finally {
      if (toggleLockBtn) {
        toggleLockBtn.disabled = false;
        toggleLockBtn.textContent = origText;
      }
    }
  }

  function clearSessionLogs() {
    if (inFlight) return;
    if (typeof window.openDoubleDeleteModal !== "function") return;
    window.openDoubleDeleteModal({
      title: "Clear Admin Login Logs",
      warningText: "You are about to permanently delete historical Admin Login Session records.",
      detailsHtml: "<div><strong>Target:</strong> All past &amp; non-current Admin Login Sessions (your active session stays intact)</div>",
      impactText: "Historical admin login timestamps and session logs will be permanently cleared.",
      ackText: "I understand all historical Admin Login Session logs will be permanently cleared.",
      finalCheckText: "All historical Admin Login Session logs will be permanently cleared.",
      buttonText: "Permanently Clear Logs",
      onConfirm: async function (payload) {
        const origText = clearBtn ? clearBtn.textContent : "";
        if (clearBtn) {
          clearBtn.disabled = true;
          clearBtn.textContent = "Clearing...";
        }
        try {
          const resp = await fetch("/admin/api/admin-sessions", {
            method: "DELETE",
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json().catch(function () { return {}; });
          if (!resp.ok || !data.success) {
            const errMsg = (data && data.error) || "Could not clear admin session logs.";
            if (statusText) statusText.textContent = errMsg;
            return { ok: false, error: errMsg };
          }
          updateSummaryAndLock(data);
          await fetchAdminSessions(true);
          if (statusText) {
            const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
            statusText.textContent = "Session logs cleared at " + nowStr + ".";
          }
          return { ok: true };
        } finally {
          if (clearBtn) {
            clearBtn.disabled = false;
            clearBtn.textContent = origText;
          }
        }
      },
    });
  }

  function startAutoRefresh() {
    stopAutoRefresh();
    refreshTimer = setInterval(function () {
      if (modal.classList.contains("open") && editingSessionId === null) {
        fetchAdminSessions(true);
      }
    }, REFRESH_INTERVAL_MS);
  }

  function stopAutoRefresh() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
  }

  function openSessionsModal() {
    editingSessionId = null;
    modal.classList.add("open");
    fetchAdminSessions(false);
    startAutoRefresh();
  }

  function closeSessionsModal() {
    editingSessionId = null;
    modal.classList.remove("open");
    stopAutoRefresh();
  }

  openBtn.addEventListener("click", openSessionsModal);
  if (closeBtn) closeBtn.addEventListener("click", closeSessionsModal);
  if (footerCloseBtn) footerCloseBtn.addEventListener("click", closeSessionsModal);
  modal.addEventListener("click", function (ev) {
    if (ev.target === modal) closeSessionsModal();
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && modal.classList.contains("open")) {
      closeSessionsModal();
    }
  });

  if (filterTabsEl) {
    filterTabsEl.querySelectorAll("[data-session-status]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        activeStatusFilter = this.dataset.sessionStatus || "all";
        filterTabsEl.querySelectorAll("[data-session-status]").forEach(function (b) {
          b.classList.toggle("active", (b.dataset.sessionStatus || "all") === activeStatusFilter);
        });
        fetchAdminSessions(false);
      });
    });
  }

  if (searchInput) {
    searchInput.addEventListener("input", function () {
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        fetchAdminSessions(false);
      }, 280);
    });
  }

  if (refreshBtn) {
    refreshBtn.addEventListener("click", function () {
      fetchAdminSessions(false);
    });
  }
  if (clearBtn) {
    clearBtn.addEventListener("click", clearSessionLogs);
  }
  if (toggleLockBtn) {
    toggleLockBtn.addEventListener("click", handleToggleOtherLoginsLock);
  }
  if (restrictAllBtn) {
    restrictAllBtn.addEventListener("click", handleRestrictAllOthers);
  }
})();
