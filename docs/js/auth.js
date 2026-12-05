/* Role-based page guard, navigation, and logout helpers */

const ROLE_DASHBOARDS = {
  recruiter: "recruiter.html",
  interviewer: "interviewer.html",
  candidate: "candidate.html",
  hiring_manager: "hiring-manager.html",
};

async function requireAuthPage(expectedRoles) {
  const token = getToken();
  if (!token) {
    window.location.href = getLoginUrl();
    return null;
  }

  let user;
  try {
    user = await apiFetch("/api/auth/me");
    setSession(token, user);
  } catch {
    clearSession();
    window.location.href = getLoginUrl();
    return null;
  }

  if (expectedRoles && !expectedRoles.includes(user.role)) {
    const target = ROLE_DASHBOARDS[user.role] || getLoginUrl();
    window.location.href = target;
    return null;
  }

  const nameEl = document.getElementById("sidebar-user-name");
  const roleEl = document.getElementById("sidebar-user-role");
  const avatarEl = document.getElementById("sidebar-user-avatar");

  if (nameEl) nameEl.textContent = user.full_name;
  if (roleEl) roleEl.textContent = user.role.replaceAll("_", " ");
  if (avatarEl) {
    const initials = user.full_name
      .split(" ")
      .map((p) => p[0])
      .join("")
      .slice(0, 2)
      .toUpperCase();
    avatarEl.textContent = initials || "IF";
  }

  setupSidebarNavigation();
  return user;
}

function setupSidebarNavigation() {
  const navButtons = document.querySelectorAll(".nav-item[data-section]");
  const panels = document.querySelectorAll(".section-panel");
  const sidebar = document.getElementById("sidebar");

  navButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-section");
      navButtons.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      panels.forEach((p) => {
        p.classList.toggle("active", p.id === `section-${target}`);
      });
      if (sidebar) sidebar.classList.remove("open");
    });
  });

  const menuBtn = document.getElementById("mobile-menu-btn");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
  }

  const logoutBtn = document.getElementById("logout-btn");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
      try {
        await apiFetch("/api/auth/logout", { method: "POST", skipAuthRedirect: true });
      } catch {
        // ignore
      }
      clearSession();
      window.location.href = getLoginUrl();
    });
  }
}
