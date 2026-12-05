/* Recruiter Dashboard Controller */

let jobRolesCache = [];
let interviewersCache = [];
let recruitersCache = [];
let candidatesCache = [];
let overviewCache = null;
let candidateViewMode = "active"; // "active" | "archived" | "all"

async function initRecruiterDashboard() {
  const user = await requireAuthPage(["recruiter"]);
  if (!user) return;

  bindEvents();
  await Promise.allSettled([
    loadMeta(),
    loadOverview(),
    loadCandidates(),
    loadAnalytics(),
    loadNotifications(),
    loadPanelInterviews(),
  ]);
}

async function loadMeta() {
  const [roles, interviewers, recruiters] = await Promise.all([
    apiFetch("/api/job-roles"),
    apiFetch("/api/interviewers"),
    apiFetch("/api/recruiters"),
  ]);
  jobRolesCache = roles;
  interviewersCache = interviewers;
  recruitersCache = recruiters;

  // Populate filter selects
  const fRec = document.getElementById("f-recruiter");
  fRec.innerHTML = `<option value="">All Recruiters</option>` +
    recruiters.map((r) => `<option value="${r.id}">${escapeHtml(r.full_name)}</option>`).join("");

  const fRole = document.getElementById("f-role");
  fRole.innerHTML = `<option value="">All Job Roles</option>` +
    roles.map((r) => `<option value="${r.id}">${escapeHtml(r.title)}</option>`).join("");

  // Populate modal selects
  const candRole = document.getElementById("cand-role");
  candRole.innerHTML = roles
    .map((r) => `<option value="${r.id}">${escapeHtml(r.title)} (${escapeHtml(r.department)})</option>`)
    .join("");

  const candIv = document.getElementById("cand-interviewer");
  candIv.innerHTML = `<option value="">Unassigned</option>` +
    interviewers.map((i) => `<option value="${i.id}">${escapeHtml(i.full_name)} — ${escapeHtml(i.title)}</option>`).join("");

  const tokIv = document.getElementById("tok-interviewer");
  const tokPanel = document.getElementById("tok-panel");
  const dbIv = document.getElementById("db-interviewer");
  const ivOpts = interviewers
    .map((i) => `<option value="${i.id}">${escapeHtml(i.full_name)} (${i.available_slot_count} slots)</option>`)
    .join("");
  tokIv.innerHTML = ivOpts;
  tokPanel.innerHTML = ivOpts;
  dbIv.innerHTML = ivOpts;

  const panelSelectIds = ["panel-iv-1", "panel-iv-2", "panel-iv-3"];
  panelSelectIds.forEach((selId, idx) => {
    const el = document.getElementById(selId);
    if (!el) return;
    const prevVal = el.value;
    el.innerHTML = interviewers
      .map((i) => `<option value="${i.id}">${escapeHtml(i.full_name)} — ${escapeHtml(i.title)}</option>`)
      .join("");
    if (prevVal && interviewers.some((i) => String(i.id) === String(prevVal))) {
      el.value = prevVal;
    } else if (interviewers[idx]) {
      el.value = String(interviewers[idx].id);
    }
  });
  await loadThreeInterviewerCalendars();
}

function buildOverviewQuery() {
  const params = new URLSearchParams();
  const rec = document.getElementById("f-recruiter").value;
  const role = document.getElementById("f-role").value;
  const st = document.getElementById("f-status").value;
  const df = document.getElementById("f-date-from").value;
  const dt = document.getElementById("f-date-to").value;
  if (rec) params.set("recruiter_id", rec);
  if (role) params.set("job_role_id", role);
  if (st) params.set("status", st);
  if (df) params.set("date_from", df);
  if (dt) params.set("date_to", dt);
  return params.toString() ? `?${params.toString()}` : "";
}

async function loadOverview() {
  overviewCache = await apiFetch(`/api/dashboard/overview${buildOverviewQuery()}`);
  renderKPIs(overviewCache.metrics);
  renderStatusBoard(overviewCache.status_board);
  renderInterviewsTable(overviewCache.interviews);
}

function renderKPIs(m) {
  const items = [
    { label: "Total Candidates", value: m.total_candidates },
    { label: "Total Interviews", value: m.total_interviews },
    { label: "Upcoming Interviews", value: m.upcoming_interviews },
    { label: "Completed", value: m.completed_interviews },
    { label: "Pending Feedback", value: m.feedback_pending_count, warn: m.feedback_pending_count > 0 },
    { label: "Rescheduled", value: m.rescheduled_interviews },
    { label: "Cancelled", value: m.cancelled_interviews },
  ];
  document.getElementById("recruiter-kpis").innerHTML = items
    .map(
      (i) => `
      <div class="kpi-card ${i.warn ? "warn" : ""}">
        <div class="kpi-label">${escapeHtml(i.label)}</div>
        <div class="kpi-value">${i.value}</div>
      </div>
    `
    )
    .join("");
}

