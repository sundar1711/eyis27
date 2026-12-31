(function () {
  const toastEl = document.getElementById("adminToast");

  window.showAdminToast = function (msg, isError) {
    toastEl.textContent = msg;
    toastEl.className = "alert " + (isError ? "alert-error" : "alert-success");
    toastEl.style.display = "block";
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  window.closeModal = function (id) {
    document.getElementById(id).classList.remove("open");
  };

  // Tabs
  function activateAdminTab(tabId) {
    const btn = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
    const panel = document.getElementById(tabId);
    if (!btn || !panel) return;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    panel.classList.add("active");
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", function () {
      activateAdminTab(this.dataset.tab);
    });
  });

  try {
    const restoreTab = sessionStorage.getItem("eyis_admin_restore_tab");
    if (restoreTab) {
      sessionStorage.removeItem("eyis_admin_restore_tab");
      activateAdminTab(restoreTab);
    }
  } catch (_) {}

  // Deep-link handling for email verification links (e.g. /admin?tab=verification&verify_team=123)
  (function handleAdminDeepLinkParams() {
    try {
      const params = new URLSearchParams(window.location.search);
      const tabParam = (params.get("tab") || "").trim();
      const verifyTeamId = (params.get("verify_team") || "").trim();
      if (tabParam) {
        const targetTab = tabParam.startsWith("tab-") ? tabParam : `tab-${tabParam}`;
        activateAdminTab(targetTab);
      }
      if (verifyTeamId) {
        activateAdminTab("tab-verification");
        setTimeout(() => {
          const row = document.getElementById(`pendingTeamRow_${verifyTeamId}`);
          const verifyBtn = row
            ? row.querySelector('button[onclick*="verifyPendingTeam"]')
            : null;
          if (row) {
            row.scrollIntoView({ behavior: "smooth", block: "center" });
            row.style.outline = "2px solid #22c55e";
            row.style.backgroundColor = "rgba(34, 197, 94, 0.10)";
          }
          if (verifyBtn) {
            verifyPendingTeam(verifyBtn);
          } else {
            showAdminToast("This team is no longer in the Pending Verification queue (already approved, rejected, or deleted).", false);
          }
        }, 120);
      }
    } catch (_) {}
  })();

  // Approved Teams view switcher + Event & Search filtering
  window.switchApprovedTeamsView = function (view, btn) {
    document.querySelectorAll(".approved-view-btn").forEach((b) => {
      b.classList.remove("btn-primary");
      b.classList.add("btn-secondary");
    });
    if (btn) {
      btn.classList.remove("btn-secondary");
      btn.classList.add("btn-primary");
    }
    const byEventEl = document.getElementById("teamsByEventView");
    const byLotEl = document.getElementById("teamsByLotView");
    if (byEventEl && byLotEl) {
      if (view === "by-lot") {
        byEventEl.style.display = "none";
        byLotEl.style.display = "block";
      } else {
        byEventEl.style.display = "grid";
        byLotEl.style.display = "none";
      }
    }
  };

  function escapeHtmlText(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function applyApprovedTeamsFilters() {
    const searchInput = document.getElementById("teamSearchInput");
    const eventFilter = document.getElementById("approvedEventFilter");
    const q = searchInput ? searchInput.value.trim().toLowerCase() : "";
    const evId = eventFilter ? eventFilter.value : "all";

    // Filter By-Lot rows
    document.querySelectorAll(".team-row").forEach((row) => {
      const matchesQuery = !q || row.dataset.search.includes(q);
      const matchesEvent = evId === "all" || (row.dataset.eventIds || "").includes("," + evId + ",");
      row.style.display = matchesQuery && matchesEvent ? "" : "none";
    });

    // Filter By-Event cards & rows
    document.querySelectorAll(".approved-event-card").forEach((card) => {
      const cardMatchesEvent = evId === "all" || card.dataset.eventId === evId;
      if (!cardMatchesEvent) {
        card.style.display = "none";
        return;
      }
      card.style.display = "block";
      card.querySelectorAll(".approved-ev-row").forEach((row) => {
        const matchesQuery = !q || row.dataset.search.includes(q);
        row.style.display = matchesQuery ? "" : "none";
      });
    });
  }

  const searchInput = document.getElementById("teamSearchInput");
  if (searchInput) {
    searchInput.addEventListener("input", applyApprovedTeamsFilters);
  }
  const approvedEventFilter = document.getElementById("approvedEventFilter");
  if (approvedEventFilter) {
    approvedEventFilter.addEventListener("change", applyApprovedTeamsFilters);
  }

  // Edit participant name
  window.openEditParticipantModal = function (arg1, currentName, eventName) {
    const regId = arg1 && arg1.dataset ? arg1.dataset.regId : arg1;
    const pName = arg1 && arg1.dataset ? arg1.dataset.participantName : currentName;
    const evName = arg1 && arg1.dataset ? arg1.dataset.eventName : eventName;
    document.getElementById("editRegId").value = regId;
    document.getElementById("editPartNameInput").value = pName;
    document.getElementById("editPartEventLabel").textContent = "Event: " + evName;
    document.getElementById("editParticipantModal").classList.add("open");
  };

  window.submitParticipantEdit = async function () {
    const regId = document.getElementById("editRegId").value;
    const newName = document.getElementById("editPartNameInput").value.trim();
    const resp = await fetch("/admin/api/registrations/" + regId, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ participant_name: newName }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
      alert(data.error || "Failed to update participant name.");
      return;
    }
    const nameEl = document.getElementById("regName_" + regId);
    if (nameEl) nameEl.textContent = data.participant_name;
    const evEl = document.getElementById("regName_ev_" + regId);
    if (evEl) evEl.textContent = data.participant_name;
    const pendEl = document.getElementById("regName_pending_" + regId);
    if (pendEl) pendEl.textContent = data.participant_name;
    closeModal("editParticipantModal");
    showAdminToast("Participant name updated successfully.", false);
  };

  // Edit team college & department name
  window.openEditTeamCollegeDeptModal = function (btn) {
    if (!btn || !btn.dataset) return;
    document.getElementById("editCollegeDeptTeamId").value = btn.dataset.teamId || "";
    document.getElementById("editTeamCollegeNameInput").value = btn.dataset.college || "";
    document.getElementById("editTeamDeptNameInput").value = btn.dataset.dept || "";
    const errBox = document.getElementById("editCollegeDeptErrorBox");
    if (errBox) {
      errBox.style.display = "none";
      errBox.textContent = "";
    }
    document.getElementById("editTeamCollegeDeptModal").classList.add("open");
  };

  window.submitTeamCollegeDeptEdit = async function () {
    const teamId = document.getElementById("editCollegeDeptTeamId").value;
    const collegeName = document.getElementById("editTeamCollegeNameInput").value.trim().replace(/\s+/g, " ");
    const deptName = document.getElementById("editTeamDeptNameInput").value.trim().replace(/\s+/g, " ");
    const errBox = document.getElementById("editCollegeDeptErrorBox");
    const saveBtn = document.getElementById("saveTeamCollegeDeptBtn");

    if (collegeName.length < 3 || collegeName.length > 255) {
      errBox.textContent = "College name must be between 3 and 255 characters.";
      errBox.style.display = "block";
      return;
    }
    if (deptName.length < 2 || deptName.length > 255) {
      errBox.textContent = "Department name must be between 2 and 255 characters.";
      errBox.style.display = "block";
      return;
    }

    errBox.style.display = "none";
    const origText = saveBtn ? saveBtn.textContent : "Save Changes";
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving...";
    }

    try {
      const resp = await fetch(`/admin/api/teams/${encodeURIComponent(teamId)}/college-department`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          college_name: collegeName,
          department_name: deptName,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Failed to update college and department name.";
        errBox.style.display = "block";
        return;
      }

      document.querySelectorAll(`[data-team-college="${teamId}"]`).forEach((el) => {
        el.textContent = data.college_name;
      });
      document.querySelectorAll(`[data-team-dept="${teamId}"]`).forEach((el) => {
        el.textContent = data.department_name;
      });

      closeModal("editTeamCollegeDeptModal");
      showAdminToast("College and department name updated successfully! Reloading...", false);
      setTimeout(() => window.location.reload(), 700);
    } catch (_) {
      errBox.textContent = "Network error while updating college and department name.";
      errBox.style.display = "block";
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.textContent = origText;
      }
    }
  };

  // Verification Desk actions (2-Step Confirmation Modal Flow)
  let pendingApproveTeamInfo = null;

  window.verifyPendingTeam = function (arg1, collegeNameArg, totalAmountArg) {
    const isBtn = arg1 && arg1.dataset;
    const teamId = isBtn ? arg1.dataset.teamId : arg1;
    const collegeName = isBtn ? arg1.dataset.college : collegeNameArg;
    const deptName = isBtn ? (arg1.dataset.dept || "") : "";
    const email = isBtn ? (arg1.dataset.email || "") : "";
    const totalAmount = isBtn ? arg1.dataset.amount : totalAmountArg;
    const pax = isBtn ? (arg1.dataset.pax || "") : "";
    const receiptUrl = isBtn ? (arg1.dataset.receiptUrl || `/admin/files/receipt/${encodeURIComponent(teamId)}`) : `/admin/files/receipt/${encodeURIComponent(teamId)}`;

    pendingApproveTeamInfo = {
      teamId,
      collegeName,
      deptName,
      email,
      totalAmount,
      pax,
      receiptUrl,
    };

    const step1Modal = document.getElementById("approveTeamStep1Modal");
    if (!step1Modal) return;

    document.getElementById("approveTeamTargetId").value = teamId;
    document.getElementById("approveTeamDetailsBox").innerHTML = `
      <div><strong>College:</strong> ${escapeHtmlText(collegeName)}</div>
      ${deptName ? `<div><strong>Department:</strong> ${escapeHtmlText(deptName)}</div>` : ""}
      ${email ? `<div><strong>Team Leader Email:</strong> ${escapeHtmlText(email)}</div>` : ""}
      <div><strong>Fee Amount:</strong> ₹${escapeHtmlText(totalAmount)}${pax ? ` (${escapeHtmlText(pax)} pax)` : ""}</div>
    `;
    document.getElementById("approveTeamReceiptLink").href = receiptUrl;
    document.getElementById("approveTeamCheckReceipt").checked = false;
    document.getElementById("approveStep1ErrorBox").style.display = "none";
    step1Modal.classList.add("open");
  };

  window.proceedToApproveTeamStep2 = function () {
    const errBox = document.getElementById("approveStep1ErrorBox");
    const checked = document.getElementById("approveTeamCheckReceipt").checked;
    if (!checked) {
      errBox.textContent = "Please confirm that you have reviewed the uploaded payment screenshot (Payment SS) and participant details before continuing.";
      errBox.style.display = "block";
      return;
    }
    errBox.style.display = "none";
    closeModal("approveTeamStep1Modal");

    const info = pendingApproveTeamInfo || {};
    document.getElementById("approveTeamStep2Summary").innerHTML = `
      <div><strong>College:</strong> ${escapeHtmlText(info.collegeName || "")}</div>
      ${info.deptName ? `<div><strong>Department:</strong> ${escapeHtmlText(info.deptName)}</div>` : ""}
      <div><strong>Fee Amount:</strong> ₹${escapeHtmlText(info.totalAmount || "0")}</div>
    `;
    document.getElementById("approveStep2ErrorBox").style.display = "none";
    document.getElementById("approveTeamStep2Modal").classList.add("open");
  };

  window.executeApproveTeam = async function () {
    const teamId = document.getElementById("approveTeamTargetId").value;
    const errBox = document.getElementById("approveStep2ErrorBox");
    const btn = document.getElementById("executeApproveTeamBtn");

    errBox.style.display = "none";
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Approving...";

    try {
      const resp = await fetch(`/admin/api/teams/${encodeURIComponent(teamId)}/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      let data = {};
      try {
        data = await resp.json();
      } catch (_) {
        data = { success: false, error: `Server returned status ${resp.status}. Please refresh and try again.` };
      }
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Verification failed.";
        errBox.style.display = "block";
        return;
      }
      closeModal("approveTeamStep2Modal");
      alert(`Team Verified & Approved! Assigned Lot Number: ${data.lot_number}`);
      window.location.reload();
    } catch (err) {
      errBox.textContent = "Network error while verifying team. Please try again.";
      errBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  };

  // Admin Verification Alert Emails (Edit & Test — supports 2+ recipients)
  function updateAdminNotifBadge(email1, email2) {
    const badge = document.getElementById("adminNotifEmailStatusBadge");
    if (!badge) return;
    const activeCnt = (email1 ? 1 : 0) + (email2 ? 1 : 0);
    badge.textContent =
      activeCnt > 0
        ? `Alerts Active (${activeCnt} field${activeCnt > 1 ? "s" : ""})`
        : "Not Set";
    badge.className = "event-badge " + (activeCnt > 0 ? "badge-success" : "badge-warning");
  }

  window.saveAdminNotificationEmail = async function (btn) {
    const inp1 = document.getElementById("adminNotificationEmailInput");
    const inp2 = document.getElementById("adminNotificationEmail2Input");
    if (!inp1) return;
    const email1 = inp1.value.trim().toLowerCase();
    const email2 = inp2 ? inp2.value.trim().toLowerCase() : "";
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving...";
    }
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          admin_notification_email: email1,
          admin_notification_email_2: email2,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save admin notification emails.", true);
        return;
      }
      inp1.value = email1;
      if (inp2) inp2.value = email2;
      updateAdminNotifBadge(email1, email2);
      const configured = [email1, email2].filter(Boolean);
      showAdminToast(
        configured.length
          ? `Admin verification alert email(s) saved: ${configured.join(", ")}.`
          : "Admin verification alert emails cleared (alerts disabled).",
        false
      );
    } catch (_) {
      showAdminToast("Network error while saving admin notification emails.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  window.testAdminNotificationEmail = async function (btn) {
    const inp1 = document.getElementById("adminNotificationEmailInput");
    const inp2 = document.getElementById("adminNotificationEmail2Input");
    const email1 = inp1 ? inp1.value.trim().toLowerCase() : "";
    const email2 = inp2 ? inp2.value.trim().toLowerCase() : "";
    if (!email1 && !email2) {
      showAdminToast("Please enter at least one Admin Notification Email address first.", true);
      return;
    }
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Sending...";
    }
    try {
      const saveResp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          admin_notification_email: email1,
          admin_notification_email_2: email2,
        }),
      });
      const saveData = await saveResp.json();
      if (!saveResp.ok || !saveData.success) {
        showAdminToast(saveData.error || "Invalid notification email address.", true);
        return;
      }
      updateAdminNotifBadge(email1, email2);

      const resp = await fetch("/admin/api/test-admin-notification", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          admin_notification_email: email1,
          admin_notification_email_2: email2,
        }),
      });
      const data = await resp.json();
      showAdminToast(
        data.success ? (data.message || "Test verification alert sent.") : (data.error || "Failed to send test alert."),
        !data.success
      );
    } catch (_) {
      showAdminToast("Network error while sending test verification alert.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  // Multi-Team Checkbox Selection & Bulk Double Verification Approval
  let bulkPendingApproveItems = [];

  function getSelectedPendingTeamCheckboxes() {
    return Array.from(document.querySelectorAll(".pending-team-checkbox:checked"));
  }

  function updateBulkPendingSelectionUI() {
    const allChecks = Array.from(document.querySelectorAll(".pending-team-checkbox"));
    const selectedChecks = getSelectedPendingTeamCheckboxes();
    const count = selectedChecks.length;

    const countBadge = document.getElementById("bulkSelectedCountBadge");
    const approveBtn = document.getElementById("bulkApproveSelectedBtn");
    const clearBtn = document.getElementById("clearPendingSelectionBtn");
    const masterChk = document.getElementById("selectAllPendingTeams");

    if (countBadge) {
      countBadge.textContent = `${count} team(s) selected`;
      countBadge.className = "event-badge " + (count > 0 ? "badge-success" : "badge-warning");
    }
    if (approveBtn) {
      approveBtn.disabled = count === 0;
      approveBtn.textContent = `Approve Selected Teams (${count})`;
    }
    if (clearBtn) {
      clearBtn.disabled = count === 0;
    }
    if (masterChk) {
      masterChk.checked = allChecks.length > 0 && count === allChecks.length;
      masterChk.indeterminate = count > 0 && count < allChecks.length;
    }
  }

  window.toggleAllPendingTeams = function (masterChk) {
    const checked = !!(masterChk && masterChk.checked);
    document.querySelectorAll(".pending-team-checkbox").forEach((chk) => {
      chk.checked = checked;
    });
    updateBulkPendingSelectionUI();
  };

  window.onPendingTeamCheckboxChange = function () {
    updateBulkPendingSelectionUI();
  };

  window.clearPendingTeamSelection = function () {
    document.querySelectorAll(".pending-team-checkbox").forEach((chk) => {
      chk.checked = false;
    });
    const masterChk = document.getElementById("selectAllPendingTeams");
    if (masterChk) {
      masterChk.checked = false;
      masterChk.indeterminate = false;
    }
    updateBulkPendingSelectionUI();
  };

  window.openBulkApproveModal = function () {
    const selectedChecks = getSelectedPendingTeamCheckboxes();
    if (!selectedChecks.length) {
      showAdminToast("Please select at least one pending team using the checkboxes.", true);
      return;
    }

    bulkPendingApproveItems = selectedChecks.map((chk) => ({
      teamId: chk.dataset.teamId || chk.value,
      collegeName: chk.dataset.college || "",
      deptName: chk.dataset.dept || "",
      email: chk.dataset.email || "",
      totalAmount: Number(chk.dataset.amount || 0),
      pax: Number(chk.dataset.pax || 0),
      receiptUrl: chk.dataset.receiptUrl || `/admin/files/receipt/${encodeURIComponent(chk.value)}`,
    }));

    const totalPax = bulkPendingApproveItems.reduce((acc, item) => acc + item.pax, 0);
    const totalAmt = bulkPendingApproveItems.reduce((acc, item) => acc + item.totalAmount, 0);

    document.getElementById("bulkApproveStep1Title").textContent =
      `Verification 1 of 2: Review ${bulkPendingApproveItems.length} Selected Team(s) & Payment SS`;
    document.getElementById("bulkApproveSummaryBanner").innerHTML =
      `<strong>Selected Teams:</strong> ${bulkPendingApproveItems.length} &nbsp;·&nbsp; ` +
      `<strong>Total Participants:</strong> ${totalPax} &nbsp;·&nbsp; ` +
      `<strong>Total Fee:</strong> ₹${totalAmt}`;

    const rowsHtml = bulkPendingApproveItems
      .map(
        (item, idx) => `
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid rgba(59,130,246,0.16);">
            <div style="min-width:220px;flex:1;">
              <div><strong>${idx + 1}. ${escapeHtmlText(item.collegeName)}</strong></div>
              <div style="font-size:0.82rem;" class="text-accent">${escapeHtmlText(item.deptName)}</div>
              <div style="font-size:0.8rem;color:var(--text-secondary);">
                ${escapeHtmlText(item.email)} · ₹${escapeHtmlText(item.totalAmount)} (${escapeHtmlText(item.pax)} pax)
              </div>
            </div>
            <a href="${escapeHtmlText(item.receiptUrl)}" target="_blank" class="btn btn-primary btn-sm" style="padding:4px 10px;font-size:0.78rem;">
              View Payment SS
            </a>
          </div>
        `
      )
      .join("");

    document.getElementById("bulkApproveTeamsListBox").innerHTML = rowsHtml;
    document.getElementById("bulkApproveCheckReceiptLabel").textContent =
      `I have reviewed the uploaded payment screenshots (Payment SS), participant details, and fee amounts for all ${bulkPendingApproveItems.length} selected team(s).`;
    document.getElementById("bulkApproveCheckReceipt").checked = false;
    document.getElementById("bulkApproveStep1ErrorBox").style.display = "none";
    document.getElementById("bulkApproveStep1Modal").classList.add("open");
  };

  window.proceedToBulkApproveStep2 = function () {
    const errBox = document.getElementById("bulkApproveStep1ErrorBox");
    const checked = document.getElementById("bulkApproveCheckReceipt").checked;
    if (!checked) {
      errBox.textContent = "Please confirm that you have reviewed the uploaded payment screenshots (Payment SS) and participant details for all selected teams before continuing.";
      errBox.style.display = "block";
      return;
    }
    if (!bulkPendingApproveItems.length) {
      closeModal("bulkApproveStep1Modal");
      return;
    }

    errBox.style.display = "none";
    closeModal("bulkApproveStep1Modal");

    const summaryHtml = bulkPendingApproveItems
      .map(
        (item, idx) => `
          <div style="padding:4px 0;border-bottom:1px dashed rgba(59,130,246,0.16);">
            <strong>${idx + 1}. ${escapeHtmlText(item.collegeName)}</strong> (${escapeHtmlText(item.deptName)}) — ₹${escapeHtmlText(item.totalAmount)}
          </div>
        `
      )
      .join("");
    document.getElementById("bulkApproveStep2Summary").innerHTML = summaryHtml;
    document.getElementById("bulkApproveStep2ErrorBox").style.display = "none";
    document.getElementById("executeBulkApproveBtn").textContent =
      `Confirm Approve ${bulkPendingApproveItems.length} Team(s) & Assign Lots`;
    document.getElementById("bulkApproveStep2Modal").classList.add("open");
  };

  window.executeBulkApproveTeams = async function () {
    if (!bulkPendingApproveItems.length) return;
    const teamIds = bulkPendingApproveItems.map((item) => Number(item.teamId));
    const errBox = document.getElementById("bulkApproveStep2ErrorBox");
    const btn = document.getElementById("executeBulkApproveBtn");

    errBox.style.display = "none";
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Approving...";

    try {
      const resp = await fetch("/admin/api/teams/verify-bulk", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          team_ids: teamIds,
        }),
      });
      let data = {};
      try {
        data = await resp.json();
      } catch (_) {
        data = { success: false, error: `Server returned status ${resp.status}. Please refresh and try again.` };
      }
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Bulk verification failed.";
        errBox.style.display = "block";
        return;
      }

      closeModal("bulkApproveStep2Modal");
      const lotSummary = (data.approved_teams || [])
        .map((t) => `Lot #${t.lot_number}: ${t.college_name} (${t.department_name})`)
        .join("\n");
      alert(
        `Verified & Approved ${data.approved_count || teamIds.length} team(s)!\n\n${lotSummary}`
      );
      window.location.reload();
    } catch (_) {
      errBox.textContent = "Network error while approving selected teams. Please try again.";
      errBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  };

  window.rejectPendingTeam = async function (arg1, collegeNameArg) {
    const isBtn = arg1 && arg1.dataset;
    const teamId = isBtn ? arg1.dataset.teamId : arg1;
    const collegeName = isBtn ? arg1.dataset.college : collegeNameArg;

    const reason = prompt(`Enter rejection reason for "${collegeName}" (e.g., Invalid payment receipt):`, "Payment receipt or details could not be verified.");
    if (reason === null) return;
    try {
      const resp = await fetch(`/admin/api/teams/${encodeURIComponent(teamId)}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason.trim() }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Rejection failed.", true);
        return;
      }
      window.location.reload();
    } catch (err) {
      showAdminToast("Network error while rejecting team.", true);
    }
  };

  // Generic Reusable Double Verification Modal Controller
  let pendingDoubleDeleteConfig = null;

  window.openDoubleDeleteModal = function (config) {
    pendingDoubleDeleteConfig = config || {};
    const titleEl = document.getElementById("doubleDeleteStep1Title");
    const warnEl = document.getElementById("doubleDeleteWarningBox");
    const detailsEl = document.getElementById("doubleDeleteDetailsBox");
    const impactEl = document.getElementById("doubleDeleteImpactText");
    const ackEl = document.getElementById("doubleDeleteAckText");
    const chkEl = document.getElementById("doubleDeleteAckChk");
    const err1El = document.getElementById("doubleDeleteStep1Error");

    if (titleEl) titleEl.textContent = `Verification 1 of 2: ${pendingDoubleDeleteConfig.title || "Confirm Removal"}`;
    if (warnEl) {
      warnEl.innerHTML = `<strong>Warning:</strong> ${escapeHtmlText(
        pendingDoubleDeleteConfig.warningText || "You are about to permanently remove this item."
      )}`;
    }
    if (detailsEl) {
      const html = pendingDoubleDeleteConfig.detailsHtml || "";
      detailsEl.innerHTML = html;
      detailsEl.style.display = html ? "grid" : "none";
    }
    if (impactEl) {
      impactEl.textContent =
        pendingDoubleDeleteConfig.impactText || "This action will permanently remove the selected item.";
    }
    if (ackEl) {
      ackEl.textContent =
        pendingDoubleDeleteConfig.ackText || "I understand this removal is permanent and cannot be undone.";
    }
    if (chkEl) chkEl.checked = false;
    if (err1El) err1El.style.display = "none";

    const m1 = document.getElementById("doubleDeleteStep1Modal");
    if (m1) m1.classList.add("open");
  };

  window.proceedToDoubleDeleteStep2 = function () {
    const chkEl = document.getElementById("doubleDeleteAckChk");
    const err1El = document.getElementById("doubleDeleteStep1Error");
    if (!chkEl || !chkEl.checked) {
      if (err1El) {
        err1El.textContent = "Please check the acknowledgement box to continue to Verification 2.";
        err1El.style.display = "block";
      }
      return;
    }
    if (err1El) err1El.style.display = "none";
    closeModal("doubleDeleteStep1Modal");

    const cfg = pendingDoubleDeleteConfig || {};
    const step2TitleEl = document.getElementById("doubleDeleteStep2Title");
    const finalBoxEl = document.getElementById("doubleDeleteFinalCheckBox");
    const phraseEl = document.getElementById("confirmDoubleDeletePhrase");
    const err2El = document.getElementById("doubleDeleteStep2Error");
    const execBtn = document.getElementById("executeDoubleDeleteBtn");

    if (step2TitleEl) {
      step2TitleEl.textContent = `Verification 2 of 2: ${cfg.step2Title || "Final Permanent Deletion"}`;
    }
    if (finalBoxEl) {
      finalBoxEl.innerHTML = `<strong>Final Check:</strong> ${escapeHtmlText(
        cfg.finalCheckText || "This item will be permanently removed. This action cannot be undone."
      )}`;
    }
    if (phraseEl) phraseEl.value = "";
    if (err2El) err2El.style.display = "none";
    if (execBtn) {
      execBtn.disabled = false;
      execBtn.textContent = cfg.buttonText || "Permanently Delete";
    }

    const m2 = document.getElementById("doubleDeleteStep2Modal");
    if (m2) m2.classList.add("open");
    if (phraseEl) setTimeout(() => phraseEl.focus(), 40);
  };

  window.executeDoubleDelete = async function () {
    const cfg = pendingDoubleDeleteConfig;
    const phraseEl = document.getElementById("confirmDoubleDeletePhrase");
    const err2El = document.getElementById("doubleDeleteStep2Error");
    const execBtn = document.getElementById("executeDoubleDeleteBtn");
    const phrase = (phraseEl ? phraseEl.value : "").trim().toUpperCase();

    if (phrase !== "DELETE") {
      if (err2El) {
        err2El.textContent = "Please type DELETE exactly to confirm permanent removal.";
        err2El.style.display = "block";
      }
      return;
    }
    if (!cfg || typeof cfg.onConfirm !== "function") {
      closeModal("doubleDeleteStep2Modal");
      return;
    }

    if (err2El) err2El.style.display = "none";
    const origBtnText = cfg.buttonText || "Permanently Delete";
    if (execBtn) {
      execBtn.disabled = true;
      execBtn.textContent = "Removing...";
    }

    try {
      const result = await cfg.onConfirm({
        confirm_acknowledged: true,
        confirm_phrase: phrase,
      });
      if (result && result.ok === false) {
        if (err2El) {
          err2El.textContent = result.error || "Removal failed.";
          err2El.style.display = "block";
        }
        return;
      }
      closeModal("doubleDeleteStep2Modal");
      pendingDoubleDeleteConfig = null;
    } catch (err) {
      if (err2El) {
        err2El.textContent = (err && err.message) || "Network error while removing item.";
        err2El.style.display = "block";
      }
    } finally {
      if (execBtn) {
        execBtn.disabled = false;
        execBtn.textContent = origBtnText;
      }
    }
  };

  window.deleteUnverifiedTeam = function (arg1, emailArg) {
    const isBtn = arg1 && arg1.dataset;
    const teamId = isBtn ? arg1.dataset.teamId : arg1;
    const email = isBtn ? arg1.dataset.email : emailArg;

    openDoubleDeleteModal({
      title: "Delete Rejected Registration",
      warningText: "You are about to permanently delete this rejected team registration.",
      detailsHtml: `<div><strong>Team Leader Email:</strong> ${escapeHtmlText(email || "")}</div>`,
      impactText:
        "Deleting this rejected entry will permanently remove its registration record and uploaded receipt/PPT files, freeing the Team Leader email to register again.",
      ackText: "I understand this rejected registration and its uploaded files will be permanently deleted.",
      finalCheckText: `Rejected registration for "${email || "this team"}" will be permanently deleted.`,
      buttonText: "Permanently Delete Entry",
      onConfirm: async (payload) => {
        const resp = await fetch(`/admin/api/teams/${encodeURIComponent(teamId)}`, {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          return { ok: false, error: data.error || "Delete failed." };
        }
        window.location.reload();
        return { ok: true };
      },
    });
  };

  // Remove Approved Team (Double Confirmation Modal Flow)
  window.openRemoveApprovedTeamModal = function (arg1, lotArg, collegeArg, deptArg, emailArg) {
    const isBtn = arg1 && arg1.dataset;
    const teamId = isBtn ? arg1.dataset.teamId : arg1;
    const lotNo = isBtn ? arg1.dataset.lot : lotArg;
    const collegeName = isBtn ? arg1.dataset.college : collegeArg;
    const deptName = isBtn ? arg1.dataset.dept : deptArg;
    const email = isBtn ? arg1.dataset.email : emailArg;

    document.getElementById("removeTeamTargetId").value = teamId;
    document.getElementById("removeTeamDetailsBox").innerHTML = `
      <div><strong>Lot Number:</strong> ${escapeHtmlText(lotNo)}</div>
      <div><strong>College:</strong> ${escapeHtmlText(collegeName)}</div>
      <div><strong>Department:</strong> ${escapeHtmlText(deptName)}</div>
      <div><strong>Coordinator / Team Leader Email:</strong> ${escapeHtmlText(email)}</div>
    `;
    const chk = document.getElementById("removeTeamAckChk");
    const err1 = document.getElementById("removeTeamStep1Error");
    if (chk) chk.checked = false;
    if (err1) err1.style.display = "none";
    document.getElementById("removeTeamStep1Modal").classList.add("open");
  };

  window.proceedToRemoveTeamStep2 = function () {
    const chk = document.getElementById("removeTeamAckChk");
    const err1 = document.getElementById("removeTeamStep1Error");
    if (!chk || !chk.checked) {
      if (err1) {
        err1.textContent = "Please check the acknowledgement box to continue to Confirmation 2.";
        err1.style.display = "block";
      }
      return;
    }
    if (err1) err1.style.display = "none";
    closeModal("removeTeamStep1Modal");
    document.getElementById("confirmRemoveTeamPhrase").value = "";
    document.getElementById("removeTeamErrorBox").style.display = "none";
    document.getElementById("removeTeamStep2Modal").classList.add("open");
  };

  window.executeRemoveApprovedTeam = async function () {
    const teamId = document.getElementById("removeTeamTargetId").value;
    const phrase = document.getElementById("confirmRemoveTeamPhrase").value.trim().toUpperCase();
    const errBox = document.getElementById("removeTeamErrorBox");
    const btn = document.getElementById("executeRemoveTeamBtn");

    if (phrase !== "DELETE") {
      errBox.textContent = "Please type DELETE exactly to confirm permanent removal.";
      errBox.style.display = "block";
      return;
    }

    errBox.style.display = "none";
    btn.disabled = true;
    btn.textContent = "Removing...";

    try {
      const resp = await fetch(`/admin/api/teams/${teamId}`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm_acknowledged: true, confirm_phrase: phrase }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Failed to remove team.";
        errBox.style.display = "block";
        return;
      }
      closeModal("removeTeamStep2Modal");
      showAdminToast("Approved team removed successfully. Reloading...", false);
      setTimeout(() => window.location.reload(), 700);
    } catch (e) {
      errBox.textContent = "Network error while removing team.";
      errBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = "Permanently Remove Team";
    }
  };

  // Delete All Teams (Dual Verification Modal Flow)
  window.openDeleteAllTeamsModal = function () {
    const chk = document.getElementById("deleteAllTeamsAckChk");
    const err1 = document.getElementById("deleteAllTeamsStep1Error");
    if (chk) chk.checked = false;
    if (err1) err1.style.display = "none";
    document.getElementById("deleteAllTeamsStep1Modal").classList.add("open");
  };

  window.proceedToDeleteAllTeamsStep2 = function () {
    const chk = document.getElementById("deleteAllTeamsAckChk");
    const err1 = document.getElementById("deleteAllTeamsStep1Error");
    if (!chk || !chk.checked) {
      if (err1) {
        err1.textContent = "Please check the acknowledgement box to continue to Verification 2.";
        err1.style.display = "block";
      }
      return;
    }
    if (err1) err1.style.display = "none";
    closeModal("deleteAllTeamsStep1Modal");
    document.getElementById("confirmDeleteAllTeamsPhrase").value = "";
    document.getElementById("deleteAllTeamsErrorBox").style.display = "none";
    document.getElementById("deleteAllTeamsStep2Modal").classList.add("open");
  };

  window.executeDeleteAllTeams = async function () {
    const phrase = document.getElementById("confirmDeleteAllTeamsPhrase").value.trim().toUpperCase();
    const errBox = document.getElementById("deleteAllTeamsErrorBox");
    const btn = document.getElementById("executeDeleteAllTeamsBtn");

    if (phrase !== "DELETE ALL TEAMS") {
      errBox.textContent = "Please type DELETE ALL TEAMS exactly to confirm permanent deletion.";
      errBox.style.display = "block";
      return;
    }

    errBox.style.display = "none";
    btn.disabled = true;
    btn.textContent = "Deleting All Teams...";

    try {
      const resp = await fetch("/admin/api/teams/delete-all", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirm_acknowledged: true,
          confirm_phrase: phrase,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Failed to delete all teams.";
        errBox.style.display = "block";
        return;
      }
      closeModal("deleteAllTeamsStep2Modal");
      showAdminToast(`Deleted ${data.deleted_count} team(s) successfully. Reloading...`, false);
      setTimeout(() => window.location.reload(), 800);
    } catch (e) {
      errBox.textContent = "Network error while deleting teams.";
      errBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = "Permanently Delete All Teams";
    }
  };

  // Save global settings & WhatsApp group link
  function syncWhatsappLinkInputs(val, badge) {
    const inp1 = document.getElementById("verificationWhatsappLinkInput");
    const inp2 = document.getElementById("settingWhatsappGroupLink");
    if (inp1) inp1.value = val;
    if (inp2) inp2.value = val;
    if (badge) {
      const hasLink = !!val.trim();
      badge.textContent = hasLink ? "Active Link Set" : "Link Not Set";
      badge.className = "event-badge " + (hasLink ? "badge-success" : "badge-warning");
    }
  }

  window.saveWhatsappGroupLink = async function (btn) {
    const inp = document.getElementById("verificationWhatsappLinkInput");
    const badge = document.getElementById("waLinkStatusBadge");
    if (!inp) return;
    let link = inp.value.trim();
    if (link && !/^https?:\/\//i.test(link)) {
      link = "https://" + link;
    }
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving...";
    }
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ whatsapp_group_link: link }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save WhatsApp link.", true);
        return;
      }
      syncWhatsappLinkInputs(link, badge);
      showAdminToast(
        link
          ? "Event WhatsApp group link saved! Approved teams will see the Join WhatsApp popup."
          : "WhatsApp group link cleared.",
        false
      );
    } catch (_) {
      showAdminToast("Network error while saving WhatsApp group link.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  window.saveGlobalSettings = async function () {
    const waEl = document.getElementById("settingWhatsappGroupLink");
    const badge = document.getElementById("waLinkStatusBadge");
    let waLink = waEl ? waEl.value.trim() : "";
    if (waLink && !/^https?:\/\//i.test(waLink)) {
      waLink = "https://" + waLink;
    }
    const upiIdEl = document.getElementById("settingPaymentUpiId");
    const payeeEl = document.getElementById("settingPaymentPayeeName");
    const upiMcEl = document.getElementById("settingPaymentUpiMc");
    const valTimEl = document.getElementById("settingValedictoryTiming");
    const valVenEl = document.getElementById("settingValedictoryVenue");
    const homeGreetingEl = document.getElementById("settingHomeGreetingTitle");
    const homeVenueEl = document.getElementById("settingHomeVenue");
    const homeDisplayDateEl = document.getElementById("settingHomeDisplayDate");
    const homeDisplayTimeEl = document.getElementById("settingHomeDisplayTime");
    const homeInviteMsgEl = document.getElementById("settingHomeInvitationMessage");
    const eventCoordNameEl = document.getElementById("settingEventCoordinatorName");
    const eventCoordPhoneEl = document.getElementById("settingEventCoordinatorPhone");
    const payload = {
      event_date: document.getElementById("settingEventDate").value,
      valedictory_timing: valTimEl ? valTimEl.value.trim() : "",
      valedictory_venue: valVenEl ? valVenEl.value.trim() : "",
      whatsapp_group_link: waLink,
      home_greeting_title: homeGreetingEl ? homeGreetingEl.value.trim() : "",
      home_venue: homeVenueEl ? homeVenueEl.value.trim() : "",
      home_display_date: homeDisplayDateEl ? homeDisplayDateEl.value.trim() : "",
      home_display_time: homeDisplayTimeEl ? homeDisplayTimeEl.value.trim() : "",
      home_invitation_message: homeInviteMsgEl ? homeInviteMsgEl.value.trim() : "",
      event_coordinator_name: eventCoordNameEl ? eventCoordNameEl.value.trim() : "",
      event_coordinator_phone: eventCoordPhoneEl ? eventCoordPhoneEl.value.trim() : "",
      overall_rules: document.getElementById("settingOverallRules").value,
      payment_instructions: document.getElementById("settingPaymentInstructions").value,
      payment_upi_id: upiIdEl ? upiIdEl.value.trim() : "",
      payment_payee_name: payeeEl ? payeeEl.value.trim() : "",
      payment_upi_mc: upiMcEl ? upiMcEl.value.trim() : "",
    };
    const resp = await fetch("/admin/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (data.success) {
      syncWhatsappLinkInputs(waLink, badge);
    }
    showAdminToast(data.success ? "Global settings updated." : (data.error || "Update failed."), !data.success);
  };

  // Add new event
  window.addNewEvent = async function () {
    const name = document.getElementById("newEventName").value.trim();
    const maxParticipants = parseInt(document.getElementById("newEventMaxParticipants").value, 10);
    const rules = document.getElementById("newEventRules").value.trim();
    const newPrelimsVenueEl = document.getElementById("newEventPrelimsVenue");
    const newPrelimsEl = document.getElementById("newEventPrelimsTiming");
    const newHasPrelimsEl = document.getElementById("newEventHasPrelims");
    const payload = {
      name,
      max_participants: maxParticipants,
      venue: document.getElementById("newEventVenue").value.trim(),
      prelims_venue: newPrelimsVenueEl ? newPrelimsVenueEl.value.trim() : "",
      prelims_timing: newPrelimsEl ? newPrelimsEl.value.trim() : "",
      timing: document.getElementById("newEventTiming").value.trim(),
      coordinator_name: document.getElementById("newEventCoordName").value.trim(),
      coordinator_phone: document.getElementById("newEventCoordPhone").value.trim(),
      rules,
      requires_ppt: document.getElementById("newEventRequiresPpt").checked,
      has_prelims: newHasPrelimsEl ? newHasPrelimsEl.checked : false,
    };
    if (!name) {
      showAdminToast("Please enter an Event Title.", true);
      return;
    }
    if (!maxParticipants || maxParticipants < 1 || maxParticipants > 20) {
      showAdminToast("Max Participants must be between 1 and 20.", true);
      return;
    }
    if (!rules) {
      showAdminToast("Please enter Event Rules.", true);
      return;
    }
    const resp = await fetch("/admin/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
      showAdminToast(data.error || "Failed to add event.", true);
      return;
    }
    showAdminToast(`Event "${name}" added! Updating all sections...`, false);
    setTimeout(() => window.location.reload(), 700);
  };

  // Save event details
  window.saveEventDetails = async function (eventId, btn) {
    const card = btn.closest(".event-editor-card");
    const name = card.querySelector(".ev-name").value.trim();
    const maxParticipants = parseInt(card.querySelector(".ev-max-participants").value, 10);
    const rules = card.querySelector(".ev-rules").value.trim();
    const preVenueInp = card.querySelector(".ev-prelims-venue");
    const preInp = card.querySelector(".ev-prelims-timing");
    const preChk = card.querySelector(".ev-has-prelims");
    const payload = {
      name,
      max_participants: maxParticipants,
      requires_ppt: card.querySelector(".ev-requires-ppt").checked,
      has_prelims: preChk ? preChk.checked : false,
      venue: card.querySelector(".ev-venue").value,
      prelims_venue: preVenueInp ? preVenueInp.value.trim() : "",
      prelims_timing: preInp ? preInp.value.trim() : "",
      timing: card.querySelector(".ev-timing").value,
      coordinator_name: card.querySelector(".ev-coord-name").value,
      coordinator_phone: card.querySelector(".ev-coord-phone").value,
      rules,
    };
    const resp = await fetch("/admin/api/events/" + eventId, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
      showAdminToast(data.error || "Save failed.", true);
      return;
    }
    showAdminToast("Event details updated across all dashboards! Reloading...", false);
    setTimeout(() => window.location.reload(), 700);
  };

  document.querySelectorAll(".ev-has-prelims").forEach((chk) => {
    chk.addEventListener("change", function () {
      const card = this.closest(".event-editor-card");
      const badge = card ? card.querySelector(".ev-prelims-badge") : null;
      if (badge) badge.style.display = this.checked ? "" : "none";
    });
  });

  // Bulk enable/disable Prelims across all events
  window.bulkSetPrelims = async function (enabled, btn) {
    const actionLabel = enabled ? "enable Prelims for ALL events" : "disable Prelims for ALL events";
    if (!confirm(`Are you sure you want to ${actionLabel}?`)) return;
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Updating...";
    }
    try {
      const resp = await fetch("/admin/api/events/bulk-prelims", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: !!enabled }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to update prelims status.", true);
        return;
      }
      document.querySelectorAll(".event-editor-card").forEach((card) => {
        const chk = card.querySelector(".ev-has-prelims");
        const badge = card.querySelector(".ev-prelims-badge");
        if (chk) chk.checked = !!enabled;
        if (badge) badge.style.display = enabled ? "" : "none";
      });
      showAdminToast(
        enabled
          ? "Prelims enabled for all events! Set each event's Prelims Venue & Timing and save."
          : "Prelims disabled for all events.",
        false
      );
    } catch (_) {
      showAdminToast("Network error while updating prelims setting.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  // Save all event cards at once
  window.saveAllEvents = async function (btn) {
    const cards = Array.from(document.querySelectorAll(".event-editor-card"));
    if (!cards.length) {
      showAdminToast("No events available to update.", true);
      return;
    }
    const eventsPayload = [];
    for (const card of cards) {
      const eventId = card.dataset.eventId;
      const name = card.querySelector(".ev-name").value.trim();
      const maxParticipants = parseInt(card.querySelector(".ev-max-participants").value, 10);
      const rules = card.querySelector(".ev-rules").value.trim();
      if (!name || name.length < 2) {
        showAdminToast("Every event must have a valid Event Title (at least 2 characters).", true);
        return;
      }
      if (!maxParticipants || maxParticipants < 1 || maxParticipants > 20) {
        showAdminToast(`Max Participants for "${name}" must be between 1 and 20.`, true);
        return;
      }
      if (!rules) {
        showAdminToast(`Event Rules for "${name}" cannot be empty.`, true);
        return;
      }
      const preVenueInp = card.querySelector(".ev-prelims-venue");
      const preInp = card.querySelector(".ev-prelims-timing");
      const preChk = card.querySelector(".ev-has-prelims");
      eventsPayload.push({
        id: eventId,
        name,
        max_participants: maxParticipants,
        requires_ppt: card.querySelector(".ev-requires-ppt").checked,
        has_prelims: preChk ? preChk.checked : false,
        venue: card.querySelector(".ev-venue").value,
        prelims_venue: preVenueInp ? preVenueInp.value.trim() : "",
        prelims_timing: preInp ? preInp.value.trim() : "",
        timing: card.querySelector(".ev-timing").value,
        coordinator_name: card.querySelector(".ev-coord-name").value,
        coordinator_phone: card.querySelector(".ev-coord-phone").value,
        rules,
      });
    }

    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving All...";
    }
    try {
      const resp = await fetch("/admin/api/events/bulk", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ events: eventsPayload }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to update all events.", true);
        return;
      }
      showAdminToast(`All ${data.updated_count} events updated across all dashboards! Reloading...`, false);
      setTimeout(() => window.location.reload(), 700);
    } catch (e) {
      showAdminToast("Network error while saving all events.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  // Edit all event rules in one modal
  window.openEditAllRulesModal = function () {
    const container = document.getElementById("allEventRulesContainer");
    const errBox = document.getElementById("allEventRulesErrorBox");
    if (!container) return;
    container.innerHTML = "";
    if (errBox) {
      errBox.style.display = "none";
      errBox.textContent = "";
    }

    const cards = Array.from(document.querySelectorAll(".event-editor-card"));
    if (!cards.length) {
      showAdminToast("No events found to edit.", true);
      return;
    }

    cards.forEach((card) => {
      const evId = card.dataset.eventId;
      const evTitle = card.querySelector(".ev-name").value.trim() || "Event";
      const evRules = card.querySelector(".ev-rules").value;

      const wrap = document.createElement("div");
      wrap.className = "form-group sub-panel-box";
      wrap.style.marginBottom = "0";
      wrap.style.padding = "12px";

      const label = document.createElement("label");
      label.className = "form-label";
      label.textContent = evTitle + " — Rules *";
      label.setAttribute("for", "bulkRuleInput_" + evId);

      const textarea = document.createElement("textarea");
      textarea.id = "bulkRuleInput_" + evId;
      textarea.className = "form-control bulk-ev-rule-input";
      textarea.dataset.eventId = evId;
      textarea.dataset.eventName = evTitle;
      textarea.rows = 4;
      textarea.value = evRules;

      wrap.appendChild(label);
      wrap.appendChild(textarea);
      container.appendChild(wrap);
    });

    document.getElementById("editAllEventRulesModal").classList.add("open");
  };

  window.saveAllEventRules = async function (btn) {
    const errBox = document.getElementById("allEventRulesErrorBox");
    const inputs = Array.from(document.querySelectorAll(".bulk-ev-rule-input"));
    const rulesPayload = [];
    for (const ta of inputs) {
      const val = ta.value.trim();
      if (!val) {
        errBox.textContent = `Rules for "${ta.dataset.eventName}" cannot be empty.`;
        errBox.style.display = "block";
        ta.focus();
        return;
      }
      rulesPayload.push({ id: ta.dataset.eventId, rules: val });
    }
    errBox.style.display = "none";

    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Updating...";
    }
    try {
      const resp = await fetch("/admin/api/events/bulk-rules", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rules: rulesPayload }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Failed to update event rules.";
        errBox.style.display = "block";
        return;
      }
      // Sync updated rules back into the per-event editor cards too
      rulesPayload.forEach((item) => {
        const card = document.querySelector(`.event-editor-card[data-event-id="${item.id}"]`);
        if (card) {
          const ta = card.querySelector(".ev-rules");
          if (ta) ta.value = item.rules;
        }
      });
      closeModal("editAllEventRulesModal");
      showAdminToast(`All ${data.updated_count} event rules updated successfully! Reloading...`, false);
      setTimeout(() => window.location.reload(), 700);
    } catch (e) {
      errBox.textContent = "Network error while updating event rules.";
      errBox.style.display = "block";
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  // Delete event
  window.deleteEvent = function (arg1, eventNameArg) {
    const isBtn = arg1 && arg1.dataset;
    const eventId = isBtn ? arg1.dataset.eventId : arg1;
    const eventName = isBtn ? arg1.dataset.eventName : eventNameArg;

    openDoubleDeleteModal({
      title: "Delete Event",
      warningText: "You are about to permanently delete this symposium event.",
      detailsHtml: `<div><strong>Event Name:</strong> ${escapeHtmlText(eventName || "")}</div>`,
      impactText:
        "Deleting this event will remove it from the website, registration page, schedule, and reports (blocked if participant registrations exist).",
      ackText: `I understand "${eventName || "this event"}" will be permanently deleted.`,
      finalCheckText: `Event "${eventName || "this event"}" will be permanently deleted.`,
      buttonText: "Permanently Delete Event",
      onConfirm: async (payload) => {
        const resp = await fetch("/admin/api/events/" + encodeURIComponent(eventId), {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          return { ok: false, error: data.error || "Could not delete event." };
        }
        showAdminToast(`Event "${eventName}" deleted.`, false);
        setTimeout(() => window.location.reload(), 700);
        return { ok: true };
      },
    });
  };

  // Colleges & Departments
  window.filterDepartmentsList = function () {
    const sel = document.getElementById("deptCollegeFilter");
    if (!sel) return;
    const cid = sel.value;
    document.querySelectorAll(".dept-item-row").forEach((row) => {
      row.style.display = row.dataset.collegeId === cid ? "flex" : "none";
    });
  };
  filterDepartmentsList();

  window.addCollege = async function () {
    const name = document.getElementById("newCollegeName").value.trim();
    if (!name) return;
    const resp = await fetch("/admin/api/colleges", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await resp.json();
    if (!data.success) {
      showAdminToast(data.error, true);
      return;
    }
    window.location.reload();
  };

  window.renameCollege = async function (arg1, oldNameArg) {
    const isBtn = arg1 && arg1.dataset;
    const id = isBtn ? arg1.dataset.id : arg1;
    const oldName = isBtn ? arg1.dataset.name : oldNameArg;
    const name = prompt("Rename college:", oldName);
    if (!name || name.trim() === oldName) return;
    const resp = await fetch("/admin/api/colleges/" + encodeURIComponent(id), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    const data = await resp.json();
    if (!data.success) {
      showAdminToast(data.error, true);
      return;
    }
    window.location.reload();
  };

  window.deleteCollege = function (arg1, nameArg) {
    const isBtn = arg1 && arg1.dataset;
    const id = isBtn ? arg1.dataset.id : arg1;
    const name = isBtn ? arg1.dataset.name : nameArg;

    openDoubleDeleteModal({
      title: "Delete College",
      warningText: "You are about to permanently delete this college and all of its departments.",
      detailsHtml: `<div><strong>College Name:</strong> ${escapeHtmlText(name || "")}</div>`,
      impactText:
        "This will remove the college and cascade-delete all departments listed under it from the registration directory.",
      ackText: `I understand "${name || "this college"}" and all its departments will be permanently deleted.`,
      finalCheckText: `College "${name || "this college"}" and all its departments will be permanently deleted.`,
      buttonText: "Permanently Delete College",
      onConfirm: async (payload) => {
        const resp = await fetch("/admin/api/colleges/" + encodeURIComponent(id), {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          return { ok: false, error: data.error || "Could not delete college." };
        }
        window.location.reload();
        return { ok: true };
      },
    });
  };

  window.addDepartment = async function () {
    const collegeId = document.getElementById("deptCollegeFilter").value;
    const name = document.getElementById("newDeptName").value.trim();
    if (!collegeId || !name) return;
    const resp = await fetch("/admin/api/departments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ college_id: collegeId, name }),
    });
    const data = await resp.json();
    if (!data.success) {
      showAdminToast(data.error, true);
      return;
    }
    window.location.reload();
  };

  window.renameDepartment = async function (arg1, oldNameArg) {
    const isBtn = arg1 && arg1.dataset;
    const id = isBtn ? arg1.dataset.id : arg1;
    const oldName = isBtn ? arg1.dataset.name : oldNameArg;
    const name = prompt("Rename department:", oldName);
    if (!name || name.trim() === oldName) return;
    const resp = await fetch("/admin/api/departments/" + encodeURIComponent(id), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    const data = await resp.json();
    if (!data.success) {
      showAdminToast(data.error, true);
      return;
    }
    window.location.reload();
  };

  window.deleteDepartment = function (arg1, nameArg) {
    const isBtn = arg1 && arg1.dataset;
    const id = isBtn ? arg1.dataset.id : arg1;
    const name = isBtn ? arg1.dataset.name : nameArg;

    openDoubleDeleteModal({
      title: "Delete Department",
      warningText: "You are about to permanently delete this department.",
      detailsHtml: `<div><strong>Department Name:</strong> ${escapeHtmlText(name || "")}</div>`,
      impactText: "This will remove the department from the selected college in the registration directory.",
      ackText: `I understand department "${name || "this department"}" will be permanently deleted.`,
      finalCheckText: `Department "${name || "this department"}" will be permanently deleted.`,
      buttonText: "Permanently Delete Department",
      onConfirm: async (payload) => {
        const resp = await fetch("/admin/api/departments/" + encodeURIComponent(id), {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          return { ok: false, error: data.error || "Could not delete department." };
        }
        window.location.reload();
        return { ok: true };
      },
    });
  };

  // Winners & Certificates
  function gatherWinnersPayload() {
    const winners = {};
    document.querySelectorAll(".winner-event-block").forEach((block) => {
      const evId = block.dataset.eventId;
      const selects = block.querySelectorAll(".winner-select");
      if (!selects.length) return;
      winners[evId] = {};
      selects.forEach((sel) => {
        winners[evId][sel.dataset.rank] = sel.value || null;
      });
    });
    return winners;
  }

  window.saveWinners = async function (silent) {
    const resp = await fetch("/admin/api/winners", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ winners: gatherWinnersPayload() }),
    });
    const data = await resp.json();
    if (!silent || !data.success) {
      showAdminToast(data.success ? "Winner selections saved." : (data.error || "Failed to save winners."), !data.success);
    }
    return data.success;
  };

  let _certZipBusy = false;

  function setCertZipButtonsDisabled(disabled, activeBtn, busyLabel) {
    document.querySelectorAll(".cert-zip-action-btn").forEach((btn) => {
      if (disabled) {
        if (!btn.dataset.origLabel) btn.dataset.origLabel = btn.textContent;
        btn.disabled = true;
        if (activeBtn && btn === activeBtn && busyLabel) {
          btn.textContent = busyLabel;
        }
      } else {
        btn.disabled = false;
        if (btn.dataset.origLabel) {
          btn.textContent = btn.dataset.origLabel;
        }
      }
    });
  }

  function updateCertZipProgressUI(visible, pct, title, subtext) {
    const box = document.getElementById("certZipProgressBox");
    const txt = document.getElementById("certZipProgressText");
    const pctEl = document.getElementById("certZipProgressPct");
    const bar = document.getElementById("certZipProgressBar");
    const sub = document.getElementById("certZipProgressSubtext");
    if (!box) return;
    box.style.display = visible ? "block" : "none";
    if (!visible) return;
    const safePct = Math.max(0, Math.min(100, Number(pct) || 0));
    if (txt && title !== undefined) txt.textContent = title;
    if (pctEl) pctEl.textContent = `${safePct}%`;
    if (bar) bar.style.width = `${safePct}%`;
    if (sub && subtext !== undefined) sub.textContent = subtext;
  }

  function triggerHiddenFileDownload(url, filename) {
    const a = document.createElement("a");
    a.href = url;
    if (filename) a.download = filename;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => a.remove(), 1500);
  }

  async function startCertificateZipDownload({
    teamId = "all",
    type = "all",
    includeReceipt = false,
    receiptDate = "",
    triggerBtn = null,
    title = "Generating ZIP archive...",
  }) {
    if (_certZipBusy) {
      showAdminToast("A certificate ZIP export is already in progress. Please wait.", true);
      return;
    }
    _certZipBusy = true;
    setCertZipButtonsDisabled(true, triggerBtn, "Generating ZIP...");
    updateCertZipProgressUI(true, 0, title, "Saving selections & preparing team data...");

    try {
      const prepResp = await fetch("/admin/certificates/prepare-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          team_id: teamId,
          type: type,
          include_receipt: !!includeReceipt,
          receipt_date: receiptDate || "",
        }),
      });
      const prepData = await prepResp.json().catch(() => ({}));
      if (!prepResp.ok || !prepData.success || !prepData.job_id) {
        throw new Error(prepData.error || "Could not start ZIP generation.");
      }

      const jobId = prepData.job_id;
      while (true) {
        await new Promise((resolve) => setTimeout(resolve, 400));
        const stResp = await fetch(`/admin/certificates/zip-status/${encodeURIComponent(jobId)}`, {
          cache: "no-store",
        });
        const stData = await stResp.json().catch(() => ({}));
        if (!stResp.ok || !stData.success) {
          throw new Error(stData.error || "Failed to check ZIP generation progress.");
        }

        if (stData.status === "running") {
          const total = Number(stData.total) || 0;
          const completed = Number(stData.completed) || 0;
          const countLabel = total > 0 ? `${completed} / ${total} PDFs` : "Preparing...";
          updateCertZipProgressUI(
            true,
            stData.percent || 0,
            `${title} (${countLabel})`,
            stData.current_label || ""
          );
          continue;
        }

        if (stData.status === "ready") {
          const mb = ((Number(stData.file_size_bytes) || 0) / (1024 * 1024)).toFixed(2);
          updateCertZipProgressUI(
            true,
            100,
            `ZIP Ready — ${stData.cert_count} PDFs across ${stData.team_count} team(s) (${mb} MB)`,
            `Downloading ${stData.download_name || "archive.zip"}...`
          );
          triggerHiddenFileDownload(
            `/admin/certificates/zip-download/${encodeURIComponent(jobId)}`,
            stData.download_name || ""
          );
          showAdminToast(
            `ZIP ready: ${stData.cert_count} PDFs (${mb} MB) for ${stData.team_count} team(s).`,
            false
          );
          setTimeout(() => {
            if (!_certZipBusy) updateCertZipProgressUI(false);
          }, 3500);
          return;
        }

        throw new Error(stData.error || "ZIP generation failed.");
      }
    } catch (err) {
      updateCertZipProgressUI(false);
      showAdminToast((err && err.message) ? err.message : "Failed to generate ZIP archive.", true);
    } finally {
      _certZipBusy = false;
      setCertZipButtonsDisabled(false);
    }
  }

  window.downloadAllWinnersCertsZip = async function (btn) {
    const hasWinner = Array.from(document.querySelectorAll(".winner-select")).some((sel) => !!sel.value);
    if (!hasWinner) {
      showAdminToast("Please select at least one event winner (1st, 2nd, or 3rd Place) before downloading winners certificates.", true);
      return;
    }
    const ok = await window.saveWinners(true);
    if (!ok) return;
    await startCertificateZipDownload({
      teamId: "all",
      type: "winners",
      includeReceipt: false,
      triggerBtn: btn,
      title: "Generating All Events Winners Certificates ZIP",
    });
  };

  window.downloadAllParticipationCertsZip = async function (btn) {
    const ok = await window.saveWinners(true);
    if (!ok) return;
    await startCertificateZipDownload({
      teamId: "all",
      type: "participation",
      includeReceipt: false,
      triggerBtn: btn,
      title: "Generating All Teams Participation Certificates ZIP",
    });
  };

  window.downloadAllParticipationWithReceiptsZip = async function (btn) {
    const ok = await window.saveWinners(true);
    if (!ok) return;
    await window.saveReceiptDate(true);
    await startCertificateZipDownload({
      teamId: "all",
      type: "participation",
      includeReceipt: true,
      receiptDate: getReceiptDateValue(),
      triggerBtn: btn,
      title: "Generating All Teams Participation + Payment Receipts ZIP",
    });
  };

  window.downloadAllCertsZip = async function (btn) {
    const ok = await window.saveWinners(true);
    if (!ok) return;
    await startCertificateZipDownload({
      teamId: "all",
      type: "all",
      includeReceipt: false,
      triggerBtn: btn,
      title: "Generating All Colleges Certificates ZIP",
    });
  };

  window.downloadSelectedTeamZip = async function (btn) {
    const sel = document.getElementById("zipTeamSelect");
    if (!sel || !sel.value) return;
    const ok = await window.saveWinners(true);
    if (!ok) return;
    const incReceipt = !!document.getElementById("zipIncludeReceiptCheck")?.checked;
    if (incReceipt) await window.saveReceiptDate(true);
    await startCertificateZipDownload({
      teamId: sel.value,
      type: "all",
      includeReceipt: incReceipt,
      receiptDate: incReceipt ? getReceiptDateValue() : "",
      triggerBtn: btn,
      title: "Generating Team Certificates ZIP",
    });
  };

  window.downloadSelectedTeamParticipationZip = async function (btn) {
    const sel = document.getElementById("zipTeamSelect");
    if (!sel || !sel.value) return;
    const ok = await window.saveWinners(true);
    if (!ok) return;
    const incReceipt = !!document.getElementById("zipIncludeReceiptCheck")?.checked;
    if (incReceipt) await window.saveReceiptDate(true);
    await startCertificateZipDownload({
      teamId: sel.value,
      type: "participation",
      includeReceipt: incReceipt,
      receiptDate: incReceipt ? getReceiptDateValue() : "",
      triggerBtn: btn,
      title: "Generating Team Participation Certificates ZIP",
    });
  };

  window.downloadWinnersListPdf = async function () {
    const ok = await window.saveWinners(true);
    if (!ok) return;
    window.location.href = "/admin/reports/winners-pdf";
  };

  window.downloadParticipationsListPdf = async function () {
    const ok = await window.saveWinners(true);
    if (!ok) return;
    window.location.href = "/admin/reports/participations-pdf";
  };

  window.copyFeedbackShareUrl = async function () {
    const inp = document.getElementById("shareFeedbackUrlInput");
    if (!inp) return;
    const url = inp.value;
    try {
      await navigator.clipboard.writeText(url);
      showAdminToast("Feedback URL copied to clipboard: " + url, false);
    } catch (_) {
      inp.select();
      document.execCommand("copy");
      showAdminToast("Feedback URL copied: " + url, false);
    }
  };

  // Auto-sync SMTP Port <-> Security Mode so 465 always pairs with SSL and 587 with STARTTLS
  const smtpPortEl = document.getElementById("smtpPort");
  const smtpSecEl = document.getElementById("smtpSecurity");
  if (smtpPortEl && smtpSecEl) {
    smtpPortEl.addEventListener("input", function () {
      const p = this.value.trim();
      if (p === "465") smtpSecEl.value = "ssl";
      else if (p === "587") smtpSecEl.value = "starttls";
    });
    smtpSecEl.addEventListener("change", function () {
      if (this.value === "ssl" && (!smtpPortEl.value.trim() || smtpPortEl.value.trim() === "587")) {
        smtpPortEl.value = "465";
      } else if (this.value === "starttls" && (!smtpPortEl.value.trim() || smtpPortEl.value.trim() === "465")) {
        smtpPortEl.value = "587";
      }
    });
  }

  window.toggleMailTransportFields = function () {
    const sel = document.getElementById("mailTransport");
    const smtpBox = document.getElementById("smtpOnlyFields");
    const apiBox = document.getElementById("httpsApiKeyFields");
    const whBox = document.getElementById("httpsWebhookFields");
    if (!sel) return;
    const mode = sel.value;
    if (smtpBox) smtpBox.style.display = mode === "smtp" ? "" : "none";
    if (apiBox) apiBox.style.display = (mode === "brevo" || mode === "resend") ? "" : "none";
    if (whBox) whBox.style.display = mode === "webhook" ? "" : "none";
  };
  toggleMailTransportFields();

  window.saveSmtpSettings = async function (silent) {
    const trEl = document.getElementById("mailTransport");
    const apiEl = document.getElementById("mailApiKey");
    const whUrlEl = document.getElementById("mailWebhookUrl");
    const whSecEl = document.getElementById("mailWebhookSecret");
    const payload = {
      mail_transport: trEl ? trEl.value : "smtp",
      mail_api_key: apiEl ? apiEl.value.trim() : "",
      mail_webhook_url: whUrlEl ? whUrlEl.value.trim() : "",
      mail_webhook_secret: whSecEl ? whSecEl.value.trim() : "",
      smtp_host: document.getElementById("smtpHost").value,
      smtp_port: document.getElementById("smtpPort").value,
      smtp_security: document.getElementById("smtpSecurity").value,
      smtp_username: document.getElementById("smtpUsername").value,
      smtp_password: document.getElementById("smtpPassword").value,
      smtp_from_name: document.getElementById("smtpFromName").value,
    };
    const resp = await fetch("/admin/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!silent) {
      showAdminToast(data.success ? "Mail settings saved." : (data.error || "Failed to save mail settings."), !data.success);
    }
    return data.success;
  };

  window.testSmtpConnection = async function () {
    const btn = document.getElementById("testSmtpBtn");
    const box = document.getElementById("smtpTestFeedback");
    btn.disabled = true;
    btn.textContent = "Testing...";
    box.style.display = "none";

    try {
      await window.saveSmtpSettings(true);
      const resp = await fetch("/admin/api/test-smtp", { method: "POST" });
      const data = await resp.json();
      box.className = "alert " + (data.success ? "alert-success" : "alert-error");
      box.textContent = data.success ? data.message : (data.error || "SMTP connection test failed.");
      box.style.display = "block";
    } catch (e) {
      box.className = "alert alert-error";
      box.textContent = "Network error while testing SMTP connection.";
      box.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = "Test SMTP Connection";
    }
  };

  function getEffectivePublishExtraName() {
    const fileInp = document.getElementById("publishExtraFile");
    const nameInp = document.getElementById("publishExtraFileName");
    const file = fileInp && fileInp.files && fileInp.files[0];
    if (!file) return "";
    const orig = file.name || "attachment";
    const dotIdx = orig.lastIndexOf(".");
    const ext = dotIdx > 0 ? orig.slice(dotIdx + 1) : "";
    const custom = nameInp ? nameInp.value.trim() : "";
    if (!custom) return orig;
    if (ext && !custom.includes(".")) return `${custom}.${ext}`;
    return custom;
  }

  window.onPublishExtraFileChange = function () {
    const fileInp = document.getElementById("publishExtraFile");
    const clearBtn = document.getElementById("clearPublishExtraFileBtn");
    const hasFile = !!(fileInp && fileInp.files && fileInp.files.length > 0);
    if (clearBtn) clearBtn.style.display = hasFile ? "inline-flex" : "none";
    window.updatePublishScopePreview();
  };

  window.clearPublishExtraFile = function () {
    const fileInp = document.getElementById("publishExtraFile");
    const nameInp = document.getElementById("publishExtraFileName");
    const clearBtn = document.getElementById("clearPublishExtraFileBtn");
    if (fileInp) fileInp.value = "";
    if (nameInp) nameInp.value = "";
    if (clearBtn) clearBtn.style.display = "none";
    window.updatePublishScopePreview();
  };

  window.uploadSignature = async function (role) {
    const isHod = role === "hod";
    const fileInp = document.getElementById(isHod ? "hodSigInput" : "principalSigInput");
    const uploadBtn = document.getElementById(isHod ? "uploadHodSigBtn" : "uploadPrincipalSigBtn");
    const removeBtn = document.getElementById(isHod ? "removeHodSigBtn" : "removePrincipalSigBtn");
    const previewImg = document.getElementById(isHod ? "hodSigPreview" : "principalSigPreview");
    const emptyTxt = document.getElementById(isHod ? "hodSigEmptyText" : "principalSigEmptyText");
    const badge = document.getElementById(isHod ? "hodSigBadge" : "principalSigBadge");
    const label = isHod ? "HOD" : "Principal";

    if (!fileInp || !fileInp.files || !fileInp.files.length) {
      showAdminToast(`Please choose a ${label} signature image first.`, true);
      return;
    }

    const origText = uploadBtn.textContent;
    uploadBtn.disabled = true;
    uploadBtn.textContent = "Enhancing...";

    const fd = new FormData();
    fd.append("signature_image", fileInp.files[0]);

    try {
      const resp = await fetch(`/admin/api/signature/${encodeURIComponent(role)}`, {
        method: "POST",
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || `Failed to upload ${label} signature.`, true);
        return;
      }
      if (previewImg) {
        previewImg.src = data.preview_url;
        previewImg.style.display = "";
      }
      if (emptyTxt) emptyTxt.style.display = "none";
      if (removeBtn) removeBtn.style.display = "";
      if (badge) {
        badge.textContent = "Uploaded";
        badge.className = "event-badge badge-success";
      }
      fileInp.value = "";
      showAdminToast(`${label} signature enhanced (${data.width}×${data.height}px) and saved!`, false);
    } catch (_) {
      showAdminToast(`Network error while uploading ${label} signature.`, true);
    } finally {
      uploadBtn.disabled = false;
      uploadBtn.textContent = origText;
    }
  };

  window.removeSignature = function (role) {
    const isHod = role === "hod";
    const label = isHod ? "HOD" : "Principal";
    const removeBtn = document.getElementById(isHod ? "removeHodSigBtn" : "removePrincipalSigBtn");
    const previewImg = document.getElementById(isHod ? "hodSigPreview" : "principalSigPreview");
    const emptyTxt = document.getElementById(isHod ? "hodSigEmptyText" : "principalSigEmptyText");
    const badge = document.getElementById(isHod ? "hodSigBadge" : "principalSigBadge");

    openDoubleDeleteModal({
      title: `Remove ${label} Signature`,
      warningText: `You are about to remove the uploaded ${label} certificate signature.`,
      detailsHtml: `<div><strong>Signature Role:</strong> ${escapeHtmlText(label)}</div>`,
      impactText: `Removing this signature will delete the image file and omit the ${label} signature from generated certificates until re-uploaded.`,
      ackText: `I understand the ${label} signature image will be permanently removed.`,
      finalCheckText: `The uploaded ${label} signature image will be permanently deleted.`,
      buttonText: `Permanently Remove ${label} Signature`,
      onConfirm: async (payload) => {
        if (removeBtn) removeBtn.disabled = true;
        try {
          const resp = await fetch(`/admin/api/signature/${encodeURIComponent(role)}`, {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            return { ok: false, error: data.error || `Failed to remove ${label} signature.` };
          }
          if (previewImg) {
            previewImg.src = "";
            previewImg.style.display = "none";
          }
          if (emptyTxt) emptyTxt.style.display = "";
          if (removeBtn) removeBtn.style.display = "none";
          if (badge) {
            badge.textContent = "Not Uploaded";
            badge.className = "event-badge badge-warning";
          }
          showAdminToast(`${label} signature removed.`, false);
          return { ok: true };
        } finally {
          if (removeBtn) removeBtn.disabled = false;
        }
      },
    });
  };

  function getReceiptDateValue() {
    const inp = document.getElementById("receiptDateInput");
    const val = inp ? inp.value.trim() : "";
    return val || "07.01.2027";
  }

  window.saveReceiptDate = async function (silent) {
    const receiptDate = getReceiptDateValue();
    const inp = document.getElementById("receiptDateInput");
    if (inp) inp.value = receiptDate;
    const btn = document.getElementById("saveReceiptDateBtn");
    if (btn && !silent) btn.disabled = true;
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ receipt_date: receiptDate }),
      });
      const data = await resp.json();
      if (!silent) {
        showAdminToast(
          data.success ? `Receipt date saved (${receiptDate}).` : (data.error || "Failed to save receipt date."),
          !data.success
        );
      }
      return !!data.success;
    } catch (_) {
      if (!silent) showAdminToast("Network error while saving receipt date.", true);
      return false;
    } finally {
      if (btn && !silent) btn.disabled = false;
    }
  };

  window.resetReceiptDateDefault = function () {
    const inp = document.getElementById("receiptDateInput");
    if (inp) inp.value = "07.01.2027";
    window.saveReceiptDate(false);
  };

  window.previewSamplePaymentReceipt = function () {
    const d = encodeURIComponent(getReceiptDateValue());
    window.open(`/admin/payment-receipt/preview?receipt_date=${d}`, "_blank");
  };

  window.previewSelectedTeamReceipt = function () {
    const sel = document.getElementById("receiptZipTeamSelect");
    if (!sel || !sel.value) return;
    const d = encodeURIComponent(getReceiptDateValue());
    window.open(`/admin/payment-receipt/preview?team_id=${encodeURIComponent(sel.value)}&receipt_date=${d}`, "_blank");
  };

  async function downloadZipBlobSafe(url, fallbackName, btn) {
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Generating ZIP...";
    }
    try {
      const resp = await fetch(url);
      if (!resp.ok) {
        const errText = await resp.text();
        throw new Error(errText || `Download failed (HTTP ${resp.status}).`);
      }
      const cd = resp.headers.get("Content-Disposition") || "";
      const match = cd.match(/filename\*?=(?:UTF-8''|")?([^\";]+)/i);
      const fname = match ? decodeURIComponent(match[1].replace(/\"/g, "").trim()) : fallbackName;
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      triggerHiddenFileDownload(objUrl, fname);
      setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      showAdminToast(`Downloaded ${fname}.`, false);
    } catch (err) {
      showAdminToast((err && err.message) ? err.message : "Failed to download ZIP.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  }

  window.downloadAllPaymentReceiptsZip = async function (btn) {
    await window.saveReceiptDate(true);
    const d = encodeURIComponent(getReceiptDateValue());
    await downloadZipBlobSafe(
      `/admin/payment-receipts/download-zip?team_id=all&receipt_date=${d}`,
      "All_Teams_Generated_Payment_Receipts.zip",
      btn
    );
  };

  window.downloadSelectedTeamReceiptZip = async function (btn) {
    const sel = document.getElementById("receiptZipTeamSelect");
    if (!sel || !sel.value) return;
    await window.saveReceiptDate(true);
    const d = encodeURIComponent(getReceiptDateValue());
    await downloadZipBlobSafe(
      `/admin/payment-receipts/download-zip?team_id=${encodeURIComponent(sel.value)}&receipt_date=${d}`,
      "Team_Payment_Receipt.zip",
      btn
    );
  };

  window.syncPublishTeamUploadRows = function () {
    const targetEl = document.getElementById("publishTargetTeam");
    const targetVal = targetEl ? targetEl.value : "all";
    document.querySelectorAll(".publish-team-upload-row").forEach((row) => {
      const tid = row.dataset.teamId;
      row.style.display = (targetVal === "all" || targetVal === tid) ? "" : "none";
    });
  };

  function getSelectedTeamUploadCount() {
    const targetEl = document.getElementById("publishTargetTeam");
    const targetVal = targetEl ? targetEl.value : "all";
    let count = 0;
    document.querySelectorAll(".publish-team-file-input").forEach((inp) => {
      const tid = inp.dataset.teamId;
      if ((targetVal === "all" || targetVal === tid) && inp.files && inp.files.length > 0) {
        count += 1;
      }
    });
    return count;
  }

  window.onPublishTeamFilesChange = function () {
    let totalAny = 0;
    document.querySelectorAll(".publish-team-file-input").forEach((inp) => {
      const tid = inp.dataset.teamId;
      const hasFile = !!(inp.files && inp.files.length > 0);
      if (hasFile) totalAny += 1;
      const clr = document.querySelector(`.publish-team-clear-btn[data-team-id="${tid}"]`);
      if (clr) clr.style.display = hasFile ? "" : "none";
    });
    const badge = document.getElementById("publishTeamFilesCountBadge");
    const clrAll = document.getElementById("clearAllPublishTeamFilesBtn");
    if (badge) {
      badge.textContent = `${totalAny} team ${totalAny === 1 ? "file" : "files"}`;
      badge.className = "event-badge " + (totalAny > 0 ? "badge-success" : "");
    }
    if (clrAll) clrAll.style.display = totalAny > 0 ? "" : "none";
    window.updatePublishScopePreview();
  };

  window.clearPublishTeamFile = function (teamId) {
    const fInp = document.querySelector(`.publish-team-file-input[data-team-id="${teamId}"]`);
    const nInp = document.querySelector(`.publish-team-filename-input[data-team-id="${teamId}"]`);
    if (fInp) fInp.value = "";
    if (nInp) nInp.value = "";
    window.onPublishTeamFilesChange();
  };

  window.clearAllPublishTeamFiles = function () {
    document.querySelectorAll(".publish-team-file-input").forEach((inp) => { inp.value = ""; });
    document.querySelectorAll(".publish-team-filename-input").forEach((inp) => { inp.value = ""; });
    window.onPublishTeamFilesChange();
  };

  window.openPublishReceiptOnly = function (targetMode) {
    const scopeEl = document.getElementById("publishCertScope");
    const targetEl = document.getElementById("publishTargetTeam");
    const genChk = document.getElementById("publishIncludeGeneratedReceipt");
    const ssChk = document.getElementById("publishIncludeUploadedSS");
    const receiptSel = document.getElementById("receiptZipTeamSelect");

    if (scopeEl) scopeEl.value = "receipt_only";
    if (genChk) genChk.checked = true;
    if (ssChk) ssChk.checked = false;
    if (targetEl) {
      if (targetMode === "selected" && receiptSel && receiptSel.value) {
        targetEl.value = receiptSel.value;
      } else {
        targetEl.value = "all";
      }
    }
    applySavedMailTemplateOrDefault();
    window.syncPublishTeamUploadRows();
    window.updatePublishScopePreview();
    document.getElementById("publishStep1Modal").classList.add("open");
  };

  let publishSubjectEdited = false;
  let publishBodyEdited = false;

  function applySavedMailTemplateOrDefault() {
    const savedSubjEl = document.getElementById("savedPublishSubject");
    const savedBodyEl = document.getElementById("savedPublishBody");
    const subjInp = document.getElementById("publishCustomSubject");
    const bodyInp = document.getElementById("publishCustomBody");
    const savedSubj = savedSubjEl ? savedSubjEl.value.trim() : "";
    const savedBody = savedBodyEl ? savedBodyEl.value : "";

    publishSubjectEdited = Boolean(savedSubj);
    publishBodyEdited = Boolean(savedBody && savedBody.trim());
    if (subjInp && savedSubj) subjInp.value = savedSubj;
    if (bodyInp && savedBody && savedBody.trim()) bodyInp.value = savedBody;
  }

  window.savePublishMailTemplate = async function () {
    const subjInp = document.getElementById("publishCustomSubject");
    const bodyInp = document.getElementById("publishCustomBody");
    const savedSubjEl = document.getElementById("savedPublishSubject");
    const savedBodyEl = document.getElementById("savedPublishBody");
    const saveBtn = document.getElementById("savePublishMailTemplateBtn");

    const customSubj = subjInp ? subjInp.value.trim() : "";
    const customBody = bodyInp ? bodyInp.value : "";
    if (saveBtn) saveBtn.disabled = true;
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mail_custom_subject: customSubj,
          mail_custom_body: customBody,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save email subject & body.", true);
        return;
      }
      if (savedSubjEl) savedSubjEl.value = customSubj;
      if (savedBodyEl) savedBodyEl.value = customBody;
      publishSubjectEdited = Boolean(customSubj);
      publishBodyEdited = Boolean(customBody.trim());
      showAdminToast("Email subject & body saved as default template!", false);
    } catch (_) {
      showAdminToast("Network error while saving email template.", true);
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  };

  function getDefaultPublishMailTemplate(certScope, includeGeneratedReceipt, includeUploadedSS, extraName) {
    const modal = document.getElementById("publishStep1Modal");
    const evTitle = (modal && modal.dataset && modal.dataset.eventTitle) ? modal.dataset.eventTitle : "{event_title}";
    const participationOnly = certScope === "participation";
    const receiptOnly = certScope === "receipt_only";

    let subject;
    if (receiptOnly) {
      subject = `${evTitle} Official Payment Receipt | Lot #{lot_number} – {college_name}`;
    } else {
      const certLabel = participationOnly ? "Participation Certificates" : "Certificates";
      const receiptSuffix = (includeGeneratedReceipt || includeUploadedSS) ? " & Payment Receipt" : "";
      subject = `${evTitle} ${certLabel}${receiptSuffix} | Lot #{lot_number} – {college_name}`;
    }

    const extraPhrases = [];
    if (includeGeneratedReceipt) extraPhrases.push("official payment receipt (PDF)");
    if (includeUploadedSS) extraPhrases.push("uploaded payment screenshot (Payment SS)");
    if (extraName) extraPhrases.push(extraName);

    let introLine;
    if (receiptOnly) {
      const what = extraPhrases.length ? extraPhrases.join(" and ") : "official payment receipt (PDF)";
      introLine = `Please find attached your team's ${what} for {event_title}.\n\n`;
    } else {
      const certNoun = participationOnly ? "digital participation certificates" : "digital certificates";
      const alongPhrase = extraPhrases.length ? ` along with your ${extraPhrases.join(" and ")}` : "";
      introLine =
        `Please find attached the ${certNoun} for your team${alongPhrase}:\n\n` +
        `{participant_summary}\n\n`;
    }

    const body =
      `Dear Coordinator / Team Leader ({college_name} – {department_name}),\n\n` +
      `Greetings from the Department of Information Technology, Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar!\n\n` +
      `Thank you for participating in {event_title} — State Level Inter-Collegiate Meet (Lot Number: {lot_number}).\n` +
      introLine +
      `Attached Files:\n` +
      `{attachments_list}\n\n` +
      `Warm regards,\n` +
      `Organizing Committee — {event_title}\n` +
      `Department of Information Technology\n` +
      `Virudhunagar Hindu Nadars' Senthikumara Nadar College (Autonomous), Virudhunagar – 626001`;

    return { subject, body };
  }

  window.onPublishSubjectInput = function () {
    publishSubjectEdited = true;
    const subjInp = document.getElementById("publishCustomSubject");
    const previewEl = document.getElementById("publishStep2SubjectPreview");
    if (previewEl && subjInp) {
      previewEl.innerHTML = `<strong>Email Subject:</strong> ${escapeHtmlText(subjInp.value.trim() || "(Default)")}`;
    }
  };

  window.onPublishBodyInput = function () {
    publishBodyEdited = true;
  };

  window.resetPublishMailTemplate = async function () {
    const savedSubjEl = document.getElementById("savedPublishSubject");
    const savedBodyEl = document.getElementById("savedPublishBody");
    if (savedSubjEl) savedSubjEl.value = "";
    if (savedBodyEl) savedBodyEl.value = "";
    publishSubjectEdited = false;
    publishBodyEdited = false;
    window.updatePublishScopePreview();
    try {
      await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mail_custom_subject: "", mail_custom_body: "" }),
      });
      showAdminToast("Email subject & body reset to default.", false);
    } catch (_) {}
  };

  function getPublishButtonLabel(certScope, includeGeneratedReceipt, includeUploadedSS, extraName, teamFileCount) {
    const parts = [];
    if (certScope === "participation") {
      parts.push("Participation Certificates");
    } else if (certScope !== "receipt_only") {
      parts.push("Certificates");
    }
    if (includeGeneratedReceipt) parts.push("Official Receipt");
    if (includeUploadedSS) parts.push("Payment SS");
    if (teamFileCount > 0) parts.push("Team Files");
    if (extraName) parts.push("Uploaded File");
    return parts.length ? ("Send " + parts.join(" & ") + " Now") : "Send Email Now";
  }

  window.updatePublishScopePreview = function () {
    const scopeEl = document.getElementById("publishCertScope");
    const genChk = document.getElementById("publishIncludeGeneratedReceipt");
    const ssChk = document.getElementById("publishIncludeUploadedSS");
    const step1Box = document.getElementById("publishStep1Summary");
    const step2Box = document.getElementById("publishStep2Summary");
    const subjInp = document.getElementById("publishCustomSubject");
    const bodyInp = document.getElementById("publishCustomBody");
    const step2SubjBox = document.getElementById("publishStep2SubjectPreview");
    const btn = document.getElementById("executePublishBtn");

    const certScope = scopeEl ? scopeEl.value : "all";
    const participationOnly = certScope === "participation";
    const receiptOnly = certScope === "receipt_only";

    if (receiptOnly && genChk && !genChk.checked && !(ssChk && ssChk.checked)) {
      genChk.checked = true;
    }

    const includeGeneratedReceipt = genChk ? genChk.checked : true;
    const includeUploadedSS = ssChk ? ssChk.checked : false;
    const extraName = getEffectivePublishExtraName();
    const teamFileCount = getSelectedTeamUploadCount();

    const defaults = getDefaultPublishMailTemplate(certScope, includeGeneratedReceipt, includeUploadedSS, extraName);
    if (subjInp && !publishSubjectEdited) {
      subjInp.value = defaults.subject;
    }
    if (bodyInp && !publishBodyEdited) {
      bodyInp.value = defaults.body;
    }

    if (step1Box) {
      const items = [];
      if (participationOnly) {
        items.push(`<li><strong>Only Certificate of Participation</strong> (non-winning participants only; <code>{participant_summary}</code> still includes the Merit winner list)</li>`);
      } else if (!receiptOnly) {
        items.push(`<li>Official <strong>Certificate of Merit</strong> (1st / 2nd / 3rd Place winners only) &amp; <strong>Certificate of Participation</strong> (non-winning participants only)</li>`);
      }
      if (includeGeneratedReceipt) {
        items.push(`<li>Generated <strong>Official Payment Receipt (PDF)</strong> (Date: ${escapeHtmlText(getReceiptDateValue())})</li>`);
      }
      if (includeUploadedSS) {
        items.push(`<li>Team's <strong>Uploaded Payment SS</strong> (registration screenshot/PDF)</li>`);
      }
      if (!includeGeneratedReceipt && !includeUploadedSS) {
        items.push(`<li><strong>Payment Receipt / SS:</strong> <em>Not attached</em></li>`);
      }
      if (teamFileCount > 0) {
        items.push(`<li>Per-team uploaded file (e.g. Attendance Certificate): <strong>${teamFileCount} ${teamFileCount === 1 ? "team" : "teams"}</strong></li>`);
      }
      if (extraName) {
        items.push(`<li>Shared extra file: <strong>${escapeHtmlText(extraName)}</strong></li>`);
      }
      let leadText;
      if (receiptOnly) {
        leadText = "Each selected Team Leader will receive an email with:";
      } else if (participationOnly) {
        leadText = "First, your latest winner selections will be saved. Each selected Team Leader will receive an email with:";
      } else {
        leadText = "First, your latest winner selections will be saved. Each registered Team Leader will receive an email with:";
      }
      step1Box.innerHTML = `${leadText}<ul style="margin: 8px 0 0; padding-left: 18px;">${items.join("")}</ul>`;
    }

    if (step2Box) {
      const attParts = [];
      if (includeGeneratedReceipt) attParts.push("generated Official Payment Receipt (PDF)");
      if (includeUploadedSS) attParts.push("uploaded Payment SS");
      if (teamFileCount > 0) attParts.push(`per-team file (${teamFileCount} ${teamFileCount === 1 ? "team" : "teams"})`);
      if (extraName) attParts.push(`attached file <strong>${escapeHtmlText(extraName)}</strong>`);
      const attDesc = attParts.length ? `with ${attParts.join(" and ")}` : "<strong>without</strong> payment receipt attachments";
      if (receiptOnly) {
        step2Box.innerHTML = `<strong>Confirm Dispatch (Official Payment Receipt Only):</strong> This will generate Official Payment Receipt PDF(s) (Date: ${escapeHtmlText(getReceiptDateValue())}) and send emails ${attDesc} to the selected Team Leader email address(es).`;
      } else if (participationOnly) {
        step2Box.innerHTML = `<strong>Confirm Dispatch (Only Participation Certificates):</strong> This will generate <strong>ONLY Participation Certificate</strong> PDFs (excluding Merit/Winner certificates, while including the Merit list in <code>{participant_summary}</code>) and send emails ${attDesc} to the selected Team Leader email address(es).`;
      } else {
        step2Box.innerHTML = `<strong>Confirm Dispatch:</strong> This will generate PDF certificates and send emails ${attDesc} to the selected Team Leader email address(es).`;
      }
    }

    if (step2SubjBox) {
      const currentSubj = subjInp ? subjInp.value.trim() : defaults.subject;
      step2SubjBox.innerHTML = `<strong>Email Subject:</strong> ${escapeHtmlText(currentSubj || defaults.subject)}`;
    }

    if (btn) {
      btn.textContent = getPublishButtonLabel(certScope, includeGeneratedReceipt, includeUploadedSS, extraName, teamFileCount);
    }
  };

  window.openPublishStep1 = function () {
    const scopeEl = document.getElementById("publishCertScope");
    if (scopeEl && scopeEl.value === "receipt_only") {
      scopeEl.value = "all";
    }
    applySavedMailTemplateOrDefault();
    window.syncPublishTeamUploadRows();
    window.updatePublishScopePreview();
    document.getElementById("publishStep1Modal").classList.add("open");
  };

  window.proceedToPublishStep2 = async function () {
    const scopeEl = document.getElementById("publishCertScope");
    const certScope = scopeEl ? scopeEl.value : "all";
    if (certScope !== "receipt_only") {
      const saved = await saveWinners();
      if (!saved) return;
    }
    await window.saveReceiptDate(true);
    window.updatePublishScopePreview();
    closeModal("publishStep1Modal");
    document.getElementById("confirmPublishPhrase").value = "";
    document.getElementById("publishStatusOutput").style.display = "none";
    document.getElementById("publishStep2Modal").classList.add("open");
  };

  window.executePublishCertificates = async function () {
    const phrase = document.getElementById("confirmPublishPhrase").value.trim().toUpperCase();
    const targetTeam = document.getElementById("publishTargetTeam").value;
    const scopeEl = document.getElementById("publishCertScope");
    const genChk = document.getElementById("publishIncludeGeneratedReceipt");
    const ssChk = document.getElementById("publishIncludeUploadedSS");
    const extraFileInp = document.getElementById("publishExtraFile");
    const extraNameInp = document.getElementById("publishExtraFileName");
    const subjInp = document.getElementById("publishCustomSubject");
    const bodyInp = document.getElementById("publishCustomBody");

    const certScope = scopeEl ? scopeEl.value : "all";
    const includeGeneratedReceipt = genChk ? genChk.checked : true;
    const includeUploadedSS = ssChk ? ssChk.checked : false;
    const extraFile = extraFileInp && extraFileInp.files && extraFileInp.files[0];
    const extraFileName = extraNameInp ? extraNameInp.value.trim() : "";
    const customSubject = subjInp ? subjInp.value.trim() : "";
    const customBody = bodyInp ? bodyInp.value : "";
    const defaultBtnText = getPublishButtonLabel(
      certScope,
      includeGeneratedReceipt,
      includeUploadedSS,
      getEffectivePublishExtraName(),
      getSelectedTeamUploadCount()
    );
    const statusBox = document.getElementById("publishStatusOutput");
    const btn = document.getElementById("executePublishBtn");

    if (phrase !== "PUBLISH") {
      statusBox.className = "alert alert-error";
      statusBox.textContent = "Please type PUBLISH exactly to confirm.";
      statusBox.style.display = "block";
      return;
    }

    btn.disabled = true;
    btn.textContent = "Sending Emails...";
    statusBox.style.display = "none";

    const formData = new FormData();
    formData.append("team_id", targetTeam);
    formData.append("cert_scope", certScope);
    formData.append("include_generated_receipt", includeGeneratedReceipt ? "true" : "false");
    formData.append("include_uploaded_ss", includeUploadedSS ? "true" : "false");
    formData.append("receipt_date", getReceiptDateValue());
    formData.append("confirm_phrase", phrase);
    if (customSubject) {
      formData.append("custom_subject", customSubject);
    }
    if (customBody.trim()) {
      formData.append("custom_body", customBody);
    }
    if (extraFile) {
      formData.append("extra_file", extraFile);
      formData.append("extra_file_name", extraFileName);
    }
    document.querySelectorAll(".publish-team-file-input").forEach((inp) => {
      const tid = inp.dataset.teamId;
      if ((targetTeam === "all" || targetTeam === tid) && inp.files && inp.files[0]) {
        formData.append(`team_extra_file_${tid}`, inp.files[0]);
        const nameEl = document.querySelector(`.publish-team-filename-input[data-team-id="${tid}"]`);
        const customName = nameEl ? nameEl.value.trim() : "";
        if (customName) {
          formData.append(`team_extra_file_name_${tid}`, customName);
        }
      }
    });

    try {
      const resp = await fetch("/admin/api/send-certificates", {
        method: "POST",
        body: formData,
      });
      const data = await resp.json();
      if (!resp.ok) {
        statusBox.className = "alert alert-error";
        statusBox.textContent = data.error || "Dispatch failed.";
        statusBox.style.display = "block";
        return;
      }
      const skippedCount = Number(data.skipped_count || 0);
      statusBox.className = (data.failed_count === 0 && (data.sent_count > 0 || skippedCount === 0))
        ? "alert alert-success"
        : "alert alert-warning";
      statusBox.textContent = skippedCount > 0
        ? `Completed: ${data.sent_count} sent, ${skippedCount} skipped, ${data.failed_count} failed. Reloading logs...`
        : `Completed: ${data.sent_count} sent, ${data.failed_count} failed. Reloading logs...`;
      statusBox.style.display = "block";
      setTimeout(() => window.location.reload(), 1600);
    } catch (e) {
      statusBox.className = "alert alert-error";
      statusBox.textContent = "Network error while dispatching emails.";
      statusBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = defaultBtnText;
    }
  };

  // ---------------- Payment QR Auto-Cropper & Uploader ----------------
  const qrFileInput = document.getElementById("qrFileInput");
  const qrCropWorkspace = document.getElementById("qrCropWorkspace");
  const qrSourceCanvas = document.getElementById("qrSourceCanvas");
  const qrPreviewCanvas = document.getElementById("qrPreviewCanvas");
  const qrCropX = document.getElementById("qrCropX");
  const qrCropY = document.getElementById("qrCropY");
  const qrCropSize = document.getElementById("qrCropSize");

  let qrSelectedFile = null;
  let qrLoadedImage = null;
  let qrBox = { x: 0, y: 0, size: 100 };
  let qrDecodedUpi = { pa: "", pn: "", mc: "" };

  function parseUpiPayload(rawText) {
    if (!rawText || !/^upi:\/\/pay/i.test(rawText.trim())) return null;
    try {
      const url = new URL(rawText.trim());
      const pa = (url.searchParams.get("pa") || "").trim();
      const pn = (url.searchParams.get("pn") || "").trim();
      const mc = (url.searchParams.get("mc") || "").trim();
      if (!pa) return null;
      return { pa, pn, mc };
    } catch (_) {
      return null;
    }
  }

  async function tryDecodeUpiFromImage(img, cropRect) {
    try {
      const sx = cropRect ? Math.max(0, Math.round(cropRect.x)) : 0;
      const sy = cropRect ? Math.max(0, Math.round(cropRect.y)) : 0;
      const sw = cropRect ? Math.max(20, Math.round(cropRect.size)) : img.naturalWidth;
      const sh = cropRect ? Math.max(20, Math.round(cropRect.size)) : img.naturalHeight;

      const tmp = document.createElement("canvas");
      const targetDim = Math.min(720, Math.max(sw, sh));
      const scale = targetDim / Math.max(sw, sh);
      tmp.width = Math.max(1, Math.round(sw * scale));
      tmp.height = Math.max(1, Math.round(sh * scale));
      const ctx = tmp.getContext("2d");
      ctx.drawImage(img, sx, sy, sw, sh, 0, 0, tmp.width, tmp.height);

      if (typeof window.jsQR === "function") {
        const imgData = ctx.getImageData(0, 0, tmp.width, tmp.height);
        const code = window.jsQR(imgData.data, imgData.width, imgData.height, { inversionAttempts: "attemptBoth" });
        if (code && code.data) {
          const parsed = parseUpiPayload(code.data);
          if (parsed) return parsed;
        }
      }
      if ("BarcodeDetector" in window) {
        const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
        const found = await detector.detect(tmp);
        for (const item of found) {
          const parsed = parseUpiPayload(item.rawValue || "");
          if (parsed) return parsed;
        }
      }
    } catch (_) {}
    return null;
  }

  function renderQrCropCanvases() {
    if (!qrLoadedImage || !qrSourceCanvas || !qrPreviewCanvas) return;
    const iw = qrLoadedImage.naturalWidth;
    const ih = qrLoadedImage.naturalHeight;

    // Fit source preview into max 280x280
    const dispScale = Math.min(280 / iw, 280 / ih, 1);
    const dw = Math.max(1, Math.round(iw * dispScale));
    const dh = Math.max(1, Math.round(ih * dispScale));
    qrSourceCanvas.width = dw;
    qrSourceCanvas.height = dh;

    const sctx = qrSourceCanvas.getContext("2d");
    sctx.clearRect(0, 0, dw, dh);
    sctx.drawImage(qrLoadedImage, 0, 0, dw, dh);

    // Dim outside square crop
    const rx = qrBox.x * dispScale;
    const ry = qrBox.y * dispScale;
    const rs = qrBox.size * dispScale;
    sctx.fillStyle = "rgba(0, 0, 0, 0.55)";
    sctx.fillRect(0, 0, dw, ry);
    sctx.fillRect(0, ry + rs, dw, dh - (ry + rs));
    sctx.fillRect(0, ry, rx, rs);
    sctx.fillRect(rx + rs, ry, dw - (rx + rs), rs);

    sctx.strokeStyle = "#3b82f6";
    sctx.lineWidth = 2;
    sctx.strokeRect(rx, ry, rs, rs);

    // Render cropped QR-only preview
    const pctx = qrPreviewCanvas.getContext("2d");
    pctx.fillStyle = "#ffffff";
    pctx.fillRect(0, 0, 160, 160);
    pctx.drawImage(
      qrLoadedImage,
      qrBox.x,
      qrBox.y,
      qrBox.size,
      qrBox.size,
      8,
      8,
      144,
      144
    );
  }

  function syncSlidersFromBox() {
    if (!qrLoadedImage) return;
    const iw = qrLoadedImage.naturalWidth;
    const ih = qrLoadedImage.naturalHeight;
    const maxSide = Math.min(iw, ih);
    qrCropSize.min = String(Math.max(20, Math.round(maxSide * 0.15)));
    qrCropSize.max = String(maxSide);
    qrCropSize.value = String(Math.round(qrBox.size));

    qrCropX.max = String(Math.max(0, iw - qrBox.size));
    qrCropY.max = String(Math.max(0, ih - qrBox.size));
    qrCropX.value = String(Math.round(qrBox.x));
    qrCropY.value = String(Math.round(qrBox.y));
  }

  function clampQrBox() {
    if (!qrLoadedImage) return;
    const iw = qrLoadedImage.naturalWidth;
    const ih = qrLoadedImage.naturalHeight;
    qrBox.size = Math.max(20, Math.min(qrBox.size, Math.min(iw, ih)));
    qrBox.x = Math.max(0, Math.min(qrBox.x, iw - qrBox.size));
    qrBox.y = Math.max(0, Math.min(qrBox.y, ih - qrBox.size));
  }

  if (qrFileInput) {
    qrFileInput.addEventListener("change", async function () {
      if (!this.files || !this.files.length) return;
      const file = this.files[0];
      qrSelectedFile = file;

      const reader = new FileReader();
      reader.onload = async function (ev) {
        const img = new Image();
        img.onload = async function () {
          qrLoadedImage = img;
          const minSide = Math.min(img.naturalWidth, img.naturalHeight);
          qrBox = {
            x: Math.round((img.naturalWidth - minSide) / 2),
            y: Math.round((img.naturalHeight - minSide) / 2),
            size: minSide,
          };

          // Ask backend to auto-detect exact QR square
          try {
            const fd = new FormData();
            fd.append("qr_image", file);
            const resp = await fetch("/admin/api/qr-detect", { method: "POST", body: fd });
            const data = await resp.json();
            if (data.success && Array.isArray(data.crop_rect)) {
              const [l, t, r, b] = data.crop_rect;
              const side = Math.max(r - l, b - t);
              qrBox = { x: l, y: t, size: side };
            }
          } catch (_) {}

          clampQrBox();
          syncSlidersFromBox();
          renderQrCropCanvases();
          qrCropWorkspace.style.display = "block";

          qrDecodedUpi = { pa: "", pn: "", mc: "" };
          const decoded = (await tryDecodeUpiFromImage(img, qrBox)) || (await tryDecodeUpiFromImage(img, null));
          if (decoded) {
            qrDecodedUpi = decoded;
            const upiInp = document.getElementById("settingPaymentUpiId");
            const pnInp = document.getElementById("settingPaymentPayeeName");
            const mcInp = document.getElementById("settingPaymentUpiMc");
            if (upiInp && decoded.pa) upiInp.value = decoded.pa;
            if (pnInp && decoded.pn) pnInp.value = decoded.pn;
            if (mcInp) mcInp.value = decoded.mc || "";
            showAdminToast(`Detected UPI account from QR: ${decoded.pa}`, false);
          }
        };
        img.src = ev.target.result;
      };
      reader.readAsDataURL(file);
    });

    [qrCropX, qrCropY, qrCropSize].forEach((slider) => {
      slider.addEventListener("input", function () {
        qrBox.size = Number(qrCropSize.value);
        qrBox.x = Number(qrCropX.value);
        qrBox.y = Number(qrCropY.value);
        clampQrBox();
        syncSlidersFromBox();
        renderQrCropCanvases();
      });
    });

    // Drag square crop box directly on canvas
    let draggingQr = false;
    let dragStart = { px: 0, py: 0, bx: 0, by: 0 };
    qrSourceCanvas.addEventListener("pointerdown", function (e) {
      if (!qrLoadedImage) return;
      draggingQr = true;
      dragStart = { px: e.clientX, py: e.clientY, bx: qrBox.x, by: qrBox.y };
      qrSourceCanvas.setPointerCapture(e.pointerId);
    });
    qrSourceCanvas.addEventListener("pointermove", function (e) {
      if (!draggingQr || !qrLoadedImage) return;
      const dispScale = qrSourceCanvas.width / qrLoadedImage.naturalWidth;
      qrBox.x = dragStart.bx + (e.clientX - dragStart.px) / dispScale;
      qrBox.y = dragStart.by + (e.clientY - dragStart.py) / dispScale;
      clampQrBox();
      syncSlidersFromBox();
      renderQrCropCanvases();
    });
    qrSourceCanvas.addEventListener("pointerup", function () {
      draggingQr = false;
    });
  }

  window.cancelQrCrop = function () {
    qrCropWorkspace.style.display = "none";
    qrFileInput.value = "";
    qrSelectedFile = null;
    qrLoadedImage = null;
  };

  window.uploadCroppedQr = async function () {
    if (!qrSelectedFile) return;
    const btn = document.getElementById("saveQrBtn");
    btn.disabled = true;
    btn.textContent = "Saving...";

    const fd = new FormData();
    fd.append("qr_image", qrSelectedFile);
    fd.append(
      "crop_rect",
      JSON.stringify([
        Math.round(qrBox.x),
        Math.round(qrBox.y),
        Math.round(qrBox.x + qrBox.size),
        Math.round(qrBox.y + qrBox.size),
      ])
    );

    if (qrLoadedImage) {
      const decodedNow = (await tryDecodeUpiFromImage(qrLoadedImage, qrBox)) || qrDecodedUpi;
      if (decodedNow && decodedNow.pa) {
        qrDecodedUpi = decodedNow;
      }
    }
    const upiInp = document.getElementById("settingPaymentUpiId");
    const pnInp = document.getElementById("settingPaymentPayeeName");
    const mcInp = document.getElementById("settingPaymentUpiMc");
    const finalPa = (qrDecodedUpi.pa || (upiInp ? upiInp.value.trim() : "")).trim();
    const finalPn = (qrDecodedUpi.pn || (pnInp ? pnInp.value.trim() : "")).trim();
    const finalMc = (qrDecodedUpi.mc || (mcInp ? mcInp.value.trim() : "")).trim();
    if (finalPa) fd.append("upi_id", finalPa);
    if (finalPn) fd.append("payee_name", finalPn);
    if (finalMc) fd.append("upi_mc", finalMc);

    try {
      const resp = await fetch("/admin/api/qr-upload", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save QR code.", true);
        return;
      }
      if (upiInp && data.upi_id) upiInp.value = data.upi_id;
      if (pnInp && data.payee_name) pnInp.value = data.payee_name;
      if (mcInp && data.upi_mc) mcInp.value = data.upi_mc;
      document.getElementById("savedQrImg").src = data.qr_url;
      document.getElementById("savedQrPreviewWrap").style.display = "block";
      cancelQrCrop();
      showAdminToast(
        data.upi_id
          ? `Payment QR saved & linked to UPI ID: ${data.upi_id}`
          : "Payment QR code cropped and saved successfully.",
        false
      );
    } catch (e) {
      showAdminToast("Network error while uploading QR code.", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Save Cropped QR Code";
    }
  };

  window.deletePaymentQr = function () {
    openDoubleDeleteModal({
      title: "Remove Payment QR Code",
      warningText: "You are about to remove the active Payment QR code from the registration page.",
      detailsHtml: `<div><strong>Target:</strong> Active Registration Payment QR Image</div>`,
      impactText: "Participants will not see a custom QR code image on the registration page until a new QR is uploaded.",
      ackText: "I understand the active Payment QR code image will be permanently removed.",
      finalCheckText: "The active Payment QR code image will be permanently deleted.",
      buttonText: "Permanently Remove QR Code",
      onConfirm: async (payload) => {
        const resp = await fetch("/admin/api/qr-upload", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          return { ok: false, error: data.error || "Failed to remove Payment QR code." };
        }
        document.getElementById("savedQrPreviewWrap").style.display = "none";
        document.getElementById("savedQrImg").src = "";
        showAdminToast("Payment QR code removed.", false);
        return { ok: true };
      },
    });
  };

  // ---------------- Event Feedback Permission & Reader ----------------
  window.toggleFeedbackPermission = async function (btn) {
    const currentlyEnabled = btn.dataset.enabled === "true";
    const targetState = !currentlyEnabled;
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Updating...";

    try {
      const resp = await fetch("/admin/api/feedback/permission", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: targetState }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Could not update feedback permission.", true);
        btn.textContent = origText;
        return;
      }

      const enabled = !!data.feedback_enabled;
      btn.dataset.enabled = enabled ? "true" : "false";
      btn.className = "btn " + (enabled ? "btn-danger" : "btn-success");
      btn.textContent = enabled ? "Disable Team Feedback" : "Allow Team Feedback";

      const badge = document.getElementById("feedbackPermBadge");
      if (badge) {
        badge.textContent = enabled ? "Permission: ENABLED" : "Permission: DISABLED";
        badge.className = "event-badge " + (enabled ? "badge-success" : "badge-danger");
      }

      const statLabel = document.getElementById("statFeedbackStatus");
      if (statLabel) {
        statLabel.textContent = enabled ? "Team Form: ON" : "Team Form: OFF";
        statLabel.style.color = enabled ? "var(--success)" : "var(--danger)";
      }

      showAdminToast(
        enabled
          ? "Feedback enabled! Approved teams can now see the Feedback option on their Team Page."
          : "Feedback disabled. The Feedback option is now hidden from Team Pages.",
        false
      );
    } catch (_) {
      showAdminToast("Network error while updating feedback permission.", true);
      btn.textContent = origText;
    } finally {
      btn.disabled = false;
    }
  };

  function applyFeedbackFilters() {
    const evSel = document.getElementById("feedbackEventFilter");
    const rateSel = document.getElementById("feedbackRatingFilter");
    const searchEl = document.getElementById("feedbackSearchInput");
    const evVal = evSel ? evSel.value : "all";
    const rateVal = rateSel ? rateSel.value : "all";
    const q = searchEl ? searchEl.value.trim().toLowerCase() : "";

    document.querySelectorAll(".feedback-row").forEach((row) => {
      const matchEv = evVal === "all" || row.dataset.eventId === evVal;
      const matchRate = rateVal === "all" || row.dataset.rating === rateVal;
      const matchSearch = !q || (row.dataset.search || "").includes(q);
      row.style.display = matchEv && matchRate && matchSearch ? "" : "none";
    });
  }

  window.filterFeedbackByEvent = function (eventId) {
    const evSel = document.getElementById("feedbackEventFilter");
    if (evSel) {
      evSel.value = String(eventId);
      applyFeedbackFilters();
    }
  };

  const fbEvFilter = document.getElementById("feedbackEventFilter");
  if (fbEvFilter) fbEvFilter.addEventListener("change", applyFeedbackFilters);
  const fbRateFilter = document.getElementById("feedbackRatingFilter");
  if (fbRateFilter) fbRateFilter.addEventListener("change", applyFeedbackFilters);
  const fbSearch = document.getElementById("feedbackSearchInput");
  if (fbSearch) fbSearch.addEventListener("input", applyFeedbackFilters);

  window.deleteFeedbackEntry = function (feedbackId, btn) {
    const row = btn ? btn.closest("tr") : null;
    const teamCell = row && row.cells && row.cells[1] ? row.cells[1].innerText.trim().split("\n")[0] : "";
    const eventCell = row && row.cells && row.cells[2] ? row.cells[2].innerText.trim() : "";

    openDoubleDeleteModal({
      title: "Delete Event Feedback Entry",
      warningText: "You are about to permanently delete this event feedback entry.",
      detailsHtml: `
        <div><strong>Feedback ID:</strong> #${escapeHtmlText(feedbackId)}</div>
        ${teamCell ? `<div><strong>College:</strong> ${escapeHtmlText(teamCell)}</div>` : ""}
        ${eventCell ? `<div><strong>Event:</strong> ${escapeHtmlText(eventCell)}</div>` : ""}
      `,
      impactText: "This event rating and written comment will be permanently deleted from the database and feedback reports.",
      ackText: "I understand this event feedback entry will be permanently deleted.",
      finalCheckText: `Event feedback entry #${feedbackId} will be permanently deleted.`,
      buttonText: "Permanently Delete Feedback",
      onConfirm: async (payload) => {
        if (btn) btn.disabled = true;
        try {
          const resp = await fetch("/admin/api/feedback/" + encodeURIComponent(feedbackId), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            if (btn) btn.disabled = false;
            return { ok: false, error: data.error || "Failed to delete feedback." };
          }
          if (row) row.remove();
          showAdminToast("Feedback entry deleted.", false);
          return { ok: true };
        } catch (err) {
          if (btn) btn.disabled = false;
          throw err;
        }
      },
    });
  };

  window.deleteGeneralFeedbackEntry = function (gfId, btn) {
    const row = btn ? btn.closest("tr") : null;
    const teamCell = row && row.cells && row.cells[1] ? row.cells[1].innerText.trim().split("\n")[0] : "";

    openDoubleDeleteModal({
      title: "Delete General Feedback Entry",
      warningText: "You are about to permanently delete this general feedback entry.",
      detailsHtml: `
        <div><strong>General Feedback ID:</strong> #${escapeHtmlText(gfId)}</div>
        ${teamCell ? `<div><strong>College:</strong> ${escapeHtmlText(teamCell)}</div>` : ""}
      `,
      impactText: "This general feedback rating and written comment will be permanently deleted from the database and feedback reports.",
      ackText: "I understand this general feedback entry will be permanently deleted.",
      finalCheckText: `General feedback entry #${gfId} will be permanently deleted.`,
      buttonText: "Permanently Delete Feedback",
      onConfirm: async (payload) => {
        if (btn) btn.disabled = true;
        try {
          const resp = await fetch("/admin/api/general-feedback/" + encodeURIComponent(gfId), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            if (btn) btn.disabled = false;
            return { ok: false, error: data.error || "Failed to delete general feedback." };
          }
          if (row) row.remove();
          showAdminToast("General feedback entry deleted.", false);
          return { ok: true };
        } catch (err) {
          if (btn) btn.disabled = false;
          throw err;
        }
      },
    });
  };

  // ---------------- Competition Title, Overall Winners, Team Login & Shutdown ----------------
  window.saveEventTitle = async function (btn) {
    const inp = document.getElementById("settingEventTitle");
    if (!inp) return;
    const title = inp.value.trim();
    if (!title || title.length < 2) {
      showAdminToast("Please enter a valid Competition Title (at least 2 characters).", true);
      return;
    }
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving...";
    }
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_title: title }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to update competition title.", true);
        return;
      }
      showAdminToast(`Competition Title updated to "${title}"! Reloading...`, false);
      setTimeout(() => window.location.reload(), 650);
    } catch (_) {
      showAdminToast("Network error while saving competition title.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.syncOverallSelects = function (changedEl) {
    if (!changedEl) return;
    if (changedEl.classList.contains("overall-winner-sync")) {
      document.querySelectorAll(".overall-winner-sync").forEach((el) => {
        if (el !== changedEl) el.value = changedEl.value;
      });
    } else if (changedEl.classList.contains("overall-runner-sync")) {
      document.querySelectorAll(".overall-runner-sync").forEach((el) => {
        if (el !== changedEl) el.value = changedEl.value;
      });
    }
  };

  function getSelectedOverallIds() {
    const wEl = document.getElementById("ctrlOverallWinnerSelect") || document.getElementById("certOverallWinnerSelect");
    const rEl = document.getElementById("ctrlOverallRunnerSelect") || document.getElementById("certOverallRunnerSelect");
    return {
      winnerId: wEl ? wEl.value : "",
      runnerId: rEl ? rEl.value : "",
      winnerText: wEl && wEl.selectedIndex >= 0 && wEl.value ? wEl.options[wEl.selectedIndex].textContent.trim() : "None selected",
      runnerText: rEl && rEl.selectedIndex >= 0 && rEl.value ? rEl.options[rEl.selectedIndex].textContent.trim() : "None selected",
    };
  }

  window.saveOverallWinners = async function () {
    const { winnerId, runnerId } = getSelectedOverallIds();
    if (winnerId && runnerId && winnerId === runnerId) {
      showAdminToast("Overall Championship Winner and Overall Runner-Up cannot be the same Lot Number.", true);
      return false;
    }
    try {
      const resp = await fetch("/admin/api/overall-winners", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          overall_winner_team_id: winnerId,
          overall_runner_team_id: runnerId,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save overall winners.", true);
        return false;
      }
      showAdminToast("Overall Championship Winner selection saved.", false);
      return true;
    } catch (_) {
      showAdminToast("Network error while saving overall winners.", true);
      return false;
    }
  };

  window.toggleTeamLogin = async function (btn) {
    const curDisabled = btn.dataset.disabled === "true";
    const nextDisabled = !curDisabled;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Updating...";
    try {
      const resp = await fetch("/admin/api/team-login-toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disabled: nextDisabled }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Could not update Team Login setting.", true);
        btn.textContent = orig;
        return;
      }
      const isDisabled = !!data.team_login_disabled;
      btn.dataset.disabled = isDisabled ? "true" : "false";
      btn.className = "btn " + (isDisabled ? "btn-success" : "btn-danger");
      btn.textContent = isDisabled ? "Enable Team Login" : "Disable Team Login";

      const badge = document.getElementById("teamLoginStatusBadge");
      if (badge) {
        badge.textContent = isDisabled ? "Team Login: DISABLED" : "Team Login: ENABLED";
        badge.className = "event-badge " + (isDisabled ? "badge-danger" : "badge-success");
      }
      showAdminToast(
        isDisabled ? "Team Login is now DISABLED." : "Team Login is now ENABLED.",
        false
      );
    } catch (_) {
      showAdminToast("Network error while toggling Team Login.", true);
      btn.textContent = orig;
    } finally {
      btn.disabled = false;
    }
  };

  async function toggleCoordinatorVisibility(btn, opts) {
    const curDisabled = btn.dataset.disabled === "true";
    const nextDisabled = !curDisabled;
    const buttons = Array.from(document.querySelectorAll(opts.btnSelector));
    const badges = Array.from(document.querySelectorAll(opts.badgeSelector));
    const origTexts = buttons.map((b) => b.textContent);

    buttons.forEach((b) => {
      b.disabled = true;
      b.textContent = "Updating...";
    });
    try {
      const resp = await fetch(opts.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disabled: nextDisabled }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || opts.errorMsg, true);
        buttons.forEach((b, idx) => {
          b.textContent = origTexts[idx];
        });
        return;
      }
      const isDisabled = !!data[opts.responseKey];
      buttons.forEach((b) => {
        const isSmall = b.classList.contains("btn-sm");
        b.dataset.disabled = isDisabled ? "true" : "false";
        b.className = `btn ${isSmall ? "btn-sm " : ""}${opts.btnClass} ${isDisabled ? "btn-success" : "btn-danger"}`;
        b.textContent = isDisabled ? opts.enableBtnLabel : opts.disableBtnLabel;
      });
      badges.forEach((badge) => {
        badge.textContent = isDisabled ? opts.disabledBadgeLabel : opts.enabledBadgeLabel;
        badge.className = `event-badge ${opts.badgeClass} ${isDisabled ? "badge-danger" : "badge-success"}`;
      });
      showAdminToast(isDisabled ? opts.disabledToast : opts.enabledToast, false);
    } catch (_) {
      showAdminToast(opts.networkErrorMsg, true);
      buttons.forEach((b, idx) => {
        b.textContent = origTexts[idx];
      });
    } finally {
      buttons.forEach((b) => {
        b.disabled = false;
      });
    }
  }

  window.toggleCoordinatorReports = function (btn) {
    return toggleCoordinatorVisibility(btn, {
      endpoint: "/admin/api/coordinator-reports-toggle",
      responseKey: "hide_coordinator_in_reports",
      btnSelector: ".js-coord-reports-btn",
      badgeSelector: ".js-coord-reports-badge",
      btnClass: "js-coord-reports-btn",
      badgeClass: "js-coord-reports-badge",
      enableBtnLabel: "Enable Coordinator in Reports",
      disableBtnLabel: "Disable Coordinator in Reports",
      enabledBadgeLabel: "Reports Coordinator: ENABLED",
      disabledBadgeLabel: "Reports Coordinator: DISABLED",
      enabledToast: "Coordinator field in Staff Reports is now ENABLED.",
      disabledToast: "Coordinator field in Staff Reports is now DISABLED.",
      errorMsg: "Could not update Staff Reports coordinator visibility.",
      networkErrorMsg: "Network error while toggling Staff Reports coordinator visibility.",
    });
  };

  window.toggleCoordinatorTeamLogin = function (btn) {
    return toggleCoordinatorVisibility(btn, {
      endpoint: "/admin/api/coordinator-team-login-toggle",
      responseKey: "hide_coordinator_in_team_login",
      btnSelector: ".js-coord-team-login-btn",
      badgeSelector: ".js-coord-team-login-badge",
      btnClass: "js-coord-team-login-btn",
      badgeClass: "js-coord-team-login-badge",
      enableBtnLabel: "Enable Coordinator in Team Login",
      disableBtnLabel: "Disable Coordinator in Team Login",
      enabledBadgeLabel: "Team Login Coordinator: ENABLED",
      disabledBadgeLabel: "Team Login Coordinator: DISABLED",
      enabledToast: "Event Coordinators section on Team Login Page is now ENABLED.",
      disabledToast: "Event Coordinators section on Team Login Page is now DISABLED.",
      errorMsg: "Could not update Team Login Page coordinator visibility.",
      networkErrorMsg: "Network error while toggling Team Login Page coordinator visibility.",
    });
  };

  window.toggleStartEvent = async function (btn, start) {
    const promptMsg = start
      ? "Start the event now? This will mark the event as Live / In Progress and close new team registrations (Team Login stays open)."
      : "Reopen team registrations and return to Pre-Event Mode?";
    if (!confirm(promptMsg)) {
      return;
    }
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = start ? "Starting..." : "Updating...";
    }
    try {
      const resp = await fetch("/admin/api/symposium/start-event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ started: !!start }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to update event state.", true);
        if (btn) {
          btn.disabled = false;
          btn.textContent = orig;
        }
        return;
      }
      showAdminToast(
        data.event_started
          ? "Event Started! Live mode is now active and registrations are closed. Reloading..."
          : "Registrations reopened (Pre-Event Mode). Reloading...",
        false
      );
      setTimeout(() => window.location.reload(), 650);
    } catch (_) {
      showAdminToast("Network error while updating event state.", true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.openShutdownStep1 = function () {
    const { winnerId, runnerId, winnerText, runnerText } = getSelectedOverallIds();
    if (winnerId && runnerId && winnerId === runnerId) {
      showAdminToast("Overall Winner and Runner-Up cannot be the same Lot Number. Please fix before shutting down.", true);
      return;
    }
    const titleInp = document.getElementById("settingEventTitle");
    const curTitle = titleInp ? titleInp.value.trim() : "EYIS";
    const summaryBox = document.getElementById("shutdownSummaryBox");
    if (summaryBox) {
      summaryBox.innerHTML = `
        <div><strong>Competition:</strong> ${escapeHtmlText(curTitle)}</div>
        <div><strong>Overall Winner:</strong> ${escapeHtmlText(winnerText)}</div>
        <div><strong>Overall Runner-Up:</strong> ${escapeHtmlText(runnerText)}</div>
        <div style="font-size: 0.84rem; color: var(--text-secondary); margin-top: 4px;">
          Note: Make sure all event winners and Overall Winner by Lot Number are saved before confirming.
        </div>
      `;
    }
    const chk = document.getElementById("shutdownDisableLoginChk");
    const loginBtn = document.getElementById("toggleTeamLoginBtn");
    if (chk && loginBtn) {
      chk.checked = loginBtn.dataset.disabled === "true";
    }
    document.getElementById("shutdownStep1Modal").classList.add("open");
  };

  window.proceedToShutdownStep2 = function () {
    closeModal("shutdownStep1Modal");
    document.getElementById("confirmShutdownPhrase").value = "";
    document.getElementById("shutdownErrorBox").style.display = "none";
    document.getElementById("shutdownStep2Modal").classList.add("open");
  };

  window.executeShutdownSymposium = async function () {
    const phrase = document.getElementById("confirmShutdownPhrase").value.trim().toUpperCase();
    const errBox = document.getElementById("shutdownErrorBox");
    const btn = document.getElementById("executeShutdownBtn");
    if (phrase !== "SHUTDOWN") {
      errBox.textContent = "Please type SHUTDOWN exactly to confirm ending the competition.";
      errBox.style.display = "block";
      return;
    }
    errBox.style.display = "none";
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Shutting down...";

    const { winnerId, runnerId } = getSelectedOverallIds();
    const disableLoginChk = document.getElementById("shutdownDisableLoginChk");
    try {
      const resp = await fetch("/admin/api/symposium/shutdown", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirm_phrase: phrase,
          overall_winner_team_id: winnerId,
          overall_runner_team_id: runnerId,
          disable_team_login: disableLoginChk ? disableLoginChk.checked : false,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        errBox.textContent = data.error || "Shutdown failed.";
        errBox.style.display = "block";
        return;
      }
      closeModal("shutdownStep2Modal");
      showAdminToast("Competition shut down (Event Ended Only mode)! Click Show Results below when ready to publish winners. Reloading...", false);
      setTimeout(() => window.location.reload(), 700);
    } catch (_) {
      errBox.textContent = "Network error while shutting down.";
      errBox.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  };

  window.toggleShowResults = async function (btn, enable) {
    const promptMsg = enable
      ? "Show Results on the public Home Page? This will display Overall Championship Winners and each Event's Winners."
      : "Hide Results and switch the public Home Page back to Event Ended Only mode?";
    if (!confirm(promptMsg)) {
      return;
    }
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = enable ? "Publishing Results..." : "Hiding Results...";
    }
    try {
      const resp = await fetch("/admin/api/symposium/show-results", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ show_results: !!enable }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to update Show Results setting.", true);
        if (btn) {
          btn.disabled = false;
          btn.textContent = orig;
        }
        return;
      }
      showAdminToast(
        data.show_results
          ? "Results are now live! Overall & Event Winners are visible on the Home Page. Reloading..."
          : "Results hidden! Public Home Page is now in Event Ended Only mode. Reloading...",
        false
      );
      setTimeout(() => window.location.reload(), 650);
    } catch (_) {
      showAdminToast("Network error while updating Show Results.", true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.reopenSymposium = async function (btn) {
    if (!confirm("Return the portal back to Normal Mode? This will restore the regular landing page, re-open registrations, and re-enable Team Login.")) {
      return;
    }
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Restoring...";
    try {
      const resp = await fetch("/admin/api/symposium/reopen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enable_team_login: true }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Could not restore normal mode.", true);
        btn.disabled = false;
        btn.textContent = orig;
        return;
      }
      showAdminToast("Returned to Normal Mode! Reloading...", false);
      setTimeout(() => window.location.reload(), 650);
    } catch (_) {
      showAdminToast("Network error while restoring normal mode.", true);
      btn.disabled = false;
      btn.textContent = orig;
    }
  };

  // ---------------- Winners Page Background Music Controls ----------------
  const adminAudioPreview = document.getElementById("adminWinnersMusicPreview");
  const adminVolSlider = document.getElementById("adminWinnersMusicVolume");
  if (adminAudioPreview && adminVolSlider) {
    const initVol = Math.max(0, Math.min(100, parseInt(adminVolSlider.value || "50", 10) || 0));
    adminAudioPreview.volume = initVol / 100;
  }

  window.onAdminMusicVolumeInput = function (slider) {
    if (!slider) return;
    const val = Math.max(0, Math.min(100, parseInt(slider.value || "50", 10) || 0));
    const lbl = document.getElementById("adminWinnersMusicVolLabel");
    if (lbl) lbl.textContent = `${val}%`;
    if (adminAudioPreview) adminAudioPreview.volume = val / 100;
  };

  window.saveWinnersMusicVolume = async function (btn) {
    const slider = document.getElementById("adminWinnersMusicVolume");
    if (!slider) return;
    const val = Math.max(0, Math.min(100, parseInt(slider.value || "50", 10) || 0));
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving...";
    }
    try {
      const resp = await fetch("/admin/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ winners_music_volume: val }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to save Winners Page music volume.", true);
        return;
      }
      showAdminToast(`Winners Page music volume saved (${val}%).`, false);
    } catch (_) {
      showAdminToast("Network error while saving music volume.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.toggleWinnersMusic = async function (btn) {
    const curEnabled = btn.dataset.enabled === "true";
    const nextEnabled = !curEnabled;
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Updating...";
    try {
      const resp = await fetch("/admin/api/winners-music/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Could not update Winners Page music status.", true);
        btn.textContent = orig;
        return;
      }
      const isEnabled = !!data.winners_music_enabled;
      btn.dataset.enabled = isEnabled ? "true" : "false";
      btn.className = "btn " + (isEnabled ? "btn-danger" : "btn-success");
      btn.textContent = isEnabled ? "Turn Music OFF" : "Turn Music ON";

      const badge = document.getElementById("winnersMusicStatusBadge");
      if (badge) {
        badge.textContent = isEnabled ? "Winners Music: ON" : "Winners Music: OFF";
        badge.className = "event-badge " + (isEnabled ? "badge-success" : "badge-danger");
      }
      showAdminToast(
        isEnabled ? "Winners Page background music is now ON." : "Winners Page background music is now OFF.",
        false
      );
    } catch (_) {
      showAdminToast("Network error while toggling Winners Page music.", true);
      btn.textContent = orig;
    } finally {
      btn.disabled = false;
    }
  };

  window.uploadWinnersMusic = async function (btn) {
    const inp = document.getElementById("winnersMusicFileInput");
    const file = inp && inp.files && inp.files[0];
    if (!file) {
      showAdminToast("Please choose an audio file (MP3, WAV, OGG, M4A, AAC, or WEBM) first.", true);
      return;
    }
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Uploading...";
    }
    const fd = new FormData();
    fd.append("music_file", file);
    try {
      const resp = await fetch("/admin/api/winners-music", {
        method: "POST",
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to upload background music.", true);
        return;
      }
      const wrap = document.getElementById("winnersMusicPreviewWrap");
      const trackEl = document.getElementById("winnersMusicTrackName");
      const removeBtn = document.getElementById("removeWinnersMusicBtn");
      if (wrap) wrap.style.display = "block";
      if (trackEl) trackEl.textContent = data.original_name || file.name;
      if (removeBtn) removeBtn.style.display = "inline-flex";
      if (adminAudioPreview && data.music_url) {
        adminAudioPreview.src = data.music_url;
        adminAudioPreview.load();
      }
      inp.value = "";
      showAdminToast("Winners Page background music uploaded successfully!", false);
    } catch (_) {
      showAdminToast("Network error while uploading background music.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.deleteWinnersMusic = function (btn) {
    openDoubleDeleteModal({
      title: "Remove Winners Background Music",
      warningText: "You are about to remove the Winners Page background music track.",
      detailsHtml: `<div><strong>Target:</strong> Winners Announcement Background Music</div>`,
      impactText: "The uploaded audio file will be deleted from the server and will no longer play on the public Winners page.",
      ackText: "I understand the Winners Page background music file will be permanently deleted.",
      finalCheckText: "The Winners Page background music file will be permanently deleted.",
      buttonText: "Permanently Remove Music",
      onConfirm: async (payload) => {
        const orig = btn ? btn.textContent : "";
        if (btn) {
          btn.disabled = true;
          btn.textContent = "Removing...";
        }
        try {
          const resp = await fetch("/admin/api/winners-music", {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            return { ok: false, error: data.error || "Failed to remove background music." };
          }
          const wrap = document.getElementById("winnersMusicPreviewWrap");
          if (wrap) wrap.style.display = "none";
          if (btn) btn.style.display = "none";
          if (adminAudioPreview) {
            adminAudioPreview.pause();
            adminAudioPreview.removeAttribute("src");
            adminAudioPreview.load();
          }
          showAdminToast("Winners Page background music removed.", false);
          return { ok: true };
        } finally {
          if (btn) {
            btn.disabled = false;
            btn.textContent = orig;
          }
        }
      },
    });
  };

  // ---------------- Full System Backup Controls ----------------
  function renderLocalBackupsTable(backups) {
    const tbody = document.getElementById("localBackupsTableBody");
    if (!tbody) return;
    if (!backups || !backups.length) {
      tbody.innerHTML = `
        <tr>
          <td colspan="5" style="text-align: center; color: var(--text-muted); padding: 18px;">
            No local backup ZIP files created yet.
          </td>
        </tr>
      `;
      return;
    }
    tbody.innerHTML = backups
      .map((b) => {
        const fname = escapeHtmlText(b.filename);
        const enc = encodeURIComponent(b.filename);
        const btype = escapeHtmlText(b.backup_type || "Manual");
        const badgeCls = btype.includes("Auto") ? "event-badge badge-success" : "event-badge";
        return `
          <tr>
            <td><strong>${fname}</strong></td>
            <td><span class="${badgeCls}">${btype}</span></td>
            <td>${escapeHtmlText(b.size_label)}</td>
            <td style="font-size: 0.84rem; color: var(--text-secondary);">${escapeHtmlText(b.created_at)}</td>
            <td>
              <div style="display: flex; flex-wrap: wrap; gap: 6px;">
                <a href="/admin/backup/download/${enc}" class="btn btn-primary btn-sm">Download ZIP</a>
                <button type="button" class="btn btn-danger btn-sm" data-filename="${fname}" onclick="deleteLocalBackup(this)">Delete</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  window.exportAndDownloadFullBackup = function () {
    window.location.href = "/admin/backup/export";
    setTimeout(() => {
      showAdminToast("Full backup ZIP generated, stored locally, and download started.", false);
    }, 500);
  };

  window.createLocalBackupOnly = async function (btn) {
    const statusBox = document.getElementById("backupStatusAlert");
    const orig = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Creating Backup...";
    }
    if (statusBox) statusBox.style.display = "none";

    try {
      const resp = await fetch("/admin/api/backup/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        if (statusBox) {
          statusBox.className = "alert alert-error";
          statusBox.textContent = data.error || "Failed to create local backup.";
          statusBox.style.display = "block";
        }
        showAdminToast(data.error || "Failed to create local backup.", true);
        return;
      }

      renderLocalBackupsTable(data.backups || []);
      const b = data.backup || {};
      const prunedMsg = b.removed_old_count ? ` Cleaned up ${b.removed_old_count} backup(s) older than 1 day.` : "";
      const summaryMsg = `Backup saved (${b.size_label}): ${b.path} — ${b.teams_count} teams, ${b.receipts_count} receipts, ${b.ppts_count} PPTs.${prunedMsg}`;
      if (statusBox) {
        statusBox.className = "alert alert-success";
        statusBox.textContent = summaryMsg;
        statusBox.style.display = "block";
      }
      showAdminToast("Full backup ZIP saved locally!", false);
    } catch (_) {
      showAdminToast("Network error while creating backup.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  window.toggleAutoBackup = async function (btn) {
    const statusBox = document.getElementById("backupStatusAlert");
    const badge = document.getElementById("autoBackupStatusBadge");
    const descEl = document.getElementById("autoBackupDescription");
    const currentlyEnabled = btn && btn.dataset && btn.dataset.enabled === "true";
    const targetEnabled = !currentlyEnabled;
    const orig = btn ? btn.textContent : "";

    if (btn) {
      btn.disabled = true;
      btn.textContent = targetEnabled ? "Starting..." : "Stopping...";
    }
    try {
      const resp = await fetch("/admin/api/backup/auto-toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: targetEnabled }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        if (statusBox) {
          statusBox.className = "alert alert-error";
          statusBox.textContent = data.error || "Failed to update auto backup setting.";
          statusBox.style.display = "block";
        }
        showAdminToast(data.error || "Failed to update auto backup setting.", true);
        if (btn) btn.textContent = orig;
        return;
      }

      const isEnabled = !!data.auto_backup_enabled;
      if (btn) {
        btn.dataset.enabled = isEnabled ? "true" : "false";
        btn.classList.toggle("btn-danger", isEnabled);
        btn.classList.toggle("btn-success", !isEnabled);
        btn.textContent = isEnabled ? "Stop Auto Backup" : "Start Auto Backup";
      }
      if (badge) {
        badge.classList.toggle("badge-success", isEnabled);
        badge.classList.toggle("badge-danger", !isEnabled);
        badge.textContent = isEnabled ? "Auto Backup: Every 12 Hours (Active)" : "Auto Backup: STOPPED";
      }
      if (descEl) {
        descEl.innerHTML = isEnabled
          ? "Automatically checks every <strong>12 hours</strong> and creates a local ZIP backup whenever any database or uploaded file changes occur. To save storage, backups older than <strong>1 day (24 hours)</strong> are automatically removed while always preserving the 1-day backup and latest archive."
          : "<strong>Auto Backup is currently stopped.</strong> Scheduled 12-hour automatic backups will not run until you re-enable them. Manual backup &amp; export buttons below still work anytime.";
      }
      if (statusBox) {
        statusBox.className = isEnabled ? "alert alert-success" : "alert alert-warning";
        statusBox.textContent = isEnabled
          ? "12-hour automatic backup has been started (enabled)."
          : "12-hour automatic backup has been stopped. You can still run manual backups anytime.";
        statusBox.style.display = "block";
      }
      showAdminToast(isEnabled ? "Auto Backup started." : "Auto Backup stopped.", false);
    } catch (_) {
      showAdminToast("Network error while updating auto backup setting.", true);
      if (btn) btn.textContent = orig;
    } finally {
      if (btn) btn.disabled = false;
    }
  };

  window.deleteLocalBackup = function (btn) {
    const filename = btn && btn.dataset ? btn.dataset.filename : "";
    if (!filename) return;

    openDoubleDeleteModal({
      title: "Delete Local Backup",
      warningText: "You are about to permanently delete a saved local backup ZIP archive.",
      detailsHtml: `<div><strong>Backup File:</strong> ${escapeHtmlText(filename)}</div>`,
      impactText: "This backup ZIP archive will be permanently removed from server storage and cannot be recovered.",
      ackText: `I understand backup "${filename}" will be permanently deleted.`,
      finalCheckText: `Local backup "${filename}" will be permanently deleted.`,
      buttonText: "Permanently Delete Backup",
      onConfirm: async (payload) => {
        btn.disabled = true;
        try {
          const resp = await fetch("/admin/api/backup/" + encodeURIComponent(filename), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await resp.json();
          if (!resp.ok || !data.success) {
            btn.disabled = false;
            return { ok: false, error: data.error || "Could not delete backup file." };
          }
          renderLocalBackupsTable(data.backups || []);
          showAdminToast(`Deleted backup "${filename}".`, false);
          return { ok: true };
        } catch (err) {
          btn.disabled = false;
          throw err;
        }
      },
    });
  };

  // ---------------- Admin Manual PPT Upload & Supplementary Staff Reports ----------------
  const MAX_PPT_UPLOAD_SIZE_BYTES = 15 * 1024 * 1024;

  function hasAllowedPptExtension(filename) {
    if (!filename || !filename.includes(".")) return false;
    const ext = filename.split(".").pop().toLowerCase();
    return ext === "ppt" || ext === "pptx";
  }

  function syncAdminPptRemoveBtn(inputEl) {
    if (!inputEl || !inputEl.id) return;
    const removeBtn = document.querySelector(`.ppt-remove-btn[data-target-input="${inputEl.id}"]`);
    if (!removeBtn) return;
    const hasFile = Boolean(inputEl.files && inputEl.files.length > 0);
    removeBtn.style.display = hasFile ? "inline-flex" : "none";
  }

  document.addEventListener("change", function (e) {
    const target = e.target;
    if (!target || !target.id) return;
    if (!target.id.startsWith("adminPptInput_") && !target.id.startsWith("adminPptReplaceInput_")) return;
    const file = target.files && target.files[0];
    if (!file) {
      syncAdminPptRemoveBtn(target);
      return;
    }
    if (!hasAllowedPptExtension(file.name)) {
      target.value = "";
      syncAdminPptRemoveBtn(target);
      const msg = "Only .ppt and .pptx presentation files are allowed.";
      showAdminToast(msg, true);
      alert(msg);
      return;
    }
    if (file.size > MAX_PPT_UPLOAD_SIZE_BYTES) {
      target.value = "";
      syncAdminPptRemoveBtn(target);
      const msg = "Presentation file exceeds the 15 MB upload limit. Please select a smaller file.";
      showAdminToast(msg, true);
      alert(msg);
      return;
    }
    syncAdminPptRemoveBtn(target);
  });

  document.addEventListener("click", function (e) {
    const removeBtn = e.target.closest(".ppt-remove-btn[data-target-input]");
    if (!removeBtn) return;
    const inputId = removeBtn.getAttribute("data-target-input");
    const fileInp = inputId ? document.getElementById(inputId) : null;
    if (fileInp) {
      fileInp.value = "";
      syncAdminPptRemoveBtn(fileInp);
    }
  });

  window.adminUploadTeamPpt = async function (teamId, inputId, btn) {
    const fileInp = document.getElementById(inputId);
    const file = fileInp && fileInp.files && fileInp.files[0];
    if (!file) {
      showAdminToast("Please choose a .ppt or .pptx file to upload.", true);
      return;
    }
    if (!hasAllowedPptExtension(file.name)) {
      fileInp.value = "";
      syncAdminPptRemoveBtn(fileInp);
      showAdminToast("Only .ppt and .pptx presentation files are allowed.", true);
      return;
    }
    if (file.size > MAX_PPT_UPLOAD_SIZE_BYTES) {
      showAdminToast("Presentation file must be less than 15 MB.", true);
      return;
    }
    const origText = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Uploading...";
    }
    const fd = new FormData();
    fd.append("paper_ppt", file);
    try {
      const resp = await fetch(`/admin/api/teams/${encodeURIComponent(teamId)}/upload-ppt`, {
        method: "POST",
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        showAdminToast(data.error || "Failed to upload presentation file.", true);
        return;
      }
      try {
        sessionStorage.setItem("eyis_admin_restore_tab", "tab-ppts");
      } catch (_) {}
      showAdminToast(`PPT uploaded & saved as "${data.stored_filename}". Reloading...`, false);
      setTimeout(() => window.location.reload(), 650);
    } catch (_) {
      showAdminToast("Network error while uploading presentation file.", true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  };

  function syncSuppLotChipsFromInput() {
    const lotsInp = document.getElementById("suppReportLotsInput");
    if (!lotsInp) return;
    const rawParts = lotsInp.value.split(",").map((s) => s.trim()).filter(Boolean);
    const selected = new Set(rawParts);
    document.querySelectorAll(".supp-lot-chip").forEach((chip) => {
      const isSelected = selected.has(String(chip.dataset.lot || ""));
      chip.classList.toggle("btn-primary", isSelected);
      chip.classList.toggle("btn-secondary", !isSelected);
    });
  }

  window.toggleSuppLotChip = function (chipBtn) {
    const lotsInp = document.getElementById("suppReportLotsInput");
    if (!lotsInp || !chipBtn) return;
    const lotStr = String(chipBtn.dataset.lot || "").trim();
    if (!lotStr) return;
    const parts = lotsInp.value
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const idx = parts.indexOf(lotStr);
    if (idx >= 0) {
      parts.splice(idx, 1);
    } else {
      parts.push(lotStr);
    }
    lotsInp.value = parts.join(", ");
    syncSuppLotChipsFromInput();
  };

  window.clearSuppReportFilter = function () {
    const fromInp = document.getElementById("suppReportFromLot");
    const lotsInp = document.getElementById("suppReportLotsInput");
    const evSel = document.getElementById("suppReportEventSelect");
    if (fromInp) fromInp.value = "";
    if (lotsInp) lotsInp.value = "";
    if (evSel) evSel.value = "all";
    syncSuppLotChipsFromInput();
  };

  const suppLotsInpEl = document.getElementById("suppReportLotsInput");
  if (suppLotsInpEl) {
    suppLotsInpEl.addEventListener("input", syncSuppLotChipsFromInput);
  }

  window.downloadSupplementaryEventReport = function () {
    const evSel = document.getElementById("suppReportEventSelect");
    const fromInp = document.getElementById("suppReportFromLot");
    const lotsInp = document.getElementById("suppReportLotsInput");
    const eventId = evSel ? evSel.value : "all";
    const fromLot = fromInp ? fromInp.value.trim() : "";
    const lots = lotsInp ? lotsInp.value.trim() : "";

    if (!fromLot && !lots) {
      showAdminToast("Please enter a 'From Lot Number' or select specific Lot Number(s) for the supplementary report.", true);
      return;
    }

    const params = new URLSearchParams();
    params.set("event_id", eventId || "all");
    if (fromLot) params.set("from_lot", fromLot);
    if (lots) params.set("lots", lots);
    window.location.href = "/admin/reports/event-pdf?" + params.toString();
  };

  // ---------------- Universal Enter Key Support Across All Admin Sections & Modals ----------------
  function clickBtnById(id) {
    const el = document.getElementById(id);
    if (el && !el.disabled) {
      el.click();
      return true;
    }
    return false;
  }

  function clickSelectorIn(root, selector) {
    if (!root) return false;
    const el = root.querySelector(selector);
    if (el && !el.disabled) {
      el.click();
      return true;
    }
    return false;
  }

  const modalEnterHandlers = {
    editParticipantModal: () => submitParticipantEdit(),
    editTeamCollegeDeptModal: () => submitTeamCollegeDeptEdit(),
    shutdownStep1Modal: () => proceedToShutdownStep2(),
    shutdownStep2Modal: () => clickBtnById("executeShutdownBtn"),
    editAllEventRulesModal: () => clickBtnById("saveAllEventRulesBtn"),
    publishStep1Modal: () => proceedToPublishStep2(),
    publishStep2Modal: () => clickBtnById("executePublishBtn"),
    approveTeamStep1Modal: () => proceedToApproveTeamStep2(),
    approveTeamStep2Modal: () => clickBtnById("executeApproveTeamBtn"),
    bulkApproveStep1Modal: () => proceedToBulkApproveStep2(),
    bulkApproveStep2Modal: () => clickBtnById("executeBulkApproveBtn"),
    removeTeamStep1Modal: () => proceedToRemoveTeamStep2(),
    removeTeamStep2Modal: () => clickBtnById("executeRemoveTeamBtn"),
    deleteAllTeamsStep1Modal: () => proceedToDeleteAllTeamsStep2(),
    deleteAllTeamsStep2Modal: () => clickBtnById("executeDeleteAllTeamsBtn"),
    doubleDeleteStep1Modal: () => proceedToDoubleDeleteStep2(),
    doubleDeleteStep2Modal: () => clickBtnById("executeDoubleDeleteBtn"),
    adminHistoryModal: () => clickBtnById("adminHistoryRefreshBtn"),
  };

  const exactIdEnterHandlers = {
    verificationWhatsappLinkInput: () => clickBtnById("saveWaLinkBtn"),
    adminNotificationEmailInput: () => clickBtnById("saveAdminNotifEmailBtn"),
    adminNotificationEmail2Input: () => clickBtnById("saveAdminNotifEmailBtn"),
    settingEventDate: () => saveGlobalSettings(),
    settingValedictoryTiming: () => saveGlobalSettings(),
    settingValedictoryVenue: () => saveGlobalSettings(),
    settingWhatsappGroupLink: () => saveGlobalSettings(),
    settingHomeGreetingTitle: () => saveGlobalSettings(),
    settingHomeVenue: () => saveGlobalSettings(),
    settingHomeDisplayDate: () => saveGlobalSettings(),
    settingHomeDisplayTime: () => saveGlobalSettings(),
    settingEventCoordinatorName: () => saveGlobalSettings(),
    settingEventCoordinatorPhone: () => saveGlobalSettings(),
    settingPaymentUpiId: () => saveGlobalSettings(),
    settingPaymentPayeeName: () => saveGlobalSettings(),
    qrCropX: () => clickBtnById("saveQrBtn"),
    qrCropY: () => clickBtnById("saveQrBtn"),
    qrCropSize: () => clickBtnById("saveQrBtn"),
    newEventName: () => addNewEvent(),
    newEventMaxParticipants: () => addNewEvent(),
    newEventVenue: () => addNewEvent(),
    newEventPrelimsVenue: () => addNewEvent(),
    newEventPrelimsTiming: () => addNewEvent(),
    newEventTiming: () => addNewEvent(),
    newEventCoordName: () => addNewEvent(),
    newEventCoordPhone: () => addNewEvent(),
    newEventRequiresPpt: () => addNewEvent(),
    newEventHasPrelims: () => addNewEvent(),
    newCollegeName: () => addCollege(),
    newDeptName: () => addDepartment(),
    deptCollegeFilter: () => addDepartment(),
    suppReportEventSelect: () => downloadSupplementaryEventReport(),
    suppReportFromLot: () => downloadSupplementaryEventReport(),
    suppReportLotsInput: () => downloadSupplementaryEventReport(),
    zipTeamSelect: () => downloadSelectedTeamZip(),
    certOverallWinnerSelect: () => saveOverallWinners("cert"),
    certOverallRunnerSelect: () => saveOverallWinners("cert"),
    ctrlOverallWinnerSelect: () => saveOverallWinners("control"),
    ctrlOverallRunnerSelect: () => saveOverallWinners("control"),
    hodSigInput: () => clickBtnById("uploadHodSigBtn"),
    principalSigInput: () => clickBtnById("uploadPrincipalSigBtn"),
    receiptDateInput: () => clickBtnById("saveReceiptDateBtn"),
    receiptZipTeamSelect: () => previewSelectedTeamReceipt(),
    mailTransport: () => saveSmtpSettings(),
    smtpUsername: () => saveSmtpSettings(),
    smtpFromName: () => saveSmtpSettings(),
    smtpHost: () => saveSmtpSettings(),
    smtpPort: () => saveSmtpSettings(),
    smtpSecurity: () => saveSmtpSettings(),
    smtpPassword: () => saveSmtpSettings(),
    mailApiKey: () => saveSmtpSettings(),
    mailWebhookUrl: () => saveSmtpSettings(),
    mailWebhookSecret: () => saveSmtpSettings(),
    settingEventTitle: () => clickSelectorIn(document.getElementById("settingEventTitle")?.closest(".card"), 'button[onclick*="saveEventTitle"]'),
    winnersMusicFileInput: () => clickBtnById("uploadWinnersMusicBtn"),
    adminWinnersMusicVolume: () => clickBtnById("saveWinnersMusicVolBtn"),
  };

  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" || ev.isComposing) return;
    const target = ev.target;
    if (!target || !target.tagName) return;
    const tag = target.tagName.toUpperCase();

    // Allow native activation on buttons, links, summary toggles, and newlines in textareas (unless Ctrl/Cmd+Enter)
    if (tag === "BUTTON" || tag === "A" || tag === "SUMMARY") return;
    if (tag === "TEXTAREA" && !(ev.ctrlKey || ev.metaKey)) return;

    // 1. If an admin modal is open, trigger its primary action (preferring top-most modal)
    const openModals = document.querySelectorAll(".modal-backdrop.open");
    const openModal =
      target.closest(".modal-backdrop.open") ||
      (openModals.length ? openModals[openModals.length - 1] : null);
    if (openModal && openModal.id && modalEnterHandlers[openModal.id]) {
      ev.preventDefault();
      modalEnterHandlers[openModal.id]();
      return;
    }

    // Only handle form inputs/selects outside modals
    if (tag !== "INPUT" && tag !== "SELECT") return;
    if (target.id === "teamSearchInput" || target.id === "feedbackSearchInput") {
      ev.preventDefault();
      return;
    }

    // 2. Exact field ID match
    if (target.id && exactIdEnterHandlers[target.id]) {
      ev.preventDefault();
      exactIdEnterHandlers[target.id]();
      return;
    }

    // 3. Event editor card inputs -> save that specific event
    const evCard = target.closest(".event-editor-card");
    if (evCard) {
      ev.preventDefault();
      clickSelectorIn(evCard, 'button[onclick*="saveEventDetails"]');
      return;
    }

    // 4. Winner selection dropdowns -> Save Winners Selection
    if (target.classList.contains("winner-select")) {
      ev.preventDefault();
      saveWinners();
      return;
    }

    // 5. PPT file inputs -> click sibling Upload/Replace button
    if (target.id && (target.id.startsWith("adminPptInput_") || target.id.startsWith("adminPptReplaceInput_"))) {
      ev.preventDefault();
      clickSelectorIn(target.parentElement, 'button[onclick*="adminUploadTeamPpt"]');
      return;
    }

    // 6. Pending team selection checkbox -> open bulk approve if any selected
    if (target.classList.contains("pending-team-checkbox")) {
      ev.preventDefault();
      clickBtnById("bulkApproveSelectedBtn");
    }
  });
})();
