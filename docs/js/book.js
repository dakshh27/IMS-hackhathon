/* Candidate Self-Service Booking Page Logic */

const pathParts = window.location.pathname.split("/").filter(Boolean);
const bookingToken = new URLSearchParams(window.location.search).get("token") || pathParts[pathParts.length - 1];

let pageContext = null;
let selectedSlotObj = null;
let selectedDate = null;
let rescheduleSlotObj = null;
let rescheduleDate = null;

async function loadBookingContext() {
  const loadingEl = document.getElementById("booking-loading");
  const errorCard = document.getElementById("booking-error-card");
  const errorMsg = document.getElementById("booking-error-msg");
  const mainEl = document.getElementById("booking-main");

  try {
    pageContext = await apiFetch(`/api/public/book/${encodeURIComponent(bookingToken)}`, {
      skipAuth: true,
      skipAuthRedirect: true,
    });
    loadingEl.style.display = "none";

    if (pageContext.is_revoked) {
      errorMsg.textContent = "This booking link has been revoked by the recruiter.";
      errorCard.style.display = "block";
      return;
    }
    if (pageContext.is_expired && !pageContext.is_booked) {
      errorMsg.textContent = "This booking link has expired. Please request a new link from your recruiter.";
      errorCard.style.display = "block";
      return;
    }

    mainEl.style.display = "grid";
    renderContextSummary();

    if (pageContext.is_booked && pageContext.interview) {
      renderConfirmedView(pageContext.interview);
    } else {
      renderSlotSelector();
    }
  } catch (err) {
    loadingEl.style.display = "none";
    errorMsg.textContent = err.message || "Unable to load booking invitation.";
    errorCard.style.display = "block";
  }
}

function renderContextSummary() {
  document.getElementById("ctx-type").textContent = pageContext.interview_type.replaceAll("_", " ");
  document.getElementById("ctx-role").textContent = pageContext.job_role_title;
  document.getElementById("ctx-dept").textContent = pageContext.department;
  document.getElementById("ctx-candidate").textContent = pageContext.candidate_name;
  document.getElementById("ctx-email").textContent = pageContext.candidate_email_masked;
  document.getElementById("ctx-interviewer").textContent = pageContext.interviewer_name;
  document.getElementById("ctx-interviewer-title").textContent = pageContext.interviewer_title;
  document.getElementById("ctx-duration").textContent = `${pageContext.duration_minutes} minutes`;
  document.getElementById("ctx-expires").textContent = formatIST(pageContext.expires_at_ist);

  const panelEl = document.getElementById("ctx-panel");
  if (pageContext.panel_interviewers && pageContext.panel_interviewers.length > 0) {
    panelEl.textContent = `Panel: + ${pageContext.panel_interviewers.join(", ")}`;
  } else {
    panelEl.textContent = "";
  }
}

function groupSlotsByDate(slots) {
  const groups = {};
  for (const s of slots) {
    if (!groups[s.date_ist]) groups[s.date_ist] = [];
    groups[s.date_ist].push(s);
  }
  return groups;
}

