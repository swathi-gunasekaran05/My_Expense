(() => {
  const STORAGE_KEY = "swathi_my_expense_tracker_v1";
  const PRIMARY_USER = "Swathi";
  const HOUSE_MEMBERS = ["Swathi", "Vaishali", "Kaviya", "Elakiya"];
  const DEFAULT_CATEGORIES = [
    "Rent",
    "Groceries",
    "Electricity",
    "Water",
    "Gas",
    "Internet",
    "Food",
    "Cleaning",
    "Personal",
    "Other",
  ];
  const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function toPaise(v) {
    return Math.round(Number(v) * 100);
  }
  function fromPaise(p) {
    return Math.round(p) / 100;
  }
  function todayISO() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function computeBreakdown({ total_amount, paid_by, expense_type, shared_among, split_type, custom_values }) {
    const totalPaise = toPaise(total_amount);
    if (totalPaise <= 0) throw new Error("Amount must be greater than ₹0.");
    if (!HOUSE_MEMBERS.includes(paid_by)) throw new Error("Invalid payer.");

    if (expense_type === "personal") {
      const amt = fromPaise(totalPaise);
      return {
        paid_by: PRIMARY_USER,
        expense_type: "personal",
        split_type: "equal",
        shared_among: [PRIMARY_USER],
        split_details: { [PRIMARY_USER]: { amount: amt, percentage: 100 } },
        swathi_share: amt,
        settlements: [],
      };
    }

    const members = HOUSE_MEMBERS.filter((m) => (shared_among || []).includes(m));
    if (!members.length) throw new Error("Select at least one member in Shared Among.");

    const memberPaise = {};
    const memberPct = {};

    if (split_type === "equal") {
      const base = Math.floor(totalPaise / members.length);
      const rem = totalPaise % members.length;
      members.forEach((m, idx) => {
        const p = base + (idx < rem ? 1 : 0);
        memberPaise[m] = p;
        memberPct[m] = Math.round((p / totalPaise) * 10000) / 100;
      });
    } else if (split_type === "custom_amount") {
      let sum = 0;
      members.forEach((m) => {
        const val = Number((custom_values || {})[m] || 0);
        if (val < 0) throw new Error(`Amount for ${m} cannot be negative.`);
        memberPaise[m] = toPaise(val);
        sum += memberPaise[m];
      });
      const diff = totalPaise - sum;
      if (Math.abs(diff) > 2) {
        throw new Error(`Custom amounts must sum to ₹${fromPaise(totalPaise).toFixed(2)}.`);
      }
      if (diff !== 0) {
        const top = members.reduce((a, b) => (memberPaise[a] >= memberPaise[b] ? a : b));
        memberPaise[top] += diff;
      }
      members.forEach((m) => {
        memberPct[m] = Math.round((memberPaise[m] / totalPaise) * 10000) / 100;
      });
    } else if (split_type === "custom_percentage") {
      let sumPct = 0;
      const pcts = {};
      members.forEach((m) => {
        const pct = Number((custom_values || {})[m] || 0);
        if (pct < 0 || pct > 100) throw new Error(`Percentage for ${m} must be 0–100%.`);
        pcts[m] = pct;
        sumPct += pct;
      });
      if (Math.abs(sumPct - 100) > 0.05) {
        throw new Error(`Percentages must sum to 100% (currently ${sumPct.toFixed(2)}%).`);
      }
      let alloc = 0;
      const rems = members.map((m) => {
        const raw = (totalPaise * pcts[m]) / sumPct;
        const fl = Math.floor(raw);
        alloc += fl;
        return { m, fl, rem: raw - fl };
      });
      const left = totalPaise - alloc;
      const ranked = [...rems].sort((a, b) => b.rem - a.rem);
      const bonus = {};
      ranked.forEach((r, idx) => (bonus[r.m] = idx < left ? 1 : 0));
      rems.forEach((r) => {
        memberPaise[r.m] = r.fl + bonus[r.m];
        memberPct[r.m] = Math.round(pcts[r.m] * 100) / 100;
      });
    }

    const split_details = {};
    members.forEach((m) => {
      split_details[m] = { amount: fromPaise(memberPaise[m]), percentage: memberPct[m] };
    });

    const swathi_share = fromPaise(memberPaise[PRIMARY_USER] || 0);
    const settlements = [];
    if (paid_by === PRIMARY_USER) {
      members.forEach((m) => {
        if (m !== PRIMARY_USER && memberPaise[m] > 0) {
          settlements.push({ direction: "receivable", other_member: m, amount: fromPaise(memberPaise[m]) });
        }
      });
    } else if ((memberPaise[PRIMARY_USER] || 0) > 0) {
      settlements.push({ direction: "payable", other_member: paid_by, amount: swathi_share });
    }

    return { paid_by, expense_type: "shared", split_type, shared_among: members, split_details, swathi_share, settlements };
  }

  function buildSeedState() {
    const db = {
      nextExpenseId: 1,
      nextSettlementId: 1,
      nextCategoryId: 1,
      monthly_budget: 12000,
      default_shared_among: [...HOUSE_MEMBERS],
      categories: DEFAULT_CATEGORIES.map((name, i) => ({ id: i + 1, name, is_default: true })),
      expenses: [],
      settlements: [],
    };
    db.nextCategoryId = db.categories.length + 1;

    const allFour = [...HOUSE_MEMBERS];
    const items = [
      { name: "House Rent - August", total_amount: 16000, date: "2026-08-03", category: "Rent", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-08-05" } },
      { name: "Supermarket Groceries", total_amount: 3200, date: "2026-08-10", category: "Groceries", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-08-12", Kaviya: "2026-08-12", Elakiya: "2026-08-13" } },
      { name: "TNEB Electricity Bill", total_amount: 1800, date: "2026-08-16", category: "Electricity", paid_by: "Kaviya", expense_type: "shared", shared_among: allFour, settled: { Kaviya: "2026-08-18" } },
      { name: "ACT Fibernet Wi-Fi", total_amount: 1000, date: "2026-08-20", category: "Internet", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-08-22", Kaviya: "2026-08-22", Elakiya: "2026-08-23" } },
      { name: "Skincare & Pharmacy", total_amount: 650, date: "2026-08-24", category: "Personal", paid_by: "Swathi", expense_type: "personal", shared_among: ["Swathi"] },

      { name: "House Rent - September", total_amount: 16000, date: "2026-09-03", category: "Rent", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-09-04" } },
      { name: "Monthly Pantry & Produce", total_amount: 3600, date: "2026-09-09", category: "Groceries", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-09-11", Kaviya: "2026-09-12", Elakiya: "2026-09-12" } },
      { name: "Indane Cooking Gas Cylinder", total_amount: 920, date: "2026-09-14", category: "Gas", paid_by: "Elakiya", expense_type: "shared", shared_among: allFour, settled: { Elakiya: "2026-09-15" } },
      { name: "Weekend Biryani & Dinner", total_amount: 1400, date: "2026-09-19", category: "Food", paid_by: "Kaviya", expense_type: "shared", shared_among: allFour, settled: { Kaviya: "2026-09-20" } },
      { name: "Metro Card Recharge & Books", total_amount: 950, date: "2026-09-25", category: "Personal", paid_by: "Swathi", expense_type: "personal", shared_among: ["Swathi"] },

      { name: "House Rent - October", total_amount: 16000, date: "2026-10-03", category: "Rent", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-10-05" } },
      { name: "Electricity Bill - October", total_amount: 2200, date: "2026-10-11", category: "Electricity", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-10-14" } },
      { name: "Groceries & Fresh Fruits", total_amount: 2800, date: "2026-10-14", category: "Groceries", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-10-16", Kaviya: "2026-10-17" } },
      { name: "Drinking Water Cans & Cleaning", total_amount: 1100, date: "2026-10-20", category: "Cleaning", paid_by: "Elakiya", expense_type: "shared", shared_among: allFour, settled: { Elakiya: "2026-10-22" } },
      { name: "ACT Fibernet Wi-Fi", total_amount: 1000, date: "2026-10-22", category: "Internet", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-10-23", Kaviya: "2026-10-24", Elakiya: "2026-10-24" } },
      { name: "Diwali Outfit Accessories", total_amount: 1250, date: "2026-10-28", category: "Personal", paid_by: "Swathi", expense_type: "personal", shared_among: ["Swathi"] },

      { name: "House Rent - November", total_amount: 16000, date: "2026-11-03", category: "Rent", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-11-04" } },
      { name: "Monthly Groceries & Staples", total_amount: 2400, date: "2026-11-07", category: "Groceries", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Vaishali: "2026-11-09" } },
      { name: "Electricity Bill - November", total_amount: 2000, date: "2026-11-12", category: "Electricity", paid_by: "Vaishali", expense_type: "shared", shared_among: allFour },
      { name: "Maid & House Cleaning Supplies", total_amount: 1200, date: "2026-11-14", category: "Cleaning", paid_by: "Kaviya", expense_type: "shared", shared_among: allFour },
      { name: "ACT Fibernet Wi-Fi", total_amount: 1000, date: "2026-11-18", category: "Internet", paid_by: "Swathi", expense_type: "shared", shared_among: allFour, settled: { Kaviya: "2026-11-19" } },
      { name: "Drinking Water & Kitchen Gas", total_amount: 1000, date: "2026-11-20", category: "Water", paid_by: "Elakiya", expense_type: "shared", shared_among: allFour, split_type: "custom_percentage", custom_values: { Swathi: 25, Vaishali: 25, Kaviya: 25, Elakiya: 25 } },
      { name: "Team Lunch & Coffee", total_amount: 1500, date: "2026-11-22", category: "Food", paid_by: "Swathi", expense_type: "shared", shared_among: ["Swathi", "Vaishali", "Kaviya"], split_type: "custom_amount", custom_values: { Swathi: 600, Vaishali: 450, Kaviya: 450 } },
      { name: "Personal Headphones & Coffee Mug", total_amount: 800, date: "2026-11-24", category: "Personal", paid_by: "Swathi", expense_type: "personal", shared_among: ["Swathi"] },
    ];

    items.forEach((item) => {
      const comp = computeBreakdown({
        total_amount: item.total_amount,
        paid_by: item.paid_by,
        expense_type: item.expense_type,
        shared_among: item.shared_among,
        split_type: item.split_type || "equal",
        custom_values: item.custom_values || {},
      });
      const expId = db.nextExpenseId++;
      db.expenses.push({
        id: expId,
        name: item.name,
        total_amount: item.total_amount,
        date: item.date,
        category: item.category,
        paid_by: comp.paid_by,
        expense_type: comp.expense_type,
        split_type: comp.split_type,
        shared_among: comp.shared_among,
        split_details: comp.split_details,
        swathi_share: comp.swathi_share,
        notes: "",
      });
      const settledMap = item.settled || {};
      comp.settlements.forEach((s) => {
        const pd = settledMap[s.other_member] || null;
        db.settlements.push({
          id: db.nextSettlementId++,
          expense_id: expId,
          direction: s.direction,
          other_member: s.other_member,
          amount: s.amount,
          status: pd ? (s.direction === "payable" ? "paid" : "received") : "pending",
          payment_date: pd,
        });
      });
    });

    return db;
  }

  function loadDb() {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) {
      const seeded = buildSeedState();
      saveDb(seeded);
      return seeded;
    }
    return JSON.parse(raw);
  }

  function saveDb(db) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(db));
  }

  function deriveStatus(exp, settles) {
    if (exp.expense_type === "personal") return "Personal";
    if (exp.paid_by === PRIMARY_USER) {
      if (!settles.length) return "Settled";
      if (settles.every((s) => s.status === "received")) return "All Received";
      if (settles.some((s) => s.status === "received")) return "Partially Received";
      return "Owed to Me";
    }
    if (exp.swathi_share <= 0) return "Not Involved";
    return settles.length && settles.every((s) => s.status === "paid") ? "Paid" : "Pending Pay";
  }

  function matchesDate(dateStr, year, month) {
    if (year && year !== "all" && dateStr.slice(0, 4) !== year) return false;
    if (month && month !== "all" && dateStr.slice(5, 7) !== month.padStart(2, "0")) return false;
    return true;
  }

  function getPeriods(db) {
    const ymSet = new Set(db.expenses.map((e) => e.date.slice(0, 7)));
    const months = Array.from(ymSet).sort().reverse();
    const yearSet = new Set(months.map((m) => m.slice(0, 4)));
    const curYm = todayISO().slice(0, 7);
    yearSet.add(curYm.slice(0, 4));
    const years = Array.from(yearSet).sort().reverse();
    const latest = months[0] || curYm;
    return { months, years, default_year: latest.slice(0, 4), default_month: latest.slice(5, 7) };
  }

  function serializeExpenses(db, params) {
    return db.expenses
      .filter((e) => {
        if (!matchesDate(e.date, params.get("year"), params.get("month"))) return false;
        const cat = params.get("category");
        if (cat && cat !== "all" && e.category !== cat) return false;
        const pb = params.get("paid_by");
        if (pb && pb !== "all" && e.paid_by !== pb) return false;
        const et = params.get("expense_type");
        if (et && et !== "all" && e.expense_type !== et) return false;
        const q = (params.get("search") || "").trim().toLowerCase();
        if (q && !`${e.name} ${e.category} ${e.notes}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => (a.date === b.date ? b.id - a.id : a.date < b.date ? 1 : -1))
      .map((e) => {
        const settles = db.settlements.filter((s) => s.expense_id === e.id);
        return { ...e, my_payment_status: deriveStatus(e, settles), settlements: settles };
      });
  }

  function triggerDownload(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function exportCsv(params) {
    const db = loadDb();
    const items = serializeExpenses(db, params);
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const rows = [
      ["Date", "Expense Name", "Category", "Expense Type", "Total Bill (INR)", "Paid By", "Split Type", "Shared Among", "My Share (INR)", "My Payment Status", "Notes"].map(esc).join(","),
    ];
    let total = 0;
    items.forEach((e) => {
      total += e.swathi_share;
      rows.push(
        [
          e.date,
          e.name,
          e.category,
          e.expense_type === "shared" ? "Shared Expense" : "Personal Expense",
          e.total_amount.toFixed(2),
          e.paid_by,
          e.split_type.replace("_", " "),
          e.shared_among.join(", "),
          e.swathi_share.toFixed(2),
          e.my_payment_status,
          e.notes,
        ].map(esc).join(",")
      );
    });
    rows.push(["", "", "", "", "", "", "", "TOTAL MY SPENDING", total.toFixed(2), "", ""].map(esc).join(","));
    triggerDownload("swathi_expenses.csv", "\uFEFF" + rows.join("\r\n"), "text/csv;charset=utf-8");
  }

  function exportExcel(params) {
    const db = loadDb();
    const items = serializeExpenses(db, params);
    const esc = (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    let total = 0;
    const bodyRows = items
      .map((e) => {
        total += e.swathi_share;
        return `<tr><td>${esc(e.date)}</td><td>${esc(e.name)}</td><td>${esc(e.category)}</td><td>${e.expense_type === "shared" ? "Shared Expense" : "Personal Expense"}</td><td>${e.total_amount.toFixed(2)}</td><td>${esc(e.paid_by)}</td><td>${esc(e.shared_among.join(", "))}</td><td>${e.swathi_share.toFixed(2)}</td><td>${esc(e.my_payment_status)}</td></tr>`;
      })
      .join("");
    const html = `<html><head><meta charset="UTF-8"></head><body><table border="1"><thead><tr><th>Date</th><th>Expense Name</th><th>Category</th><th>Type</th><th>Total Bill (INR)</th><th>Paid By</th><th>Shared Among</th><th>My Share (INR)</th><th>My Payment Status</th></tr></thead><tbody>${bodyRows}<tr><td colspan="7"><b>Total My Spending</b></td><td><b>${total.toFixed(2)}</b></td><td></td></tr></tbody></table></body></html>`;
    triggerDownload("swathi_expenses.xls", html, "application/vnd.ms-excel;charset=utf-8");
  }

  async function request(url, options = {}) {
    const db = loadDb();
    const parsed = new URL(url, window.location.href);
    const path = parsed.pathname;
    const params = parsed.searchParams;
    const method = (options.method || "GET").toUpperCase();
    const body = options.body ? JSON.parse(options.body) : null;

    if (path === "/api/dashboard" && method === "GET") {
      const periods = getPeriods(db);
      const selYear = params.get("year") || periods.default_year;
      const selMonth = params.get("month") || periods.default_month;
      const expFiltered = serializeExpenses(db, new URLSearchParams({ year: selYear, month: selMonth }));

      let totalShared = 0;
      let totalPersonal = 0;
      const catTotals = {};
      expFiltered.forEach((e) => {
        if (e.expense_type === "shared") totalShared += e.swathi_share;
        else totalPersonal += e.swathi_share;
        if (e.swathi_share > 0) catTotals[e.category] = (catTotals[e.category] || 0) + e.swathi_share;
      });
      const totalSpending = totalShared + totalPersonal;

      const expMap = Object.fromEntries(db.expenses.map((e) => [e.id, e]));
      let periodPay = 0;
      let periodRec = 0;
      let overallPay = 0;
      let overallRec = 0;
      const pendingList = [];

      db.settlements.forEach((s) => {
        const exp = expMap[s.expense_id];
        if (!exp) return;
        if (s.status === "pending") {
          if (s.direction === "payable") overallPay += s.amount;
          else overallRec += s.amount;
          if (matchesDate(exp.date, selYear, selMonth)) {
            if (s.direction === "payable") periodPay += s.amount;
            else periodRec += s.amount;
          }
          pendingList.push({
            id: s.id,
            expense_id: s.expense_id,
            expense_name: exp.name,
            expense_date: exp.date,
            direction: s.direction,
            other_member: s.other_member,
            amount: s.amount,
            status: s.status,
          });
        }
      });

      pendingList.sort((a, b) => (a.expense_date < b.expense_date ? 1 : -1));
      const catBreakdown = Object.entries(catTotals)
        .sort((a, b) => b[1] - a[1])
        .map(([category, amount]) => ({
          category,
          amount: Math.round(amount * 100) / 100,
          percentage: totalSpending > 0 ? Math.round((amount / totalSpending) * 1000) / 10 : 0,
        }));

      return {
        filter: { year: selYear, month: selMonth },
        periods,
        cards: {
          total_monthly_spending: Math.round(totalSpending * 100) / 100,
          total_shared_expenses: Math.round(totalShared * 100) / 100,
          pending_amount_to_pay: Math.round(periodPay * 100) / 100,
          amount_others_owe_me: Math.round(periodRec * 100) / 100,
          total_personal_expenses: Math.round(totalPersonal * 100) / 100,
          overall_pending_to_pay: Math.round(overallPay * 100) / 100,
          overall_others_owe_me: Math.round(overallRec * 100) / 100,
        },
        monthly_budget: db.monthly_budget,
        category_breakdown: catBreakdown,
        recent_expenses: expFiltered.slice(0, 6),
        pending_settlements: pendingList.slice(0, 6),
      };
    }

    if (path === "/api/expenses" && method === "GET") {
      return { items: serializeExpenses(db, params) };
    }

    if (path === "/api/expenses" && method === "POST") {
      const comp = computeBreakdown(body);
      if (!db.categories.some((c) => c.name.toLowerCase() === body.category.toLowerCase())) {
        db.categories.push({ id: db.nextCategoryId++, name: body.category, is_default: false });
      }
      const exp = {
        id: db.nextExpenseId++,
        name: body.name,
        total_amount: Math.round(body.total_amount * 100) / 100,
        date: body.date,
        category: body.category,
        paid_by: comp.paid_by,
        expense_type: comp.expense_type,
        split_type: comp.split_type,
        shared_among: comp.shared_among,
        split_details: comp.split_details,
        swathi_share: comp.swathi_share,
        notes: body.notes || "",
      };
      db.expenses.push(exp);
      comp.settlements.forEach((s) => {
        db.settlements.push({
          id: db.nextSettlementId++,
          expense_id: exp.id,
          direction: s.direction,
          other_member: s.other_member,
          amount: s.amount,
          status: "pending",
          payment_date: null,
        });
      });
      saveDb(db);
      return exp;
    }

    if (path.startsWith("/api/expenses/") && method === "PUT") {
      const id = Number(path.split("/").pop());
      const idx = db.expenses.findIndex((e) => e.id === id);
      if (idx === -1) throw new Error("Expense not found");
      const comp = computeBreakdown(body);
      const oldSettles = db.settlements.filter((s) => s.expense_id === id);
      db.settlements = db.settlements.filter((s) => s.expense_id !== id);
      db.expenses[idx] = {
        id,
        name: body.name,
        total_amount: Math.round(body.total_amount * 100) / 100,
        date: body.date,
        category: body.category,
        paid_by: comp.paid_by,
        expense_type: comp.expense_type,
        split_type: comp.split_type,
        shared_among: comp.shared_among,
        split_details: comp.split_details,
        swathi_share: comp.swathi_share,
        notes: body.notes || "",
      };
      comp.settlements.forEach((s) => {
        const prev = oldSettles.find((o) => o.direction === s.direction && o.other_member === s.other_member && Math.abs(o.amount - s.amount) < 0.01);
        db.settlements.push({
          id: db.nextSettlementId++,
          expense_id: id,
          direction: s.direction,
          other_member: s.other_member,
          amount: s.amount,
          status: prev ? prev.status : "pending",
          payment_date: prev ? prev.payment_date : null,
        });
      });
      saveDb(db);
      return db.expenses[idx];
    }

    if (path.startsWith("/api/expenses/") && method === "DELETE") {
      const id = Number(path.split("/").pop());
      db.expenses = db.expenses.filter((e) => e.id !== id);
      db.settlements = db.settlements.filter((s) => s.expense_id !== id);
      saveDb(db);
      return { deleted: true, id };
    }

    if (path === "/api/settlements" && method === "GET") {
      const expMap = Object.fromEntries(db.expenses.map((e) => [e.id, e]));
      const year = params.get("year");
      const month = params.get("month");
      const dir = params.get("direction");
      const status = params.get("status");
      const member = params.get("member");

      let pendingPay = 0;
      let pendingRec = 0;
      let paidTot = 0;
      let recTot = 0;
      const byMember = {};
      HOUSE_MEMBERS.filter((m) => m !== PRIMARY_USER).forEach((m) => (byMember[m] = { i_owe: 0, owes_me: 0 }));

      const items = [];
      db.settlements.forEach((s) => {
        const exp = expMap[s.expense_id];
        if (!exp || !matchesDate(exp.date, year, month)) return;
        if (s.direction === "payable") {
          if (s.status === "pending") {
            pendingPay += s.amount;
            if (byMember[s.other_member]) byMember[s.other_member].i_owe += s.amount;
          } else if (s.status === "paid") paidTot += s.amount;
        } else {
          if (s.status === "pending") {
            pendingRec += s.amount;
            if (byMember[s.other_member]) byMember[s.other_member].owes_me += s.amount;
          } else if (s.status === "received") recTot += s.amount;
        }

        if (dir && dir !== "all" && s.direction !== dir) return;
        if (member && member !== "all" && s.other_member !== member) return;
        if (status && status !== "all") {
          if (status === "settled" && !["paid", "received"].includes(s.status)) return;
          if (status !== "settled" && s.status !== status) return;
        }
        items.push({
          ...s,
          expense_name: exp.name,
          expense_date: exp.date,
          expense_category: exp.category,
          expense_total: exp.total_amount,
        });
      });

      items.sort((a, b) => {
        if ((a.status === "pending") !== (b.status === "pending")) return a.status === "pending" ? -1 : 1;
        return a.expense_date < b.expense_date ? 1 : -1;
      });

      return {
        items,
        summary: {
          pending_to_pay: Math.round(pendingPay * 100) / 100,
          pending_receivable: Math.round(pendingRec * 100) / 100,
          total_paid: Math.round(paidTot * 100) / 100,
          total_received: Math.round(recTot * 100) / 100,
          net_balance: Math.round((pendingRec - pendingPay) * 100) / 100,
        },
        member_balances: Object.entries(byMember).map(([m, v]) => ({
          member: m,
          i_owe: Math.round(v.i_owe * 100) / 100,
          owes_me: Math.round(v.owes_me * 100) / 100,
          net: Math.round((v.owes_me - v.i_owe) * 100) / 100,
        })),
      };
    }

    if (path.startsWith("/api/settlements/") && method === "PATCH") {
      const id = Number(path.split("/").pop());
      const item = db.settlements.find((s) => s.id === id);
      if (!item) throw new Error("Settlement not found");
      item.status = body.status;
      item.payment_date = body.status === "pending" ? null : body.payment_date || todayISO();
      saveDb(db);
      return item;
    }

    if (path === "/api/analytics" && method === "GET") {
      const periods = getPeriods(db);
      const selYear = params.get("year") || periods.default_year;
      const selMonth = params.get("month") || periods.default_month;
      const filtered = db.expenses.filter((e) => matchesDate(e.date, selYear, selMonth));

      const catMap = {};
      let totalSpending = 0;
      filtered.forEach((e) => {
        if (e.swathi_share <= 0) return;
        if (!catMap[e.category]) {
          catMap[e.category] = { category: e.category, amount: 0, shared_amount: 0, personal_amount: 0, count: 0 };
        }
        catMap[e.category].amount += e.swathi_share;
        if (e.expense_type === "shared") catMap[e.category].shared_amount += e.swathi_share;
        else catMap[e.category].personal_amount += e.swathi_share;
        catMap[e.category].count += 1;
        totalSpending += e.swathi_share;
      });

      const category_breakdown = Object.values(catMap)
        .sort((a, b) => b.amount - a.amount)
        .map((c) => ({
          ...c,
          amount: Math.round(c.amount * 100) / 100,
          shared_amount: Math.round(c.shared_amount * 100) / 100,
          personal_amount: Math.round(c.personal_amount * 100) / 100,
          percentage: totalSpending > 0 ? Math.round((c.amount / totalSpending) * 1000) / 10 : 0,
        }));

      const monthly_series = [];
      if (selYear !== "all") {
        for (let i = 1; i <= 12; i++) {
          const mk = String(i).padStart(2, "0");
          const mExps = db.expenses.filter((e) => e.date.slice(0, 4) === selYear && e.date.slice(5, 7) === mk);
          const sh = mExps.filter((e) => e.expense_type === "shared").reduce((s, e) => s + e.swathi_share, 0);
          const pe = mExps.filter((e) => e.expense_type === "personal").reduce((s, e) => s + e.swathi_share, 0);
          monthly_series.push({
            period: `${selYear}-${mk}`,
            month: mk,
            label: MONTH_NAMES[i - 1],
            shared_spending: Math.round(sh * 100) / 100,
            personal_spending: Math.round(pe * 100) / 100,
            total_spending: Math.round((sh + pe) * 100) / 100,
          });
        }
      } else {
        const yms = Array.from(new Set(db.expenses.map((e) => e.date.slice(0, 7)))).sort();
        yms.forEach((ym) => {
          const mExps = db.expenses.filter((e) => e.date.slice(0, 7) === ym);
          const sh = mExps.filter((e) => e.expense_type === "shared").reduce((s, e) => s + e.swathi_share, 0);
          const pe = mExps.filter((e) => e.expense_type === "personal").reduce((s, e) => s + e.swathi_share, 0);
          const mIdx = Number(ym.slice(5, 7)) - 1;
          monthly_series.push({
            period: ym,
            month: ym.slice(5, 7),
            label: `${MONTH_NAMES[mIdx]} ${ym.slice(2, 4)}`,
            shared_spending: Math.round(sh * 100) / 100,
            personal_spending: Math.round(pe * 100) / 100,
            total_spending: Math.round((sh + pe) * 100) / 100,
          });
        });
      }

      const prev = { label: null, total: null, change_amount: null, change_pct: null };
      if (selYear !== "all" && selMonth !== "all") {
        const mi = Number(selMonth);
        const yi = Number(selYear);
        const pm = mi === 1 ? 12 : mi - 1;
        const py = mi === 1 ? yi - 1 : yi;
        const pym = `${py}-${String(pm).padStart(2, "0")}`;
        prev.label = `${MONTH_NAMES[pm - 1]} ${py}`;
        prev.total = Math.round(db.expenses.filter((e) => e.date.slice(0, 7) === pym).reduce((s, e) => s + e.swathi_share, 0) * 100) / 100;
        prev.change_amount = Math.round((totalSpending - prev.total) * 100) / 100;
        if (prev.total > 0) prev.change_pct = Math.round((prev.change_amount / prev.total) * 1000) / 10;
      }

      return {
        filter: { year: selYear, month: selMonth },
        periods,
        total_spending: Math.round(totalSpending * 100) / 100,
        previous_period: prev,
        highest_category: category_breakdown[0] || null,
        lowest_category: category_breakdown[category_breakdown.length - 1] || null,
        category_breakdown,
        monthly_series,
      };
    }

    if (path === "/api/settings" && method === "GET") {
      return {
        primary_user: PRIMARY_USER,
        members: HOUSE_MEMBERS,
        monthly_budget: db.monthly_budget,
        default_shared_among: db.default_shared_among,
        categories: db.categories,
      };
    }

    if (path === "/api/settings" && method === "PUT") {
      if (body.monthly_budget !== undefined) db.monthly_budget = body.monthly_budget;
      if (body.default_shared_among) db.default_shared_among = body.default_shared_among;
      saveDb(db);
      return {
        primary_user: PRIMARY_USER,
        members: HOUSE_MEMBERS,
        monthly_budget: db.monthly_budget,
        default_shared_among: db.default_shared_among,
        categories: db.categories,
      };
    }

    if (path === "/api/categories" && method === "POST") {
      if (db.categories.some((c) => c.name.toLowerCase() === body.name.toLowerCase())) {
        throw new Error(`Category '${body.name}' already exists.`);
      }
      const cat = { id: db.nextCategoryId++, name: body.name, is_default: false };
      db.categories.push(cat);
      saveDb(db);
      return cat;
    }

    if (path.startsWith("/api/categories/") && method === "DELETE") {
      const id = Number(path.split("/").pop());
      db.categories = db.categories.filter((c) => c.id !== id || c.is_default);
      saveDb(db);
      return { deleted: true };
    }

    if (path === "/api/data/reset-sample" && method === "POST") {
      saveDb(buildSeedState());
      return { status: "reset" };
    }

    if (path === "/api/data/clear" && method === "POST") {
      db.expenses = [];
      db.settlements = [];
      saveDb(db);
      return { status: "cleared" };
    }

    throw new Error(`Unsupported local route: ${method} ${path}`);
  }

  window.LocalExpenseStore = { request, exportCsv, exportExcel };
})();
