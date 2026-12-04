/* Lightweight SaaS data visualizations (pure HTML/SVG) */

function renderHorizontalBarChart(containerId, items) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!items || items.length === 0) {
    el.innerHTML = `<div class="empty-state">No chart data available</div>`;
    return;
  }

  const maxVal = Math.max(...items.map((i) => i.value), 1);
  el.innerHTML = items
    .map((item) => {
      const pct = Math.round((item.value / maxVal) * 100);
      const color = item.color || "#4f46e5";
      return `
        <div style="margin-bottom:12px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px;">
            <span style="font-weight:600;color:#334155;">${escapeHtml(item.label)}</span>
            <span style="font-weight:700;color:#0f172a;">${escapeHtml(item.display ?? item.value)}</span>
          </div>
          <div style="background:#f1f5f9;border-radius:999px;height:10px;overflow:hidden;">
            <div style="width:${pct}%;height:100%;background:${color};border-radius:999px;transition:width .35s ease;"></div>
          </div>
        </div>
      `;
    })
    .join("");
}
