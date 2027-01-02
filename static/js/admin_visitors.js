(function () {
  "use strict";

  const openBtn = document.getElementById("adminVisitorsOpenBtn");
  const countBadge = document.getElementById("adminVisitorsCountBadge");
  const modal = document.getElementById("adminVisitorsModal");
  const closeBtn = document.getElementById("adminVisitorsCloseBtn");
  const footerCloseBtn = document.getElementById("adminVisitorsFooterCloseBtn");
  const listEl = document.getElementById("adminVisitorsList");
  const pageFiltersEl = document.getElementById("adminVisitorsPageFilters");
  const searchInput = document.getElementById("adminVisitorsSearchInput");
  const refreshBtn = document.getElementById("adminVisitorsRefreshBtn");
  const clearBtn = document.getElementById("adminVisitorsClearBtn");
  const statusText = document.getElementById("adminVisitorsStatusText");

  const statTotalEl = document.getElementById("visitorStatTotal");
  const statUniqueEl = document.getElementById("visitorStatUnique");
  const statTodayEl = document.getElementById("visitorStatToday");
  const statTeamsEl = document.getElementById("visitorStatTeams");

  if (!openBtn || !modal) return;

  const REFRESH_INTERVAL_MS = 15000;
  let activePageFilter = "all";
  let inFlight = false;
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

  function updateSummary(summary) {
    if (!summary) return;
    const total = Number(summary.total_visits || 0);
    const unique = Number(summary.unique_visitors || 0);
    const today = Number(summary.today_visits || 0);
    const teams = Number(summary.identified_teams || 0);

    if (statTotalEl) statTotalEl.textContent = String(total);
    if (statUniqueEl) statUniqueEl.textContent = String(unique);
    if (statTodayEl) statTodayEl.textContent = String(today);
    if (statTeamsEl) statTeamsEl.textContent = String(teams);

    if (countBadge) {
      if (unique <= 0) {
        countBadge.style.display = "none";
        countBadge.textContent = "0";
      } else {
        countBadge.style.display = "inline-block";
        countBadge.textContent = unique > 999 ? "999+" : String(unique);
      }
    }
  }

  function renderPageFilterChips(breakdown, totalVisits) {
    if (!pageFiltersEl) return;
    const rows = Array.isArray(breakdown) ? breakdown : [];
    const chips = [
      {
        path: "all",
        label: "All Pages (" + Number(totalVisits || 0) + ")",
      },
    ];
    rows.forEach(function (r) {
      chips.push({
        path: r.page_path,
        label: (r.page_label || r.page_path) + " (" + Number(r.visit_count || 0) + ")",
      });
    });

    const hasActive = chips.some(function (c) {
      return c.path === activePageFilter;
    });
    if (!hasActive) {
      activePageFilter = "all";
    }

    pageFiltersEl.innerHTML = chips
      .map(function (c) {
        const isActive = c.path === activePageFilter;
        return (
          '<button type="button" class="admin-history-filter-btn' +
          (isActive ? " active" : "") +
          '" data-visitor-page="' +
          escapeHtml(c.path) +
          '">' +
          escapeHtml(c.label) +
          "</button>"
        );
      })
      .join("");

    pageFiltersEl.querySelectorAll("[data-visitor-page]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        activePageFilter = this.dataset.visitorPage || "all";
        fetchVisitors(false);
      });
    });
  }

  function renderVisitRows(visits) {
    if (!listEl) return;
    if (!Array.isArray(visits) || visits.length === 0) {
      listEl.innerHTML =
        '<div style="text-align: center; padding: 28px 16px; color: var(--text-muted); font-size: 0.88rem;">' +
        "No page visits match the current filter yet." +
        "</div>";
      return;
    }

    listEl.innerHTML = visits
      .map(function (v) {
        const isTeam = Boolean(v.visitor_identity);
        const rel = formatRelativeTime(v.visited_at_iso);
        const timeStr = escapeHtml(v.visited_at_ist || "") + (rel ? " (" + escapeHtml(rel) + ")" : "");
        const whoTitle = isTeam
          ? escapeHtml(v.visitor_identity)
          : "Guest Visitor #" + escapeHtml(v.visitor_short || "GUEST");
        const whoBadge = isTeam
          ? '<span class="event-badge badge-success" style="font-size: 0.7rem; padding: 2px 8px;">Team Identified</span>'
          : '<span class="event-badge" style="font-size: 0.7rem; padding: 2px 8px;">Guest #' +
            escapeHtml(v.visitor_short || "GUEST") +
            "</span>";
        const deviceBadge =
          '<span class="event-badge" style="font-size: 0.7rem; padding: 2px 8px;">' +
          escapeHtml(v.device_type || "Desktop") +
          "</span>";
        const pageBadge =
          '<span class="event-badge" style="font-size: 0.72rem; padding: 2px 8px; font-weight: 700;">' +
          escapeHtml(v.page_label || v.page_path) +
          "</span>";

        const metaParts = [
          "<strong>Page:</strong> <code>" + escapeHtml(v.page_path || "/") + "</code>",
          "<strong>Location:</strong> " + escapeHtml(v.visitor_location || "Unknown"),
          "<strong>IP:</strong> " + escapeHtml(v.ip_address || "Unknown"),
        ];
        if (v.browser_os) {
          metaParts.push("<strong>Client:</strong> " + escapeHtml(v.browser_os));
        }
        if (v.referrer) {
          metaParts.push("<strong>From:</strong> " + escapeHtml(v.referrer));
        }

        return (
          '<div class="admin-visitor-item ' +
          (isTeam ? "is-team" : "") +
          '">' +
          '  <div class="admin-history-item-meta">' +
          '    <div class="admin-history-item-badges">' +
          pageBadge +
          whoBadge +
          deviceBadge +
          "    </div>" +
          '    <span class="admin-history-time">' +
          timeStr +
          "</span>" +
          "  </div>" +
          '  <div class="admin-history-item-title">' +
          whoTitle +
          "</div>" +
          '  <div class="admin-visitor-meta-line">' +
          metaParts.map(function (p) { return "<span>" + p + "</span>"; }).join("") +
          "  </div>" +
          "</div>"
        );
      })
      .join("");
  }

  async function fetchVisitors(silent) {
    if (inFlight) return;
    inFlight = true;
    if (!silent && listEl && !listEl.children.length) {
      listEl.innerHTML =
        '<div style="text-align: center; padding: 24px; color: var(--text-muted); font-size: 0.88rem;">Loading visitor logs...</div>';
    }
    try {
      const qVal = searchInput ? searchInput.value.trim() : "";
      const params = new URLSearchParams({
        page: activePageFilter,
        q: qVal,
        limit: "150",
      });
      const resp = await fetch("/admin/api/visitors?" + params.toString(), {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.success) return;

      updateSummary(data.summary);
      renderPageFilterChips(data.page_breakdown, data.summary ? data.summary.total_visits : 0);
      renderVisitRows(data.visits || []);

      if (statusText) {
        const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        statusText.textContent = "Synced at " + nowStr + " (shows latest 150 matching visits).";
      }
    } catch (_) {
      // Keep UI undisturbed on transient errors
    } finally {
      inFlight = false;
    }
  }

  function startAutoRefresh() {
    stopAutoRefresh();
    refreshTimer = setInterval(function () {
      if (modal.classList.contains("open")) {
        fetchVisitors(true);
      }
    }, REFRESH_INTERVAL_MS);
  }

  function stopAutoRefresh() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
  }

  function openVisitorsModal() {
    modal.classList.add("open");
    fetchVisitors(false);
    startAutoRefresh();
  }

  function closeVisitorsModal() {
    modal.classList.remove("open");
    stopAutoRefresh();
  }

  function clearVisitorLogs() {
    if (inFlight) return;
    if (typeof window.openDoubleDeleteModal !== "function") return;
    window.openDoubleDeleteModal({
      title: "Clear Page Visitor Logs",
      warningText: "You are about to permanently delete all recorded Page Visitor & Traffic logs.",
      detailsHtml: "<div><strong>Target:</strong> All recorded public &amp; team page visit records</div>",
      impactText: "All historical page visit counts, IP logs, and visitor entries will be permanently cleared.",
      ackText: "I understand all Page Visitor & Traffic logs will be permanently cleared.",
      finalCheckText: "All Page Visitor & Traffic logs will be permanently cleared.",
      buttonText: "Permanently Clear Logs",
      onConfirm: async function (payload) {
        const origText = clearBtn ? clearBtn.textContent : "";
        if (clearBtn) {
          clearBtn.disabled = true;
          clearBtn.textContent = "Clearing...";
        }
        try {
          const resp = await fetch("/admin/api/visitors", {
            method: "DELETE",
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            const errMsg = (data && data.error) || "Could not clear visitor logs.";
            if (statusText) statusText.textContent = errMsg;
            return { ok: false, error: errMsg };
          }
          await fetchVisitors(true);
          if (statusText) {
            const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
            statusText.textContent = "Visitor logs cleared at " + nowStr + ".";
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

  openBtn.addEventListener("click", openVisitorsModal);
  if (closeBtn) closeBtn.addEventListener("click", closeVisitorsModal);
  if (footerCloseBtn) footerCloseBtn.addEventListener("click", closeVisitorsModal);
  modal.addEventListener("click", function (ev) {
    if (ev.target === modal) closeVisitorsModal();
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && modal.classList.contains("open")) {
      closeVisitorsModal();
    }
  });

  if (refreshBtn) {
    refreshBtn.addEventListener("click", function () {
      fetchVisitors(false);
    });
  }
  if (clearBtn) {
    clearBtn.addEventListener("click", clearVisitorLogs);
  }
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        fetchVisitors(false);
      }, 280);
    });
  }
})();
