from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .calculations import compute_expense_breakdown
from .models import (
    HOUSE_MEMBERS,
    PRIMARY_USER,
    CategoryCreate,
    ExpenseCreate,
    ExpenseUpdate,
    SettlementAction,
    SettingsUpdate,
)

DEFAULT_SUPABASE_URL = "https://jolkotpnbotjvqdkueoh.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_publishable_nMybnUvZlc7ZReTi4l8mHA_YAqLe8pt"
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _base_url() -> str:
    return os.environ.get("SUPABASE_URL", DEFAULT_SUPABASE_URL).rstrip("/")


def _api_key() -> str:
    return os.environ.get("SUPABASE_KEY", DEFAULT_SUPABASE_KEY)


def _today_str() -> str:
    return date.today().isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sb_request(
    path: str,
    *,
    method: str = "GET",
    body: Any = None,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Any:
    url = f"{_base_url()}/rest/v1/{path}"
    headers = {
        "apikey": _api_key(),
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Supabase HTTP {err.code}: {detail}") from err


def _matches_date(date_str: str, year: Optional[str], month: Optional[str]) -> bool:
    if year and year != "all" and date_str[:4] != year:
        return False
    if month and month != "all" and date_str[5:7] != month.zfill(2):
        return False
    return True


def _derive_status(exp: Dict[str, Any], settlements: List[Dict[str, Any]]) -> str:
    if exp["expense_type"] == "personal":
        return "Personal"
    if exp["paid_by"] == PRIMARY_USER:
        if not settlements:
            return "Settled"
        statuses = [s["status"] for s in settlements]
        if all(st == "received" for st in statuses):
            return "All Received"
        if any(st == "received" for st in statuses):
            return "Partially Received"
        return "Owed to Me"
    if float(exp["swathi_share"]) <= 0:
        return "Not Involved"
    if settlements and all(s["status"] == "paid" for s in settlements):
        return "Paid"
    return "Pending Pay"


def _normalize_expense(exp: Dict[str, Any], settlements: List[Dict[str, Any]]) -> Dict[str, Any]:
    norm_settles = [
        {
            "id": int(s["id"]),
            "direction": s["direction"],
            "other_member": s["other_member"],
            "amount": round(float(s["amount"]), 2),
            "status": s["status"],
            "payment_date": s.get("payment_date"),
        }
        for s in settlements
    ]
    out = {
        "id": int(exp["id"]),
        "name": exp["name"],
        "total_amount": round(float(exp["total_amount"]), 2),
        "date": exp["date"],
        "category": exp["category"],
        "paid_by": exp["paid_by"],
        "expense_type": exp["expense_type"],
        "split_type": exp["split_type"],
        "shared_among": exp.get("shared_among") or [],
        "split_details": exp.get("split_details") or {},
        "swathi_share": round(float(exp["swathi_share"]), 2),
        "notes": exp.get("notes") or "",
        "created_at": exp.get("created_at", ""),
        "updated_at": exp.get("updated_at", ""),
    }
    out["my_payment_status"] = _derive_status(out, norm_settles)
    out["settlements"] = norm_settles
    return out


def _fetch_all_core() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    expenses = _sb_request("expenses?select=*&order=date.desc,id.desc") or []
    settlements = _sb_request("settlements?select=*&order=id.asc") or []
    by_exp: Dict[int, List[Dict[str, Any]]] = {}
    for s in settlements:
        eid = int(s["expense_id"])
        by_exp.setdefault(eid, []).append(s)
    norm_exps = [_normalize_expense(e, by_exp.get(int(e["id"]), [])) for e in expenses]
    return norm_exps, settlements


def create_expense(payload: ExpenseCreate) -> Dict[str, Any]:
    computed = compute_expense_breakdown(
        total_amount=payload.total_amount,
        paid_by=payload.paid_by,
        expense_type=payload.expense_type,
        shared_among=payload.shared_among,
        split_type=payload.split_type,
        custom_values=payload.custom_values,
    )
    _sb_request(
        "categories?on_conflict=name",
        method="POST",
        body={"name": payload.category, "is_default": False},
        extra_headers={"Prefer": "resolution=ignore-duplicates"},
    )
    inserted = _sb_request(
        "expenses",
        method="POST",
        body={
            "name": payload.name,
            "total_amount": round(payload.total_amount, 2),
            "date": payload.date,
            "category": payload.category,
            "paid_by": computed.paid_by,
            "expense_type": computed.expense_type,
            "split_type": computed.split_type,
            "shared_among": computed.shared_among,
            "split_details": computed.split_details,
            "swathi_share": computed.swathi_share,
            "notes": payload.notes,
        },
        extra_headers={"Prefer": "return=representation"},
    )[0]

    created_settles: List[Dict[str, Any]] = []
    if computed.settlements:
        created_settles = _sb_request(
            "settlements",
            method="POST",
            body=[
                {
                    "expense_id": inserted["id"],
                    "direction": d.direction,
                    "other_member": d.other_member,
                    "amount": d.amount,
                    "status": "pending",
                    "payment_date": None,
                }
                for d in computed.settlements
            ],
            extra_headers={"Prefer": "return=representation"},
        )
    return _normalize_expense(inserted, created_settles)


def get_expense(expense_id: int) -> Optional[Dict[str, Any]]:
    rows = _sb_request(f"expenses?id=eq.{expense_id}&select=*") or []
    if not rows:
        return None
    settles = _sb_request(f"settlements?expense_id=eq.{expense_id}&select=*&order=id.asc") or []
    return _normalize_expense(rows[0], settles)


def update_expense(expense_id: int, payload: ExpenseUpdate) -> Optional[Dict[str, Any]]:
    computed = compute_expense_breakdown(
        total_amount=payload.total_amount,
        paid_by=payload.paid_by,
        expense_type=payload.expense_type,
        shared_among=payload.shared_among,
        split_type=payload.split_type,
        custom_values=payload.custom_values,
    )
    existing = _sb_request(f"expenses?id=eq.{expense_id}&select=id") or []
    if not existing:
        return None

    old_settles = _sb_request(f"settlements?expense_id=eq.{expense_id}&select=*") or []
    old_lookup = {(s["direction"], s["other_member"]): s for s in old_settles}

    _sb_request(
        "categories?on_conflict=name",
        method="POST",
        body={"name": payload.category, "is_default": False},
        extra_headers={"Prefer": "resolution=ignore-duplicates"},
    )
    updated = _sb_request(
        f"expenses?id=eq.{expense_id}",
        method="PATCH",
        body={
            "name": payload.name,
            "total_amount": round(payload.total_amount, 2),
            "date": payload.date,
            "category": payload.category,
            "paid_by": computed.paid_by,
            "expense_type": computed.expense_type,
            "split_type": computed.split_type,
            "shared_among": computed.shared_among,
            "split_details": computed.split_details,
            "swathi_share": computed.swathi_share,
            "notes": payload.notes,
            "updated_at": _now_iso(),
        },
        extra_headers={"Prefer": "return=representation"},
    )[0]

    _sb_request(f"settlements?expense_id=eq.{expense_id}", method="DELETE")
    new_settles: List[Dict[str, Any]] = []
    if computed.settlements:
        payload_rows = []
        for d in computed.settlements:
            prev = old_lookup.get((d.direction, d.other_member))
            if prev and abs(float(prev["amount"]) - d.amount) < 0.01:
                status = prev["status"]
                payment_date = prev.get("payment_date")
            else:
                status = "pending"
                payment_date = None
            payload_rows.append(
                {
                    "expense_id": expense_id,
                    "direction": d.direction,
                    "other_member": d.other_member,
                    "amount": d.amount,
                    "status": status,
                    "payment_date": payment_date,
                }
            )
        new_settles = _sb_request(
            "settlements",
            method="POST",
            body=payload_rows,
            extra_headers={"Prefer": "return=representation"},
        )
    return _normalize_expense(updated, new_settles)


def delete_expense(expense_id: int) -> bool:
    rows = _sb_request(
        f"expenses?id=eq.{expense_id}",
        method="DELETE",
        extra_headers={"Prefer": "return=representation"},
    )
    return bool(rows)


def list_expenses(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    category: Optional[str] = None,
    paid_by: Optional[str] = None,
    expense_type: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    expenses, _ = _fetch_all_core()
    q = search.strip().lower() if isinstance(search, str) and search.strip() else ""
    out: List[Dict[str, Any]] = []
    for e in expenses:
        if not _matches_date(e["date"], year, month):
            continue
        if category and category != "all" and e["category"] != category:
            continue
        if paid_by and paid_by != "all" and e["paid_by"] != paid_by:
            continue
        if expense_type and expense_type != "all" and e["expense_type"] != expense_type:
            continue
        if q and q not in f"{e['name']} {e['category']} {e['notes']}".lower():
            continue
        out.append(e)
    return out


def list_settlements(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    member: Optional[str] = None,
) -> Dict[str, Any]:
    expenses, settlements = _fetch_all_core()
    exp_map = {e["id"]: e for e in expenses}

    pending_to_pay = 0.0
    pending_receivable = 0.0
    total_paid = 0.0
    total_received = 0.0
    by_member: Dict[str, Dict[str, float]] = {
        m: {"i_owe": 0.0, "owes_me": 0.0} for m in HOUSE_MEMBERS if m != PRIMARY_USER
    }
    items: List[Dict[str, Any]] = []

    for s in settlements:
        exp = exp_map.get(int(s["expense_id"]))
        if not exp or not _matches_date(exp["date"], year, month):
            continue
        amt = float(s["amount"])
        m = s["other_member"]
        if s["direction"] == "payable":
            if s["status"] == "pending":
                pending_to_pay += amt
                if m in by_member:
                    by_member[m]["i_owe"] += amt
            elif s["status"] == "paid":
                total_paid += amt
        elif s["direction"] == "receivable":
            if s["status"] == "pending":
                pending_receivable += amt
                if m in by_member:
                    by_member[m]["owes_me"] += amt
            elif s["status"] == "received":
                total_received += amt

        if direction and direction != "all" and s["direction"] != direction:
            continue
        if member and member != "all" and s["other_member"] != member:
            continue
        if status and status != "all":
            if status == "settled" and s["status"] not in ("paid", "received"):
                continue
            if status != "settled" and s["status"] != status:
                continue

        items.append(
            {
                "id": int(s["id"]),
                "expense_id": int(s["expense_id"]),
                "expense_name": exp["name"],
                "expense_date": exp["date"],
                "expense_category": exp["category"],
                "expense_total": exp["total_amount"],
                "direction": s["direction"],
                "other_member": s["other_member"],
                "amount": round(amt, 2),
                "status": s["status"],
                "payment_date": s.get("payment_date"),
            }
        )

    items.sort(key=lambda x: (0 if x["status"] == "pending" else 1, x["expense_date"]), reverse=False)
    items.sort(key=lambda x: (0 if x["status"] == "pending" else 1, -int(x["expense_date"].replace("-", "")), -x["id"]))

    member_balances = []
    for m, vals in by_member.items():
        i_owe = round(vals["i_owe"], 2)
        owes_me = round(vals["owes_me"], 2)
        member_balances.append(
            {"member": m, "i_owe": i_owe, "owes_me": owes_me, "net": round(owes_me - i_owe, 2)}
        )

    return {
        "items": items,
        "summary": {
            "pending_to_pay": round(pending_to_pay, 2),
            "pending_receivable": round(pending_receivable, 2),
            "total_paid": round(total_paid, 2),
            "total_received": round(total_received, 2),
            "net_balance": round(pending_receivable - pending_to_pay, 2),
        },
        "member_balances": member_balances,
    }


def update_settlement_status(settlement_id: int, action: SettlementAction) -> Optional[Dict[str, Any]]:
    rows = _sb_request(f"settlements?id=eq.{settlement_id}&select=*") or []
    if not rows:
        return None
    row = rows[0]
    if action.status == "paid" and row["direction"] != "payable":
        raise ValueError("Only payable settlements can be marked as Paid.")
    if action.status == "received" and row["direction"] != "receivable":
        raise ValueError("Only receivable settlements can be marked as Received.")

    payment_date = None if action.status == "pending" else (action.payment_date or _today_str())
    updated = _sb_request(
        f"settlements?id=eq.{settlement_id}",
        method="PATCH",
        body={"status": action.status, "payment_date": payment_date, "updated_at": _now_iso()},
        extra_headers={"Prefer": "return=representation"},
    )[0]
    exp = get_expense(int(updated["expense_id"]))
    return {
        "id": int(updated["id"]),
        "expense_id": int(updated["expense_id"]),
        "expense_name": exp["name"] if exp else "",
        "expense_date": exp["date"] if exp else "",
        "expense_category": exp["category"] if exp else "",
        "expense_total": exp["total_amount"] if exp else 0.0,
        "direction": updated["direction"],
        "other_member": updated["other_member"],
        "amount": round(float(updated["amount"]), 2),
        "status": updated["status"],
        "payment_date": updated.get("payment_date"),
    }


def _periods_from_expenses(expenses: List[Dict[str, Any]]) -> Dict[str, Any]:
    months = sorted({e["date"][:7] for e in expenses}, reverse=True)
    current_ym = _today_str()[:7]
    years = sorted({ym[:4] for ym in months} | {current_ym[:4]}, reverse=True)
    latest_ym = months[0] if months else current_ym
    return {
        "months": months,
        "years": years,
        "default_year": latest_ym[:4],
        "default_month": latest_ym[5:7],
    }


def get_dashboard_summary(year: Optional[str] = None, month: Optional[str] = None) -> Dict[str, Any]:
    expenses, settlements = _fetch_all_core()
    settings_rows = _sb_request("settings?select=*") or []
    settings_map = {r["key"]: r["value"] for r in settings_rows}
    periods = _periods_from_expenses(expenses)
    sel_year = year or periods["default_year"]
    sel_month = month or periods["default_month"]

    exp_filtered = [e for e in expenses if _matches_date(e["date"], sel_year, sel_month)]
    total_shared = 0.0
    total_personal = 0.0
    cat_totals: Dict[str, float] = {}
    for e in exp_filtered:
        share = float(e["swathi_share"])
        if e["expense_type"] == "shared":
            total_shared += share
        else:
            total_personal += share
        if share > 0:
            cat_totals[e["category"]] = cat_totals.get(e["category"], 0.0) + share
    total_spending = total_shared + total_personal

    exp_map = {e["id"]: e for e in expenses}
    period_pay = 0.0
    period_rec = 0.0
    overall_pay = 0.0
    overall_rec = 0.0
    pending_list: List[Dict[str, Any]] = []

    for s in settlements:
        if s["status"] != "pending":
            continue
        exp = exp_map.get(int(s["expense_id"]))
        if not exp:
            continue
        amt = float(s["amount"])
        if s["direction"] == "payable":
            overall_pay += amt
        else:
            overall_rec += amt
        if _matches_date(exp["date"], sel_year, sel_month):
            if s["direction"] == "payable":
                period_pay += amt
            else:
                period_rec += amt
        pending_list.append(
            {
                "id": int(s["id"]),
                "expense_id": int(s["expense_id"]),
                "expense_name": exp["name"],
                "expense_date": exp["date"],
                "direction": s["direction"],
                "other_member": s["other_member"],
                "amount": round(amt, 2),
                "status": s["status"],
            }
        )

    pending_list.sort(key=lambda x: (-int(x["expense_date"].replace("-", "")), -x["id"]))
    categories_sorted = [
        {
            "category": cat,
            "amount": round(amt, 2),
            "percentage": round((amt / total_spending) * 100, 1) if total_spending > 0 else 0.0,
        }
        for cat, amt in sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)
    ]

    return {
        "filter": {"year": sel_year, "month": sel_month},
        "periods": periods,
        "cards": {
            "total_monthly_spending": round(total_spending, 2),
            "total_shared_expenses": round(total_shared, 2),
            "pending_amount_to_pay": round(period_pay, 2),
            "amount_others_owe_me": round(period_rec, 2),
            "total_personal_expenses": round(total_personal, 2),
            "overall_pending_to_pay": round(overall_pay, 2),
            "overall_others_owe_me": round(overall_rec, 2),
        },
        "monthly_budget": round(float(settings_map.get("monthly_budget", "12000")), 2),
        "category_breakdown": categories_sorted,
        "recent_expenses": exp_filtered[:6],
        "pending_settlements": pending_list[:6],
    }


def get_analytics(year: Optional[str] = None, month: Optional[str] = None) -> Dict[str, Any]:
    expenses, _ = _fetch_all_core()
    periods = _periods_from_expenses(expenses)
    sel_year = year or periods["default_year"]
    sel_month = month or periods["default_month"]
    filtered = [e for e in expenses if _matches_date(e["date"], sel_year, sel_month)]

    cat_map: Dict[str, Dict[str, Any]] = {}
    total_spending = 0.0
    for e in filtered:
        share = float(e["swathi_share"])
        if share <= 0:
            continue
        cat = e["category"]
        if cat not in cat_map:
            cat_map[cat] = {"category": cat, "amount": 0.0, "shared_amount": 0.0, "personal_amount": 0.0, "count": 0}
        cat_map[cat]["amount"] += share
        if e["expense_type"] == "shared":
            cat_map[cat]["shared_amount"] += share
        else:
            cat_map[cat]["personal_amount"] += share
        cat_map[cat]["count"] += 1
        total_spending += share

    category_breakdown = []
    for item in sorted(cat_map.values(), key=lambda x: x["amount"], reverse=True):
        amt = round(item["amount"], 2)
        category_breakdown.append(
            {
                "category": item["category"],
                "amount": amt,
                "shared_amount": round(item["shared_amount"], 2),
                "personal_amount": round(item["personal_amount"], 2),
                "percentage": round((amt / total_spending) * 100, 1) if total_spending > 0 else 0.0,
                "count": item["count"],
            }
        )

    monthly_series = []
    if sel_year != "all":
        for i in range(1, 13):
            mk = f"{i:02d}"
            m_exps = [e for e in expenses if e["date"][:4] == sel_year and e["date"][5:7] == mk]
            sh = sum(e["swathi_share"] for e in m_exps if e["expense_type"] == "shared")
            pe = sum(e["swathi_share"] for e in m_exps if e["expense_type"] == "personal")
            monthly_series.append(
                {
                    "period": f"{sel_year}-{mk}",
                    "month": mk,
                    "label": MONTH_NAMES[i - 1],
                    "shared_spending": round(sh, 2),
                    "personal_spending": round(pe, 2),
                    "total_spending": round(sh + pe, 2),
                }
            )
    else:
        for ym in sorted({e["date"][:7] for e in expenses}):
            m_exps = [e for e in expenses if e["date"][:7] == ym]
            sh = sum(e["swathi_share"] for e in m_exps if e["expense_type"] == "shared")
            pe = sum(e["swathi_share"] for e in m_exps if e["expense_type"] == "personal")
            m_idx = int(ym[5:7]) - 1
            monthly_series.append(
                {
                    "period": ym,
                    "month": ym[5:7],
                    "label": f"{MONTH_NAMES[m_idx]} {ym[2:4]}",
                    "shared_spending": round(sh, 2),
                    "personal_spending": round(pe, 2),
                    "total_spending": round(sh + pe, 2),
                }
            )

    prev_total: Optional[float] = None
    mom_amt: Optional[float] = None
    mom_pct: Optional[float] = None
    prev_label: Optional[str] = None
    if sel_year != "all" and sel_month != "all":
        mi = int(sel_month)
        yi = int(sel_year)
        pm = 12 if mi == 1 else mi - 1
        py = yi - 1 if mi == 1 else yi
        pym = f"{py}-{pm:02d}"
        prev_label = f"{MONTH_NAMES[pm - 1]} {py}"
        prev_total = round(sum(e["swathi_share"] for e in expenses if e["date"][:7] == pym), 2)
        mom_amt = round(total_spending - prev_total, 2)
        if prev_total > 0:
            mom_pct = round((mom_amt / prev_total) * 100, 1)

    return {
        "filter": {"year": sel_year, "month": sel_month},
        "periods": periods,
        "total_spending": round(total_spending, 2),
        "previous_period": {
            "label": prev_label,
            "total": prev_total,
            "change_amount": mom_amt,
            "change_pct": mom_pct,
        },
        "highest_category": category_breakdown[0] if category_breakdown else None,
        "lowest_category": category_breakdown[-1] if category_breakdown else None,
        "category_breakdown": category_breakdown,
        "monthly_series": monthly_series,
    }


def get_settings() -> Dict[str, Any]:
    settings_rows = _sb_request("settings?select=*") or []
    cats = _sb_request("categories?select=id,name,is_default&order=is_default.desc,name.asc") or []
    settings_map = {r["key"]: r["value"] for r in settings_rows}
    return {
        "primary_user": PRIMARY_USER,
        "members": HOUSE_MEMBERS,
        "monthly_budget": float(settings_map.get("monthly_budget", "12000")),
        "default_shared_among": json.loads(
            settings_map.get("default_shared_among", json.dumps(HOUSE_MEMBERS))
        ),
        "categories": [
            {"id": int(c["id"]), "name": c["name"], "is_default": bool(c["is_default"])} for c in cats
        ],
    }


def update_settings(payload: SettingsUpdate) -> Dict[str, Any]:
    rows = []
    if payload.monthly_budget is not None:
        rows.append({"key": "monthly_budget", "value": str(round(payload.monthly_budget, 2))})
    if payload.default_shared_among is not None:
        rows.append({"key": "default_shared_among", "value": json.dumps(payload.default_shared_among)})
    if rows:
        _sb_request(
            "settings?on_conflict=key",
            method="POST",
            body=rows,
            extra_headers={"Prefer": "resolution=merge-duplicates"},
        )
    return get_settings()


def add_category(payload: CategoryCreate) -> Dict[str, Any]:
    encoded = urllib.parse.quote(payload.name)
    existing = _sb_request(f"categories?name=ilike.{encoded}&select=id") or []
    if existing:
        raise ValueError(f"Category '{payload.name}' already exists.")
    created = _sb_request(
        "categories",
        method="POST",
        body={"name": payload.name, "is_default": False},
        extra_headers={"Prefer": "return=representation"},
    )[0]
    return {"id": int(created["id"]), "name": created["name"], "is_default": False}


def delete_category(category_id: int) -> bool:
    rows = _sb_request(f"categories?id=eq.{category_id}&select=is_default") or []
    if not rows:
        return False
    if rows[0]["is_default"]:
        raise ValueError("Default categories cannot be deleted.")
    _sb_request(f"categories?id=eq.{category_id}", method="DELETE")
    return True


def clear_all_data() -> None:
    _sb_request("expenses?id=gt.0", method="DELETE")


def reset_to_sample_data() -> None:
    clear_all_data()
    all_four = list(HOUSE_MEMBERS)
    sample_items: List[Dict[str, Any]] = [
        {"name": "House Rent - August", "total_amount": 16000, "date": "2026-08-03", "category": "Rent", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "notes": "Monthly 2BHK rental share", "settled": {"Vaishali": "2026-08-05"}},
        {"name": "Supermarket Groceries", "total_amount": 3200, "date": "2026-08-10", "category": "Groceries", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "notes": "Rice, oil, vegetables, dairy", "settled": {"Vaishali": "2026-08-12", "Kaviya": "2026-08-12", "Elakiya": "2026-08-13"}},
        {"name": "TNEB Electricity Bill", "total_amount": 1800, "date": "2026-08-16", "category": "Electricity", "paid_by": "Kaviya", "expense_type": "shared", "shared_among": all_four, "settled": {"Kaviya": "2026-08-18"}},
        {"name": "ACT Fibernet Wi-Fi", "total_amount": 1000, "date": "2026-08-20", "category": "Internet", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-08-22", "Kaviya": "2026-08-22", "Elakiya": "2026-08-23"}},
        {"name": "Skincare & Pharmacy", "total_amount": 650, "date": "2026-08-24", "category": "Personal", "paid_by": "Swathi", "expense_type": "personal", "shared_among": ["Swathi"], "notes": "Personal care essentials"},

        {"name": "House Rent - September", "total_amount": 16000, "date": "2026-09-03", "category": "Rent", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-09-04"}},
        {"name": "Monthly Pantry & Produce", "total_amount": 3600, "date": "2026-09-09", "category": "Groceries", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-09-11", "Kaviya": "2026-09-12", "Elakiya": "2026-09-12"}},
        {"name": "Indane Cooking Gas Cylinder", "total_amount": 920, "date": "2026-09-14", "category": "Gas", "paid_by": "Elakiya", "expense_type": "shared", "shared_among": all_four, "settled": {"Elakiya": "2026-09-15"}},
        {"name": "Weekend Biryani & Dinner", "total_amount": 1400, "date": "2026-09-19", "category": "Food", "paid_by": "Kaviya", "expense_type": "shared", "shared_among": all_four, "settled": {"Kaviya": "2026-09-20"}},
        {"name": "Metro Card Recharge & Books", "total_amount": 950, "date": "2026-09-25", "category": "Personal", "paid_by": "Swathi", "expense_type": "personal", "shared_among": ["Swathi"]},

        {"name": "House Rent - October", "total_amount": 16000, "date": "2026-10-03", "category": "Rent", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-10-05"}},
        {"name": "Electricity Bill - October", "total_amount": 2200, "date": "2026-10-11", "category": "Electricity", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-10-14"}},
        {"name": "Groceries & Fresh Fruits", "total_amount": 2800, "date": "2026-10-14", "category": "Groceries", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-10-16", "Kaviya": "2026-10-17"}},
        {"name": "Drinking Water Cans & Cleaning", "total_amount": 1100, "date": "2026-10-20", "category": "Cleaning", "paid_by": "Elakiya", "expense_type": "shared", "shared_among": all_four, "settled": {"Elakiya": "2026-10-22"}},
        {"name": "ACT Fibernet Wi-Fi", "total_amount": 1000, "date": "2026-10-22", "category": "Internet", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "settled": {"Vaishali": "2026-10-23", "Kaviya": "2026-10-24", "Elakiya": "2026-10-24"}},
        {"name": "Diwali Outfit Accessories", "total_amount": 1250, "date": "2026-10-28", "category": "Personal", "paid_by": "Swathi", "expense_type": "personal", "shared_among": ["Swathi"]},

        {"name": "House Rent - November", "total_amount": 16000, "date": "2026-11-03", "category": "Rent", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "notes": "Paid via UPI on 4th", "settled": {"Vaishali": "2026-11-04"}},
        {"name": "Monthly Groceries & Staples", "total_amount": 2400, "date": "2026-11-07", "category": "Groceries", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "notes": "BigBasket monthly order", "settled": {"Vaishali": "2026-11-09"}},
        {"name": "Electricity Bill - November", "total_amount": 2000, "date": "2026-11-12", "category": "Electricity", "paid_by": "Vaishali", "expense_type": "shared", "shared_among": all_four, "notes": "AC & geyser usage"},
        {"name": "Maid & House Cleaning Supplies", "total_amount": 1200, "date": "2026-11-14", "category": "Cleaning", "paid_by": "Kaviya", "expense_type": "shared", "shared_among": all_four},
        {"name": "ACT Fibernet Wi-Fi", "total_amount": 1000, "date": "2026-11-18", "category": "Internet", "paid_by": "Swathi", "expense_type": "shared", "shared_among": all_four, "settled": {"Kaviya": "2026-11-19"}},
        {"name": "Drinking Water & Kitchen Gas", "total_amount": 1000, "date": "2026-11-20", "category": "Water", "paid_by": "Elakiya", "expense_type": "shared", "shared_among": all_four, "split_type": "custom_percentage", "custom_values": {"Swathi": 25, "Vaishali": 25, "Kaviya": 25, "Elakiya": 25}},
        {"name": "Team Lunch & Coffee", "total_amount": 1500, "date": "2026-11-22", "category": "Food", "paid_by": "Swathi", "expense_type": "shared", "shared_among": ["Swathi", "Vaishali", "Kaviya"], "split_type": "custom_amount", "custom_values": {"Swathi": 600, "Vaishali": 450, "Kaviya": 450}, "notes": "Weekend cafe order (Elakiya was away)"},
        {"name": "Personal Headphones & Coffee Mug", "total_amount": 800, "date": "2026-11-24", "category": "Personal", "paid_by": "Swathi", "expense_type": "personal", "shared_among": ["Swathi"], "notes": "Bought for desk setup"},
    ]
    for item in sample_items:
        exp = create_expense(
            ExpenseCreate(
                name=item["name"],
                total_amount=item["total_amount"],
                date=item["date"],
                category=item["category"],
                paid_by=item["paid_by"],
                expense_type=item["expense_type"],
                shared_among=item["shared_among"],
                split_type=item.get("split_type", "equal"),
                custom_values=item.get("custom_values", {}),
                notes=item.get("notes", ""),
            )
        )
        settled_map = item.get("settled", {})
        for s in exp["settlements"]:
            pd = settled_map.get(s["other_member"])
            if pd:
                st = "paid" if s["direction"] == "payable" else "received"
                update_settlement_status(s["id"], SettlementAction(status=st, payment_date=pd))

