/* Candidate Portal Controller */

async function initCandidateDashboard() {
  const user = await requireAuthPage(["candidate"]);
  if (!user) return;
  await loadCandidatePortal();
}

async function loadCandidatePortal() {
  const data = await apiFetch("/api/candidate/me");
  const cand = data.candidate;
  const interviews = data.interviews || [];
  const links = data.booking_links || [];

  document.getElementById("cand-header-sub").textContent =
    `${cand.job_role_title} (${cand.department}) • Recruiter: ${cand.recruiter_name}`;

  const upcoming = interviews.filter((i) => i.status === "scheduled" || i.status === "rescheduled").length;
  const openLinks = links.filter((l) => !l.is_used).length;

  document.getElementById("cand-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Application Stage</div><div class="kpi-value" style="font-size:20px;text-transform:capitalize;">${escapeHtml(cand.stage)}</div></div>
    <div class="kpi-card"><div class="kpi-label">Upcoming Interviews</div><div class="kpi-value">${upcoming}</div></div>
    <div class="kpi-card"><div class="kpi-label">Total Interviews</div><div class="kpi-value">${interviews.length}</div></div>
    <div class="kpi-card"><div class="kpi-label">Pending Booking Links</div><div class="kpi-value">${openLinks}</div></div>
  `;

  const ivBody = document.getElementById("cand-interviews-tbody");
  if (!interviews.length) {
    ivBody.innerHTML = `<tr><td colspan="6" class="empty-state">No interviews scheduled yet. Check your Booking Invitations tab to pick a slot.</td></tr>`;
  } else {
    ivBody.innerHTML = interviews
      .map((iv) => {
        const panel = (iv.participants || []).map((p) => p.full_name).join(", ") || iv.primary_interviewer_name;
        const canCancel = iv.status === "scheduled" || iv.status === "rescheduled";
        return `
          <tr>
            <td><strong>${escapeHtml(iv.job_role_title)}</strong><div style="font-size:12px;color:var(--text-muted);">${escapeHtml(iv.interview_type.replaceAll("_", " "))} • ${iv.duration_minutes}m</div></td>
            <td>${escapeHtml(panel)}</td>
            <td><div>${escapeHtml(formatDateIST(iv.date_ist))}</div><div style="font-size:11px;color:var(--text-muted);">${escapeHtml(iv.time_range_ist)}</div></td>
            <td>${statusBadge(iv.status)}</td>
            <td><a href="${escapeHtml(iv.meeting_link)}" target="_blank">Join Call</a></td>
            <td>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button class="btn btn-primary btn-sm" onclick="viewMyFeedback(${iv.id})">Feedback (${iv.feedback_count})</button>
                <button class="btn btn-secondary btn-sm" onclick="downloadCandIcs(${iv.id})">.ics Invite</button>
                ${canCancel ? `<button class="btn btn-danger btn-sm" onclick="cancelMyInterview(${iv.id})">Cancel</button>` : ""}
              </div>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  const linksBody = document.getElementById("cand-links-tbody");
  if (!links.length) {
    linksBody.innerHTML = `<tr><td colspan="5" class="empty-state">No booking links issued yet.</td></tr>`;
  } else {
    linksBody.innerHTML = links
      .map(
        (l) => `
        <tr>
          <td>${escapeHtml(l.interview_type.replaceAll("_", " "))}</td>
          <td>${l.duration_minutes} min</td>
          <td>${l.is_used ? `<span class="badge badge-completed">Booked</span>` : `<span class="badge badge-scheduled">Ready to Book</span>`}</td>
          <td>${escapeHtml(formatIST(l.expires_at_ist))}</td>
          <td><a href="/book/${escapeHtml(l.token)}" class="btn btn-primary btn-sm">${l.is_used ? "Manage / Reschedule" : "Select Slot"}</a></td>
        </tr>
      `
      )
      .join("");
  }

  await loadCandidateFeedbackSection(interviews);
}

function renderFeedbackCardsHtml(bundle) {
  if (!bundle.feedbacks || !bundle.feedbacks.length) {
    return `<div class="alert alert-info">No feedback submitted yet for this interview (${bundle.submitted_count}/${bundle.total_participants}).</div>`;
  }
  return `
    <div class="alert alert-success">
      Overall Average Score: <strong>${bundle.aggregate_average} / 5</strong> (${bundle.submitted_count}/${bundle.total_participants} evaluation(s))
    </div>
    ${bundle.feedbacks
      .map(
        (f) => `
      <div class="card" style="margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <div><strong>${escapeHtml(f.interviewer_name)}</strong> <span style="font-size:12px;color:var(--text-muted);">(${escapeHtml(f.interviewer_title)})</span></div>
          ${statusBadge(f.recommendation)}
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:6px;font-size:12px;margin-bottom:8px;">
          <div>Technical Knowledge: <strong>${f.technical_knowledge}/5</strong></div>
          <div>Communication Skills: <strong>${f.communication_skills}/5</strong></div>
          <div>Problem-Solving: <strong>${f.problem_solving_ability}/5</strong></div>
          <div>Team/Cultural Fit: <strong>${f.team_cultural_fit}/5</strong></div>
        </div>
        <p style="margin:0;font-size:13px;color:var(--text-secondary);">${escapeHtml(f.comments)}</p>
        <div style="font-size:11px;color:var(--text-muted);margin-top:6px;">Submitted: ${escapeHtml(formatIST(f.submitted_at_ist))}</div>
      </div>
    `
      )
      .join("")}
  `;
}

async function loadCandidateFeedbackSection(interviews) {
  const container = document.getElementById("cand-feedback-list");
  if (!container) return;
  if (!interviews.length) {
    container.innerHTML = `<div class="empty-state">No interviews available yet.</div>`;
    return;
  }
  const bundles = await Promise.all(
    interviews.map((iv) => apiFetch(`/api/interviews/${iv.id}/feedback`).catch(() => null))
  );
  const valid = bundles.filter(Boolean);
  if (!valid.length) {
    container.innerHTML = `<div class="empty-state">Feedback is not available yet.</div>`;
    return;
  }
  container.innerHTML = valid
    .map(
      (b) => `
      <div style="margin-bottom:18px;">
        <h4 style="margin:0 0 8px;">${escapeHtml(b.interview_title)} ${statusBadge(b.interview_status)}</h4>
        ${renderFeedbackCardsHtml(b)}
      </div>
    `
    )
    .join("");
}

window.viewMyFeedback = async (interviewId) => {
  try {
    const bundle = await apiFetch(`/api/interviews/${interviewId}/feedback`);
    document.getElementById("cand-fb-title").textContent = `Feedback: ${bundle.interview_title}`;
    document.getElementById("cand-fb-body").innerHTML = renderFeedbackCardsHtml(bundle);
    openModal("cand-fb-modal");
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.downloadCandIcs = async (id) => {
  try {
    await downloadWithAuth(`/api/interviews/${id}/ics`, `interview_${id}.ics`);
  } catch (err) {
    showToast(err.message, "error");
  }
};

window.cancelMyInterview = async (id) => {
  const reason = prompt("Reason for cancellation:", "Unable to attend");
  if (reason === null) return;
  try {
    await apiFetch(`/api/interviews/${id}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    });
    showToast("Interview cancelled", "success");
    await loadCandidatePortal();
  } catch (err) {
    showToast(err.message, "error");
  }
};

initCandidateDashboard();
