(function () {
  const FEE = window.FEE_PER_PARTICIPANT || 236;
  const NAME_REGEX = /^[A-Za-z ]+$/;
  const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  const collegeSelect = document.getElementById("collegeSelect");
  const deptSelect = document.getElementById("departmentSelect");
  const deptSelectGroup = document.getElementById("deptSelectGroup");
  const otherCollegeFields = document.getElementById("otherCollegeFields");
  const otherCollegeNameInput = document.getElementById("otherCollegeName");
  const otherDepartmentNameInput = document.getElementById("otherDepartmentName");
  const leaderEmailInput = document.getElementById("leaderEmail");
  const emailFeedback = document.getElementById("emailCheckFeedback");
  const errorBanner = document.getElementById("formErrorBanner");

  const uniqueCountDisplay = document.getElementById("uniqueCountDisplay");
  const uniqueNamesPreview = document.getElementById("uniqueNamesPreview");
  const totalFeeDisplay = document.getElementById("totalFeeDisplay");
  const receiptHintAmount = document.getElementById("receiptHintAmount");

  const reviewSubmitBtn = document.getElementById("reviewSubmitBtn");
  const confirmModal = document.getElementById("confirmModal");
  const closeConfirmModalBtn = document.getElementById("closeConfirmModalBtn");
  const editDetailsBtn = document.getElementById("editDetailsBtn");
  const finalSubmitBtn = document.getElementById("finalSubmitBtn");
  const confirmSummaryBody = document.getElementById("confirmSummaryBody");

  let emailAlreadyRegistered = false;

  function showError(msg) {
    errorBanner.textContent = msg;
    errorBanner.style.display = "block";
    errorBanner.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function clearError() {
    errorBanner.style.display = "none";
    errorBanner.textContent = "";
  }

  function normalizeName(str) {
    return (str || "").trim().replace(/\s+/g, " ");
  }

  window.toggleRulesPreview = function (eventId) {
    const box = document.getElementById("rulesBox_" + eventId);
    if (box) {
      box.style.display = box.style.display === "none" ? "block" : "none";
    }
  };

  window.toggleEventCard = function (headerEl, ev) {
    const card = headerEl.closest(".event-reg-card");
    const chk = card.querySelector(".event-checkbox");
    if (ev.target !== chk && ev.target.tagName !== "LABEL") {
      chk.checked = !chk.checked;
      chk.dispatchEvent(new Event("change"));
    }
  };

  // Load departments dynamically on college change (or show manual inputs for "other")
  collegeSelect.addEventListener("change", async function () {
    const collegeId = this.value;
    if (collegeId === "other") {
      deptSelectGroup.style.display = "none";
      deptSelect.disabled = true;
      deptSelect.innerHTML = '<option value="">-- Other Selected --</option>';
      otherCollegeFields.style.display = "grid";
      return;
    }

    otherCollegeFields.style.display = "none";
    deptSelectGroup.style.display = "";
    deptSelect.innerHTML = '<option value="">Loading departments...</option>';
    deptSelect.disabled = true;
    if (!collegeId) {
      deptSelect.innerHTML = '<option value="">-- Select College First --</option>';
      return;
    }
    try {
      const resp = await fetch("/api/departments/" + encodeURIComponent(collegeId));
      const data = await resp.json();
      if (data.success && data.departments.length) {
        deptSelect.innerHTML = '<option value="">-- Select Department --</option>';
        data.departments.forEach((d) => {
          const opt = document.createElement("option");
          opt.value = d.id;
          opt.textContent = d.name;
          deptSelect.appendChild(opt);
        });
        deptSelect.disabled = false;
      } else {
        deptSelect.innerHTML = '<option value="">No available departments for this college</option>';
      }
    } catch (e) {
      deptSelect.innerHTML = '<option value="">Failed to load departments</option>';
    }
  });

  // Check duplicate email
  leaderEmailInput.addEventListener("blur", async function () {
    const email = this.value.trim().toLowerCase();
    emailFeedback.style.display = "none";
    emailAlreadyRegistered = false;
    if (!email || !EMAIL_REGEX.test(email)) return;
    try {
      const resp = await fetch("/api/check-email?email=" + encodeURIComponent(email));
      const data = await resp.json();
      if (data.exists) {
        emailAlreadyRegistered = true;
        emailFeedback.textContent = "This email is already registered. Only one registration per email is permitted.";
        emailFeedback.style.display = "block";
      }
    } catch (_) {}
  });

  // Handle event checkbox toggle & fee calculation
  function findParticipantConflicts() {
    const seen = new Map();
    const conflicts = new Map();

    document.querySelectorAll(".event-reg-card").forEach((card) => {
      const chk = card.querySelector(".event-checkbox");
      if (!chk.checked) return;
      const evId = card.dataset.eventId;
      const evName = card.dataset.eventName;

      card.querySelectorAll(".participant-name-input").forEach((inp) => {
        const cleaned = normalizeName(inp.value);
        if (!cleaned || cleaned.length < 2 || !NAME_REGEX.test(cleaned)) return;
        const key = cleaned.toLowerCase();
        if (seen.has(key)) {
          const prev = seen.get(key);
          const message =
            prev.eventId === evId
              ? `"${cleaned}" is already entered in ${evName}. Duplicate participant names are not allowed.`
              : `"${cleaned}" is already entered in "${prev.eventName}". Each participant is allowed in only one event.`;
          conflicts.set(inp, {
            key,
            name: cleaned,
            eventId: evId,
            eventName: evName,
            otherEventId: prev.eventId,
            otherEventName: prev.eventName,
            message,
          });
        } else {
          seen.set(key, { eventId: evId, eventName: evName, name: cleaned, input: inp });
        }
      });
    });

    return conflicts;
  }

  function updateDuplicateIndicators() {
    const conflicts = findParticipantConflicts();
    document.querySelectorAll(".participant-name-input").forEach((inp) => {
      const dupEl = inp.parentElement.querySelector(".duplicate-error");
      const conflict = conflicts.get(inp);
      if (conflict) {
        if (dupEl) {
          dupEl.textContent = conflict.message;
          dupEl.style.display = "block";
        }
        inp.style.borderColor = "#ef4444";
      } else {
        if (dupEl) {
          dupEl.textContent = "";
          dupEl.style.display = "none";
        }
        inp.style.borderColor = "";
        delete inp.dataset.lastAlertKey;
      }
    });
    return conflicts;
  }

  function recalculateFee() {
    const uniqueMap = new Map();
    document.querySelectorAll(".event-reg-card").forEach((card) => {
      const chk = card.querySelector(".event-checkbox");
      if (!chk.checked) return;
      card.querySelectorAll(".participant-name-input").forEach((inp) => {
        const cleaned = normalizeName(inp.value);
        if (cleaned.length >= 2 && NAME_REGEX.test(cleaned)) {
          const key = cleaned.toLowerCase();
          if (!uniqueMap.has(key)) {
            uniqueMap.set(key, cleaned);
          }
        }
      });
    });
    const count = uniqueMap.size;
    const total = count * FEE;
    uniqueCountDisplay.textContent = String(count);
    totalFeeDisplay.textContent = "₹" + total;
    receiptHintAmount.textContent = String(total);
    uniqueNamesPreview.textContent = count > 0 ? Array.from(uniqueMap.values()).join(", ") : "No participants entered yet";
    return { count, total, names: Array.from(uniqueMap.values()) };
  }

  document.querySelectorAll(".event-checkbox").forEach((chk) => {
    chk.addEventListener("change", function () {
      const card = this.closest(".event-reg-card");
      if (this.checked) {
        card.classList.add("active");
      } else {
        card.classList.remove("active");
        card.querySelectorAll(".name-error").forEach((e) => (e.style.display = "none"));
        card.querySelectorAll(".duplicate-error").forEach((e) => {
          e.textContent = "";
          e.style.display = "none";
        });
        card.querySelectorAll(".participant-name-input").forEach((inp) => {
          inp.style.borderColor = "";
          delete inp.dataset.lastAlertKey;
        });
      }
      const conflicts = updateDuplicateIndicators();
      recalculateFee();
      if (this.checked) {
        for (const inp of card.querySelectorAll(".participant-name-input")) {
          const conflict = conflicts.get(inp);
          if (conflict) {
            const sig = `${conflict.key}|${conflict.otherEventId}`;
            if (inp.dataset.lastAlertKey !== sig) {
              inp.dataset.lastAlertKey = sig;
              alert(conflict.message);
            }
            break;
          }
        }
      }
    });
  });

  document.querySelectorAll(".participant-name-input").forEach((inp) => {
    inp.addEventListener("input", function () {
      const errEl = this.parentElement.querySelector(".name-error");
      const val = normalizeName(this.value);
      if (val && (!NAME_REGEX.test(val) || val.length < 2)) {
        errEl.style.display = "block";
      } else {
        errEl.style.display = "none";
      }
      updateDuplicateIndicators();
      recalculateFee();
    });

    inp.addEventListener("blur", function () {
      const conflicts = updateDuplicateIndicators();
      const conflict = conflicts.get(this);
      if (conflict) {
        const sig = `${conflict.key}|${conflict.otherEventId}`;
        if (this.dataset.lastAlertKey !== sig) {
          this.dataset.lastAlertKey = sig;
          alert(conflict.message);
        }
      }
    });
  });

  function collectAndValidate() {
    clearError();
    if (!collegeSelect.value) {
      showError("Please select your College Name.");
      return null;
    }

    const isOtherCollege = collegeSelect.value === "other";
    let collegeName = "";
    let deptId = "";
    let deptName = "";

    if (isOtherCollege) {
      collegeName = normalizeName(otherCollegeNameInput.value);
      deptName = normalizeName(otherDepartmentNameInput.value);
      if (!collegeName || collegeName.length < 3) {
        showError("Please enter your full College Name (at least 3 characters).");
        otherCollegeNameInput.focus();
        return null;
      }
      if (!deptName || deptName.length < 2) {
        showError("Please enter your Department Name (at least 2 characters).");
        otherDepartmentNameInput.focus();
        return null;
      }
    } else {
      if (!deptSelect.value) {
        showError("Please select your Department.");
        return null;
      }
      collegeName = collegeSelect.options[collegeSelect.selectedIndex].text;
      deptId = deptSelect.value;
      deptName = deptSelect.options[deptSelect.selectedIndex].text;
    }

    const email = leaderEmailInput.value.trim().toLowerCase();
    if (!email || !EMAIL_REGEX.test(email)) {
      showError("Please enter a valid Coordinator / Team Leader Email Address.");
      return null;
    }
    if (emailAlreadyRegistered) {
      showError("This Coordinator / Team Leader email has already been registered. Only one registration per email is permitted.");
      return null;
    }

    const selectedEvents = {};
    const summaryEvents = [];
    const seenParticipantEvents = new Map();
    let pptRequired = false;
    let pptInputEl = null;

    const cards = Array.from(document.querySelectorAll(".event-reg-card"));
    for (const card of cards) {
      const chk = card.querySelector(".event-checkbox");
      if (!chk.checked) continue;

      const evId = card.dataset.eventId;
      const evName = card.dataset.eventName;
      const reqPpt = card.dataset.requiresPpt === "1";
      const inputs = Array.from(card.querySelectorAll(".participant-name-input"));

      const names = [];
      for (const inp of inputs) {
        const cleaned = normalizeName(inp.value);
        if (!cleaned) continue;
        if (!NAME_REGEX.test(cleaned) || cleaned.length < 2) {
          inp.parentElement.querySelector(".name-error").style.display = "block";
          showError(`Invalid participant name "${cleaned}" in ${evName}. Only letters and spaces are allowed.`);
          return null;
        }
        const key = cleaned.toLowerCase();
        if (seenParticipantEvents.has(key)) {
          const prevEvent = seenParticipantEvents.get(key);
          const dupMsg =
            prevEvent === evName
              ? `"${cleaned}" is entered multiple times in ${evName}. Duplicate participant names are not allowed.`
              : `"${cleaned}" is already entered in "${prevEvent}". Each participant is allowed in only one event.`;
          updateDuplicateIndicators();
          showError(dupMsg);
          alert(dupMsg);
          inp.focus();
          return null;
        }
        seenParticipantEvents.set(key, evName);
        names.push(cleaned);
      }

      if (names.length === 0) {
        showError(`Please enter at least one participant name for ${evName} (or uncheck the event).`);
        return null;
      }

      if (reqPpt) {
        pptRequired = true;
        pptInputEl = card.querySelector(".paper-ppt-input");
      }

      selectedEvents[evId] = names;
      summaryEvents.push({ evId, evName, names });
    }

    if (summaryEvents.length === 0) {
      showError("Please select at least one event and enter participant name(s).");
      return null;
    }

    let pptFile = null;
    if (pptRequired) {
      if (!pptInputEl || !pptInputEl.files || pptInputEl.files.length === 0) {
        showError("Presentation upload is required for the selected event: please upload a .ppt, .pptx, or .pdf file.");
        return null;
      }
      pptFile = pptInputEl.files[0];
      const pptExt = pptFile.name.split(".").pop().toLowerCase();
      if (!["ppt", "pptx", "pdf"].includes(pptExt)) {
        showError("Presentation file must be in .ppt, .pptx, or .pdf format.");
        return null;
      }
    }

    const receiptInput = document.getElementById("paymentReceiptInput");
    if (!receiptInput.files || receiptInput.files.length === 0) {
      showError("Please upload your payment receipt before proceeding.");
      return null;
    }
    const receiptFile = receiptInput.files[0];
    const recExt = receiptFile.name.split(".").pop().toLowerCase();
    if (!["png", "jpg", "jpeg", "pdf"].includes(recExt)) {
      showError("Payment receipt must be a PNG, JPG, JPEG, or PDF file.");
      return null;
    }

    const feeInfo = recalculateFee();

    return {
      isOtherCollege,
      collegeId: collegeSelect.value,
      collegeName,
      deptId,
      deptName,
      email,
      selectedEvents,
      summaryEvents,
      pptFile,
      receiptFile,
      feeInfo,
    };
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  let validatedPayload = null;

  reviewSubmitBtn.addEventListener("click", async function () {
    const payload = collectAndValidate();
    if (!payload) return;

    reviewSubmitBtn.disabled = true;
    reviewSubmitBtn.textContent = "Verifying...";
    try {
      const emailResp = await fetch("/api/check-email?email=" + encodeURIComponent(payload.email));
      const emailData = await emailResp.json();
      if (emailData.exists) {
        emailAlreadyRegistered = true;
        emailFeedback.textContent = "This email is already registered. Only one registration per email is permitted.";
        emailFeedback.style.display = "block";
        showError("This Coordinator / Team Leader email has already been registered. Only one registration per email is permitted.");
        return;
      }
      if (payload.isOtherCollege) {
        const teamResp = await fetch(
          "/api/check-team?college_name=" +
            encodeURIComponent(payload.collegeName) +
            "&department_name=" +
            encodeURIComponent(payload.deptName)
        );
        const teamData = await teamResp.json();
        if (teamData.exists) {
          showError(`${payload.collegeName} (${payload.deptName}) is already registered and approved.`);
          return;
        }
      }
    } catch (_) {
      // Backend /api/register still enforces uniqueness atomically
    } finally {
      reviewSubmitBtn.disabled = false;
      reviewSubmitBtn.textContent = "Register Team";
    }

    validatedPayload = payload;

    let html = `
      <div style="display: grid; gap: 8px; margin-bottom: 14px; background: rgba(15,23,42,0.75); padding: 14px; border-radius: 10px; border: 1px solid rgba(59,130,246,0.25);">
        <div><strong>College:</strong> ${escapeHtml(payload.collegeName)}</div>
        <div><strong>Department:</strong> ${escapeHtml(payload.deptName)}</div>
        <div><strong>Coordinator / Team Leader Email:</strong> ${escapeHtml(payload.email)}</div>
        <div><strong>Total Participants:</strong> ${payload.feeInfo.count} (${escapeHtml(payload.feeInfo.names.join(", "))})</div>
        <div><strong>Total Registration Fee (Incl. of Taxes):</strong> ₹${payload.feeInfo.total}</div>
        <div><strong>Payment Receipt:</strong> ${escapeHtml(payload.receiptFile.name)}</div>
        ${payload.pptFile ? `<div><strong>Paper Presentation File:</strong> ${escapeHtml(payload.pptFile.name)}</div>` : ""}
      </div>
      <div style="font-weight: 700; margin-bottom: 8px;">Selected Events &amp; Participants:</div>
      <ul style="margin: 0; padding-left: 20px; display: grid; gap: 6px;">
    `;
    payload.summaryEvents.forEach((ev) => {
      html += `<li><strong>${escapeHtml(ev.evName)}:</strong> ${escapeHtml(ev.names.join(", "))}</li>`;
    });
    html += "</ul>";

    confirmSummaryBody.innerHTML = html;
    confirmModal.classList.add("open");
  });

  function closeConfirmModal() {
    confirmModal.classList.remove("open");
  }

  closeConfirmModalBtn.addEventListener("click", closeConfirmModal);
  editDetailsBtn.addEventListener("click", closeConfirmModal);

  finalSubmitBtn.addEventListener("click", async function () {
    if (!validatedPayload) return;
    finalSubmitBtn.disabled = true;
    finalSubmitBtn.textContent = "Submitting...";

    const fd = new FormData();
    fd.append("college_id", validatedPayload.collegeId);
    fd.append("department_id", validatedPayload.deptId);
    if (validatedPayload.isOtherCollege) {
      fd.append("other_college_name", validatedPayload.collegeName);
      fd.append("other_department_name", validatedPayload.deptName);
    }
    fd.append("leader_email", validatedPayload.email);
    fd.append("events_json", JSON.stringify(validatedPayload.selectedEvents));
    fd.append("payment_receipt", validatedPayload.receiptFile);
    if (validatedPayload.pptFile) {
      fd.append("paper_ppt", validatedPayload.pptFile);
    }

    try {
      const resp = await fetch("/api/register", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        closeConfirmModal();
        showError(data.error || "Registration failed. Please check your entries.");
        return;
      }
      window.location.href = data.redirect_url;
    } catch (err) {
      closeConfirmModal();
      showError("Network error while submitting registration. Please try again.");
    } finally {
      finalSubmitBtn.disabled = false;
      finalSubmitBtn.textContent = "Confirm & Register";
    }
  });

  // Demo screenshot modal
  const demoBtn = document.getElementById("openDemoScreenshotBtn");
  const demoModal = document.getElementById("demoScreenshotModal");
  const closeDemoBtn = document.getElementById("closeDemoScreenshotBtn");
  const okDemoBtn = document.getElementById("okDemoScreenshotBtn");

  if (demoBtn && demoModal) {
    function closeDemoModal() {
      demoModal.classList.remove("open");
    }
    demoBtn.addEventListener("click", () => demoModal.classList.add("open"));
    if (closeDemoBtn) closeDemoBtn.addEventListener("click", closeDemoModal);
    if (okDemoBtn) okDemoBtn.addEventListener("click", closeDemoModal);
    demoModal.addEventListener("click", (e) => {
      if (e.target === demoModal) closeDemoModal();
    });
  }
})();
