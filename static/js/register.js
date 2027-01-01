(function () {
  const FEE = window.FEE_PER_PARTICIPANT || 236;
  const MAX_UPLOAD_SIZE_BYTES = 15 * 1024 * 1024;
  const NAME_REGEX = /^[A-Za-z ]+$/;
  const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  const form = document.getElementById("registrationForm");
  const collegeSelect = document.getElementById("collegeSelect");
  const deptSelect = document.getElementById("departmentSelect");
  const collegeSelectRow = document.getElementById("collegeSelectRow");
  const editCollegeBtn = document.getElementById("editCollegeBtn");
  const inlineCollegeEditRow = document.getElementById("inlineCollegeEditRow");
  const inlineCollegeEditInput = document.getElementById("inlineCollegeEditInput");
  const cancelEditCollegeBtn = document.getElementById("cancelEditCollegeBtn");
  const deptSelectRow = document.getElementById("deptSelectRow");
  const editDeptBtn = document.getElementById("editDeptBtn");
  const inlineDeptEditRow = document.getElementById("inlineDeptEditRow");
  const inlineDeptEditInput = document.getElementById("inlineDeptEditInput");
  const cancelEditDeptBtn = document.getElementById("cancelEditDeptBtn");
  const deptSelectGroup = document.getElementById("deptSelectGroup");
  const otherCollegeFields = document.getElementById("otherCollegeFields");
  const otherCollegeNameGroup = document.getElementById("otherCollegeNameGroup");
  const otherDepartmentNameGroup = document.getElementById("otherDepartmentNameGroup");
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
  let isEditingCollege = false;
  let isEditingDept = false;

  function syncCollegeEditButton() {
    if (!editCollegeBtn) return;
    const val = collegeSelect.value;
    editCollegeBtn.style.display = !isEditingCollege && val && val !== "other" ? "inline-flex" : "none";
  }

  function syncDeptEditButton() {
    if (!editDeptBtn) return;
    const cVal = collegeSelect.value;
    const dVal = deptSelect.value;
    editDeptBtn.style.display = !isEditingDept && cVal !== "other" && dVal && dVal !== "other" ? "inline-flex" : "none";
  }

  function resetInlineCollegeEdit() {
    isEditingCollege = false;
    if (inlineCollegeEditRow) inlineCollegeEditRow.style.display = "none";
    if (collegeSelectRow) collegeSelectRow.style.display = "flex";
    syncCollegeEditButton();
  }

  function resetInlineDeptEdit() {
    isEditingDept = false;
    if (inlineDeptEditRow) inlineDeptEditRow.style.display = "none";
    if (deptSelectRow) deptSelectRow.style.display = "flex";
    syncDeptEditButton();
  }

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

  function isValidParticipantName(name) {
    return name.length >= 2 && name.length <= 100 && NAME_REGEX.test(name);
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
    resetInlineCollegeEdit();
    resetInlineDeptEdit();
    if (collegeId === "other") {
      deptSelectGroup.style.display = "none";
      deptSelect.disabled = true;
      deptSelect.innerHTML = '<option value="">-- Other Selected --</option>';
      otherCollegeFields.style.display = "grid";
      if (otherCollegeNameGroup) otherCollegeNameGroup.style.display = "";
      if (otherDepartmentNameGroup) otherDepartmentNameGroup.style.display = "";
      syncCollegeEditButton();
      syncDeptEditButton();
      return;
    }

    otherCollegeFields.style.display = "none";
    if (otherCollegeNameGroup) otherCollegeNameGroup.style.display = "";
    if (otherDepartmentNameGroup) otherDepartmentNameGroup.style.display = "";
    deptSelectGroup.style.display = "";
    deptSelect.innerHTML = '<option value="">Loading departments...</option>';
    deptSelect.disabled = true;
    syncCollegeEditButton();
    syncDeptEditButton();
    if (!collegeId) {
      deptSelect.innerHTML = '<option value="">-- Select College First --</option>';
      return;
    }
    try {
      const resp = await fetch("/api/departments/" + encodeURIComponent(collegeId));
      const data = await resp.json();
      if (data.success) {
        deptSelect.innerHTML = '<option value="">-- Select Department --</option>';
        (data.departments || []).forEach((d) => {
          const opt = document.createElement("option");
          opt.value = d.id;
          opt.textContent = d.name;
          deptSelect.appendChild(opt);
        });
        const otherOpt = document.createElement("option");
        otherOpt.value = "other";
        otherOpt.textContent = "Other Department";
        deptSelect.appendChild(otherOpt);
        deptSelect.disabled = false;
      } else {
        deptSelect.innerHTML = '<option value="">Failed to load departments</option>';
      }
    } catch (e) {
      deptSelect.innerHTML = '<option value="">Failed to load departments</option>';
    }
    syncDeptEditButton();
  });

  deptSelect.addEventListener("change", function () {
    if (collegeSelect.value === "other") return;
    resetInlineDeptEdit();
    if (this.value === "other") {
      otherCollegeFields.style.display = "grid";
      if (otherCollegeNameGroup) otherCollegeNameGroup.style.display = "none";
      if (otherDepartmentNameGroup) otherDepartmentNameGroup.style.display = "";
      if (otherDepartmentNameInput) otherDepartmentNameInput.focus();
    } else {
      otherCollegeFields.style.display = "none";
    }
    syncDeptEditButton();
  });

  if (editCollegeBtn && inlineCollegeEditRow && inlineCollegeEditInput) {
    editCollegeBtn.addEventListener("click", function () {
      if (!collegeSelect.value || collegeSelect.value === "other") return;
      const selectedText = collegeSelect.options[collegeSelect.selectedIndex]
        ? collegeSelect.options[collegeSelect.selectedIndex].text
        : "";
      inlineCollegeEditInput.value = selectedText;
      isEditingCollege = true;
      if (collegeSelectRow) collegeSelectRow.style.display = "none";
      inlineCollegeEditRow.style.display = "flex";
      inlineCollegeEditInput.focus();
      inlineCollegeEditInput.select();
    });
  }

  if (cancelEditCollegeBtn) {
    cancelEditCollegeBtn.addEventListener("click", resetInlineCollegeEdit);
  }

  if (editDeptBtn && inlineDeptEditRow && inlineDeptEditInput) {
    editDeptBtn.addEventListener("click", function () {
      if (!deptSelect.value || deptSelect.value === "other") return;
      const selectedText = deptSelect.options[deptSelect.selectedIndex]
        ? deptSelect.options[deptSelect.selectedIndex].text
        : "";
      inlineDeptEditInput.value = selectedText;
      isEditingDept = true;
      if (deptSelectRow) deptSelectRow.style.display = "none";
      inlineDeptEditRow.style.display = "flex";
      inlineDeptEditInput.focus();
      inlineDeptEditInput.select();
    });
  }

  if (cancelEditDeptBtn) {
    cancelEditDeptBtn.addEventListener("click", resetInlineDeptEdit);
  }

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

  // Handle event checkbox toggle & fee calculation (same participant names allowed across events)
  function validateSelectedEventParticipants() {
    const namesList = [];
    let selectedEventsCount = 0;
    let firstIssue = null;

    document.querySelectorAll(".event-reg-card").forEach((card) => {
      const chk = card.querySelector(".event-checkbox");
      if (!chk || !chk.checked) return;
      selectedEventsCount += 1;

      const evName = card.dataset.eventName || "the selected event";
      const inputs = Array.from(card.querySelectorAll(".participant-name-input"));

      inputs.forEach((inp) => {
        const cleaned = normalizeName(inp.value);
        if (isValidParticipantName(cleaned)) {
          namesList.push(cleaned);
        } else if (!firstIssue) {
          firstIssue = {
            evName,
            totalSlots: inputs.length,
            inp,
            isEmpty: !cleaned,
            cleaned,
          };
        }
      });
    });

    const allValid = selectedEventsCount > 0 && !firstIssue && namesList.length > 0;
    return {
      namesList,
      selectedEventsCount,
      firstIssue,
      allValid,
    };
  }

  function recalculateFee() {
    const validation = validateSelectedEventParticipants();
    const namesList = validation.namesList;
    const count = namesList.length;
    const total = count * FEE;
    uniqueCountDisplay.textContent = String(count);
    totalFeeDisplay.textContent = "₹" + total;
    receiptHintAmount.textContent = String(total);
    uniqueNamesPreview.textContent = count > 0 ? namesList.join(", ") : "No participants entered yet";

    const upiPayBtn = document.getElementById("upiPayBtn");
    const upiPayBtnText = document.getElementById("upiPayBtnText");
    const upiDesktopHint = document.getElementById("upiDesktopHint");
    const upiHintAmt = document.getElementById("upiHintAmt");
    const upiCfg = window.PAYMENT_UPI_CONFIG || {};
    if (upiPayBtn && upiCfg.upiId) {
      if (validation.allValid && total > 0) {
        const params = new URLSearchParams();
        params.set("pa", upiCfg.upiId);
        params.set("pn", upiCfg.payeeName || "EYIS-2k27 Organizing Committee");
        if (upiCfg.mc) {
          params.set("mc", upiCfg.mc);
        }
        params.set("am", total.toFixed(2));
        params.set("cu", "INR");
        params.set("tn", "EYIS-2k27 Registration Fee");
        upiPayBtn.href = "upi://pay?" + params.toString();
        upiPayBtn.setAttribute("aria-disabled", "false");
        upiPayBtn.style.opacity = "1";
        upiPayBtn.title = "Pay exact calculated amount via your UPI app";
        if (upiPayBtnText) upiPayBtnText.textContent = `Pay ₹${total} via UPI App`;
        if (upiHintAmt) upiHintAmt.textContent = String(total);
      } else {
        upiPayBtn.href = "#upi-disabled";
        upiPayBtn.setAttribute("aria-disabled", "true");
        upiPayBtn.style.opacity = "0.5";
        upiPayBtn.title = validation.selectedEventsCount > 0
          ? "Enter all valid participant names for every selected event before paying"
          : "Select events and enter participant names first to pay via your UPI app";
        if (upiPayBtnText) {
          upiPayBtnText.textContent = validation.selectedEventsCount > 0
            ? "Complete All Participant Names to Pay"
            : "Enter Participants to Pay via UPI";
        }
        if (upiDesktopHint) upiDesktopHint.style.display = "none";
      }
    }

    return {
      count,
      total,
      names: namesList,
      allValid: validation.allValid,
      selectedEventsCount: validation.selectedEventsCount,
      firstIssue: validation.firstIssue,
    };
  }

  const upiPayBtnEl = document.getElementById("upiPayBtn");
  if (upiPayBtnEl) {
    upiPayBtnEl.addEventListener("click", function (e) {
      const feeInfo = recalculateFee();
      if (this.getAttribute("aria-disabled") === "true" || !feeInfo.allValid) {
        e.preventDefault();
        if (feeInfo.selectedEventsCount === 0) {
          showError("Please select at least one event and enter all participant name(s) before making payment.");
          return;
        }
        if (feeInfo.firstIssue) {
          const issue = feeInfo.firstIssue;
          if (issue.isEmpty) {
            showError(`Please enter all ${issue.totalSlots} participant name(s) for ${issue.evName} before making payment.`);
          } else {
            const errEl = issue.inp.parentElement.querySelector(".name-error");
            if (errEl) errEl.style.display = "block";
            showError(`Invalid participant name "${issue.cleaned}" in ${issue.evName}. Only letters and spaces are allowed (2–100 characters).`);
          }
          issue.inp.focus();
        }
        return;
      }
      clearError();
      const upiDesktopHint = document.getElementById("upiDesktopHint");
      if (upiDesktopHint) {
        upiDesktopHint.style.display = "block";
      }
    });
  }

  document.querySelectorAll(".event-checkbox").forEach((chk) => {
    chk.addEventListener("change", function () {
      const card = this.closest(".event-reg-card");
      if (this.checked) {
        card.classList.add("active");
      } else {
        card.classList.remove("active");
        card.querySelectorAll(".name-error").forEach((e) => (e.style.display = "none"));
        card.querySelectorAll(".participant-name-input").forEach((inp) => {
          inp.style.borderColor = "";
        });
      }
      recalculateFee();
    });
  });

  document.querySelectorAll(".participant-name-input").forEach((inp) => {
    inp.addEventListener("input", function () {
      const errEl = this.parentElement.querySelector(".name-error");
      const val = normalizeName(this.value);
      if (val && !isValidParticipantName(val)) {
        errEl.style.display = "block";
      } else {
        errEl.style.display = "none";
      }
      recalculateFee();
    });
  });

  function hasAllowedPptExtension(filename) {
    if (!filename || !filename.includes(".")) return false;
    const ext = filename.split(".").pop().toLowerCase();
    return ext === "ppt" || ext === "pptx";
  }

  function validateSelectedFileSize(inputEl, label) {
    if (!inputEl) return;
    inputEl.addEventListener("change", function () {
      const file = this.files && this.files[0];
      if (!file) return;
      if (file.size > MAX_UPLOAD_SIZE_BYTES) {
        this.value = "";
        alert(`${label} exceeds the 15 MB upload limit. Please select a smaller file.`);
      }
    });
  }

  function setupPptFileInput(inputEl) {
    if (!inputEl) return;
    const removeBtn = document.querySelector(`.ppt-remove-btn[data-target-input="${inputEl.id}"]`);

    function syncRemoveButton() {
      if (!removeBtn) return;
      const hasFile = Boolean(inputEl.files && inputEl.files.length > 0);
      removeBtn.style.display = hasFile ? "inline-flex" : "none";
    }

    inputEl.addEventListener("change", function () {
      const file = this.files && this.files[0];
      if (!file) {
        syncRemoveButton();
        return;
      }
      if (!hasAllowedPptExtension(file.name)) {
        this.value = "";
        syncRemoveButton();
        const msg = "Only .ppt and .pptx presentation files are allowed.";
        showError(msg);
        alert(msg);
        return;
      }
      if (file.size > MAX_UPLOAD_SIZE_BYTES) {
        this.value = "";
        syncRemoveButton();
        const msg = "Presentation file exceeds the 15 MB upload limit. Please select a smaller file.";
        showError(msg);
        alert(msg);
        return;
      }
      clearError();
      syncRemoveButton();
    });

    if (removeBtn) {
      removeBtn.addEventListener("click", function () {
        inputEl.value = "";
        clearError();
        syncRemoveButton();
      });
    }

    syncRemoveButton();
  }

  validateSelectedFileSize(document.getElementById("paymentReceiptInput"), "Payment receipt file");
  document.querySelectorAll(".paper-ppt-input").forEach((inp) => {
    setupPptFileInput(inp);
  });

  function collectAndValidate() {
    clearError();
    if (!collegeSelect.value) {
      showError("Please select your College Name.");
      return null;
    }

    const selectedCollegeText =
      collegeSelect.selectedIndex >= 0 ? collegeSelect.options[collegeSelect.selectedIndex].text : "";
    const selectedDeptText =
      deptSelect.selectedIndex >= 0 ? deptSelect.options[deptSelect.selectedIndex].text : "";

    const editedCollegeVal =
      isEditingCollege && inlineCollegeEditInput ? normalizeName(inlineCollegeEditInput.value) : "";
    const editedDeptVal =
      isEditingDept && inlineDeptEditInput ? normalizeName(inlineDeptEditInput.value) : "";

    const hasEditedCollege =
      isEditingCollege && editedCollegeVal !== normalizeName(selectedCollegeText);
    const hasEditedDept =
      isEditingDept && editedDeptVal !== normalizeName(selectedDeptText);

    const isOtherCollege = collegeSelect.value === "other" || hasEditedCollege;
    const isOtherDept = !isOtherCollege && (deptSelect.value === "other" || hasEditedDept);
    let collegeId = collegeSelect.value;
    let collegeName = "";
    let deptId = "";
    let deptName = "";

    if (collegeSelect.value === "other") {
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
    } else if (hasEditedCollege) {
      collegeId = "other";
      collegeName = editedCollegeVal;
      if (!collegeName || collegeName.length < 3) {
        showError("Please enter your full College Name (at least 3 characters).");
        inlineCollegeEditInput.focus();
        return null;
      }
      if (isEditingDept) {
        deptName = editedDeptVal;
        if (!deptName || deptName.length < 2) {
          showError("Please enter your Department Name (at least 2 characters).");
          inlineDeptEditInput.focus();
          return null;
        }
      } else if (deptSelect.value === "other") {
        deptName = normalizeName(otherDepartmentNameInput.value);
        if (!deptName || deptName.length < 2) {
          showError("Please enter your Department Name (at least 2 characters).");
          otherDepartmentNameInput.focus();
          return null;
        }
      } else if (!deptSelect.value) {
        showError("Please select your Department.");
        return null;
      } else {
        deptName = selectedDeptText;
      }
      deptId = "other";
    } else if (isOtherDept) {
      if (isEditingCollege && (!editedCollegeVal || editedCollegeVal.length < 3)) {
        showError("Please enter your full College Name (at least 3 characters).");
        inlineCollegeEditInput.focus();
        return null;
      }
      collegeName = selectedCollegeText;
      deptId = "other";
      deptName = hasEditedDept ? editedDeptVal : normalizeName(otherDepartmentNameInput.value);
      if (!deptName || deptName.length < 2) {
        showError("Please enter your Department Name (at least 2 characters).");
        (hasEditedDept ? inlineDeptEditInput : otherDepartmentNameInput).focus();
        return null;
      }
    } else {
      if (isEditingCollege && (!editedCollegeVal || editedCollegeVal.length < 3)) {
        showError("Please enter your full College Name (at least 3 characters).");
        inlineCollegeEditInput.focus();
        return null;
      }
      if (isEditingDept && (!editedDeptVal || editedDeptVal.length < 2)) {
        showError("Please enter your Department Name (at least 2 characters).");
        inlineDeptEditInput.focus();
        return null;
      }
      if (!deptSelect.value) {
        showError("Please select your Department.");
        return null;
      }
      collegeName = selectedCollegeText;
      deptId = deptSelect.value;
      deptName = selectedDeptText;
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
        if (!cleaned) {
          showError(`Please enter all ${inputs.length} participant name(s) for ${evName} (or uncheck the event).`);
          inp.focus();
          return null;
        }
        if (!isValidParticipantName(cleaned)) {
          inp.parentElement.querySelector(".name-error").style.display = "block";
          showError(`Invalid participant name "${cleaned}" in ${evName}. Only letters and spaces are allowed (2–100 characters).`);
          inp.focus();
          return null;
        }
        names.push(cleaned);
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
    if (pptRequired && pptInputEl && pptInputEl.files && pptInputEl.files.length > 0) {
      pptFile = pptInputEl.files[0];
      if (!hasAllowedPptExtension(pptFile.name)) {
        showError("Presentation file must be in .ppt or .pptx format only.");
        return null;
      }
      if (pptFile.size > MAX_UPLOAD_SIZE_BYTES) {
        showError("Presentation file must be less than 15 MB.");
        return null;
      }
    }

    const receiptInput = document.getElementById("paymentReceiptInput");
    if (!receiptInput.files || receiptInput.files.length === 0) {
      showError("Please upload your payment receipt before proceeding.");
      return null;
    }
    const receiptFile = receiptInput.files[0];
    if (receiptFile.size > MAX_UPLOAD_SIZE_BYTES) {
      showError("Payment receipt file must be less than 15 MB.");
      return null;
    }
    const recExt = receiptFile.name.split(".").pop().toLowerCase();
    if (!["png", "jpg", "jpeg", "pdf"].includes(recExt)) {
      showError("Payment receipt must be a PNG, JPG, JPEG, or PDF file.");
      return null;
    }

    const feeInfo = recalculateFee();

    return {
      isOtherCollege,
      isOtherDept,
      collegeId,
      collegeName,
      deptId,
      deptName,
      email,
      selectedEvents,
      summaryEvents,
      pptRequired,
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
      if (payload.isOtherCollege || payload.isOtherDept) {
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
      <div class="sub-panel-box" style="display: grid; gap: 8px; margin-bottom: 14px;">
        <div><strong>College:</strong> ${escapeHtml(payload.collegeName)}</div>
        <div><strong>Department:</strong> ${escapeHtml(payload.deptName)}</div>
        <div><strong>Coordinator / Team Leader Email:</strong> ${escapeHtml(payload.email)}</div>
        <div><strong>Total Participants:</strong> ${payload.feeInfo.count} (${escapeHtml(payload.feeInfo.names.join(", "))})</div>
        <div><strong>Total Registration Fee (Incl. of Taxes):</strong> ₹${payload.feeInfo.total}</div>
        <div><strong>Payment Receipt:</strong> ${escapeHtml(payload.receiptFile.name)}</div>
        ${
          payload.pptFile
            ? `<div><strong>Paper Presentation File:</strong> ${escapeHtml(payload.pptFile.name)}</div>`
            : payload.pptRequired
            ? `<div><strong>Paper Presentation File:</strong> Not uploaded yet (must upload before 6<sup>th</sup> January 2027 via Team Login)</div>`
            : ""
        }
      </div>
      <div style="font-weight: 700; margin-bottom: 8px;">Selected Events &amp; Participants:</div>
      <ul style="margin: 0; padding-left: 20px; display: grid; gap: 6px;">
    `;
    payload.summaryEvents.forEach((ev) => {
      html += `<li><strong>${escapeHtml(ev.evName)}:</strong> ${escapeHtml(ev.names.join(", "))}</li>`;
    });
    html += "</ul>";

    confirmSummaryBody.innerHTML = html;
    const pptNoteEl = document.getElementById("confirmPptDeadlineNote");
    if (pptNoteEl) {
      pptNoteEl.style.display = payload.pptRequired && !payload.pptFile ? "block" : "none";
    }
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
    } else if (validatedPayload.isOtherDept) {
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

  // Enter key support on registration form & confirmation/demo modals
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.isComposing) return;
    const tag = e.target && e.target.tagName ? e.target.tagName.toUpperCase() : "";
    if (tag === "BUTTON" || tag === "A" || tag === "TEXTAREA" || tag === "SUMMARY") return;

    if (demoModal && demoModal.classList.contains("open")) {
      e.preventDefault();
      if (okDemoBtn) okDemoBtn.click();
      return;
    }
    if (confirmModal && confirmModal.classList.contains("open")) {
      e.preventDefault();
      if (finalSubmitBtn && !finalSubmitBtn.disabled) finalSubmitBtn.click();
      return;
    }
    if (form && e.target && form.contains(e.target) && (tag === "INPUT" || tag === "SELECT")) {
      e.preventDefault();
      if (reviewSubmitBtn && !reviewSubmitBtn.disabled) reviewSubmitBtn.click();
    }
  });

  // Sync initial UI state (e.g., if browser restored checkbox/input values on back navigation)
  document.querySelectorAll(".event-checkbox").forEach((chk) => {
    const card = chk.closest(".event-reg-card");
    if (card) {
      card.classList.toggle("active", chk.checked);
    }
  });
  recalculateFee();
})();
