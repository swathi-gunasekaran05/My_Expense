(() => {
  const PALETTE = [
    "#ec4899",
    "#a855f7",
    "#f472b6",
    "#38bdf8",
    "#10b981",
    "#c084fc",
    "#fb7185",
    "#f59e0b",
    "#14b8a6",
    "#9d8596",
  ];

  function formatINR(num) {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
      maximumFractionDigits: 2,
      minimumFractionDigits: num % 1 === 0 ? 0 : 2,
    }).format(num || 0);
  }

  let tooltipEl = null;
  function getTooltip() {
    if (!tooltipEl) {
      tooltipEl = document.createElement("div");
      tooltipEl.className = "chart-tooltip hidden";
      document.body.appendChild(tooltipEl);
    }
    return tooltipEl;
  }

  function showTooltip(evt, html) {
    const tip = getTooltip();
    tip.innerHTML = html;
    tip.classList.remove("hidden");
    const pad = 12;
    const x = Math.min(window.innerWidth - tip.offsetWidth - 10, evt.clientX + pad);
    const y = Math.max(10, evt.clientY - tip.offsetHeight - pad);
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }

  function hideTooltip() {
    if (tooltipEl) tooltipEl.classList.add("hidden");
  }

  function polarToCartesian(cx, cy, r, angleDeg) {
    const rad = ((angleDeg - 90) * Math.PI) / 180.0;
    return {
      x: cx + r * Math.cos(rad),
      y: cy + r * Math.sin(rad),
    };
  }

  function describeArc(cx, cy, rOuter, rInner, startAngle, endAngle) {
    const startOuter = polarToCartesian(cx, cy, rOuter, endAngle);
    const endOuter = polarToCartesian(cx, cy, rOuter, startAngle);
    const startInner = polarToCartesian(cx, cy, rInner, endAngle);
    const endInner = polarToCartesian(cx, cy, rInner, startAngle);
    const largeArc = endAngle - startAngle <= 180 ? "0" : "1";
    return [
      "M", startOuter.x, startOuter.y,
      "A", rOuter, rOuter, 0, largeArc, 0, endOuter.x, endOuter.y,
      "L", endInner.x, endInner.y,
      "A", rInner, rInner, 0, largeArc, 1, startInner.x, startInner.y,
      "Z",
    ].join(" ");
  }

  function renderPieChart(container, items, options = {}) {
    if (!container) return;
    if (!items || items.length === 0) {
      container.innerHTML = `<div class="empty-state">No spending data for this period.</div>`;
      return;
    }

    const total = items.reduce((s, x) => s + x.amount, 0);
    if (total <= 0) {
      container.innerHTML = `<div class="empty-state">No spending data for this period.</div>`;
      return;
    }

    const size = options.size || 220;
    const cx = size / 2;
    const cy = size / 2;
    const rOuter = size * 0.44;
    const rInner = options.donut === false ? 0 : size * 0.25;

    let currentAngle = 0;
    let pathsHtml = "";

    items.forEach((item, idx) => {
      const color = PALETTE[idx % PALETTE.length];
      const pct = (item.amount / total) * 100;
      const sweep = (item.amount / total) * 360;

      if (items.length === 1 || sweep >= 359.9) {
        pathsHtml += `
          <circle cx="${cx}" cy="${cy}" r="${rOuter}" fill="${color}"
            class="pie-slice" data-label="${escapeAttr(item.category)}"
            data-val="${item.amount}" data-pct="100" />
          ${rInner > 0 ? `<circle cx="${cx}" cy="${cy}" r="${rInner}" fill="#ffffff" />` : ""}
        `;
      } else {
        const d = describeArc(cx, cy, rOuter, rInner, currentAngle, currentAngle + sweep);
        pathsHtml += `
          <path d="${d}" fill="${color}" stroke="#ffffff" stroke-width="2"
            class="pie-slice" data-label="${escapeAttr(item.category)}"
            data-val="${item.amount}" data-pct="${pct.toFixed(1)}" />
        `;
      }
      currentAngle += sweep;
    });

    const centerText = rInner > 0 ? `
      <text x="${cx}" y="${cy - 4}" text-anchor="middle" font-size="11" fill="#647087" font-weight="600">My Total</text>
      <text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="13.5" fill="#1e2433" font-weight="700">${formatINR(total)}</text>
    ` : "";

    const legendHtml = options.showLegend === false
      ? ""
      : `<div class="pie-legend">
          ${items.slice(0, 7).map((item, idx) => {
            const color = PALETTE[idx % PALETTE.length];
            const pct = ((item.amount / total) * 100).toFixed(1);
            return `
              <div class="legend-item">
                <div class="legend-left">
                  <span class="legend-dot" style="background:${color}"></span>
                  <span>${escapeHtml(item.category)}</span>
                </div>
                <strong>${pct}%</strong>
              </div>
            `;
          }).join("")}
        </div>`;

    container.innerHTML = `
      <div class="pie-layout">
        <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="Category spending pie chart">
          ${pathsHtml}
          ${centerText}
        </svg>
        ${legendHtml}
      </div>
    `;

    container.querySelectorAll(".pie-slice").forEach((el) => {
      el.style.cursor = "pointer";
      el.addEventListener("mousemove", (evt) => {
        const label = el.getAttribute("data-label");
        const val = Number(el.getAttribute("data-val"));
        const pct = el.getAttribute("data-pct");
        showTooltip(evt, `<strong>${escapeHtml(label)}</strong><br>${formatINR(val)} (${pct}%)`);
      });
      el.addEventListener("mouseleave", hideTooltip);
    });
  }

  function renderBarChart(container, series) {
    if (!container) return;
    if (!series || series.length === 0 || series.every((d) => d.total_spending <= 0)) {
      container.innerHTML = `<div class="empty-state">No monthly comparison data for this year.</div>`;
      return;
    }

    const width = 560;
    const height = 260;
    const pad = { top: 20, right: 16, bottom: 38, left: 60 };
    const chartW = width - pad.left - pad.right;
    const chartH = height - pad.top - pad.bottom;

    const maxVal = Math.max(...series.map((d) => d.total_spending), 1000);
    const niceMax = Math.ceil(maxVal / 1000) * 1000;

    const ticks = 4;
    let gridHtml = "";
    for (let i = 0; i <= ticks; i++) {
      const val = (niceMax / ticks) * i;
      const y = pad.top + chartH - (val / niceMax) * chartH;
      gridHtml += `
        <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#edf0f7" stroke-width="1" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#647087">
          ₹${val >= 1000 ? `${(val / 1000).toFixed(val % 1000 === 0 ? 0 : 1)}k` : val}
        </text>
      `;
    }

    const slotW = chartW / series.length;
    const barW = Math.min(28, Math.max(12, slotW * 0.56));
    let barsHtml = "";

    series.forEach((d, idx) => {
      const x = pad.left + idx * slotW + (slotW - barW) / 2;
      const sharedH = (d.shared_spending / niceMax) * chartH;
      const personalH = (d.personal_spending / niceMax) * chartH;
      const sharedY = pad.top + chartH - sharedH;
      const personalY = sharedY - personalH;

      barsHtml += `
        <g class="bar-group" data-label="${escapeAttr(d.label)}" data-shared="${d.shared_spending}"
           data-personal="${d.personal_spending}" data-total="${d.total_spending}">
          <rect x="${x}" y="${pad.top}" width="${barW}" height="${chartH}" fill="transparent" />
          ${sharedH > 0 ? `<rect x="${x}" y="${sharedY}" width="${barW}" height="${sharedH}" rx="5" fill="#ec4899" />` : ""}
          ${personalH > 0 ? `<rect x="${x}" y="${personalY}" width="${barW}" height="${personalH}" rx="5" fill="#c084fc" />` : ""}
          <text x="${x + barW / 2}" y="${height - 14}" text-anchor="middle" font-size="10.5" fill="#8a6c80">${escapeHtml(d.label)}</text>
        </g>
      `;
    });

    container.innerHTML = `
      <div style="display:flex;gap:14px;justify-content:flex-end;font-size:12px;margin-bottom:4px;color:#8a6c80;">
        <span style="display:inline-flex;align-items:center;gap:5px;"><span class="legend-dot" style="background:#ec4899"></span>Shared Share</span>
        <span style="display:inline-flex;align-items:center;gap:5px;"><span class="legend-dot" style="background:#c084fc"></span>Personal</span>
      </div>
      <svg viewBox="0 0 ${width} ${height}" style="width:100%;height:auto;max-height:260px;" role="img" aria-label="Monthly spending bar chart">
        ${gridHtml}
        ${barsHtml}
      </svg>
    `;

    container.querySelectorAll(".bar-group").forEach((el) => {
      el.style.cursor = "pointer";
      el.addEventListener("mousemove", (evt) => {
        const label = el.getAttribute("data-label");
        const shared = Number(el.getAttribute("data-shared"));
        const personal = Number(el.getAttribute("data-personal"));
        const total = Number(el.getAttribute("data-total"));
        showTooltip(
          evt,
          `<strong>${escapeHtml(label)}</strong><br>Total: ${formatINR(total)}<br>Shared: ${formatINR(shared)}<br>Personal: ${formatINR(personal)}`
        );
      });
      el.addEventListener("mouseleave", hideTooltip);
    });
  }

  function renderLineChart(container, series) {
    if (!container) return;
    if (!series || series.length === 0 || series.every((d) => d.total_spending <= 0)) {
      container.innerHTML = `<div class="empty-state">No spending trend data available yet.</div>`;
      return;
    }

    const width = 880;
    const height = 250;
    const pad = { top: 22, right: 24, bottom: 36, left: 62 };
    const chartW = width - pad.left - pad.right;
    const chartH = height - pad.top - pad.bottom;

    const maxVal = Math.max(...series.map((d) => d.total_spending), 1000);
    const niceMax = Math.ceil(maxVal / 1000) * 1000;

    let gridHtml = "";
    for (let i = 0; i <= 4; i++) {
      const val = (niceMax / 4) * i;
      const y = pad.top + chartH - (val / niceMax) * chartH;
      gridHtml += `
        <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#edf0f7" stroke-width="1" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#647087">
          ₹${val >= 1000 ? `${(val / 1000).toFixed(val % 1000 === 0 ? 0 : 1)}k` : val}
        </text>
      `;
    }

    const stepX = series.length > 1 ? chartW / (series.length - 1) : 0;
    const points = series.map((d, idx) => {
      const x = series.length === 1 ? pad.left + chartW / 2 : pad.left + idx * stepX;
      const y = pad.top + chartH - (d.total_spending / niceMax) * chartH;
      return { x, y, ...d };
    });

    const linePath = points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
    const areaPath =
      points.length > 1
        ? `${linePath} L ${points[points.length - 1].x} ${pad.top + chartH} L ${points[0].x} ${pad.top + chartH} Z`
        : "";

    const dotsHtml = points
      .map(
        (p) => `
      <g class="line-point" data-label="${escapeAttr(p.label)}" data-total="${p.total_spending}">
        <text x="${p.x}" y="${height - 12}" text-anchor="middle" font-size="11" fill="#8a6c80">${escapeHtml(p.label)}</text>
        <circle cx="${p.x}" cy="${p.y}" r="5" fill="#ffffff" stroke="#ec4899" stroke-width="2.5" />
        <circle cx="${p.x}" cy="${p.y}" r="12" fill="transparent" />
      </g>
    `
      )
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" style="width:100%;height:auto;max-height:255px;" role="img" aria-label="Monthly spending trend line chart">
        <defs>
          <linearGradient id="lineAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#ec4899" stop-opacity="0.26" />
            <stop offset="100%" stop-color="#c084fc" stop-opacity="0.02" />
          </linearGradient>
        </defs>
        ${gridHtml}
        ${areaPath ? `<path d="${areaPath}" fill="url(#lineAreaGrad)" />` : ""}
        ${points.length > 1 ? `<path d="${linePath}" fill="none" stroke="#ec4899" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />` : ""}
        ${dotsHtml}
      </svg>
    `;

    container.querySelectorAll(".line-point").forEach((el) => {
      el.style.cursor = "pointer";
      el.addEventListener("mousemove", (evt) => {
        const label = el.getAttribute("data-label");
        const total = Number(el.getAttribute("data-total"));
        showTooltip(evt, `<strong>${escapeHtml(label)}</strong><br>My Spending: ${formatINR(total)}`);
      });
      el.addEventListener("mouseleave", hideTooltip);
    });
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function escapeAttr(str) {
    return escapeHtml(str).replace(/'/g, "&#39;");
  }

  window.ExpenseCharts = {
    PALETTE,
    formatINR,
    renderPieChart,
    renderBarChart,
    renderLineChart,
  };
})();