function renderStatusBoard(board) {
  const cols = [
    { key: "scheduled", title: "Scheduled", items: board.scheduled },
    { key: "completed", title: "Completed", items: board.completed },
    { key: "feedback_pending", title: "Feedback Pending", items: board.feedback_pending, warn: true },
    { key: "rescheduled", title: "Rescheduled", items: board.rescheduled },
    { key: "cancelled", title: "Cancelled", items: board.cancelled },
  ];

  document.getElementById("status-board").innerHTML = cols
    .map(
      (col) => `
      <div class="board-col ${col.warn ? "highlight-pending" : ""}">
        <div class="board-col-header">
          <span>${escapeHtml(col.title)}</span>
          <span class="badge ${col.warn ? "badge-rescheduled" : "badge-new"}">${col.items.length}</span>
        </div>
        ${
          col.items.length === 0
            ? `<div style="font-size:12px;color:var(--text-muted);padding:12px 4px;">No interviews</div>`
            : col.items
                .map(
                  (iv) => `
                <div class="board-card ${iv.feedback_pending || iv.needs_reschedule ? "missing-feedback" : ""}">
                  <div class="board-card-title">${escapeHtml(iv.candidate_name)}</div>
                  <div class="board-card-meta">${escapeHtml(iv.job_role_title)}</div>
                  <div class="board-card-meta">${escapeHtml(formatDateIST(iv.date_ist))} • ${escapeHtml(iv.time_range_ist)}</div>
                  <div class="board-card-meta">${iv.participants && iv.participants.length > 1 ? `Panel (${iv.participants.length} interviewers)` : `Interviewer: ${escapeHtml(iv.primary_interviewer_name)}`}</div>
                  ${iv.needs_reschedule ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px;"><span class="badge badge-danger">Conflict Detected</span><span class="badge badge-rescheduled">Rescheduling Required</span></div>` : ""}
                  <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;">
                    ${statusBadge(iv.status)}
                    <button class="btn btn-secondary btn-sm" onclick="viewInterviewFeedback(${iv.id})">
                      FB ${iv.feedback_count}/${iv.expected_feedback_count}
                    </button>
                  </div>
                </div>
              `
                )
                .join("")
        }
      </div>
    `
    )
    .join("");
}

function renderInterviewsTable(interviews) {
  const tbody = document.getElementById("interviews-tbody");
  if (!interviews.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No interviews match the selected filters.</td></tr>`;
    return;
  }

  tbody.innerHTML = interviews
    .map((iv) => {
      const panelText =
        iv.participants && iv.participants.length > 1
          ? iv.participants.map((p) => p.full_name).join(", ")
          : iv.primary_interviewer_name;
      const canModify = iv.status === "scheduled" || iv.status === "rescheduled";
      return `
        <tr>
          <td>
            <strong>${escapeHtml(iv.title)}</strong>
            <div style="font-size:11px;color:var(--text-muted);">${escapeHtml(iv.interview_type.replaceAll("_", " "))} • ${iv.duration_minutes}m</div>
          </td>
          <td>${escapeHtml(iv.candidate_name)}</td>
          <td>${escapeHtml(panelText)}</td>
          <td>
            <div>${escapeHtml(formatDateIST(iv.date_ist))}</div>
            <div style="font-size:11px;color:var(--text-muted);">${escapeHtml(iv.time_range_ist)}</div>
          </td>
          <td>
            ${statusBadge(iv.status)}
            ${iv.needs_reschedule ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px;"><span class="badge badge-danger">Conflict Detected</span><span class="badge badge-rescheduled">Rescheduling Required</span></div>` : ""}
            ${iv.feedback_pending ? `<div class="badge badge-rescheduled" style="margin-top:4px;">Missing Feedback</div>` : ""}
          </td>
          <td>
            <button class="btn btn-secondary btn-sm" onclick="viewInterviewFeedback(${iv.id})">
              View (${iv.feedback_count}/${iv.expected_feedback_count})
            </button>
          </td>
          <td>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${canModify ? `<button class="btn btn-secondary btn-sm" onclick="${iv.participants && iv.participants.length > 1 ? `openPanelRescheduleModal(${iv.id})` : `openRecReschedule(${iv.id}, ${iv.primary_interviewer_id})`}">Reschedule</button>` : ""}
              ${canModify ? `<button class="btn btn-success btn-sm" onclick="markCompleted(${iv.id})">Mark Done</button>` : ""}
              ${canModify ? `<button class="btn btn-danger btn-sm" onclick="cancelInterviewRec(${iv.id})">Cancel</button>` : ""}
              <button class="btn btn-secondary btn-sm" onclick="downloadIcs(${iv.id})">.ics</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
}

async function loadCandidates() {
  const search = document.getElementById("cand-search").value.trim();
  const showArchBox = document.getElementById("cand-show-archived");
  if (candidateViewMode === "active" && showArchBox.checked) {
    candidateViewMode = "all";
  }

  const params = new URLSearchParams();
  if (search) params.set("search", search);
  params.set("include_archived", "true");
  const allCandidates = await apiFetch(`/api/candidates?${params.toString()}`);

  const archivedCount = allCandidates.filter((c) => c.is_archived).length;
  const countEl = document.getElementById("archived-count");
  if (countEl) countEl.textContent = archivedCount;

  // Update active filter button styles
  const btnActive = document.getElementById("cand-filter-active");
  const btnArch = document.getElementById("cand-filter-archived");
  const btnAll = document.getElementById("cand-filter-all");
  if (btnActive && btnArch && btnAll) {
    btnActive.className = `btn btn-sm ${candidateViewMode === "active" ? "btn-primary" : "btn-secondary"}`;
    btnArch.className = `btn btn-sm ${candidateViewMode === "archived" ? "btn-primary" : "btn-secondary"}`;
    btnAll.className = `btn btn-sm ${candidateViewMode === "all" ? "btn-primary" : "btn-secondary"}`;
  }

  if (candidateViewMode === "archived") {
    candidatesCache = allCandidates.filter((c) => c.is_archived);
  } else if (candidateViewMode === "all") {
    candidatesCache = allCandidates;
  } else {
    candidatesCache = allCandidates.filter((c) => !c.is_archived);
  }

  const dbCand = document.getElementById("db-cand");
  const activeList = allCandidates.filter((c) => !c.is_archived);
  dbCand.innerHTML = activeList
    .map((c) => `<option value="${c.id}">${escapeHtml(c.full_name)} (${escapeHtml(c.job_role_title || "")})</option>`)
    .join("");

  const panelCandSel = document.getElementById("panel-cand-id");
  if (panelCandSel) {
    const prev = panelCandSel.value;
    panelCandSel.innerHTML = activeList
      .map((c) => `<option value="${c.id}">${escapeHtml(c.full_name)} (${escapeHtml(c.job_role_title || "Candidate")})</option>`)
      .join("");
    if (prev && activeList.some((c) => String(c.id) === String(prev))) {
      panelCandSel.value = prev;
    }
  }

  const tbody = document.getElementById("candidates-tbody");
  if (!candidatesCache.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No ${candidateViewMode === "archived" ? "archived " : ""}candidates found.</td></tr>`;
    return;
  }

  tbody.innerHTML = candidatesCache
    .map(
      (c) => `
      <tr>
        <td>
          <strong>${escapeHtml(c.full_name)}</strong>
          <div style="font-size:12px;color:var(--text-muted);">${escapeHtml(c.email)}</div>
        </td>
        <td>${escapeHtml(c.job_role_title || "—")}</td>
        <td>${escapeHtml(c.assigned_interviewer_name || "Unassigned")}</td>
        <td>${statusBadge(c.stage)}</td>
        <td>
          ${
            c.latest_booking_token
              ? `<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                   <a href="${escapeHtml(buildBookingUrl(c.latest_booking_token))}" target="_blank" class="btn btn-secondary btn-sm">Open Link</a>
                   <button class="btn btn-secondary btn-sm" onclick="copyBookingLink('${escapeHtml(c.latest_booking_token)}')">Copy</button>
                 </div>`
              : `<span style="color:var(--text-muted);font-size:12px;">Not generated</span>`
          }
        </td>
        <td>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${!c.is_archived ? `<button class="btn btn-primary btn-sm" onclick="openTokenModal(${c.id})">Booking Link</button>` : ""}
            <button class="btn btn-secondary btn-sm" onclick="openEditCandidate(${c.id})">Edit</button>
            ${
              c.is_archived
                ? `<button class="btn btn-success btn-sm" onclick="restoreCandidate(${c.id})">Restore</button>
                   <button class="btn btn-danger btn-sm" onclick="deleteCandidatePermanent(${c.id})">Delete</button>`
                : `<button class="btn btn-danger btn-sm" onclick="archiveCandidate(${c.id})">Archive</button>`
            }
          </div>
        </td>
      </tr>
    `
    )
    .join("");
}

async function loadAnalytics() {
  const [workload, comparison] = await Promise.all([
    apiFetch("/api/dashboard/workload"),
    apiFetch("/api/dashboard/candidate-comparison"),
  ]);

  renderHorizontalBarChart(
    "workload-chart",
    workload.map((w) => ({
      label: `${w.interviewer_name} (${w.department})`,
      value: w.total_assigned,
      display: `${w.total_assigned} interviews`,
      color: w.feedback_pending_count > 0 ? "#d97706" : "#4f46e5",
    }))
  );

  document.getElementById("workload-tbody").innerHTML = workload
    .map(
      (w) => `
      <tr>
        <td><strong>${escapeHtml(w.interviewer_name)}</strong><div style="font-size:11px;color:var(--text-muted);">${escapeHtml(w.title)}</div></td>
        <td>${w.total_assigned}</td>
        <td>${w.upcoming_count}</td>
        <td>${w.available_slots_count}</td>
        <td>${w.feedback_pending_count > 0 ? `<span class="badge badge-rescheduled">${w.feedback_pending_count} pending</span>` : `<span class="badge badge-completed">0</span>`}</td>
      </tr>
    `
    )
    .join("");

  document.getElementById("comparison-tbody").innerHTML = comparison
    .map(
      (r) => `
      <tr>
        <td><strong>${escapeHtml(r.candidate_name)}</strong></td>
        <td>${escapeHtml(r.job_role_title)}</td>
        <td>${statusBadge(r.stage)}</td>
        <td>${r.avg_technical ?? "—"}</td>
        <td>${r.avg_communication ?? "—"}</td>
        <td>${r.avg_problem_solving ?? "—"}</td>
        <td>${r.avg_cultural_fit ?? "—"}</td>
        <td><strong>${r.overall_average !== null ? `${r.overall_average} / 5` : "—"}</strong></td>
        <td>${r.recommendations.length ? r.recommendations.map((rec) => statusBadge(rec)).join(" ") : "—"}</td>
      </tr>
    `
    )
    .join("");
}

async function loadNotifications() {
  const [logs, smtp] = await Promise.all([
    apiFetch("/api/notifications?limit=40"),
    apiFetch("/api/notifications/smtp-config"),
  ]);

  const badge = document.getElementById("smtp-mode-badge");
  if (badge && smtp) {
    badge.className = `badge ${smtp.email_dry_run ? "badge-rescheduled" : "badge-completed"}`;
    badge.textContent = smtp.email_dry_run
      ? "Local Inbox Only (Dry Run)"
      : `Live SMTP: ${smtp.smtp_host}:${smtp.smtp_port}`;
    document.getElementById("smtp-mode").value = smtp.email_dry_run ? "true" : "false";
    document.getElementById("smtp-host").value = smtp.smtp_host;
    document.getElementById("smtp-port").value = smtp.smtp_port;
    document.getElementById("smtp-security").value = smtp.smtp_use_ssl ? "ssl" : smtp.smtp_use_tls ? "tls" : "none";
    document.getElementById("smtp-username").value = smtp.smtp_username || "";
    document.getElementById("smtp-from-email").value = smtp.smtp_from_email;
    if (smtp.has_smtp_password) {
      document.getElementById("smtp-password").placeholder = "Saved (leave blank to keep existing)";
    }
  }

  const tbody = document.getElementById("notifications-tbody");
  if (!logs.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No emails dispatched yet. Book, reschedule, or trigger reminders to see logs.</td></tr>`;
    return;
  }
  tbody.innerHTML = logs
    .map(
      (n) => `
      <tr>
        <td><span class="badge badge-purple">${escapeHtml(n.notification_type.replaceAll("_", " "))}</span></td>
        <td>${escapeHtml(n.recipient_email)}</td>
        <td>
          ${escapeHtml(n.subject)}
          ${n.error_message ? `<div style="font-size:11px;color:var(--danger);margin-top:2px;">${escapeHtml(n.error_message)}</div>` : ""}
        </td>
        <td>${n.has_ics_attachment ? "Yes (.ics)" : "No"}</td>
        <td>${statusBadge(n.status)}</td>
        <td>${escapeHtml(formatIST(n.sent_at_ist || n.created_at_ist))}</td>
      </tr>
    `
    )
    .join("");
}

function bindEvents() {
  ["f-recruiter", "f-role", "f-status", "f-date-from", "f-date-to"].forEach((id) => {
    document.getElementById(id).addEventListener("change", loadOverview);
  });
  document.getElementById("reset-filters-btn").addEventListener("click", () => {
    ["f-recruiter", "f-role", "f-status", "f-date-from", "f-date-to"].forEach((id) => {
      document.getElementById(id).value = "";
    });
    loadOverview();
  });

  document.getElementById("cand-search").addEventListener("input", loadCandidates);
  document.getElementById("cand-show-archived").addEventListener("change", (e) => {
    candidateViewMode = e.target.checked ? "all" : "active";
    loadCandidates();
  });
  document.getElementById("cand-filter-active").addEventListener("click", () => {
    candidateViewMode = "active";
    document.getElementById("cand-show-archived").checked = false;
    loadCandidates();
  });
  document.getElementById("cand-filter-archived").addEventListener("click", () => {
    candidateViewMode = "archived";
    document.getElementById("cand-show-archived").checked = true;
    loadCandidates();
  });
  document.getElementById("cand-filter-all").addEventListener("click", () => {
    candidateViewMode = "all";
    document.getElementById("cand-show-archived").checked = true;
    loadCandidates();
  });
  document.getElementById("refresh-interviews-btn").addEventListener("click", loadOverview);

  document.getElementById("export-excel-btn").addEventListener("click", async () => {
    try {
      await downloadWithAuth("/api/dashboard/export.xlsx", "interviewflow_report.xlsx");
      showToast("Excel report downloaded!", "success");
    } catch (err) {
      showToast(err.message || "Export failed", "error");
    }
  });

  document.getElementById("open-new-candidate-btn").addEventListener("click", () => {
    document.getElementById("candidate-modal-title").textContent = "New Candidate";
    document.getElementById("candidate-form").reset();
    document.getElementById("cand-id").value = "";
    openModal("candidate-modal");
  });

  document.getElementById("candidate-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("cand-id").value;
    const ivVal = document.getElementById("cand-interviewer").value;
    const body = {
      full_name: document.getElementById("cand-name").value.trim(),
      email: document.getElementById("cand-email").value.trim(),
      phone: document.getElementById("cand-phone").value.trim() || null,
      job_role_id: Number(document.getElementById("cand-role").value),
      assigned_interviewer_id: ivVal ? Number(ivVal) : null,
      stage: document.getElementById("cand-stage").value,
      notes: document.getElementById("cand-notes").value.trim() || null,
    };
    try {
      if (id) {
        await apiFetch(`/api/candidates/${id}`, { method: "PUT", body: JSON.stringify(body) });
        showToast("Candidate updated", "success");
      } else {
        await apiFetch("/api/candidates", { method: "POST", body: JSON.stringify(body) });
        showToast("Candidate created", "success");
      }
      closeModal("candidate-modal");
      await Promise.all([loadCandidates(), loadOverview(), loadAnalytics()]);
    } catch (err) {
      showToast(err.message || "Failed to save candidate", "error");
    }
  });

  document.getElementById("token-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const candId = document.getElementById("tok-cand-id").value;
    const primaryIv = Number(document.getElementById("tok-interviewer").value);
    const panelSelect = document.getElementById("tok-panel");
    const panelIds = Array.from(panelSelect.selectedOptions).map((o) => Number(o.value));

    try {
      const res = await apiFetch(`/api/candidates/${candId}/booking-token`, {
        method: "POST",
        body: JSON.stringify({
          interviewer_id: primaryIv,
          panel_interviewer_ids: panelIds,
          duration_minutes: Number(document.getElementById("tok-duration").value),
          interview_type: document.getElementById("tok-type").value,
        }),
      });
      closeModal("token-modal");
      showToast("Unique booking link generated!", "success");
      await loadCandidates();
      copyBookingLink(res.token);
    } catch (err) {
      showToast(err.message || "Failed to generate link", "error");
    }
  });

  document.getElementById("open-direct-book-btn").addEventListener("click", async () => {
    await loadDirectBookSlots();
    openModal("direct-book-modal");
  });

  document.getElementById("db-interviewer").addEventListener("change", loadDirectBookSlots);

  document.getElementById("direct-book-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/interviews", {
        method: "POST",
        body: JSON.stringify({
          candidate_id: Number(document.getElementById("db-cand").value),
          slot_id: Number(document.getElementById("db-slot").value),
          interview_type: document.getElementById("db-type").value,
        }),
      });
      closeModal("direct-book-modal");
      showToast("Interview scheduled and .ics invite sent!", "success");
      await Promise.all([loadOverview(), loadCandidates(), loadAnalytics(), loadNotifications()]);
    } catch (err) {
      showToast(err.message || "Direct schedule failed", "error");
    }
  });

  document.getElementById("rec-reschedule-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ivId = document.getElementById("rr-interview-id").value;
    try {
      await apiFetch(`/api/interviews/${ivId}/reschedule`, {
        method: "POST",
        body: JSON.stringify({
          new_slot_id: Number(document.getElementById("rr-slot").value),
          reason: document.getElementById("rr-reason").value.trim() || "Rescheduled by recruiter",
        }),
      });
      closeModal("rec-reschedule-modal");
      showToast("Interview rescheduled!", "success");
      await Promise.all([loadOverview(), loadNotifications()]);
    } catch (err) {
      showToast(err.message || "Reschedule failed", "error");
    }
  });

  document.getElementById("run-reminders-btn").addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/notifications/run-reminders", { method: "POST" });
      showToast(`24h Reminder check complete: ${res.reminders_sent} email(s) sent.`, "success");
      await loadNotifications();
    } catch (err) {
      showToast(err.message || "Reminder run failed", "error");
    }
  });

  document.getElementById("preset-gmail-btn").addEventListener("click", () => {
    document.getElementById("smtp-mode").value = "false";
    document.getElementById("smtp-security").value = "tls";
    document.getElementById("smtp-host").value = "smtp.gmail.com";
    document.getElementById("smtp-port").value = "587";
    const userVal = document.getElementById("smtp-username").value.trim();
    if (userVal) {
      document.getElementById("smtp-from-email").value = userVal;
    }
  });

  document.getElementById("smtp-username").addEventListener("input", (e) => {
    const fromEl = document.getElementById("smtp-from-email");
    if (!fromEl.value || fromEl.value === "noreply@interviewflow.dev") {
      fromEl.value = e.target.value.trim();
    }
  });

  document.getElementById("preset-mailpit-btn").addEventListener("click", () => {
    document.getElementById("smtp-mode").value = "false";
    document.getElementById("smtp-security").value = "none";
    document.getElementById("smtp-host").value = "mailpit";
    document.getElementById("smtp-port").value = "1025";
    document.getElementById("smtp-username").value = "";
    document.getElementById("smtp-password").value = "";
    document.getElementById("smtp-from-email").value = "noreply@interviewflow.dev";
  });

  document.getElementById("smtp-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const sec = document.getElementById("smtp-security").value;
    const username = document.getElementById("smtp-username").value.trim() || null;
    const fromEmail = document.getElementById("smtp-from-email").value.trim() || username;
    try {
      await apiFetch("/api/notifications/smtp-config", {
        method: "PUT",
        body: JSON.stringify({
          email_dry_run: document.getElementById("smtp-mode").value === "true",
          smtp_host: document.getElementById("smtp-host").value.trim(),
          smtp_port: Number(document.getElementById("smtp-port").value),
          smtp_use_tls: sec === "tls",
          smtp_use_ssl: sec === "ssl",
          smtp_username: username,
          smtp_password: document.getElementById("smtp-password").value,
          smtp_from_email: fromEmail,
        }),
      });
      document.getElementById("smtp-password").value = "";
      showToast("SMTP settings saved and applied immediately!", "success");
      await loadNotifications();
    } catch (err) {
      showToast(err.message || "Failed to save SMTP config", "error");
    }
  });

  document.getElementById("test-smtp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("send-test-email-btn");
    const box = document.getElementById("test-smtp-result");
    btn.disabled = true;
    btn.textContent = "Sending...";
    box.style.display = "none";
    try {
      const res = await apiFetch("/api/notifications/test-smtp", {
        method: "POST",
        body: JSON.stringify({ recipient_email: document.getElementById("test-smtp-email").value.trim() }),
      });
      if (res.status === "sent") {
        box.className = "alert alert-success";
        box.textContent = `Email sent to ${res.recipient_email}!`;
      } else {
        box.className = "alert alert-danger";
        box.textContent = `SMTP failed: ${res.error_message || "Unknown SMTP error"}`;
      }
      box.style.display = "block";
      await loadNotifications();
    } catch (err) {
      box.className = "alert alert-danger";
      box.textContent = err.message;
      box.style.display = "block";
    } finally {
      btn.disabled = false;
      btn.textContent = "Send Test Email";
    }
  });

  document.getElementById("panel-demo-setup-btn")?.addEventListener("click", setupPanelDemo);
  document.getElementById("check-panel-slots-btn")?.addEventListener("click", () => {
    checkPanelCommonSlots();
    loadThreeInterviewerCalendars();
  });
  document.getElementById("create-panel-invite-btn")?.addEventListener("click", createPanelInvite);
  document.getElementById("refresh-panels-btn")?.addEventListener("click", () => {
    loadPanelInterviews();
    loadThreeInterviewerCalendars();
  });
  document.getElementById("refresh-three-cal-btn")?.addEventListener("click", loadThreeInterviewerCalendars);
  ["panel-iv-1", "panel-iv-2", "panel-iv-3"].forEach((selId) => {
    document.getElementById(selId)?.addEventListener("change", loadThreeInterviewerCalendars);
  });

  document.getElementById("panel-reschedule-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const ivId = document.getElementById("pr-interview-id").value;
    const newStartUtc = document.getElementById("pr-slot").value;
    const reason = document.getElementById("pr-reason").value.trim() || "Panel rescheduled due to interviewer unavailability";
    if (!newStartUtc) {
      showToast("Please select a valid common slot across all panelists.", "error");
      return;
    }
    const btn = document.getElementById("pr-submit-btn");
    btn.disabled = true;
    btn.textContent = "Rescheduling...";
    try {
      await apiFetch(`/api/panel-interviews/${ivId}/reschedule`, {
        method: "POST",
        body: JSON.stringify({ new_start_at_utc: newStartUtc, reason }),
      });
      closeModal("panel-reschedule-modal");
      showToast("Panel rescheduled! Old slot released and updated .ics sent to all 4 participants.", "success");
      await Promise.all([loadPanelInterviews(), loadOverview(), loadNotifications(), loadMeta(), loadThreeInterviewerCalendars()]);
    } catch (err) {
      showToast(err.message || "Panel reschedule failed", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Reschedule Panel & Update All 4 Invites";
    }
  });
}