function renderSlotSelector() {
  document.getElementById("booking-slot-panel").style.display = "block";
  document.getElementById("booking-confirmed-panel").style.display = "none";

  const slots = pageContext.available_slots || [];
  const datePillsEl = document.getElementById("date-pills");
  const slotsContainer = document.getElementById("slots-container");
  const confirmBtn = document.getElementById("confirm-booking-btn");
  confirmBtn.disabled = !selectedSlotObj;

  if (slots.length === 0) {
    datePillsEl.innerHTML = "";
    slotsContainer.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No available slots right now. Please check back later or contact your recruiter.</div>`;
    return;
  }

  const grouped = groupSlotsByDate(slots);
  const dates = Object.keys(grouped).sort();
  if (!selectedDate || !grouped[selectedDate]) {
    selectedDate = dates[0];
  }

  datePillsEl.innerHTML = dates
    .map(
      (d) =>
        `<button type="button" class="date-pill ${d === selectedDate ? "active" : ""}" data-date="${escapeHtml(d)}">${escapeHtml(formatDateIST(d))}</button>`
    )
    .join("");

  datePillsEl.querySelectorAll(".date-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectedDate = btn.getAttribute("data-date");
      selectedSlotObj = null;
      renderSlotSelector();
    });
  });

  const daySlots = grouped[selectedDate] || [];
  slotsContainer.innerHTML = daySlots
    .map(
      (s) => `
      <button type="button" class="slot-btn ${selectedSlotObj && selectedSlotObj.start_at_utc === s.start_at_utc ? "selected" : ""}" data-start-utc="${escapeHtml(s.start_at_utc)}">
        <div style="font-weight:700;font-size:13px;">${escapeHtml(s.time_range_ist)}</div>
        <div style="font-size:11px;opacity:.82;margin-top:3px;">${s.duration_minutes} min • ${escapeHtml(s.is_panel_common && s.panel_interviewer_names ? `All ${s.panel_interviewer_names.length} Panelists` : s.interviewer_name)}</div>
      </button>
    `
    )
    .join("");

  slotsContainer.querySelectorAll(".slot-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const startUtc = btn.getAttribute("data-start-utc");
      selectedSlotObj = daySlots.find((item) => item.start_at_utc === startUtc) || null;
      renderSlotSelector();
    });
  });
}

function renderConfirmedView(interview) {
  document.getElementById("booking-slot-panel").style.display = "none";
  document.getElementById("booking-confirmed-panel").style.display = "block";

  const banner = document.getElementById("confirmed-banner");
  if (interview.status === "cancelled") {
    banner.className = "alert alert-danger";
    banner.innerHTML = `<strong>This interview was cancelled.</strong> Reason: ${escapeHtml(interview.cancelled_reason || "Cancelled")}`;
  } else if (interview.status === "rescheduled") {
    banner.className = "alert alert-warning";
    banner.innerHTML = `<strong>Your interview has been rescheduled!</strong> An updated calendar invitation (.ics) has been sent.`;
  } else {
    banner.className = "alert alert-success";
    banner.innerHTML = `<strong>Your interview is confirmed!</strong> A calendar invitation (.ics) has been sent to your email.`;
  }

  document.getElementById("conf-status").innerHTML = statusBadge(interview.status);
  document.getElementById("conf-time").textContent = `${formatDateIST(interview.date_ist)} • ${interview.time_range_ist}`;
  const linkEl = document.getElementById("conf-link");
  linkEl.href = interview.meeting_link;
  linkEl.textContent = interview.meeting_link;

  document.getElementById("download-ics-btn").href = `/api/public/book/${encodeURIComponent(bookingToken)}/ics`;

  const canModify = interview.status === "scheduled" || interview.status === "rescheduled";
  document.getElementById("open-reschedule-btn").style.display = canModify ? "inline-flex" : "none";
  document.getElementById("open-cancel-btn").style.display = canModify ? "inline-flex" : "none";
}

function renderRescheduleModalSlots() {
  const slots = pageContext.available_slots || [];
  const pillsEl = document.getElementById("reschedule-date-pills");
  const slotsEl = document.getElementById("reschedule-slots");
  const submitBtn = document.getElementById("submit-reschedule-btn");
  submitBtn.disabled = !rescheduleSlotId;

  if (slots.length === 0) {
    pillsEl.innerHTML = "";
    slotsEl.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No alternative slots available right now.</div>`;
    return;
  }

  const grouped = groupSlotsByDate(slots);
  const dates = Object.keys(grouped).sort();
  if (!rescheduleDate || !grouped[rescheduleDate]) {
    rescheduleDate = dates[0];
  }

  pillsEl.innerHTML = dates
    .map(
      (d) =>
        `<button type="button" class="date-pill ${d === rescheduleDate ? "active" : ""}" data-date="${escapeHtml(d)}">${escapeHtml(formatDateIST(d))}</button>`
    )
    .join("");

  pillsEl.querySelectorAll(".date-pill").forEach((b) => {
    b.addEventListener("click", () => {
      rescheduleDate = b.getAttribute("data-date");
      rescheduleSlotObj = null;
      renderRescheduleModalSlots();
    });
  });

  const resDaySlots = grouped[rescheduleDate] || [];
  slotsEl.innerHTML = resDaySlots
    .map(
      (s) => `
      <button type="button" class="slot-btn ${rescheduleSlotObj && rescheduleSlotObj.start_at_utc === s.start_at_utc ? "selected" : ""}" data-start-utc="${escapeHtml(s.start_at_utc)}">
        <div style="font-weight:700;font-size:13px;">${escapeHtml(s.time_range_ist)}</div>
        <div style="font-size:11px;opacity:.82;">${s.duration_minutes} min</div>
      </button>
    `
    )
    .join("");

  slotsEl.querySelectorAll(".slot-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const startUtc = b.getAttribute("data-start-utc");
      rescheduleSlotObj = resDaySlots.find((item) => item.start_at_utc === startUtc) || null;
      renderRescheduleModalSlots();
    });
  });
}

