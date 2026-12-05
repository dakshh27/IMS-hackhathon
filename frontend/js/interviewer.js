/* Interviewer Dashboard Controller */

let currentUser = null;
let myInterviews = [];
let myAvailability = [];
let mySlots = [];
const feedbackScores = {
  technical_knowledge: 4,
  communication_skills: 4,
  problem_solving_ability: 4,
  team_cultural_fit: 4,
};

async function initInterviewerDashboard() {
  currentUser = await requireAuthPage(["interviewer"]);
  if (!currentUser) return;

  initRatingPills();
  await reloadAll();
  bindEvents();
}

async function reloadAll() {
  const [interviews, avails, slots] = await Promise.all([
    apiFetch("/api/interviews"),
    apiFetch("/api/availability"),
    apiFetch("/api/availability/slots"),
  ]);
  myInterviews = interviews;
  myAvailability = avails;
  mySlots = slots;

  renderKPIs();
  renderInterviews();
  renderAvailability();
  renderCalendar();
}

function renderKPIs() {
  const myIvId = currentUser.interviewer_id;
  const upcoming = myInterviews.filter((i) => i.status === "scheduled" || i.status === "rescheduled").length;
  const completed = myInterviews.filter((i) => i.status === "completed").length;
  const pendingFb = myInterviews.filter((i) => {
    if (i.status === "cancelled") return false;
    const me = (i.participants || []).find((p) => p.interviewer_id === myIvId);
    return me && !me.has_submitted_feedback;
  }).length;
  const openSlots = mySlots.filter((s) => s.status === "available").length;

  const cards = [
    { label: "Upcoming Interviews", value: upcoming },
    { label: "Completed Interviews", value: completed },
    { label: "My Pending Feedback", value: pendingFb, warn: pendingFb > 0 },
    { label: "Open Bookable Slots", value: openSlots },
  ];

  document.getElementById("interviewer-kpis").innerHTML = cards
    .map(
      (c) => `
      <div class="kpi-card ${c.warn ? "warn" : ""}">
        <div class="kpi-label">${escapeHtml(c.label)}</div>
        <div class="kpi-value">${c.value}</div>
      </div>
    `
    )
    .join("");
}

