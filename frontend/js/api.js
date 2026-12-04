/* Shared API client, IST formatters, toast & modal helpers */

const IF_TOKEN_KEY = "interviewflow_token";
const IF_USER_KEY = "interviewflow_user";
const API_BASE = window.location.protocol === "file:" ? "http://localhost:8000" : "";

function getToken() {
  return localStorage.getItem(IF_TOKEN_KEY);
}

function getStoredUser() {
  try {
    const raw = localStorage.getItem(IF_USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function setSession(token, user) {
  localStorage.setItem(IF_TOKEN_KEY, token);
  localStorage.setItem(IF_USER_KEY, JSON.stringify(user));
}

function clearSession() {
  localStorage.removeItem(IF_TOKEN_KEY);
  localStorage.removeItem(IF_USER_KEY);
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatIST(isoStr) {
  if (!isoStr) return "—";
  try {
    const d = new Date(isoStr);
    return (
      d.toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: true,
      }) + " IST"
    );
  } catch {
    return isoStr;
  }
}

function formatDateIST(dateStr) {
  if (!dateStr) return "—";
  try {
    const [y, m, d] = dateStr.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d, 6, 0, 0));
    return dt.toLocaleDateString("en-IN", {
      timeZone: "Asia/Kolkata",
      weekday: "short",
      day: "2-digit",
      month: "short",
      year: "numeric",
    });
  } catch {
    return dateStr;
  }
}

function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "toast-container";
    document.body.appendChild(container);
  }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4200);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = getToken();
  if (token && !options.skipAuth) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const targetUrl = path.startsWith("http") ? path : `${API_BASE}${path}`;
  const res = await fetch(targetUrl, {
    ...options,
    headers,
  });

  if (res.status === 401 && !options.skipAuthRedirect) {
    clearSession();
    window.location.href = `${API_BASE}/login`;
    throw new Error("Session expired. Please sign in again.");
  }

  if (res.status === 204) {
    return null;
  }

  const contentType = res.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await res.json() : await res.text();

  if (!res.ok) {
    const detail =
      (data && typeof data === "object" && (data.detail || data.message)) ||
      (typeof data === "string" && data) ||
      `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return data;
}

async function downloadWithAuth(path, filename) {
  const token = getToken();
  const headers = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const res = await fetch(path, { headers });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `Download failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}

function statusBadge(status) {
  const s = String(status || "").toLowerCase();
  const label = s.replaceAll("_", " ");
  return `<span class="badge badge-${escapeHtml(s)}">${escapeHtml(label)}</span>`;
}
