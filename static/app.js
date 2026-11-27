(() => {
  const HOUSE_MEMBERS = ["Swathi", "Vaishali", "Kaviya", "Elakiya"];
  const PRIMARY_USER = "Swathi";
  const MONTH_OPTIONS = [
    { value: "all", label: "All Months (Yearly)" },
    { value: "01", label: "January" },
    { value: "02", label: "February" },
    { value: "03", label: "March" },
    { value: "04", label: "April" },
    { value: "05", label: "May" },
    { value: "06", label: "June" },
    { value: "07", label: "July" },
    { value: "08", label: "August" },
    { value: "09", label: "September" },
    { value: "10", label: "October" },
    { value: "11", label: "November" },
    { value: "12", label: "December" },
  ];

  const VIEW_META = {
    dashboard: ["Dashboard", "Swathi's monthly personal & shared expense overview"],
    "add-expense": ["Add Expense", "Record shared household bills or personal items"],
    history: ["Expense History", "Review, filter, edit, delete, or export your expenses"],
    settlements: ["My Settlements", "Track whom Swathi needs to pay and who owes Swathi"],
    analytics: ["Monthly Analytics", "Understand Swathi's spending trends and category breakdown"],
    settings: ["Settings", "Manage Swathi's budget, categories, and data backups"],
  };

  const state = {
    backendMode: "api", // "api" (FastAPI) | "supabase" (Direct Supabase Data API)
    activeView: "dashboard",
    settings: null,
    periods: null,
    dashFilter: { year: "", month: "" },
    histFilter: { year: "", month: "", category: "all", paid_by: "all", expense_type: "all", search: "" },
    settleFilter: { year: "all", month: "all", direction: "all", status: "all", member: "all" },
    anaFilter: { year: "", month: "" },
    expensesCache: [],
    editingExpenseId: null,
  };

  // Helpers
  const $ = (id) => document.getElementById(id);
  const { formatINR, PALETTE, renderPieChart, renderBarChart, renderLineChart } = window.ExpenseCharts;

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function todayISO() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  async function detectBackendMode() {
    try {
      const res = await fetch("./api/health", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        if (data && data.status === "ok") {
          state.backendMode = "api";
          return;
        }
      }
    } catch (_) {}
    state.backendMode = "supabase";
  }

  async function api(url, options = {}) {
    if (state.backendMode === "supabase" && window.SupabaseExpenseStore) {
      return window.SupabaseExpenseStore.request(url, options);
    }
    const cleanUrl = url.startsWith("/") ? `.${url}` : url;
    const res = await fetch(cleanUrl, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const data = await res.json();
        if (data.detail) {
          msg = Array.isArray(data.detail)
            ? data.detail.map((e) => e.msg).join(", ")
            : data.detail;
        }
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  function triggerExport(kind, queryString = "") {
    if (state.backendMode === "supabase" && window.SupabaseExpenseStore) {
      const params = new URLSearchParams(queryString);
      if (kind === "csv") window.SupabaseExpenseStore.exportCsv(params);
      else window.SupabaseExpenseStore.exportExcel(params);
      return;
    }
    const suffix = queryString ? `?${queryString}` : "";
    window.location.href = `./api/export/${kind}${suffix}`;
  }

  function toast(message, type = "success") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  function confirmDialog(title, message) {
    return new Promise((resolve) => {
      $("confirmTitle").textContent = title;
      $("confirmMessage").textContent = message;
      $("confirmModal").classList.remove("hidden");

      const cleanup = (val) => {
        $("confirmModal").classList.add("hidden");
        $("confirmOkBtn").onclick = null;
        $("confirmCancelBtn").onclick = null;
        $("closeConfirmModal").onclick = null;
        resolve(val);
      };

      $("confirmOkBtn").onclick = () => cleanup(true);
      $("confirmCancelBtn").onclick = () => cleanup(false);
      $("closeConfirmModal").onclick = () => cleanup(false);
    });
  }

  function statusBadge(status) {
    const map = {
      Personal: "pill-purple",
      Paid: "pill-green",
      "All Received": "pill-green",
      Settled: "pill-green",
      "Partially Received": "pill-amber",
      "Owed to Me": "pill-blue",
      "Pending Pay": "pill-red",
      "Not Involved": "pill-neutral",
    };
    const cls = map[status] || "pill-neutral";
    return `<span class="pill-badge ${cls}">${escapeHtml(status)}</span>`;
  }

  function populateYearSelect(selectEl, years, selected, includeAll = true) {
    const opts = [];
    if (includeAll) opts.push(`<option value="all">All Years</option>`);
    years.forEach((y) => opts.push(`<option value="${y}">${y}</option>`));
    selectEl.innerHTML = opts.join("");
    selectEl.value = selected;
  }

  function populateMonthSelect(selectEl, selected) {
    selectEl.innerHTML = MONTH_OPTIONS.map(
      (m) => `<option value="${m.value}">${m.label}</option>`
    ).join("");
    selectEl.value = selected;
  }

  function populateCategorySelect(selectEl, includeAll = false, selected = "all") {
    const cats = (state.settings?.categories || []).map((c) => c.name);
    const opts = [];
    if (includeAll) opts.push(`<option value="all">All Categories</option>`);
    cats.forEach((c) => opts.push(`<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`));
    selectEl.innerHTML = opts.join("");
    if (selected) selectEl.value = selected;
  }

  // Navigation
  function switchView(viewName) {
    state.activeView = viewName;
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    $(`view-${viewName}`).classList.add("active");

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });

    const [title, subtitle] = VIEW_META[viewName] || ["My Expense Tracker", ""];
    $("pageTitle").textContent = title;
    $("pageSubtitle").textContent = subtitle;

    closeSidebar();

    if (viewName === "dashboard") loadDashboard();
    else if (viewName === "add-expense") initAddForm();
    else if (viewName === "history") loadHistory();
    else if (viewName === "settlements") loadSettlements();
    else if (viewName === "analytics") loadAnalytics();
    else if (viewName === "settings") renderSettingsView();
  }

  function openSidebar() {
    $("sidebar").classList.add("open");
    $("sidebarBackdrop").classList.remove("hidden");
  }

  function closeSidebar() {
    $("sidebar").classList.remove("open");
    $("sidebarBackdrop").classList.add("hidden");
  }

  async function refreshBadge() {
    try {
      const data = await api("/api/settlements?status=pending");
      const count = data.items.length;
      const badge = $("pendingBadge");
      badge.textContent = String(count);
      badge.classList.toggle("hidden", count === 0);
    } catch (_) {}
  }

  // =========================================================================
  // DASHBOARD
  // =========================================================================
  async function loadDashboard() {
    const params = new URLSearchParams();
    if (state.dashFilter.year) params.set("year", state.dashFilter.year);
    if (state.dashFilter.month) params.set("month", state.dashFilter.month);

    const data = await api(`/api/dashboard?${params.toString()}`);
    state.periods = data.periods;

    if (!state.dashFilter.year) state.dashFilter.year = data.filter.year;
    if (!state.dashFilter.month) state.dashFilter.month = data.filter.month;

    populateYearSelect($("dashYear"), data.periods.years, state.dashFilter.year, true);
    populateMonthSelect($("dashMonth"), state.dashFilter.month);

    const c = data.cards;
    $("kpiTotalSpending").textContent = formatINR(c.total_monthly_spending);
    $("kpiSharedSpending").textContent = formatINR(c.total_shared_expenses);
    $("kpiPendingPay").textContent = formatINR(c.pending_amount_to_pay);
    $("kpiOthersOwe").textContent = formatINR(c.amount_others_owe_me);
    $("kpiPersonalSpending").textContent = formatINR(c.total_personal_expenses);

    $("kpiPendingPayHint").textContent =
      c.overall_pending_to_pay !== c.pending_amount_to_pay
        ? `Overall unpaid across all months: ${formatINR(c.overall_pending_to_pay)}`
        : "Pending to roommates";

    $("kpiOthersOweHint").textContent =
      c.overall_others_owe_me !== c.amount_others_owe_me
        ? `Overall owed across all months: ${formatINR(c.overall_others_owe_me)}`
        : "Pending receivables";

    // Budget progress
    const budget = data.monthly_budget || 0;
    const showBudget = state.dashFilter.month !== "all" && budget > 0;
    $("dashBudgetWrap").classList.toggle("hidden", !showBudget);
    if (showBudget) {
      const pct = Math.min(100, Math.round((c.total_monthly_spending / budget) * 100));
      $("dashBudgetText").textContent = `${formatINR(c.total_monthly_spending)} / ${formatINR(budget)} (${pct}%)`;
      const bar = $("dashBudgetBar");
      bar.style.width = `${pct}%`;
      bar.classList.toggle("over", c.total_monthly_spending > budget);
    }

    // Category breakdown
    renderPieChart($("dashPieChart"), data.category_breakdown, { size: 205, showLegend: false });
    const barsEl = $("dashCategoryBars");
    if (!data.category_breakdown.length) {
      barsEl.innerHTML = `<div class="empty-state">No expenses recorded in this period.</div>`;
    } else {
      barsEl.innerHTML = data.category_breakdown
        .slice(0, 6)
        .map((item, idx) => {
          const color = PALETTE[idx % PALETTE.length];
          return `
            <div class="cat-bar-row">
              <div class="cat-bar-meta">
                <span>${escapeHtml(item.category)}</span>
                <strong>${formatINR(item.amount)} (${item.percentage}%)</strong>
              </div>
              <div class="cat-bar-track">
                <div class="cat-bar-fill" style="width:${item.percentage}%;background:${color};"></div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    // Pending Settlements preview
    const pendingEl = $("dashPendingList");
    if (!data.pending_settlements.length) {
      pendingEl.innerHTML = `<div class="empty-state">All settled up! No pending payments or receivables.</div>`;
    } else {
      pendingEl.innerHTML = data.pending_settlements
        .map((s) => {
          const isPay = s.direction === "payable";
          const actionStatus = isPay ? "paid" : "received";
          const actionLabel = isPay ? "Mark Paid" : "Mark Received";
          const btnClass = isPay ? "btn-red" : "btn-green";
          return `
            <div class="settlement-mini-item ${s.direction}">
              <div>
                <strong>${isPay ? `You owe ${escapeHtml(s.other_member)}` : `${escapeHtml(s.other_member)} owes you`}</strong>
                <div class="exp-sub">${escapeHtml(s.expense_name)} • ${s.expense_date}</div>
              </div>
              <div style="display:flex;align-items:center;gap:10px;">
                <strong style="color:${isPay ? "var(--red)" : "var(--green)"};font-variant-numeric:tabular-nums;">
                  ${formatINR(s.amount)}
                </strong>
                <button class="btn btn-sm ${btnClass}" data-quick-settle="${s.id}" data-status="${actionStatus}">
                  ${actionLabel}
                </button>
              </div>
            </div>
          `;
        })
        .join("");

      pendingEl.querySelectorAll("[data-quick-settle]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.getAttribute("data-quick-settle");
          const status = btn.getAttribute("data-status");
          await api(`/api/settlements/${id}`, {
            method: "PATCH",
            body: JSON.stringify({ status, payment_date: todayISO() }),
          });
          toast(status === "paid" ? "Marked as Paid" : "Marked as Received");
          await Promise.all([loadDashboard(), refreshBadge()]);
        });
      });
    }

    // Recent expenses
    const recentBody = $("dashRecentBody");
    if (!data.recent_expenses.length) {
      recentBody.innerHTML = `<tr><td colspan="7"><div class="empty-state">No expenses in this period.</div></td></tr>`;
    } else {
      recentBody.innerHTML = data.recent_expenses
        .map(
          (e) => `
          <tr>
            <td>${e.date}</td>
            <td>
              <strong>${escapeHtml(e.name)}</strong>
              <div class="exp-sub">${e.expense_type === "personal" ? "Personal" : `${e.shared_among.length} members • ${e.split_type.replace("_", " ")}`}</div>
            </td>
            <td><span class="pill-badge pill-neutral">${escapeHtml(e.category)}</span></td>
            <td>${escapeHtml(e.paid_by)}</td>
            <td class="num">${formatINR(e.total_amount)}</td>
            <td class="num"><strong>${formatINR(e.swathi_share)}</strong></td>
            <td>${statusBadge(e.my_payment_status)}</td>
          </tr>
        `
        )
        .join("");
    }
  }

  // =========================================================================
  // SHARED EXPENSE FORM BUILDER (Used by Add Expense & Edit Modal)
  // =========================================================================
  function buildExpenseForm(formEl, previewEl, initialData = null, onSubmit) {
    const categories = (state.settings?.categories || []).map((c) => c.name);
    const defaultMembers = state.settings?.default_shared_among || [...HOUSE_MEMBERS];

    const formState = {
      name: initialData?.name || "",
      total_amount: initialData ? String(initialData.total_amount) : "",
      date: initialData?.date || todayISO(),
      category: initialData?.category || (categories[0] || "Groceries"),
      expense_type: initialData?.expense_type || "shared",
      paid_by: initialData?.paid_by || PRIMARY_USER,
      shared_among: initialData?.shared_among ? [...initialData.shared_among] : [...defaultMembers],
      split_type: initialData?.split_type || "equal",
      custom_amounts: {},
      custom_percentages: {},
      notes: initialData?.notes || "",
    };

    HOUSE_MEMBERS.forEach((m) => {
      const detail = initialData?.split_details?.[m];
      formState.custom_amounts[m] = detail ? String(detail.amount) : "";
      formState.custom_percentages[m] = detail ? String(detail.percentage) : "";
    });

    function renderForm() {
      const isPersonal = formState.expense_type === "personal";
      if (isPersonal) {
        formState.paid_by = PRIMARY_USER;
      }

      formEl.innerHTML = `
        <div class="form-grid-2">
          <div class="field">
            <label>Expense Name *</label>
            <input name="name" type="text" class="input" placeholder="e.g. Electricity Bill" value="${escapeHtml(formState.name)}" required />
          </div>
          <div class="field">
            <label>Amount (₹) *</label>
            <input name="total_amount" type="number" min="0.01" step="0.01" class="input" placeholder="e.g. 2000" value="${escapeHtml(formState.total_amount)}" required />
          </div>
        </div>

        <div class="form-grid-2">
          <div class="field">
            <label>Date *</label>
            <input name="date" type="date" class="input" value="${escapeHtml(formState.date)}" required />
          </div>
          <div class="field">
            <label>Category *</label>
            <select name="category" class="input">
              ${categories
                .map(
                  (c) => `<option value="${escapeHtml(c)}" ${formState.category === c ? "selected" : ""}>${escapeHtml(c)}</option>`
                )
                .join("")}
            </select>
          </div>
        </div>

        <div class="form-grid-2">
          <div class="field">
            <label>Expense Type *</label>
            <div class="segmented">
              <button type="button" class="seg-btn ${formState.expense_type === "shared" ? "active" : ""}" data-type="shared">Shared Expense</button>
              <button type="button" class="seg-btn ${formState.expense_type === "personal" ? "active" : ""}" data-type="personal">Personal Expense</button>
            </div>
          </div>

          <div class="field">
            <label>Who Paid? *</label>
            <select name="paid_by" class="input" ${isPersonal ? "disabled" : ""}>
              ${HOUSE_MEMBERS.map(
                (m) => `<option value="${m}" ${formState.paid_by === m ? "selected" : ""}>${m}${m === PRIMARY_USER ? " (Me)" : ""}</option>`
              ).join("")}
            </select>
            ${isPersonal ? `<span class="exp-sub">Personal expenses are always paid by Swathi with no settlement.</span>` : ""}
          </div>
        </div>

        <div class="field ${isPersonal ? "hidden" : ""}" id="sharedAmongWrap">
          <label>Shared Among *</label>
          <div class="checkbox-pills">
            ${HOUSE_MEMBERS.map((m) => {
              const checked = formState.shared_among.includes(m);
              return `
                <label class="member-pill ${checked ? "checked" : ""}">
                  <input type="checkbox" data-member="${m}" ${checked ? "checked" : ""} style="display:none;" />
                  <span>${checked ? "✓ " : ""}${m}${m === PRIMARY_USER ? " (Me)" : ""}</span>
                </label>
              `;
            }).join("")}
          </div>
        </div>

        <div class="field ${isPersonal ? "hidden" : ""}" id="splitTypeWrap">
          <label>Split Type</label>
          <div class="segmented-3">
            <button type="button" class="seg-btn ${formState.split_type === "equal" ? "active" : ""}" data-split="equal">Equally</button>
            <button type="button" class="seg-btn ${formState.split_type === "custom_amount" ? "active" : ""}" data-split="custom_amount">Custom Amount</button>
            <button type="button" class="seg-btn ${formState.split_type === "custom_percentage" ? "active" : ""}" data-split="custom_percentage">Custom %</button>
          </div>
        </div>

        <div class="split-rows ${isPersonal || formState.split_type === "equal" ? "hidden" : ""}" id="customSplitRows"></div>

        <div class="field">
          <label>Notes (optional)</label>
          <input name="notes" type="text" class="input" placeholder="e.g. Monthly bill split" value="${escapeHtml(formState.notes)}" maxlength="300" />
        </div>

        <div class="form-error hidden" id="formErrorBox"></div>

        <div style="display:flex;justify-content:flex-end;gap:10px;">
          ${initialData ? `<button type="button" class="btn btn-outline" id="cancelModalFormBtn">Cancel</button>` : ""}
          <button type="submit" class="btn btn-primary">${initialData ? "Save Changes" : "Save Expense"}</button>
        </div>
      `;

      renderCustomSplitRows();
      bindFormEvents();
      updatePreview();
    }

    function renderCustomSplitRows() {
      const box = formEl.querySelector("#customSplitRows");
      if (!box || formState.expense_type === "personal" || formState.split_type === "equal") return;

      const members = HOUSE_MEMBERS.filter((m) => formState.shared_among.includes(m));
      const totalAmt = Number(formState.total_amount) || 0;
      const isAmt = formState.split_type === "custom_amount";

      box.innerHTML = `
        ${members
          .map((m) => {
            const val = isAmt ? formState.custom_amounts[m] : formState.custom_percentages[m];
            const derived = isAmt
              ? totalAmt > 0
                ? `${(((Number(val) || 0) / totalAmt) * 100).toFixed(1)}%`
                : "0%"
              : formatINR((totalAmt * (Number(val) || 0)) / 100);
            return `
              <div class="split-row">
                <strong>${m}${m === PRIMARY_USER ? " (Me)" : ""}</strong>
                <input type="number" min="0" step="0.01" class="input custom-split-input"
                  data-split-member="${m}" placeholder="${isAmt ? "₹ Amount" : "% Share"}" value="${escapeHtml(val)}" />
                <span class="num muted" data-derived-for="${m}">${derived}</span>
              </div>
            `;
          })
          .join("")}
        <div class="split-total-bar" id="splitTotalBar"></div>
      `;
      updateSplitTotalBar();
    }

    function updateSplitTotalBar() {
      const bar = formEl.querySelector("#splitTotalBar");
      if (!bar) return;
      const members = HOUSE_MEMBERS.filter((m) => formState.shared_among.includes(m));
      const totalAmt = Number(formState.total_amount) || 0;
      if (formState.split_type === "custom_amount") {
        const sum = members.reduce((s, m) => s + (Number(formState.custom_amounts[m]) || 0), 0);
        const diff = totalAmt - sum;
        const ok = Math.abs(diff) <= 0.02;
        bar.innerHTML = `
          <span>Entered Total: ${formatINR(sum)} / ${formatINR(totalAmt)}</span>
          <span style="color:${ok ? "var(--green)" : "var(--red)"}">
            ${ok ? "Balanced ✓" : `Remaining: ${formatINR(diff)}`}
          </span>
        `;
      } else {
        const sumPct = members.reduce((s, m) => s + (Number(formState.custom_percentages[m]) || 0), 0);
        const diff = 100 - sumPct;
        const ok = Math.abs(diff) <= 0.05;
        bar.innerHTML = `
          <span>Total Percentage: ${sumPct.toFixed(1)}% / 100%</span>
          <span style="color:${ok ? "var(--green)" : "var(--red)"}">
            ${ok ? "Balanced ✓" : `Remaining: ${diff.toFixed(1)}%`}
          </span>
        `;
      }
    }

    function computeClientPreview() {
      const amount = Number(formState.total_amount) || 0;
      if (amount <= 0) return { valid: false, reason: "Enter an amount to preview Swathi's share." };

      if (formState.expense_type === "personal") {
        return {
          valid: true,
          swathiShare: amount,
          shares: { Swathi: amount },
          settlements: [],
          summaryText: "Personal expense — 100% counted for Swathi, no settlement needed.",
        };
      }

      const members = HOUSE_MEMBERS.filter((m) => formState.shared_among.includes(m));
      if (!members.length) {
        return { valid: false, reason: "Select at least one member under Shared Among." };
      }

      const shares = {};
      if (formState.split_type === "equal") {
        const each = amount / members.length;
        members.forEach((m) => (shares[m] = Math.round(each * 100) / 100));
      } else if (formState.split_type === "custom_amount") {
        members.forEach((m) => (shares[m] = Number(formState.custom_amounts[m]) || 0));
      } else {
        members.forEach((m) => (shares[m] = Math.round(((amount * (Number(formState.custom_percentages[m]) || 0)) / 100) * 100) / 100));
      }

      const swathiShare = shares[PRIMARY_USER] || 0;
      const settlements = [];
      if (formState.paid_by === PRIMARY_USER) {
        members.forEach((m) => {
          if (m !== PRIMARY_USER && (shares[m] || 0) > 0) {
            settlements.push({ dir: "receivable", member: m, amount: shares[m] });
          }
        });
      } else if (swathiShare > 0) {
        settlements.push({ dir: "payable", member: formState.paid_by, amount: swathiShare });
      }

      return { valid: true, swathiShare, shares, settlements };
    }

    function updatePreview() {
      if (!previewEl) return;
      const prev = computeClientPreview();
      if (!prev.valid) {
        previewEl.innerHTML = `<div class="empty-state">${escapeHtml(prev.reason)}</div>`;
        return;
      }

      const totalOwedToMe = prev.settlements
        .filter((s) => s.dir === "receivable")
        .reduce((a, b) => a + b.amount, 0);
      const totalIOwe = prev.settlements
        .filter((s) => s.dir === "payable")
        .reduce((a, b) => a + b.amount, 0);

      let settleHtml = "";
      if (formState.expense_type === "personal") {
        settleHtml = `<div class="preview-row"><span>Settlement Impact</span><span class="pill-badge pill-purple">None (Personal)</span></div>`;
      } else if (prev.settlements.length === 0) {
        settleHtml = `<div class="preview-row"><span>Settlement Impact</span><span class="pill-badge pill-neutral">No balance change for Swathi</span></div>`;
      } else {
        settleHtml = prev.settlements
          .map(
            (s) => `
            <div class="preview-row">
              <span>${s.dir === "payable" ? `You owe <strong>${s.member}</strong>` : `<strong>${s.member}</strong> owes you`}</span>
              <strong style="color:${s.dir === "payable" ? "var(--red)" : "var(--green)"}">${formatINR(s.amount)}</strong>
            </div>
          `
          )
          .join("");
      }

      previewEl.innerHTML = `
        <div class="preview-highlight">
          <div class="kpi-label">My Share (Counts Toward My Spending)</div>
          <div class="big">${formatINR(prev.swathiShare)}</div>
          ${
            formState.expense_type === "shared"
              ? `<div class="kpi-hint">Out of ${formatINR(Number(formState.total_amount) || 0)} total bill</div>`
              : `<div class="kpi-hint">100% personal expense</div>`
          }
        </div>
        ${
          totalOwedToMe > 0
            ? `<div class="preview-row"><span>Total Others Owe Me</span><strong style="color:var(--green)">+${formatINR(totalOwedToMe)}</strong></div>`
            : ""
        }
        ${
          totalIOwe > 0
            ? `<div class="preview-row"><span>Total I Need to Pay</span><strong style="color:var(--red)">-${formatINR(totalIOwe)}</strong></div>`
            : ""
        }
        <div class="preview-list">${settleHtml}</div>
      `;
    }

    function bindFormEvents() {
      formEl.querySelector('[name="name"]').addEventListener("input", (e) => {
        formState.name = e.target.value;
      });
      formEl.querySelector('[name="total_amount"]').addEventListener("input", (e) => {
        formState.total_amount = e.target.value;
        updateSplitTotalBar();
        updatePreview();
      });
      formEl.querySelector('[name="date"]').addEventListener("input", (e) => {
        formState.date = e.target.value;
      });
      formEl.querySelector('[name="category"]').addEventListener("change", (e) => {
        formState.category = e.target.value;
      });
      formEl.querySelector('[name="paid_by"]').addEventListener("change", (e) => {
        formState.paid_by = e.target.value;
        updatePreview();
      });
      formEl.querySelector('[name="notes"]').addEventListener("input", (e) => {
        formState.notes = e.target.value;
      });

      formEl.querySelectorAll("[data-type]").forEach((btn) => {
        btn.addEventListener("click", () => {
          formState.expense_type = btn.getAttribute("data-type");
          if (formState.expense_type === "personal") {
            formState.category = categories.includes("Personal") ? "Personal" : formState.category;
          }
          renderForm();
        });
      });

      formEl.querySelectorAll("[data-split]").forEach((btn) => {
        btn.addEventListener("click", () => {
          formState.split_type = btn.getAttribute("data-split");
          const members = HOUSE_MEMBERS.filter((m) => formState.shared_among.includes(m));
          const amt = Number(formState.total_amount) || 0;
          if (formState.split_type === "custom_amount" && members.length && amt > 0) {
            const empty = members.every((m) => !formState.custom_amounts[m]);
            if (empty) {
              const each = (amt / members.length).toFixed(2);
              members.forEach((m) => (formState.custom_amounts[m] = each));
            }
          }
          if (formState.split_type === "custom_percentage" && members.length) {
            const empty = members.every((m) => !formState.custom_percentages[m]);
            if (empty) {
              const eachPct = (100 / members.length).toFixed(2);
              members.forEach((m) => (formState.custom_percentages[m] = eachPct));
            }
          }
          renderForm();
        });
      });

      formEl.querySelectorAll("[data-member]").forEach((cb) => {
        cb.addEventListener("change", () => {
          const m = cb.getAttribute("data-member");
          if (cb.checked && !formState.shared_among.includes(m)) {
            formState.shared_among.push(m);
          } else if (!cb.checked) {
            formState.shared_among = formState.shared_among.filter((x) => x !== m);
          }
          renderForm();
        });
      });

      formEl.querySelectorAll(".custom-split-input").forEach((inp) => {
        inp.addEventListener("input", () => {
          const m = inp.getAttribute("data-split-member");
          if (formState.split_type === "custom_amount") {
            formState.custom_amounts[m] = inp.value;
            const totalAmt = Number(formState.total_amount) || 0;
            const dEl = formEl.querySelector(`[data-derived-for="${m}"]`);
            if (dEl) dEl.textContent = totalAmt > 0 ? `${(((Number(inp.value) || 0) / totalAmt) * 100).toFixed(1)}%` : "0%";
          } else {
            formState.custom_percentages[m] = inp.value;
            const totalAmt = Number(formState.total_amount) || 0;
            const dEl = formEl.querySelector(`[data-derived-for="${m}"]`);
            if (dEl) dEl.textContent = formatINR((totalAmt * (Number(inp.value) || 0)) / 100);
          }
          updateSplitTotalBar();
          updatePreview();
        });
      });

      const cancelBtn = formEl.querySelector("#cancelModalFormBtn");
      if (cancelBtn) {
        cancelBtn.addEventListener("click", () => $("editModal").classList.add("hidden"));
      }

      formEl.onsubmit = async (e) => {
        e.preventDefault();
        const errBox = formEl.querySelector("#formErrorBox");
        errBox.classList.add("hidden");

        const totalAmount = Number(formState.total_amount);
        if (!formState.name.trim()) {
          errBox.textContent = "Please enter an expense name.";
          errBox.classList.remove("hidden");
          return;
        }
        if (!(totalAmount > 0)) {
          errBox.textContent = "Amount must be greater than ₹0.";
          errBox.classList.remove("hidden");
          return;
        }

        const customValues = {};
        if (formState.expense_type === "shared") {
          const members = HOUSE_MEMBERS.filter((m) => formState.shared_among.includes(m));
          if (!members.length) {
            errBox.textContent = "Please select at least one member in Shared Among.";
            errBox.classList.remove("hidden");
            return;
          }
          if (formState.split_type === "custom_amount") {
            members.forEach((m) => (customValues[m] = Number(formState.custom_amounts[m]) || 0));
          } else if (formState.split_type === "custom_percentage") {
            members.forEach((m) => (customValues[m] = Number(formState.custom_percentages[m]) || 0));
          }
        }

        const payload = {
          name: formState.name.trim(),
          total_amount: totalAmount,
          date: formState.date,
          category: formState.category,
          paid_by: formState.expense_type === "personal" ? PRIMARY_USER : formState.paid_by,
          expense_type: formState.expense_type,
          shared_among: formState.expense_type === "personal" ? [PRIMARY_USER] : formState.shared_among,
          split_type: formState.expense_type === "personal" ? "equal" : formState.split_type,
          custom_values: customValues,
          notes: formState.notes.trim(),
        };

        try {
          await onSubmit(payload);
        } catch (err) {
          errBox.textContent = err.message;
          errBox.classList.remove("hidden");
        }
      };
    }

    renderForm();
    return {
      setPreset: (name, cat) => {
        formState.name = name;
        if (categories.includes(cat)) formState.category = cat;
        renderForm();
      },
    };
  }

  let addFormController = null;
  function initAddForm() {
    addFormController = buildExpenseForm($("addExpenseForm"), $("addPreviewBody"), null, async (payload) => {
      await api("/api/expenses", { method: "POST", body: JSON.stringify(payload) });
      toast("Expense saved & Swathi's share updated!");
      await refreshBadge();
      state.dashFilter.year = payload.date.slice(0, 4);
      state.dashFilter.month = payload.date.slice(5, 7);
      switchView("dashboard");
    });
  }

  // =========================================================================
  // EXPENSE HISTORY
  // =========================================================================
  function getHistoryQueryParams() {
    const p = new URLSearchParams();
    if (state.histFilter.year) p.set("year", state.histFilter.year);
    if (state.histFilter.month) p.set("month", state.histFilter.month);
    if (state.histFilter.category !== "all") p.set("category", state.histFilter.category);
    if (state.histFilter.paid_by !== "all") p.set("paid_by", state.histFilter.paid_by);
    if (state.histFilter.expense_type !== "all") p.set("expense_type", state.histFilter.expense_type);
    if (state.histFilter.search.trim()) p.set("search", state.histFilter.search.trim());
    return p.toString();
  }

  async function loadHistory() {
    if (!state.periods) {
      const dash = await api("/api/dashboard");
      state.periods = dash.periods;
    }
    if (!state.histFilter.year) state.histFilter.year = "all";
    if (!state.histFilter.month) state.histFilter.month = "all";

    populateYearSelect($("histYear"), state.periods.years, state.histFilter.year, true);
    populateMonthSelect($("histMonth"), state.histFilter.month);
    populateCategorySelect($("histCategory"), true, state.histFilter.category);

    const data = await api(`/api/expenses?${getHistoryQueryParams()}`);
    state.expensesCache = data.items;

    const totalShare = data.items.reduce((s, e) => s + e.swathi_share, 0);
    $("histSummaryText").textContent = `Showing ${data.items.length} expenses • Total My Share: ${formatINR(totalShare)}`;

    const tbody = $("historyTableBody");
    if (!data.items.length) {
      tbody.innerHTML = `<tr><td colspan="8"><div class="empty-state">No expenses match your filters.</div></td></tr>`;
      return;
    }

    tbody.innerHTML = data.items
      .map(
        (e) => `
        <tr>
          <td>${e.date}</td>
          <td>
            <strong>${escapeHtml(e.name)}</strong>
            <div class="exp-sub">${
              e.expense_type === "personal"
                ? "Personal Expense"
                : `${e.shared_among.join(", ")} • ${e.split_type.replace("_", " ")}`
            }</div>
          </td>
          <td><span class="pill-badge pill-neutral">${escapeHtml(e.category)}</span></td>
          <td class="num">${formatINR(e.total_amount)}</td>
          <td>${escapeHtml(e.paid_by)}</td>
          <td class="num"><strong>${formatINR(e.swathi_share)}</strong></td>
          <td>${statusBadge(e.my_payment_status)}</td>
          <td class="actions-col">
            <button class="btn btn-sm btn-soft" data-edit-exp="${e.id}">Edit</button>
            <button class="btn btn-sm btn-red" data-del-exp="${e.id}">Delete</button>
          </td>
        </tr>
      `
      )
      .join("");

    tbody.querySelectorAll("[data-edit-exp]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.getAttribute("data-edit-exp"));
        const exp = state.expensesCache.find((x) => x.id === id);
        if (!exp) return;
        $("editModal").classList.remove("hidden");
        buildExpenseForm($("editExpenseForm"), $("editPreviewBody"), exp, async (payload) => {
          await api(`/api/expenses/${id}`, { method: "PUT", body: JSON.stringify(payload) });
          $("editModal").classList.add("hidden");
          toast("Expense updated & balances recalculated!");
          await Promise.all([loadHistory(), refreshBadge()]);
        });
      });
    });

    tbody.querySelectorAll("[data-del-exp]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.getAttribute("data-del-exp"));
        const exp = state.expensesCache.find((x) => x.id === id);
        const ok = await confirmDialog(
          "Delete Expense",
          `Delete "${exp?.name || "this expense"}"? Any linked settlements for Swathi will also be removed.`
        );
        if (!ok) return;
        await api(`/api/expenses/${id}`, { method: "DELETE" });
        toast("Expense deleted");
        await Promise.all([loadHistory(), refreshBadge()]);
      });
    });
  }

  // =========================================================================
  // MY SETTLEMENTS
  // =========================================================================
  async function loadSettlements() {
    if (!state.periods) {
      const dash = await api("/api/dashboard");
      state.periods = dash.periods;
    }

    populateYearSelect($("settleYear"), state.periods.years, state.settleFilter.year, true);
    populateMonthSelect($("settleMonth"), state.settleFilter.month);
    $("settleDirection").value = state.settleFilter.direction;
    $("settleStatus").value = state.settleFilter.status;
    $("settleMember").value = state.settleFilter.member;

    const p = new URLSearchParams();
    if (state.settleFilter.year !== "all") p.set("year", state.settleFilter.year);
    if (state.settleFilter.month !== "all") p.set("month", state.settleFilter.month);
    if (state.settleFilter.direction !== "all") p.set("direction", state.settleFilter.direction);
    if (state.settleFilter.status !== "all") p.set("status", state.settleFilter.status);
    if (state.settleFilter.member !== "all") p.set("member", state.settleFilter.member);

    const data = await api(`/api/settlements?${p.toString()}`);
    const s = data.summary;

    $("settleToPay").textContent = formatINR(s.pending_to_pay);
    $("settlePaidTotal").textContent = `Already paid: ${formatINR(s.total_paid)}`;
    $("settleReceivable").textContent = formatINR(s.pending_receivable);
    $("settleReceivedTotal").textContent = `Already received: ${formatINR(s.total_received)}`;
    $("settleNet").textContent = `${s.net_balance >= 0 ? "+" : "-"}${formatINR(Math.abs(s.net_balance))}`;

    // Member balances (strictly Swathi vs each friend)
    $("memberBalanceGrid").innerHTML = data.member_balances
      .map((mb) => {
        const netPos = mb.net >= 0;
        return `
          <div class="member-bal-card">
            <div class="member-bal-head">
              <strong>Swathi ↔ ${escapeHtml(mb.member)}</strong>
              <span class="pill-badge ${mb.net === 0 ? "pill-neutral" : netPos ? "pill-green" : "pill-red"}">
                ${mb.net === 0 ? "Settled" : netPos ? `Owes me ${formatINR(mb.net)}` : `I owe ${formatINR(Math.abs(mb.net))}`}
              </span>
            </div>
            <div class="member-bal-rows">
              <div><span class="muted">Pending I Need to Pay:</span><strong style="color:var(--red)">${formatINR(mb.i_owe)}</strong></div>
              <div><span class="muted">Pending Owes Me:</span><strong style="color:var(--green)">${formatINR(mb.owes_me)}</strong></div>
            </div>
          </div>
        `;
      })
      .join("");

    const tbody = $("settlementsTableBody");
    if (!data.items.length) {
      tbody.innerHTML = `<tr><td colspan="8"><div class="empty-state">No settlement records match these filters.</div></td></tr>`;
      return;
    }

    tbody.innerHTML = data.items
      .map((item) => {
        const isPay = item.direction === "payable";
        const isPending = item.status === "pending";
        const dirBadge = isPay
          ? `<span class="pill-badge pill-red">I Need to Pay</span>`
          : `<span class="pill-badge pill-green">Owes Me</span>`;

        const stBadge =
          item.status === "pending"
            ? `<span class="pill-badge pill-amber">Pending</span>`
            : item.status === "paid"
            ? `<span class="pill-badge pill-green">Paid</span>`
            : `<span class="pill-badge pill-green">Received</span>`;

        const actionBtn = isPending
          ? `<button class="btn btn-sm ${isPay ? "btn-red" : "btn-green"}" data-settle-id="${item.id}" data-new-status="${isPay ? "paid" : "received"}">
              ${isPay ? "Mark as Paid" : "Mark as Received"}
            </button>`
          : `<button class="btn btn-sm btn-outline" data-settle-id="${item.id}" data-new-status="pending">
              Mark Pending
            </button>`;

        return `
          <tr>
            <td>${item.expense_date}</td>
            <td>
              <strong>${escapeHtml(item.expense_name)}</strong>
              <div class="exp-sub">${escapeHtml(item.expense_category)} • Bill ${formatINR(item.expense_total)}</div>
            </td>
            <td>${dirBadge}</td>
            <td><strong>${escapeHtml(item.other_member)}</strong></td>
            <td class="num"><strong style="color:${isPay ? "var(--red)" : "var(--green)"}">${formatINR(item.amount)}</strong></td>
            <td>${stBadge}</td>
            <td>
              ${
                isPending
                  ? `<input type="date" class="input" style="padding:5px 8px;width:136px;" data-pay-date="${item.id}" value="${todayISO()}" />`
                  : `<span>${item.payment_date || "—"}</span>`
              }
            </td>
            <td class="actions-col">${actionBtn}</td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll("[data-settle-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-settle-id");
        const status = btn.getAttribute("data-new-status");
        const dateInput = tbody.querySelector(`[data-pay-date="${id}"]`);
        const payment_date = status === "pending" ? null : dateInput?.value || todayISO();

        await api(`/api/settlements/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ status, payment_date }),
        });
        toast(
          status === "paid"
            ? "Marked as Paid! Pending balance updated."
            : status === "received"
            ? "Marked as Received! Pending balance updated."
            : "Reverted to Pending."
        );
        await Promise.all([loadSettlements(), refreshBadge()]);
      });
    });
  }

  // =========================================================================
  // MONTHLY ANALYTICS
  // =========================================================================
  async function loadAnalytics() {
    const p = new URLSearchParams();
    if (state.anaFilter.year) p.set("year", state.anaFilter.year);
    if (state.anaFilter.month) p.set("month", state.anaFilter.month);

    const data = await api(`/api/analytics?${p.toString()}`);
    state.periods = data.periods;
    if (!state.anaFilter.year) state.anaFilter.year = data.filter.year;
    if (!state.anaFilter.month) state.anaFilter.month = data.filter.month;

    populateYearSelect($("anaYear"), data.periods.years, state.anaFilter.year, true);
    populateMonthSelect($("anaMonth"), state.anaFilter.month);

    $("anaTotalSpending").textContent = formatINR(data.total_spending);

    const prev = data.previous_period;
    if (prev && prev.label && prev.change_amount !== null) {
      const sign = prev.change_amount >= 0 ? "+" : "-";
      const pctText = prev.change_pct !== null ? ` (${prev.change_pct >= 0 ? "+" : ""}${prev.change_pct}%)` : "";
      $("anaMomDiff").textContent = `${sign}${formatINR(Math.abs(prev.change_amount))}`;
      $("anaMomHint").textContent = `vs ${prev.label} (${formatINR(prev.total)})${pctText}`;
    } else {
      $("anaMomDiff").textContent = "—";
      $("anaMomHint").textContent = "Select a specific month to compare";
    }

    if (data.highest_category) {
      $("anaHighestCat").textContent = data.highest_category.category;
      $("anaHighestAmt").textContent = `${formatINR(data.highest_category.amount)} (${data.highest_category.percentage}%)`;
    } else {
      $("anaHighestCat").textContent = "—";
      $("anaHighestAmt").textContent = "No expenses";
    }

    if (data.lowest_category) {
      $("anaLowestCat").textContent = data.lowest_category.category;
      $("anaLowestAmt").textContent = `${formatINR(data.lowest_category.amount)} (${data.lowest_category.percentage}%)`;
    } else {
      $("anaLowestCat").textContent = "—";
      $("anaLowestAmt").textContent = "No expenses";
    }

    renderPieChart($("anaPieChart"), data.category_breakdown, { size: 235 });
    renderBarChart($("anaBarChart"), data.monthly_series);
    renderLineChart($("anaLineChart"), data.monthly_series);

    const tbody = $("anaCategoryTableBody");
    const tfoot = $("anaCategoryTableFoot");
    if (!data.category_breakdown.length) {
      tbody.innerHTML = `<tr><td colspan="6"><div class="empty-state">No spending records for this period.</div></td></tr>`;
      tfoot.innerHTML = "";
    } else {
      let totItems = 0;
      let totShared = 0;
      let totPersonal = 0;
      tbody.innerHTML = data.category_breakdown
        .map((c, idx) => {
          totItems += c.count;
          totShared += c.shared_amount;
          totPersonal += c.personal_amount;
          return `
            <tr>
              <td>
                <span style="display:inline-flex;align-items:center;gap:8px;">
                  <span class="legend-dot" style="background:${PALETTE[idx % PALETTE.length]}"></span>
                  <strong>${escapeHtml(c.category)}</strong>
                </span>
              </td>
              <td class="num">${c.count}</td>
              <td class="num">${formatINR(c.shared_amount)}</td>
              <td class="num">${formatINR(c.personal_amount)}</td>
              <td class="num"><strong>${formatINR(c.amount)}</strong></td>
              <td class="num">${c.percentage}%</td>
            </tr>
          `;
        })
        .join("");

      tfoot.innerHTML = `
        <tr>
          <td>Total My Spending</td>
          <td class="num">${totItems}</td>
          <td class="num">${formatINR(totShared)}</td>
          <td class="num">${formatINR(totPersonal)}</td>
          <td class="num">${formatINR(data.total_spending)}</td>
          <td class="num">100%</td>
        </tr>
      `;
    }
  }

  // =========================================================================
  // SETTINGS
  // =========================================================================
  async function loadSettings() {
    state.settings = await api("/api/settings");
  }

  async function renderSettingsView() {
    await loadSettings();
    $("settingBudget").value = state.settings.monthly_budget;

    const defaults = state.settings.default_shared_among || [];
    $("settingDefaultMembers").innerHTML = HOUSE_MEMBERS.map((m) => {
      const checked = defaults.includes(m);
      return `
        <label class="member-pill ${checked ? "checked" : ""}">
          <input type="checkbox" data-default-member="${m}" ${checked ? "checked" : ""} style="display:none;" />
          <span>${checked ? "✓ " : ""}${m}</span>
        </label>
      `;
    }).join("");

    $("settingDefaultMembers").querySelectorAll("[data-default-member]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const pill = cb.closest(".member-pill");
        const m = cb.getAttribute("data-default-member");
        pill.classList.toggle("checked", cb.checked);
        pill.querySelector("span").textContent = `${cb.checked ? "✓ " : ""}${m}`;
      });
    });

    $("categoriesList").innerHTML = state.settings.categories
      .map(
        (c) => `
        <span class="cat-tag">
          <span>${escapeHtml(c.name)}</span>
          ${!c.is_default ? `<button class="cat-del" data-del-cat="${c.id}" title="Remove category">✕</button>` : ""}
        </span>
      `
      )
      .join("");

    $("categoriesList").querySelectorAll("[data-del-cat]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-del-cat");
        await api(`/api/categories/${id}`, { method: "DELETE" });
        toast("Category removed");
        renderSettingsView();
      });
    });
  }

  // =========================================================================
  // EVENT WIRING & BOOTSTRAP
  // =========================================================================
  function wireEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.getAttribute("data-goto")));
    });

    $("quickAddBtn").addEventListener("click", () => switchView("add-expense"));
    $("cardPendingPay").addEventListener("click", () => {
      state.settleFilter.direction = "payable";
      state.settleFilter.status = "pending";
      switchView("settlements");
    });
    $("cardOthersOwe").addEventListener("click", () => {
      state.settleFilter.direction = "receivable";
      state.settleFilter.status = "pending";
      switchView("settlements");
    });

    $("openSidebarBtn").addEventListener("click", openSidebar);
    $("closeSidebarBtn").addEventListener("click", closeSidebar);
    $("sidebarBackdrop").addEventListener("click", closeSidebar);
    $("closeEditModal").addEventListener("click", () => $("editModal").classList.add("hidden"));

    // Quick preset chips on Add Expense
    document.querySelectorAll(".preset-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        if (addFormController) {
          addFormController.setPreset(chip.dataset.preset, chip.dataset.cat);
        }
      });
    });

    // Dashboard filters
    $("dashYear").addEventListener("change", (e) => {
      state.dashFilter.year = e.target.value;
      loadDashboard();
    });
    $("dashMonth").addEventListener("change", (e) => {
      state.dashFilter.month = e.target.value;
      loadDashboard();
    });

    // History filters
    $("histYear").addEventListener("change", (e) => {
      state.histFilter.year = e.target.value;
      loadHistory();
    });
    $("histMonth").addEventListener("change", (e) => {
      state.histFilter.month = e.target.value;
      loadHistory();
    });
    $("histCategory").addEventListener("change", (e) => {
      state.histFilter.category = e.target.value;
      loadHistory();
    });
    $("histPaidBy").addEventListener("change", (e) => {
      state.histFilter.paid_by = e.target.value;
      loadHistory();
    });
    $("histType").addEventListener("change", (e) => {
      state.histFilter.expense_type = e.target.value;
      loadHistory();
    });
    let searchTimer = null;
    $("histSearch").addEventListener("input", (e) => {
      state.histFilter.search = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadHistory, 220);
    });

    $("exportCsvBtn").addEventListener("click", () => {
      triggerExport("csv", getHistoryQueryParams());
    });
    $("exportXlsxBtn").addEventListener("click", () => {
      triggerExport("xlsx", getHistoryQueryParams());
    });

    // Settlements filters
    $("settleYear").addEventListener("change", (e) => {
      state.settleFilter.year = e.target.value;
      loadSettlements();
    });
    $("settleMonth").addEventListener("change", (e) => {
      state.settleFilter.month = e.target.value;
      loadSettlements();
    });
    $("settleDirection").addEventListener("change", (e) => {
      state.settleFilter.direction = e.target.value;
      loadSettlements();
    });
    $("settleStatus").addEventListener("change", (e) => {
      state.settleFilter.status = e.target.value;
      loadSettlements();
    });
    $("settleMember").addEventListener("change", (e) => {
      state.settleFilter.member = e.target.value;
      loadSettlements();
    });

    // Analytics filters
    $("anaYear").addEventListener("change", (e) => {
      state.anaFilter.year = e.target.value;
      loadAnalytics();
    });
    $("anaMonth").addEventListener("change", (e) => {
      state.anaFilter.month = e.target.value;
      loadAnalytics();
    });

    // Settings
    $("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const budget = Number($("settingBudget").value);
      const selected = Array.from(
        $("settingDefaultMembers").querySelectorAll("[data-default-member]:checked")
      ).map((el) => el.getAttribute("data-default-member"));
      if (!selected.length) {
        toast("Select at least one default member", "error");
        return;
      }
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ monthly_budget: budget, default_shared_among: selected }),
      });
      await loadSettings();
      toast("Preferences saved");
    });

    $("addCategoryForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = $("newCategoryInput").value.trim();
      if (!name) return;
      try {
        await api("/api/categories", { method: "POST", body: JSON.stringify({ name }) });
        $("newCategoryInput").value = "";
        toast(`Category "${name}" added`);
        renderSettingsView();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("settingsExportCsv").addEventListener("click", () => {
      triggerExport("csv");
    });
    $("settingsExportXlsx").addEventListener("click", () => {
      triggerExport("xlsx");
    });

    $("resetSampleBtn").addEventListener("click", async () => {
      const ok = await confirmDialog(
        "Restore Sample Data",
        "This will replace current expenses and settlements with realistic sample data for Swathi, Vaishali, Kaviya, and Elakiya."
      );
      if (!ok) return;
      await api("/api/data/reset-sample", { method: "POST" });
      state.dashFilter = { year: "", month: "" };
      state.anaFilter = { year: "", month: "" };
      toast("Sample data restored");
      await Promise.all([loadSettings(), refreshBadge(), loadDashboard()]);
    });

    $("clearDataBtn").addEventListener("click", async () => {
      const ok = await confirmDialog(
        "Clear All Data",
        "This will permanently delete all recorded expenses and settlements. Are you sure?"
      );
      if (!ok) return;
      await api("/api/data/clear", { method: "POST" });
      toast("All expenses and settlements cleared");
      await Promise.all([refreshBadge(), loadDashboard()]);
    });
  }

  async function init() {
    wireEvents();
    await detectBackendMode();
    await loadSettings();
    await Promise.all([loadDashboard(), refreshBadge()]);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