function renderInterviews() {
  const tbody = document.getElementById("iv-interviews-tbody");
  const myIvId = currentUser.interviewer_id;
  if (!myInterviews.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No interviews assigned to you yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = myInterviews
    .map((iv) => {
      const me = (iv.participants || []).find((p) => p.interviewer_id === myIvId);
      const iSubmitted = me ? me.has_submitted_feedback : false;
      const canSubmit = iv.status !== "cancelled" && !iSubmitted;
      const canComplete = iv.status === "scheduled" || iv.status === "rescheduled";

      return `
        <tr>
          <td>
            <strong>${escapeHtml(iv.candidate_name)}</strong>
            <div style="font-size:12px;color:var(--text-muted);">${escapeHtml(iv.title)}</div>
          </td>
          <td>${escapeHtml(iv.job_role_title)}</td>
          <td>
            <div>${escapeHtml(formatDateIST(iv.date_ist))}</div>
            <div style="font-size:11px;color:var(--text-muted);">${escapeHtml(iv.time_range_ist)} (${iv.duration_minutes}m)</div>
          </td>
          <td>
            ${statusBadge(iv.status)}
            ${iv.needs_reschedule ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px;"><span class="badge badge-danger">Conflict Detected</span><span class="badge badge-rescheduled">Rescheduling Required</span></div>` : ""}
            ${iv.participants && iv.participants.length > 1 ? `<div style="font-size:11px;color:var(--text-muted);margin-top:4px;">Panel: ${escapeHtml(iv.participants.map((p) => p.full_name).join(", "))}</div>` : ""}
            <div style="font-size:11px;margin-top:4px;">
              ${iSubmitted ? `<span class="badge badge-completed">My FB Submitted</span>` : iv.status !== "cancelled" ? `<span class="badge badge-rescheduled">My FB Pending</span>` : ""}
            </div>
          </td>
          <td>
            <a href="${escapeHtml(iv.meeting_link)}" target="_blank" style="font-size:12px;">Join Meeting</a>
          </td>
          <td>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${canSubmit ? `<button class="btn btn-primary btn-sm" onclick="openSubmitFeedback(${iv.id}, '${escapeHtml(iv.candidate_name)}')">Submit Feedback</button>` : ""}
              <button class="btn btn-secondary btn-sm" onclick="viewPeerFeedback(${iv.id})">View Feedback (${iv.feedback_count}/${iv.expected_feedback_count})</button>
              ${canComplete ? `<button class="btn btn-success btn-sm" onclick="markInterviewDone(${iv.id})">Mark Completed</button>` : ""}
              ${iv.status === "scheduled" || iv.status === "rescheduled" ? `<button class="btn btn-danger btn-sm" onclick="markMyTimeUnavailable(${iv.id}, '${escapeHtml(iv.scheduled_start_utc)}', '${escapeHtml(iv.scheduled_end_utc)}', ${iv.participants && iv.participants.length > 1 ? "true" : "false"})">Add Conflict / Unavailable</button>` : ""}
              <button class="btn btn-secondary btn-sm" onclick="downloadIvIcs(${iv.id})">.ics</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderAvailability() {
  const tbody = document.getElementById("avail-tbody");
  if (!myAvailability.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No availability configured. Click "+ Add Availability" to generate bookable slots.</td></tr>`;
    return;
  }

  tbody.innerHTML = myAvailability
    .map(
      (a) => `
      <tr>
        <td><span class="badge ${a.availability_type === "recurring" ? "badge-purple" : "badge-scheduled"}">${escapeHtml(a.availability_type.replace("_", " "))}</span></td>
        <td>${a.availability_type === "recurring" ? `Every <strong>${escapeHtml(a.day_name)}</strong>` : escapeHtml(formatDateIST(a.specific_date))}</td>
        <td>${escapeHtml(a.start_time.slice(0, 5))} – ${escapeHtml(a.end_time.slice(0, 5))} IST</td>
        <td>${a.duration_minutes} min ${a.buffer_minutes ? `(+${a.buffer_minutes}m buffer)` : ""}</td>
        <td><strong>${a.slot_count}</strong> slots</td>
        <td>
          <div style="display:flex;gap:6px;">
            <button class="btn btn-secondary btn-sm" onclick="openEditAvail(${a.id})">Edit</button>
            <button class="btn btn-danger btn-sm" onclick="deleteAvail(${a.id})">Delete</button>
          </div>
        </td>
      </tr>
    `
    )
    .join("");
}

function renderCalendar() {
  const grid = document.getElementById("calendar-grid");
  if (!mySlots.length) {
    grid.innerHTML = `<div class="empty-state">No future slots generated yet.</div>`;
    return;
  }
  const byDate = {};
  for (const s of mySlots) {
    if (!byDate[s.date_ist]) byDate[s.date_ist] = [];
    byDate[s.date_ist].push(s);
  }
  const dates = Object.keys(byDate).sort();
  grid.innerHTML = dates
    .map(
      (d) => `
      <div style="margin-bottom:18px;">
        <h4 style="margin:0 0 10px;font-size:14px;color:var(--text-primary);border-bottom:1px solid var(--border);padding-bottom:6px;">
          ${escapeHtml(formatDateIST(d))}
        </h4>
        <div class="slot-grid">
          ${byDate[d]
            .map(
              (s) => `
            <div class="slot-btn ${s.status === "booked" || s.status === "blocked" ? "booked" : ""}" style="cursor:default;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong style="font-size:12px;">${escapeHtml(s.time_range_ist)}</strong>
                <span class="badge ${s.status === "available" ? "badge-scheduled" : s.status === "blocked" ? "badge-danger" : "badge-new"}">${escapeHtml(s.status)}</span>
              </div>
              <div style="font-size:11px;color:var(--text-muted);margin-top:4px;">${s.duration_minutes} minutes${s.block_reason ? ` • ${escapeHtml(s.block_reason)}` : ""}</div>
              ${s.status === "available" ? `<button type="button" class="btn btn-danger btn-sm" style="margin-top:6px;padding:2px 6px;font-size:11px;" onclick="blockMySlot(${s.id})">Mark Unavailable</button>` : ""}
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `
    )
    .join("");
}

function initRatingPills() {
  document.querySelectorAll(".rating-pills").forEach((group) => {
    const field = group.getAttribute("data-field");
    group.innerHTML = [1, 2, 3, 4, 5]
      .map(
        (n) =>
          `<button type="button" class="rating-pill ${feedbackScores[field] === n ? "selected" : ""}" data-val="${n}">${n}</button>`
      )
      .join("");

    group.querySelectorAll(".rating-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        feedbackScores[field] = Number(btn.getAttribute("data-val"));
        group.querySelectorAll(".rating-pill").forEach((b) => {
          b.classList.toggle("selected", Number(b.getAttribute("data-val")) === feedbackScores[field]);
        });
      });
    });
  });
}

function toggleAvailTypeFields() {
  const t = document.getElementById("avail-type").value;
  document.getElementById("avail-date-group").style.display = t === "one_time" ? "block" : "none";
  document.getElementById("avail-day-group").style.display = t === "recurring" ? "block" : "none";
}

function bindEvents() {
  document.getElementById("avail-type").addEventListener("change", toggleAvailTypeFields);

  document.getElementById("open-add-avail-btn").addEventListener("click", () => {
    document.getElementById("avail-modal-title").textContent = "Add Availability";
    document.getElementById("avail-error").style.display = "none";
    document.getElementById("avail-form").reset();
    document.getElementById("avail-id").value = "";
    document.getElementById("avail-type").disabled = false;
    toggleAvailTypeFields();
    openModal("avail-modal");
  });

  document.getElementById("avail-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("avail-error");
    errBox.style.display = "none";
    const id = document.getElementById("avail-id").value;
    const type = document.getElementById("avail-type").value;
    const body = {
      availability_type: type,
      specific_date: type === "one_time" ? document.getElementById("avail-date").value || null : null,
      day_of_week: type === "recurring" ? Number(document.getElementById("avail-day").value) : null,
      start_time: document.getElementById("avail-start").value,
      end_time: document.getElementById("avail-end").value,
      duration_minutes: Number(document.getElementById("avail-duration").value),
      buffer_minutes: Number(document.getElementById("avail-buffer").value),
    };

    try {
      if (id) {
        delete body.availability_type;
        await apiFetch(`/api/availability/${id}`, { method: "PUT", body: JSON.stringify(body) });
        showToast("Availability updated & slots regenerated!", "success");
      } else {
        await apiFetch("/api/availability", { method: "POST", body: JSON.stringify(body) });
        showToast("Availability added & slots generated!", "success");
      }
      closeModal("avail-modal");
      await reloadAll();
    } catch (err) {
      errBox.textContent = err.message || "Invalid or overlapping availability";
      errBox.style.display = "block";
    }
  });

  document.getElementById("extend-slots-btn").addEventListener("click", async () => {
    try {
      const created = await apiFetch("/api/availability/generate-slots", {
        method: "POST",
        body: JSON.stringify({ days_ahead: 14 }),
      });
      showToast(`Generated ${created.length} new slot(s)`, "success");
      await reloadAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("submit-fb-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ivId = document.getElementById("fb-interview-id").value;
    const payload = {
      ...feedbackScores,
      recommendation: document.getElementById("fb-recommendation").value,
      comments: document.getElementById("fb-comments").value.trim(),
    };
    try {
      await apiFetch(`/api/interviews/${ivId}/feedback`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal("submit-fb-modal");
      showToast("Feedback submitted! Peer evaluations are now unlocked.", "success");
      await reloadAll();
    } catch (err) {
      showToast(err.message || "Could not submit feedback", "error");
    }
  });
}

window.openEditAvail = (id) => {
  const a = myAvailability.find((x) => x.id === id);
  if (!a) return;
  document.getElementById("avail-modal-title").textContent = "Edit Availability";
  document.getElementById("avail-error").style.display = "none";
  document.getElementById("avail-id").value = a.id;
  document.getElementById("avail-type").value = a.availability_type;
  document.getElementById("avail-type").disabled = true;
  document.getElementById("avail-date").value = a.specific_date || "";
  document.getElementById("avail-day").value = a.day_of_week ?? 0;
  document.getElementById("avail-start").value = a.start_time.slice(0, 5);
  document.getElementById("avail-end").value = a.end_time.slice(0, 5);
  document.getElementById("avail-duration").value = a.duration_minutes;
  document.getElementById("avail-buffer").value = a.buffer_minutes;
  toggleAvailTypeFields();
  openModal("avail-modal");
};

window.deleteAvail = async (id) => {
  if (!confirm("Delete this availability rule and its unbooked slots?")) return;
  try {
    await apiFetch(`/api/availability/${id}`, { method: "DELETE" });
    showToast("Availability deleted", "success");
    await reloadAll();
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.openSubmitFeedback = (interviewId, candidateName) => {
  document.getElementById("fb-interview-id").value = interviewId;
  document.getElementById("submit-fb-title").textContent = `Evaluate: ${candidateName}`;
  document.getElementById("fb-comments").value = "";
  initRatingPills();
  openModal("submit-fb-modal");
};

window.viewPeerFeedback = async (interviewId) => {
  try {
    const bundle = await apiFetch(`/api/interviews/${interviewId}/feedback`);
    document.getElementById("iv-fb-view-title").textContent = `Feedback: ${bundle.candidate_name}`;
    const body = document.getElementById("iv-fb-view-body");

    if (!bundle.can_view_peer_feedback) {
      body.innerHTML = `
        <div class="alert alert-warning">
          <strong>Independent Feedback Protection Active</strong><br/>
          ${escapeHtml(bundle.locked_reason)}
        </div>
        <p style="font-size:13px;color:var(--text-muted);">
          Submitted so far: ${bundle.submitted_count} of ${bundle.total_participants} interviewer(s).
        </p>
        <button class="btn btn-primary" onclick="closeModal('iv-fb-view-modal');openSubmitFeedback(${interviewId}, '${escapeHtml(bundle.candidate_name)}')">
          Submit My Feedback to Unlock
        </button>
      `;
    } else if (!bundle.feedbacks.length) {
      body.innerHTML = `<div class="alert alert-info">No feedback submitted yet.</div>`;
    } else {
      body.innerHTML = `
        <div class="alert alert-success">
          Peer Feedback Unlocked (${bundle.submitted_count}/${bundle.total_participants} submitted) • Aggregate Score: <strong>${bundle.aggregate_average} / 5</strong>
        </div>
        ${bundle.feedbacks
          .map(
            (f) => `
          <div class="card" style="margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <strong>${escapeHtml(f.interviewer_name)}</strong>
              ${statusBadge(f.recommendation)}
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:6px;font-size:12px;margin-bottom:8px;">
              <div>Technical: <strong>${f.technical_knowledge}/5</strong></div>
              <div>Communication: <strong>${f.communication_skills}/5</strong></div>
              <div>Problem-Solving: <strong>${f.problem_solving_ability}/5</strong></div>
              <div>Cultural Fit: <strong>${f.team_cultural_fit}/5</strong></div>
            </div>
            <p style="margin:0;font-size:13px;color:var(--text-secondary);">${escapeHtml(f.comments)}</p>
          </div>
        `
          )
          .join("")}
      `;
    }
    openModal("iv-fb-view-modal");
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.markInterviewDone = async (interviewId) => {
  try {
    await apiFetch(`/api/interviews/${interviewId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status: "completed" }),
    });
    showToast("Interview marked as completed", "success");
    await reloadAll();
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.downloadIvIcs = async (interviewId) => {
  try {
    await downloadWithAuth(`/api/interviews/${interviewId}/ics`, `interview_${interviewId}.ics`);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.blockMySlot = async (slotId) => {
  const reason = prompt("Reason for unavailability:", "Unavailable due to another meeting");
  if (reason === null) return;
  try {
    await apiFetch("/api/availability/block", {
      method: "POST",
      body: JSON.stringify({ slot_id: slotId, reason }),
    });
    showToast("Time slot marked unavailable (blocked).", "success");
    await reloadAll();
  } catch (err) {
    showToast(err.message || "Failed to block slot", "error");
  }
};

window.markMyTimeUnavailable = async (interviewId, startUtc, endUtc, isPanel) => {
  const reason = prompt("Why are you unavailable at this scheduled interview time?", "Urgent conflict / another meeting");
  if (reason === null) return;
  try {
    if (isPanel && currentUser && currentUser.interviewer_id) {
      await apiFetch(`/api/panel-interviews/${interviewId}/mark-unavailable`, {
        method: "POST",
        body: JSON.stringify({ interviewer_id: currentUser.interviewer_id, reason }),
      });
    } else {
      await apiFetch("/api/availability/block", {
        method: "POST",
        body: JSON.stringify({ start_at_utc: startUtc, end_at_utc: endUtc, reason }),
      });
    }
    showToast("Marked unavailable. Recruiter notified that this panel needs rescheduling.", "warning");
    await reloadAll();
  } catch (err) {
    showToast(err.message || "Failed to mark unavailable", "error");
  }
};

initInterviewerDashboard();