document.getElementById("refresh-slots-btn").addEventListener("click", () => {
  selectedSlotObj = null;
  loadBookingContext();
});

document.getElementById("confirm-booking-btn").addEventListener("click", async () => {
  if (!selectedSlotObj) return;
  const btn = document.getElementById("confirm-booking-btn");
  const conflictBox = document.getElementById("slot-conflict-alert");
  conflictBox.style.display = "none";
  btn.disabled = true;
  btn.textContent = "Confirming Slot...";

  try {
    const notes = document.getElementById("booking-notes").value.trim() || null;
    const interview = await apiFetch(
      `/api/public/book/${encodeURIComponent(bookingToken)}/confirm`,
      {
        method: "POST",
        skipAuth: true,
        skipAuthRedirect: true,
        body: JSON.stringify({
          slot_id: selectedSlotObj.slot_id || null,
          start_at_utc: selectedSlotObj.start_at_utc,
          notes,
        }),
      }
    );
    showToast("Interview confirmed! Calendar invite sent.", "success");
    pageContext.is_booked = true;
    pageContext.interview = interview;
    await loadBookingContext();
  } catch (err) {
    conflictBox.textContent = err.message || "Could not confirm slot.";
    conflictBox.style.display = "block";
    showToast(err.message || "Booking conflict", "error");
    selectedSlotId = null;
    await loadBookingContext();
  } finally {
    btn.textContent = "Confirm Interview Slot";
  }
});

document.getElementById("open-reschedule-btn").addEventListener("click", () => {
  rescheduleSlotObj = null;
  renderRescheduleModalSlots();
  openModal("reschedule-modal");
});

document.getElementById("submit-reschedule-btn").addEventListener("click", async () => {
  if (!rescheduleSlotObj) return;
  const btn = document.getElementById("submit-reschedule-btn");
  btn.disabled = true;
  btn.textContent = "Updating...";
  try {
    const reason = document.getElementById("reschedule-reason").value.trim() || "Rescheduled by candidate";
    await apiFetch(`/api/public/book/${encodeURIComponent(bookingToken)}/reschedule`, {
      method: "POST",
      skipAuth: true,
      skipAuthRedirect: true,
      body: JSON.stringify({
        new_slot_id: rescheduleSlotObj.slot_id || null,
        new_start_at_utc: rescheduleSlotObj.start_at_utc,
        reason,
      }),
    });
    closeModal("reschedule-modal");
    showToast("Interview rescheduled! Updated .ics invite sent.", "success");
    await loadBookingContext();
  } catch (err) {
    showToast(err.message || "Reschedule failed", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Confirm New Time";
  }
});

document.getElementById("open-cancel-btn").addEventListener("click", () => {
  openModal("cancel-modal");
});

document.getElementById("submit-cancel-btn").addEventListener("click", async () => {
  const btn = document.getElementById("submit-cancel-btn");
  btn.disabled = true;
  try {
    const reason = document.getElementById("cancel-reason").value.trim() || "Cancelled by candidate";
    await apiFetch(`/api/public/book/${encodeURIComponent(bookingToken)}/cancel`, {
      method: "POST",
      skipAuth: true,
      skipAuthRedirect: true,
      body: JSON.stringify({ reason }),
    });
    closeModal("cancel-modal");
    showToast("Interview cancelled and participants notified.", "success");
    await loadBookingContext();
  } catch (err) {
    showToast(err.message || "Cancellation failed", "error");
  } finally {
    btn.disabled = false;
  }
});

loadBookingContext();
