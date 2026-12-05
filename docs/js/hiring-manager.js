/* Hiring Manager Dashboard Controller */

async function initHiringManagerDashboard() {
  const user = await requireAuthPage(["hiring_manager"]);
  if (!user) return;

  const roles = await apiFetch("/api/job-roles");
  const roleSel = document.getElementById("hm-role-filter");
  roleSel.innerHTML = `<option value="">All Job Roles</option>` +
    roles.map((r) => `<option value="${r.id}">${escapeHtml(r.title)}</option>`).join("");
  roleSel.addEventListener("change", loadComparison);

  document.getElementById("hm-export-btn").addEventListener("click", async () => {
    try {
      await downloadWithAuth("/api/dashboard/export.xlsx", "hiring_manager_report.xlsx");
      showToast("Excel report downloaded!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await Promise.all([loadOverviewAndBoard(), loadComparison(), loadWorkload()]);
}

async function loadOverviewAndBoard() {
  const overview = await apiFetch("/api/dashboard/overview");
  const m = overview.metrics;

  document.getElementById("hm-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Active Candidates</div><div class="kpi-value">${m.total_candidates}</div></div>
    <div class="kpi-card"><div class="kpi-label">Upcoming Interviews</div><div class="kpi-value">${m.upcoming_interviews}</div></div>
    <div class="kpi-card"><div class="kpi-label">Completed Interviews</div><div class="kpi-value">${m.completed_interviews}</div></div>
    <div class="kpi-card ${m.feedback_pending_count > 0 ? "warn" : ""}">
      <div class="kpi-label">Completed Missing Feedback</div>
      <div class="kpi-value">${m.feedback_pending_count}</div>
    </div>
    <div class="kpi-card"><div class="kpi-label">Rescheduled</div><div class="kpi-value">${m.rescheduled_interviews}</div></div>
    <div class="kpi-card"><div class="kpi-label">Cancelled</div><div class="kpi-value">${m.cancelled_interviews}</div></div>
  `;

  renderHorizontalBarChart("hm-status-chart", [
    { label: "Scheduled", value: m.scheduled_interviews, color: "#2563eb" },
    { label: "Completed", value: m.completed_interviews, color: "#059669" },
    { label: "Missing Feedback", value: m.feedback_pending_count, color: "#d97706" },
    { label: "Rescheduled", value: m.rescheduled_interviews, color: "#7c3aed" },
    { label: "Cancelled", value: m.cancelled_interviews, color: "#dc2626" },
  ]);

  const b = overview.status_board;
  const cols = [
    { title: "Scheduled", items: b.scheduled },
    { title: "Completed", items: b.completed },
    { title: "Feedback Pending", items: b.feedback_pending, warn: true },
    { title: "Rescheduled", items: b.rescheduled },
    { title: "Cancelled", items: b.cancelled },
  ];

  document.getElementById("hm-board").innerHTML = cols
    .map(
      (col) => `
      <div class="board-col ${col.warn ? "highlight-pending" : ""}">
        <div class="board-col-header">
          <span>${escapeHtml(col.title)}</span>
          <span class="badge ${col.warn ? "badge-rescheduled" : "badge-new"}">${col.items.length}</span>
        </div>
        ${
          col.items.length === 0
            ? `<div style="font-size:12px;color:var(--text-muted);padding:12px 4px;">None</div>`
            : col.items
                .map(
                  (iv) => `
              <div class="board-card ${iv.feedback_pending ? "missing-feedback" : ""}">
                <div class="board-card-title">${escapeHtml(iv.candidate_name)}</div>
                <div class="board-card-meta">${escapeHtml(iv.job_role_title)}</div>
                <div class="board-card-meta">${escapeHtml(formatDateIST(iv.date_ist))}</div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
                  ${statusBadge(iv.status)}
                  <button class="btn btn-secondary btn-sm" onclick="openHmFeedback(${iv.id})">Review (${iv.feedback_count}/${iv.expected_feedback_count})</button>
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

  document.getElementById("hm-interviews-tbody").innerHTML = overview.interviews
    .map((iv) => {
      const panel = (iv.participants || []).map((p) => p.full_name).join(", ") || iv.primary_interviewer_name;
      return `
        <tr>
          <td><strong>${escapeHtml(iv.candidate_name)}</strong></td>
          <td>${escapeHtml(iv.job_role_title)}</td>
          <td>${escapeHtml(panel)}</td>
          <td>${escapeHtml(formatDateIST(iv.date_ist))} • ${escapeHtml(iv.time_range_ist)}</td>
          <td>${statusBadge(iv.status)} ${iv.feedback_pending ? `<span class="badge badge-rescheduled">Missing FB</span>` : ""}</td>
          <td>${iv.feedback_count}/${iv.expected_feedback_count}</td>
          <td><button class="btn btn-primary btn-sm" onclick="openHmFeedback(${iv.id})">Inspect Feedback</button></td>
        </tr>
      `;
    })
    .join("");
}

async function loadComparison() {
  const roleId = document.getElementById("hm-role-filter").value;
  const query = roleId ? `?job_role_id=${roleId}` : "";
  const rows = await apiFetch(`/api/dashboard/candidate-comparison${query}`);

  const scored = rows.filter((r) => r.overall_average !== null);
  renderHorizontalBarChart(
    "hm-score-chart",
    scored.map((r) => ({
      label: `${r.candidate_name} (${r.job_role_title})`,
      value: r.overall_average,
      display: `${r.overall_average} / 5`,
      color: r.overall_average >= 4 ? "#059669" : "#4f46e5",
    }))
  );

  document.getElementById("hm-comparison-tbody").innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td><strong>${escapeHtml(r.candidate_name)}</strong><div style="font-size:11px;color:var(--text-muted);">${escapeHtml(r.email)}</div></td>
        <td>${escapeHtml(r.job_role_title)}</td>
        <td>${statusBadge(r.stage)}</td>
        <td>${r.interviews_count}</td>
        <td>${r.avg_technical ?? "—"}</td>
        <td>${r.avg_communication ?? "—"}</td>
        <td>${r.avg_problem_solving ?? "—"}</td>
        <td>${r.avg_cultural_fit ?? "—"}</td>
        <td><strong>${r.overall_average !== null ? `${r.overall_average} / 5` : "—"}</strong></td>
        <td>${r.recommendations.length ? r.recommendations.map((x) => statusBadge(x)).join(" ") : "—"}</td>
      </tr>
    `
    )
    .join("");
}

async function loadWorkload() {
  const rows = await apiFetch("/api/dashboard/workload");
  document.getElementById("hm-workload-tbody").innerHTML = rows
    .map(
      (w) => `
      <tr>
        <td><strong>${escapeHtml(w.interviewer_name)}</strong><div style="font-size:11px;color:var(--text-muted);">${escapeHtml(w.title)}</div></td>
        <td>${escapeHtml(w.department)}</td>
        <td>${w.total_assigned}</td>
        <td>${w.completed_count}</td>
        <td>${w.feedback_submitted_count}</td>
        <td>${w.feedback_pending_count > 0 ? `<span class="badge badge-rescheduled">${w.feedback_pending_count}</span>` : "0"}</td>
        <td>${w.available_slots_count}</td>
      </tr>
    `
    )
    .join("");
}

window.openHmFeedback = async (interviewId) => {
  try {
    const bundle = await apiFetch(`/api/interviews/${interviewId}/feedback`);
    document.getElementById("hm-fb-title").textContent = `Evaluations: ${bundle.candidate_name}`;
    const body = document.getElementById("hm-fb-body");
    if (!bundle.feedbacks.length) {
      body.innerHTML = `<div class="alert alert-warning">No evaluations submitted yet (${bundle.submitted_count}/${bundle.total_participants}).</div>`;
    } else {
      body.innerHTML = `
        <div class="alert alert-info">Submitted: <strong>${bundle.submitted_count}/${bundle.total_participants}</strong> • Aggregate Average: <strong>${bundle.aggregate_average} / 5</strong></div>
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
    openModal("hm-fb-modal");
  } catch (err) {
    showToast(err.message, "error");
  }
};

initHiringManagerDashboard();