async function loadDirectBookSlots() {
  const ivId = document.getElementById("db-interviewer").value;
  const slotSel = document.getElementById("db-slot");
  if (!ivId) return;
  const slots = await apiFetch(`/api/availability/slots?interviewer_id=${ivId}&status=available`);
  if (!slots.length) {
    slotSel.innerHTML = `<option value="">No available slots for this interviewer</option>`;
    return;
  }
  slotSel.innerHTML = slots
    .map((s) => `<option value="${s.id}">${escapeHtml(formatDateIST(s.date_ist))} • ${escapeHtml(s.time_range_ist)} (${s.duration_minutes}m)</option>`)
    .join("");
}

window.openEditCandidate = (id) => {
  const c = candidatesCache.find((x) => x.id === id);
  if (!c) return;
  document.getElementById("candidate-modal-title").textContent = "Edit Candidate";
  document.getElementById("cand-id").value = c.id;
  document.getElementById("cand-name").value = c.full_name;
  document.getElementById("cand-email").value = c.email;
  document.getElementById("cand-phone").value = c.phone || "";
  document.getElementById("cand-role").value = c.job_role_id;
  document.getElementById("cand-interviewer").value = c.assigned_interviewer_id || "";
  document.getElementById("cand-stage").value = c.stage;
  document.getElementById("cand-notes").value = c.notes || "";
  openModal("candidate-modal");
};

window.archiveCandidate = async (id) => {
  if (!confirm("Archive this candidate?")) return;
  try {
    await apiFetch(`/api/candidates/${id}`, { method: "DELETE" });
    showToast("Candidate archived", "success");
    await Promise.all([loadCandidates(), loadOverview()]);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.restoreCandidate = async (id) => {
  try {
    await apiFetch(`/api/candidates/${id}`, {
      method: "PUT",
      body: JSON.stringify({ is_archived: false, stage: "new" }),
    });
    showToast("Candidate restored to active list", "success");
    await Promise.all([loadCandidates(), loadOverview(), loadAnalytics()]);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.deleteCandidatePermanent = async (id) => {
  if (!confirm("Permanently delete this candidate and all their records?")) return;
  try {
    await apiFetch(`/api/candidates/${id}?permanent=true`, { method: "DELETE" });
    showToast("Candidate permanently deleted", "success");
    await Promise.all([loadCandidates(), loadOverview(), loadAnalytics()]);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.openTokenModal = (id) => {
  const c = candidatesCache.find((x) => x.id === id);
  if (!c) return;
  document.getElementById("tok-cand-id").value = c.id;
  document.getElementById("tok-cand-name").textContent = c.full_name;
  if (c.assigned_interviewer_id) {
    document.getElementById("tok-interviewer").value = c.assigned_interviewer_id;
  }
  openModal("token-modal");
};

function buildBookingUrl(token) {
  if (window.location.hostname.endsWith("github.io") || window.location.protocol === "file:") {
    return new URL(`book.html?token=${encodeURIComponent(token)}`, window.location.href).href;
  }
  return `${window.location.origin}/book/${encodeURIComponent(token)}`;
}

window.copyBookingLink = async (token) => {
  const fullUrl = buildBookingUrl(token);
  try {
    await navigator.clipboard.writeText(fullUrl);
    showToast(`Copied booking link: ${fullUrl}`, "success");
  } catch {
    showToast(`Booking URL: /book/${token}`, "info");
  }
};

window.viewInterviewFeedback = async (interviewId) => {
  try {
    const bundle = await apiFetch(`/api/interviews/${interviewId}/feedback`);
    document.getElementById("fb-modal-title").textContent = `Feedback: ${bundle.candidate_name}`;
    const body = document.getElementById("fb-modal-body");
    if (!bundle.feedbacks.length) {
      body.innerHTML = `<div class="alert alert-warning">No feedback submitted yet (${bundle.submitted_count}/${bundle.total_participants} interviewers).</div>`;
    } else {
      body.innerHTML = `
        <div class="alert alert-info">Submitted: <strong>${bundle.submitted_count}/${bundle.total_participants}</strong> • Average Score: <strong>${bundle.aggregate_average} / 5</strong></div>
        ${bundle.feedbacks
          .map(
            (f) => `
          <div class="card" style="margin-bottom:12px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <div><strong>${escapeHtml(f.interviewer_name)}</strong> <span style="font-size:12px;color:var(--text-muted);">(${escapeHtml(f.interviewer_title)})</span></div>
              ${statusBadge(f.recommendation)}
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:6px;font-size:12px;margin-bottom:8px;">
              <div>Technical: <strong>${f.technical_knowledge}/5</strong></div>
              <div>Communication: <strong>${f.communication_skills}/5</strong></div>
              <div>Problem-Solving: <strong>${f.problem_solving_ability}/5</strong></div>
              <div>Cultural Fit: <strong>${f.team_cultural_fit}/5</strong></div>
            </div>
            <p style="margin:0;font-size:13px;color:var(--text-secondary);">${escapeHtml(f.comments)}</p>
            <div style="font-size:11px;color:var(--text-muted);margin-top:6px;">Submitted: ${escapeHtml(formatIST(f.submitted_at_ist))}</div>
          </div>
        `
          )
          .join("")}
      `;
    }
    openModal("feedback-view-modal");
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.openRecReschedule = async (interviewId, primaryIvId) => {
  document.getElementById("rr-interview-id").value = interviewId;
  const slots = await apiFetch(`/api/availability/slots?interviewer_id=${primaryIvId}&status=available`);
  const sel = document.getElementById("rr-slot");
  sel.innerHTML = slots.length
    ? slots.map((s) => `<option value="${s.id}">${escapeHtml(formatDateIST(s.date_ist))} • ${escapeHtml(s.time_range_ist)}</option>`).join("")
    : `<option value="">No available slots</option>`;
  openModal("rec-reschedule-modal");
};

window.markCompleted = async (interviewId) => {
  try {
    await apiFetch(`/api/interviews/${interviewId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status: "completed" }),
    });
    showToast("Interview marked as completed", "success");
    await Promise.all([loadOverview(), loadAnalytics()]);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.cancelInterviewRec = async (interviewId) => {
  const reason = prompt("Cancellation reason:", "Schedule change");
  if (reason === null) return;
  try {
    await apiFetch(`/api/interviews/${interviewId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    });
    showToast("Interview cancelled and notifications sent", "success");
    await Promise.all([loadOverview(), loadNotifications()]);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.downloadIcs = async (interviewId) => {
  try {
    await downloadWithAuth(`/api/interviews/${interviewId}/ics`, `interview_${interviewId}.ics`);
    showToast("Downloaded .ics invite", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
};

function getSelectedPanelInterviewerIds() {
  return ["panel-iv-1", "panel-iv-2", "panel-iv-3"]
    .map((id) => Number(document.getElementById(id)?.value))
    .filter((v, i, arr) => v && arr.indexOf(v) === i);
}

async function setupPanelDemo() {
  const btn = document.getElementById("panel-demo-setup-btn");
  btn.disabled = true;
  btn.textContent = "Setting up Demo...";
  try {
    const res = await apiFetch("/api/panel-interviews/demo-setup", { method: "POST" });
    await Promise.all([loadMeta(), loadCandidates(), loadOverview(), loadPanelInterviews()]);
    document.getElementById("panel-cand-id").value = String(res.candidate_id);
    document.getElementById("panel-duration").value = String(res.duration_minutes || 60);
    ["panel-iv-1", "panel-iv-2", "panel-iv-3"].forEach((elId, idx) => {
      if (res.interviewer_ids[idx]) {
        document.getElementById(elId).value = String(res.interviewer_ids[idx]);
      }
    });

    const banner = document.getElementById("panel-demo-banner");
    const fullUrl = buildBookingUrl(res.booking_token);
    banner.style.display = "block";
    banner.innerHTML = `
      <strong>Demo Ready:</strong> Candidate <strong>${escapeHtml(res.candidate_name)}</strong> (${escapeHtml(res.candidate_email)}) &bull;
      Panelists: <strong>${escapeHtml(res.interviewer_names.join(" + "))}</strong> &bull;
      Common Slots Found: <strong>${res.common_slots_count}</strong>
      <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <a href="${escapeHtml(fullUrl)}" target="_blank" class="btn btn-primary btn-sm">Open Candidate Booking Page</a>
        <button type="button" class="btn btn-secondary btn-sm" onclick="copyBookingLink('${escapeHtml(res.booking_token)}')">Copy Booking Link</button>
        <code style="font-size:12px;">${escapeHtml(fullUrl)}</code>
      </div>
    `;
    showToast("Repeatable 3-interviewer panel demo prepared!", "success");
    await Promise.all([checkPanelCommonSlots(), loadThreeInterviewerCalendars()]);
  } catch (err) {
    showToast(err.message || "Failed to setup panel demo", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Setup / Reset Demo (Rahul + 3 Panelists)";
  }
}

async function checkPanelCommonSlots() {
  const ivIds = getSelectedPanelInterviewerIds();
  const wrap = document.getElementById("panel-common-slots-wrap");
  if (ivIds.length < 2) {
    showToast("Select at least 2 distinct interviewers (3 recommended for panel).", "error");
    return;
  }
  const duration = Number(document.getElementById("panel-duration").value || 60);
  wrap.innerHTML = `<div style="font-size:13px;color:var(--text-muted);">Computing common availability across ${ivIds.length} interviewers...</div>`;
  try {
    const slots = await apiFetch(
      `/api/panel-interviews/common-slots?interviewer_ids=${ivIds.join(",")}&duration_minutes=${duration}&days_ahead=14`
    );
    if (!slots.length) {
      wrap.innerHTML = `<div class="alert alert-warning">No common ${duration}-minute slots found where all ${ivIds.length} interviewers are simultaneously free.</div>`;
      return;
    }
    wrap.innerHTML = `
      <div style="font-size:12px;font-weight:600;margin-bottom:8px;color:var(--text-secondary);">
        Common Available Slots (${slots.length} slot${slots.length === 1 ? "" : "s"} free across all ${ivIds.length} interviewers — click to Direct Book):
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;">
        ${slots
          .map(
            (s) => `
          <div style="border:1px solid var(--border);border-radius:8px;padding:10px;background:#fff;">
            <div style="font-weight:700;font-size:13px;">${escapeHtml(formatDateIST(s.date_ist))}</div>
            <div style="font-size:12px;color:var(--text-secondary);margin:2px 0 6px;">${escapeHtml(s.time_range_ist)} (${s.duration_minutes}m)</div>
            <button type="button" class="btn btn-primary btn-sm" style="width:100%;" onclick="bookPanelSlotDirect('${escapeHtml(s.start_at_utc)}')">
              Book This Panel Slot
            </button>
          </div>
        `
          )
          .join("")}
      </div>
    `;
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message || "Error loading common slots")}</div>`;
  }
}

window.bookPanelSlotDirect = async (startAtUtc) => {
  const candidateId = Number(document.getElementById("panel-cand-id").value);
  const ivIds = getSelectedPanelInterviewerIds();
  const duration = Number(document.getElementById("panel-duration").value || 60);
  if (!candidateId || ivIds.length < 2) {
    showToast("Select a candidate and distinct interviewers first.", "error");
    return;
  }
  try {
    await apiFetch("/api/panel-interviews/book", {
      method: "POST",
      body: JSON.stringify({
        candidate_id: candidateId,
        interviewer_ids: ivIds,
        start_at_utc: startAtUtc,
        duration_minutes: duration,
        interview_type: "panel",
      }),
    });
    showToast("Panel interview confirmed! All 3 interviewer calendars reserved and 4 .ics emails sent.", "success");
    await Promise.all([checkPanelCommonSlots(), loadPanelInterviews(), loadOverview(), loadNotifications(), loadMeta(), loadThreeInterviewerCalendars()]);
  } catch (err) {
    showToast(err.message || "Failed to book panel slot", "error");
  }
};

async function createPanelInvite() {
  const candidateId = Number(document.getElementById("panel-cand-id").value);
  const ivIds = getSelectedPanelInterviewerIds();
  const duration = Number(document.getElementById("panel-duration").value || 60);
  if (!candidateId || ivIds.length < 2) {
    showToast("Select a candidate and at least 2 distinct interviewers.", "error");
    return;
  }
  try {
    const res = await apiFetch("/api/panel-interviews/invite", {
      method: "POST",
      body: JSON.stringify({
        candidate_id: candidateId,
        interviewer_ids: ivIds,
        duration_minutes: duration,
        interview_type: "panel",
      }),
    });
    const box = document.getElementById("panel-invite-result");
    const url = buildBookingUrl(res.token);
    box.style.display = "block";
    box.innerHTML = `
      <strong>Candidate Panel Link Ready:</strong>
      <a href="${escapeHtml(url)}" target="_blank">${escapeHtml(url)}</a>
      <button type="button" class="btn btn-secondary btn-sm" style="margin-left:8px;" onclick="copyBookingLink('${escapeHtml(res.token)}')">Copy</button>
    `;
    await loadCandidates();
  } catch (err) {
    showToast(err.message || "Failed to create panel booking link", "error");
  }
}

async function loadPanelInterviews() {
  const tbody = document.getElementById("panel-interviews-tbody");
  if (!tbody) return;
  try {
    const panels = await apiFetch("/api/panel-interviews");
    if (!panels.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-state">No panel interviews yet. Click "Setup / Reset Demo" or create a panel interview above.</td></tr>`;
      return;
    }
    const statusMap = {};
    await Promise.all(
      panels
        .filter((iv) => iv.status === "scheduled" || iv.status === "rescheduled")
        .map(async (iv) => {
          try {
            statusMap[iv.id] = await apiFetch(`/api/panel-interviews/${iv.id}/status`);
          } catch {
            // ignore
          }
        })
    );

    tbody.innerHTML = panels
      .map((iv) => {
        const isActive = iv.status === "scheduled" || iv.status === "rescheduled";
        const panelStatus = statusMap[iv.id];
        const needsReschedule = panelStatus ? panelStatus.needs_reschedule : iv.needs_reschedule;
        const conflictMap = {};
        if (panelStatus && Array.isArray(panelStatus.participant_statuses)) {
          panelStatus.participant_statuses.forEach((ps) => {
            if (!ps.is_available) {
              conflictMap[ps.interviewer_id] = ps.reason || "Marked unavailable / conflicting commitment";
            }
          });
        } else {
          (iv.conflict_details || []).forEach((msg) => {
            const matched = (iv.participants || []).find((p) => String(msg).startsWith(`${p.full_name}:`));
            if (matched) {
              conflictMap[matched.interviewer_id] = String(msg).slice(matched.full_name.length + 1).trim();
            }
          });
        }
        const participantHtml = (iv.participants || [])
          .map((p) => {
            const cReason = conflictMap[p.interviewer_id];
            return `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;font-size:12px;">
                <span>
                  <strong>${escapeHtml(p.full_name)}</strong>
                  ${
                    cReason
                      ? `<span class="badge badge-danger" style="margin-left:4px;">Unavailable</span>`
                      : `<span class="badge badge-completed" style="margin-left:4px;">Available</span>`
                  }
                </span>
                ${
                  isActive && !cReason
                    ? `<button type="button" class="btn btn-danger btn-sm" style="padding:2px 6px;font-size:11px;" onclick="markPanelUnavailable(${iv.id}, ${p.interviewer_id}, '${escapeHtml(p.full_name)}')">Add Conflict / Unavailable</button>`
                    : ""
                }
              </div>
              ${cReason ? `<div style="font-size:11px;color:var(--danger);margin-bottom:4px;">${escapeHtml(cReason)}</div>` : ""}
            `;
          })
          .join("");

        return `
          <tr>
            <td>
              <strong>#${iv.id} • ${escapeHtml(iv.candidate_name)}</strong>
              <div style="font-size:11px;color:var(--text-muted);">${escapeHtml(iv.job_role_title)} • ${iv.duration_minutes}m</div>
              <div style="margin-top:4px;">${statusBadge(iv.status)}</div>
            </td>
            <td>${participantHtml}</td>
            <td>
              <strong>${escapeHtml(formatDateIST(iv.date_ist))}</strong>
              <div style="font-size:12px;color:var(--text-secondary);">${escapeHtml(iv.time_range_ist)}</div>
            </td>
            <td>
              ${
                needsReschedule
                  ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">
                       <span class="badge badge-danger">Conflict Detected</span>
                       <span class="badge badge-rescheduled">Rescheduling Required</span>
                     </div>
                     <div style="font-size:11px;color:var(--danger);margin-top:4px;">All 3 interviewers are required — cannot proceed with 2.</div>`
                  : `<span class="badge badge-completed">All ${iv.participants.length} Panelists Confirmed</span>`
              }
            </td>
            <td>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                ${
                  isActive
                    ? `<button type="button" class="btn ${needsReschedule ? "btn-primary" : "btn-secondary"} btn-sm" onclick="openPanelRescheduleModal(${iv.id})">Find Common Slot &amp; Reschedule</button>`
                    : ""
                }
                <button type="button" class="btn btn-secondary btn-sm" onclick="downloadIcs(${iv.id})">.ics</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" class="empty-state">${escapeHtml(err.message || "Failed to load panel interviews")}</td></tr>`;
  }
}

window.markPanelUnavailable = async (interviewId, interviewerId, interviewerName) => {
  const reason = prompt(`Why is ${interviewerName} unavailable at this scheduled slot?`, "Urgent client conflict / another meeting");
  if (reason === null) return;
  try {
    const res = await apiFetch(`/api/panel-interviews/${interviewId}/mark-unavailable`, {
      method: "POST",
      body: JSON.stringify({ interviewer_id: interviewerId, reason }),
    });
    showToast(`${interviewerName} marked unavailable. Conflict detected: panel requires rescheduling.`, "warning");
    await Promise.all([loadPanelInterviews(), loadOverview(), loadMeta(), loadThreeInterviewerCalendars()]);
    if (res.needs_reschedule) {
      await openPanelRescheduleModal(interviewId);
    }
  } catch (err) {
    showToast(err.message || "Failed to mark interviewer unavailable", "error");
  }
};

window.openPanelRescheduleModal = async (interviewId) => {
  try {
    const [statusInfo, commonSlots] = await Promise.all([
      apiFetch(`/api/panel-interviews/${interviewId}/status`),
      apiFetch(`/api/panel-interviews/${interviewId}/common-slots?days_ahead=14`),
    ]);
    document.getElementById("pr-interview-id").value = String(interviewId);
    document.getElementById("pr-modal-title").textContent = `Reschedule Panel #${interviewId}`;

    const summaryEl = document.getElementById("pr-conflict-summary");
    if (statusInfo.needs_reschedule) {
      summaryEl.innerHTML = `
        <div class="alert alert-danger">
          <strong>Conflict Detected:</strong>
          ${statusInfo.unavailable_interviewers
            .map((c) => `<div>&bull; <strong>${escapeHtml(c.interviewer_name)}</strong>: ${escapeHtml(c.reason)}</div>`)
            .join("")}
        </div>
      `;
    } else {
      summaryEl.innerHTML = `<div class="alert alert-info">All panelists are currently available; you can still move the panel to another common free slot.</div>`;
    }

    const sel = document.getElementById("pr-slot");
    const submitBtn = document.getElementById("pr-submit-btn");
    if (!commonSlots.length) {
      sel.innerHTML = `<option value="">No new common slots free for all panelists right now</option>`;
      submitBtn.disabled = true;
    } else {
      sel.innerHTML = commonSlots
        .map(
          (s) =>
            `<option value="${escapeHtml(s.start_at_utc)}">${escapeHtml(formatDateIST(s.date_ist))} • ${escapeHtml(s.time_range_ist)} (${s.duration_minutes}m • All ${s.interviewer_names.length} free)</option>`
        )
        .join("");
      submitBtn.disabled = false;
    }
    openModal("panel-reschedule-modal");
  } catch (err) {
    showToast(err.message || "Failed to load panel reschedule details", "error");
  }
};

async function loadThreeInterviewerCalendars() {
  const grid = document.getElementById("panel-three-calendars-grid");
  if (!grid) return;
  const ivIds = getSelectedPanelInterviewerIds();
  if (!ivIds.length) {
    grid.innerHTML = `<div class="empty-state">Select 3 interviewers above to inspect their calendars.</div>`;
    return;
  }
  try {
    const slotLists = await Promise.all(
      ivIds.map((id) => apiFetch(`/api/availability/slots?interviewer_id=${id}`))
    );
    grid.innerHTML = ivIds
      .map((id, idx) => {
        const ivMeta = interviewersCache.find((x) => x.id === id);
        const name = ivMeta ? ivMeta.full_name : `Interviewer #${id}`;
        const title = ivMeta ? ivMeta.title : "";
        const slots = (slotLists[idx] || []).slice(0, 20);
        const byDate = {};
        slots.forEach((s) => {
          if (!byDate[s.date_ist]) byDate[s.date_ist] = [];
          byDate[s.date_ist].push(s);
        });
        const dates = Object.keys(byDate).sort();
        const bodyHtml = !dates.length
          ? `<div style="font-size:12px;color:var(--text-muted);padding:10px 0;">No upcoming slots.</div>`
          : dates
              .map(
                (d) => `
              <div style="margin-bottom:8px;">
                <div style="font-size:11px;font-weight:700;color:var(--text-secondary);margin-bottom:4px;">${escapeHtml(formatDateIST(d))}</div>
                ${byDate[d]
                  .map((s) => {
                    const bg =
                      s.status === "booked"
                        ? "#e0e7ff"
                        : s.status === "blocked"
                        ? "#fee2e2"
                        : "#ecfdf5";
                    const fg =
                      s.status === "booked"
                        ? "#3730a3"
                        : s.status === "blocked"
                        ? "#991b1b"
                        : "#065f46";
                    const label =
                      s.status === "booked"
                        ? "BOOKED"
                        : s.status === "blocked"
                        ? "BLOCKED"
                        : "FREE";
                    return `
                      <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 8px;border-radius:6px;background:${bg};color:${fg};font-size:11px;margin-bottom:4px;">
                        <span><strong>${escapeHtml(s.time_range_ist)}</strong> (${s.duration_minutes}m)${s.block_reason ? ` • ${escapeHtml(s.block_reason)}` : ""}</span>
                        <span style="font-weight:700;">${label}</span>
                      </div>
                    `;
                  })
                  .join("")}
              </div>
            `
              )
              .join("");

        return `
          <div style="border:1px solid var(--border);border-radius:10px;padding:12px;background:#fff;">
            <div style="font-weight:700;font-size:14px;">${escapeHtml(name)}</div>
            <div style="font-size:11px;color:var(--text-muted);margin-bottom:10px;">${escapeHtml(title)}</div>
            ${bodyHtml}
          </div>
        `;
      })
      .join("");
  } catch (err) {
    grid.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message || "Failed to load calendars")}</div>`;
  }
}

initRecruiterDashboard();
