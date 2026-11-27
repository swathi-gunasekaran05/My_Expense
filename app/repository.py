from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import supabase_backend
from .calculations import compute_expense_breakdown
from .database import get_connection, seed_sample_data
from .models import (
    DEFAULT_CATEGORIES,
    HOUSE_MEMBERS,
    PRIMARY_USER,
    CategoryCreate,
    ExpenseCreate,
    ExpenseUpdate,
    SettlementAction,
    SettingsUpdate,
)

MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _use_supabase() -> bool:
    return not bool(os.environ.get("MY_EXPENSE_DB_PATH"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_str() -> str:
    return date.today().isoformat()


def _build_date_filter(year: Optional[str], month: Optional[str], alias: str = "e") -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if year and year != "all":
        clauses.append(f"substr({alias}.date, 1, 4) = ?")
        params.append(year)
    if month and month != "all":
        month_padded = month.zfill(2)
        clauses.append(f"substr({alias}.date, 6, 2) = ?")
        params.append(month_padded)
    return (" AND ".join(clauses), params)


def _derive_my_payment_status(expense_row: sqlite3.Row, settlements: List[sqlite3.Row]) -> str:
    if expense_row["expense_type"] == "personal":
        return "Personal"
    if expense_row["paid_by"] == PRIMARY_USER:
        if not settlements:
            return "Settled"
        statuses = [s["status"] for s in settlements]
        if all(st == "received" for st in statuses):
            return "All Received"
        if any(st == "received" for st in statuses):
            return "Partially Received"
        return "Owed to Me"
    if float(expense_row["swathi_share"]) <= 0:
        return "Not Involved"
    if settlements and all(s["status"] == "paid" for s in settlements):
        return "Paid"
    return "Pending Pay"


def _serialize_expense(row: sqlite3.Row, settlements: List[sqlite3.Row]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "total_amount": round(float(row["total_amount"]), 2),
        "date": row["date"],
        "category": row["category"],
        "paid_by": row["paid_by"],
        "expense_type": row["expense_type"],
        "split_type": row["split_type"],
        "shared_among": json.loads(row["shared_among"]),
        "split_details": json.loads(row["split_details"]),
        "swathi_share": round(float(row["swathi_share"]), 2),
        "notes": row["notes"],
        "my_payment_status": _derive_my_payment_status(row, settlements),
        "settlements": [
            {
                "id": s["id"],
                "direction": s["direction"],
                "other_member": s["other_member"],
                "amount": round(float(s["amount"]), 2),
                "status": s["status"],
                "payment_date": s["payment_date"],
            }
            for s in settlements
        ],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_settlements_by_expense(
    conn: sqlite3.Connection, expense_ids: List[int]
) -> Dict[int, List[sqlite3.Row]]:
    if not expense_ids:
        return {}
    placeholders = ",".join("?" for _ in expense_ids)
    rows = conn.execute(
        f"SELECT * FROM settlements WHERE expense_id IN ({placeholders}) ORDER BY id ASC",
        expense_ids,
    ).fetchall()
    grouped: Dict[int, List[sqlite3.Row]] = {eid: [] for eid in expense_ids}
    for r in rows:
        grouped[r["expense_id"]].append(r)
    return grouped


def create_expense(payload: ExpenseCreate) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.create_expense(payload)
    computed = compute_expense_breakdown(
        total_amount=payload.total_amount,
        paid_by=payload.paid_by,
        expense_type=payload.expense_type,
        shared_among=payload.shared_among,
        split_type=payload.split_type,
        custom_values=payload.custom_values,
    )
    now = _now_iso()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, is_default) VALUES (?, 0)",
            (payload.category,),
        )
        cur = conn.execute(
            """
            INSERT INTO expenses (
                name, total_amount, date, category, paid_by, expense_type,
                split_type, shared_among, split_details, swathi_share, notes,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name,
                round(payload.total_amount, 2),
                payload.date,
                payload.category,
                computed.paid_by,
                computed.expense_type,
                computed.split_type,
                json.dumps(computed.shared_among),
                json.dumps(computed.split_details),
                computed.swathi_share,
                payload.notes,
                now,
                now,
            ),
        )
        expense_id = int(cur.lastrowid)
        for draft in computed.settlements:
            conn.execute(
                """
                INSERT INTO settlements (
                    expense_id, direction, other_member, amount, status, payment_date,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', NULL, ?, ?)
                """,
                (expense_id, draft.direction, draft.other_member, draft.amount, now, now),
            )
        conn.commit()
        return get_expense(expense_id, conn=conn)  # type: ignore[return-value]
    finally:
        conn.close()


def get_expense(expense_id: int, conn: Optional[sqlite3.Connection] = None) -> Optional[Dict[str, Any]]:
    if conn is None and _use_supabase():
        return supabase_backend.get_expense(expense_id)
    own_conn = conn is None
    db = conn or get_connection()
    try:
        row = db.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()
        if not row:
            return None
        settlements = db.execute(
            "SELECT * FROM settlements WHERE expense_id = ? ORDER BY id ASC",
            (expense_id,),
        ).fetchall()
        return _serialize_expense(row, settlements)
    finally:
        if own_conn:
            db.close()


def update_expense(expense_id: int, payload: ExpenseUpdate) -> Optional[Dict[str, Any]]:
    if _use_supabase():
        return supabase_backend.update_expense(expense_id, payload)
    computed = compute_expense_breakdown(
        total_amount=payload.total_amount,
        paid_by=payload.paid_by,
        expense_type=payload.expense_type,
        shared_among=payload.shared_among,
        split_type=payload.split_type,
        custom_values=payload.custom_values,
    )
    now = _now_iso()
    conn = get_connection()
    try:
        existing = conn.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()
        if not existing:
            return None

        old_settlements = conn.execute(
            "SELECT * FROM settlements WHERE expense_id = ?", (expense_id,)
        ).fetchall()
        old_lookup: Dict[Tuple[str, str], sqlite3.Row] = {
            (s["direction"], s["other_member"]): s for s in old_settlements
        }

        conn.execute(
            "INSERT OR IGNORE INTO categories (name, is_default) VALUES (?, 0)",
            (payload.category,),
        )
        conn.execute(
            """
            UPDATE expenses
            SET name = ?, total_amount = ?, date = ?, category = ?, paid_by = ?,
                expense_type = ?, split_type = ?, shared_among = ?, split_details = ?,
                swathi_share = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.name,
                round(payload.total_amount, 2),
                payload.date,
                payload.category,
                computed.paid_by,
                computed.expense_type,
                computed.split_type,
                json.dumps(computed.shared_among),
                json.dumps(computed.split_details),
                computed.swathi_share,
                payload.notes,
                now,
                expense_id,
            ),
        )

        conn.execute("DELETE FROM settlements WHERE expense_id = ?", (expense_id,))
        for draft in computed.settlements:
            prev = old_lookup.get((draft.direction, draft.other_member))
            if prev and abs(float(prev["amount"]) - draft.amount) < 0.01:
                status = prev["status"]
                payment_date = prev["payment_date"]
            else:
                status = "pending"
                payment_date = None
            conn.execute(
                """
                INSERT INTO settlements (
                    expense_id, direction, other_member, amount, status, payment_date,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    expense_id,
                    draft.direction,
                    draft.other_member,
                    draft.amount,
                    status,
                    payment_date,
                    now,
                    now,
                ),
            )
        conn.commit()
        return get_expense(expense_id, conn=conn)
    finally:
        conn.close()


def delete_expense(expense_id: int) -> bool:
    if _use_supabase():
        return supabase_backend.delete_expense(expense_id)
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_expenses(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    category: Optional[str] = None,
    paid_by: Optional[str] = None,
    expense_type: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    if _use_supabase():
        return supabase_backend.list_expenses(
            year=year,
            month=month,
            category=category,
            paid_by=paid_by,
            expense_type=expense_type,
            search=search,
        )
    clauses: List[str] = []
    params: List[Any] = []

    date_clause, date_params = _build_date_filter(year, month, alias="e")
    if date_clause:
        clauses.append(date_clause)
        params.extend(date_params)

    if category and category != "all":
        clauses.append("e.category = ?")
        params.append(category)
    if paid_by and paid_by != "all":
        clauses.append("e.paid_by = ?")
        params.append(paid_by)
    if expense_type and expense_type != "all":
        clauses.append("e.expense_type = ?")
        params.append(expense_type)
    if search and search.strip():
        clauses.append("(LOWER(e.name) LIKE ? OR LOWER(e.category) LIKE ? OR LOWER(e.notes) LIKE ?)")
        pattern = f"%{search.strip().lower()}%"
        params.extend([pattern, pattern, pattern])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = get_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM expenses e {where_sql} ORDER BY e.date DESC, e.id DESC",
            params,
        ).fetchall()
        grouped = _fetch_settlements_by_expense(conn, [r["id"] for r in rows])
        return [_serialize_expense(r, grouped.get(r["id"], [])) for r in rows]
    finally:
        conn.close()


def list_settlements(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    member: Optional[str] = None,
) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.list_settlements(
            year=year, month=month, direction=direction, status=status, member=member
        )
    clauses: List[str] = []
    params: List[Any] = []

    date_clause, date_params = _build_date_filter(year, month, alias="e")
    if date_clause:
        clauses.append(date_clause)
        params.extend(date_params)

    if direction and direction != "all":
        clauses.append("s.direction = ?")
        params.append(direction)
    if member and member != "all":
        clauses.append("s.other_member = ?")
        params.append(member)
    if status and status != "all":
        if status == "settled":
            clauses.append("s.status IN ('paid', 'received')")
        else:
            clauses.append("s.status = ?")
            params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT
                s.id, s.expense_id, s.direction, s.other_member, s.amount,
                s.status, s.payment_date, s.created_at, s.updated_at,
                e.name AS expense_name, e.date AS expense_date,
                e.category AS expense_category, e.total_amount AS expense_total,
                e.paid_by AS expense_paid_by
            FROM settlements s
            JOIN expenses e ON e.id = s.expense_id
            {where_sql}
            ORDER BY
                CASE WHEN s.status = 'pending' THEN 0 ELSE 1 END,
                e.date DESC,
                s.id DESC
            """,
            params,
        ).fetchall()

        # Also compute Swathi's overall summary for the selected date range (unfiltered by status/direction)
        summary_clause, summary_params = _build_date_filter(year, month, alias="e")
        summary_where = f"WHERE {summary_clause}" if summary_clause else ""
        all_rows = conn.execute(
            f"""
            SELECT s.direction, s.other_member, s.amount, s.status
            FROM settlements s
            JOIN expenses e ON e.id = s.expense_id
            {summary_where}
            """,
            summary_params,
        ).fetchall()

        pending_to_pay = 0.0
        pending_receivable = 0.0
        total_paid = 0.0
        total_received = 0.0
        by_member: Dict[str, Dict[str, float]] = {
            m: {"i_owe": 0.0, "owes_me": 0.0, "net": 0.0}
            for m in HOUSE_MEMBERS
            if m != PRIMARY_USER
        }

        for r in all_rows:
            amt = float(r["amount"])
            m = r["other_member"]
            if r["direction"] == "payable":
                if r["status"] == "pending":
                    pending_to_pay += amt
                    if m in by_member:
                        by_member[m]["i_owe"] += amt
                elif r["status"] == "paid":
                    total_paid += amt
            elif r["direction"] == "receivable":
                if r["status"] == "pending":
                    pending_receivable += amt
                    if m in by_member:
                        by_member[m]["owes_me"] += amt
                elif r["status"] == "received":
                    total_received += amt

        member_balances = []
        for m, vals in by_member.items():
            i_owe = round(vals["i_owe"], 2)
            owes_me = round(vals["owes_me"], 2)
            member_balances.append(
                {
                    "member": m,
                    "i_owe": i_owe,
                    "owes_me": owes_me,
                    "net": round(owes_me - i_owe, 2),
                }
            )

        items = [
            {
                "id": r["id"],
                "expense_id": r["expense_id"],
                "expense_name": r["expense_name"],
                "expense_date": r["expense_date"],
                "expense_category": r["expense_category"],
                "expense_total": round(float(r["expense_total"]), 2),
                "direction": r["direction"],
                "other_member": r["other_member"],
                "amount": round(float(r["amount"]), 2),
                "status": r["status"],
                "payment_date": r["payment_date"],
            }
            for r in rows
        ]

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
    finally:
        conn.close()


def update_settlement_status(
    settlement_id: int, action: SettlementAction
) -> Optional[Dict[str, Any]]:
    if _use_supabase():
        return supabase_backend.update_settlement_status(settlement_id, action)
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM settlements WHERE id = ?", (settlement_id,)
        ).fetchone()
        if not row:
            return None

        direction = row["direction"]
        if action.status == "paid" and direction != "payable":
            raise ValueError("Only payable settlements can be marked as Paid.")
        if action.status == "received" and direction != "receivable":
            raise ValueError("Only receivable settlements can be marked as Received.")

        if action.status == "pending":
            payment_date = None
        else:
            payment_date = action.payment_date or _today_str()

        now = _now_iso()
        conn.execute(
            """
            UPDATE settlements
            SET status = ?, payment_date = ?, updated_at = ?
            WHERE id = ?
            """,
            (action.status, payment_date, now, settlement_id),
        )
        conn.commit()

        updated = conn.execute(
            """
            SELECT s.*, e.name AS expense_name, e.date AS expense_date,
                   e.category AS expense_category, e.total_amount AS expense_total
            FROM settlements s
            JOIN expenses e ON e.id = s.expense_id
            WHERE s.id = ?
            """,
            (settlement_id,),
        ).fetchone()
        return {
            "id": updated["id"],
            "expense_id": updated["expense_id"],
            "expense_name": updated["expense_name"],
            "expense_date": updated["expense_date"],
            "expense_category": updated["expense_category"],
            "expense_total": round(float(updated["expense_total"]), 2),
            "direction": updated["direction"],
            "other_member": updated["other_member"],
            "amount": round(float(updated["amount"]), 2),
            "status": updated["status"],
            "payment_date": updated["payment_date"],
        }
    finally:
        conn.close()


def get_available_periods(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    own = conn is None
    db = conn or get_connection()
    try:
        rows = db.execute(
            "SELECT DISTINCT substr(date, 1, 7) AS ym FROM expenses ORDER BY ym DESC"
        ).fetchall()
        months = [r["ym"] for r in rows if r["ym"]]
        years = sorted({ym[:4] for ym in months}, reverse=True)
        current_ym = _today_str()[:7]
        if current_ym[:4] not in years:
            years.insert(0, current_ym[:4])
        latest_ym = months[0] if months else current_ym
        return {
            "months": months,
            "years": years,
            "default_year": latest_ym[:4],
            "default_month": latest_ym[5:7],
        }
    finally:
        if own:
            db.close()


def get_dashboard_summary(year: Optional[str] = None, month: Optional[str] = None) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.get_dashboard_summary(year=year, month=month)
    conn = get_connection()
    try:
        periods = get_available_periods(conn)
        sel_year = year or periods["default_year"]
        sel_month = month or periods["default_month"]

        date_clause, date_params = _build_date_filter(sel_year, sel_month, alias="e")
        where_sql = f"WHERE {date_clause}" if date_clause else ""

        exp_rows = conn.execute(
            f"SELECT * FROM expenses e {where_sql} ORDER BY e.date DESC, e.id DESC",
            date_params,
        ).fetchall()

        total_shared = 0.0
        total_personal = 0.0
        category_totals: Dict[str, float] = {}

        for r in exp_rows:
            share = float(r["swathi_share"])
            if r["expense_type"] == "shared":
                total_shared += share
            else:
                total_personal += share
            if share > 0:
                cat = r["category"]
                category_totals[cat] = category_totals.get(cat, 0.0) + share

        total_spending = total_shared + total_personal

        # Pending settlements for the selected period
        settle_rows = conn.execute(
            f"""
            SELECT s.direction, s.amount, s.status
            FROM settlements s
            JOIN expenses e ON e.id = s.expense_id
            {where_sql}
            """,
            date_params,
        ).fetchall()

        period_pending_to_pay = 0.0
        period_others_owe_me = 0.0
        for s in settle_rows:
            if s["status"] == "pending":
                if s["direction"] == "payable":
                    period_pending_to_pay += float(s["amount"])
                elif s["direction"] == "receivable":
                    period_others_owe_me += float(s["amount"])

        # Overall pending settlements across all time (so Swathi never misses older unpaid items)
        overall_rows = conn.execute(
            "SELECT direction, SUM(amount) AS total FROM settlements WHERE status = 'pending' GROUP BY direction"
        ).fetchall()
        overall_payable = 0.0
        overall_receivable = 0.0
        for ov in overall_rows:
            if ov["direction"] == "payable":
                overall_payable = float(ov["total"] or 0.0)
            elif ov["direction"] == "receivable":
                overall_receivable = float(ov["total"] or 0.0)

        # Recent expenses (up to 6) for selected period
        recent_rows = exp_rows[:6]
        grouped = _fetch_settlements_by_expense(conn, [r["id"] for r in recent_rows])
        recent_expenses = [_serialize_expense(r, grouped.get(r["id"], [])) for r in recent_rows]

        # Pending settlements preview (up to 6)
        pending_preview_rows = conn.execute(
            """
            SELECT s.id, s.expense_id, s.direction, s.other_member, s.amount,
                   s.status, s.payment_date, e.name AS expense_name, e.date AS expense_date
            FROM settlements s
            JOIN expenses e ON e.id = s.expense_id
            WHERE s.status = 'pending'
            ORDER BY e.date DESC, s.id DESC
            LIMIT 6
            """
        ).fetchall()

        budget_row = conn.execute(
            "SELECT value FROM settings WHERE key = 'monthly_budget'"
        ).fetchone()
        monthly_budget = float(budget_row["value"]) if budget_row else 12000.0

        categories_sorted = [
            {
                "category": cat,
                "amount": round(amt, 2),
                "percentage": round((amt / total_spending) * 100, 1) if total_spending > 0 else 0.0,
            }
            for cat, amt in sorted(category_totals.items(), key=lambda x: x[1], reverse=True)
        ]

        return {
            "filter": {"year": sel_year, "month": sel_month},
            "periods": periods,
            "cards": {
                "total_monthly_spending": round(total_spending, 2),
                "total_shared_expenses": round(total_shared, 2),
                "pending_amount_to_pay": round(period_pending_to_pay, 2),
                "amount_others_owe_me": round(period_others_owe_me, 2),
                "total_personal_expenses": round(total_personal, 2),
                "overall_pending_to_pay": round(overall_payable, 2),
                "overall_others_owe_me": round(overall_receivable, 2),
            },
            "monthly_budget": round(monthly_budget, 2),
            "category_breakdown": categories_sorted,
            "recent_expenses": recent_expenses,
            "pending_settlements": [
                {
                    "id": p["id"],
                    "expense_id": p["expense_id"],
                    "expense_name": p["expense_name"],
                    "expense_date": p["expense_date"],
                    "direction": p["direction"],
                    "other_member": p["other_member"],
                    "amount": round(float(p["amount"]), 2),
                    "status": p["status"],
                }
                for p in pending_preview_rows
            ],
        }
    finally:
        conn.close()


def get_analytics(year: Optional[str] = None, month: Optional[str] = None) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.get_analytics(year=year, month=month)
    conn = get_connection()
    try:
        periods = get_available_periods(conn)
        sel_year = year or periods["default_year"]
        sel_month = month or periods["default_month"]

        date_clause, date_params = _build_date_filter(sel_year, sel_month, alias="e")
        where_sql = f"WHERE {date_clause}" if date_clause else ""

        rows = conn.execute(
            f"SELECT category, expense_type, swathi_share FROM expenses e {where_sql}",
            date_params,
        ).fetchall()

        cat_map: Dict[str, Dict[str, Any]] = {}
        total_spending = 0.0
        for r in rows:
            share = float(r["swathi_share"])
            if share <= 0:
                continue
            cat = r["category"]
            if cat not in cat_map:
                cat_map[cat] = {
                    "category": cat,
                    "amount": 0.0,
                    "shared_amount": 0.0,
                    "personal_amount": 0.0,
                    "count": 0,
                }
            cat_map[cat]["amount"] += share
            if r["expense_type"] == "shared":
                cat_map[cat]["shared_amount"] += share
            else:
                cat_map[cat]["personal_amount"] += share
            cat_map[cat]["count"] += 1
            total_spending += share

        category_breakdown = []
        for item in sorted(cat_map.values(), key=lambda x: x["amount"], reverse=True):
            amt = round(item["amount"], 2)
            pct = round((amt / total_spending) * 100, 1) if total_spending > 0 else 0.0
            category_breakdown.append(
                {
                    "category": item["category"],
                    "amount": amt,
                    "shared_amount": round(item["shared_amount"], 2),
                    "personal_amount": round(item["personal_amount"], 2),
                    "percentage": pct,
                    "count": item["count"],
                }
            )

        highest_category = category_breakdown[0] if category_breakdown else None
        lowest_category = category_breakdown[-1] if category_breakdown else None

        # Monthly series for selected year (or all years if year == 'all', group by YYYY-MM)
        if sel_year != "all":
            year_rows = conn.execute(
                """
                SELECT substr(date, 6, 2) AS m, expense_type, SUM(swathi_share) AS total
                FROM expenses
                WHERE substr(date, 1, 4) = ?
                GROUP BY m, expense_type
                ORDER BY m ASC
                """,
                (sel_year,),
            ).fetchall()

            month_buckets: Dict[str, Dict[str, float]] = {
                f"{i:02d}": {"shared": 0.0, "personal": 0.0} for i in range(1, 13)
            }
            for yr in year_rows:
                m_key = yr["m"]
                if m_key in month_buckets:
                    month_buckets[m_key][yr["expense_type"]] += float(yr["total"] or 0.0)

            monthly_series = []
            for i in range(1, 13):
                m_key = f"{i:02d}"
                sh = round(month_buckets[m_key]["shared"], 2)
                pe = round(month_buckets[m_key]["personal"], 2)
                monthly_series.append(
                    {
                        "period": f"{sel_year}-{m_key}",
                        "month": m_key,
                        "label": MONTH_NAMES[i - 1],
                        "shared_spending": sh,
                        "personal_spending": pe,
                        "total_spending": round(sh + pe, 2),
                    }
                )
        else:
            all_rows = conn.execute(
                """
                SELECT substr(date, 1, 7) AS ym, expense_type, SUM(swathi_share) AS total
                FROM expenses
                GROUP BY ym, expense_type
                ORDER BY ym ASC
                """
            ).fetchall()
            ym_buckets: Dict[str, Dict[str, float]] = {}
            for ar in all_rows:
                ym = ar["ym"]
                if ym not in ym_buckets:
                    ym_buckets[ym] = {"shared": 0.0, "personal": 0.0}
                ym_buckets[ym][ar["expense_type"]] += float(ar["total"] or 0.0)

            monthly_series = []
            for ym in sorted(ym_buckets.keys()):
                sh = round(ym_buckets[ym]["shared"], 2)
                pe = round(ym_buckets[ym]["personal"], 2)
                m_idx = int(ym[5:7]) - 1
                monthly_series.append(
                    {
                        "period": ym,
                        "month": ym[5:7],
                        "label": f"{MONTH_NAMES[m_idx]} {ym[2:4]}",
                        "shared_spending": sh,
                        "personal_spending": pe,
                        "total_spending": round(sh + pe, 2),
                    }
                )

        # Month-to-month comparison
        previous_total: Optional[float] = None
        mom_change_amount: Optional[float] = None
        mom_change_pct: Optional[float] = None
        previous_label: Optional[str] = None

        if sel_year != "all" and sel_month != "all":
            m_int = int(sel_month)
            y_int = int(sel_year)
            prev_m = 12 if m_int == 1 else m_int - 1
            prev_y = y_int - 1 if m_int == 1 else y_int
            prev_ym = f"{prev_y}-{prev_m:02d}"
            previous_label = f"{MONTH_NAMES[prev_m - 1]} {prev_y}"
            prev_row = conn.execute(
                "SELECT SUM(swathi_share) AS total FROM expenses WHERE substr(date, 1, 7) = ?",
                (prev_ym,),
            ).fetchone()
            previous_total = round(float(prev_row["total"] or 0.0), 2)
            mom_change_amount = round(total_spending - previous_total, 2)
            if previous_total > 0:
                mom_change_pct = round((mom_change_amount / previous_total) * 100, 1)

        return {
            "filter": {"year": sel_year, "month": sel_month},
            "periods": periods,
            "total_spending": round(total_spending, 2),
            "previous_period": {
                "label": previous_label,
                "total": previous_total,
                "change_amount": mom_change_amount,
                "change_pct": mom_change_pct,
            },
            "highest_category": highest_category,
            "lowest_category": lowest_category,
            "category_breakdown": category_breakdown,
            "monthly_series": monthly_series,
        }
    finally:
        conn.close()


def get_settings() -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.get_settings()
    conn = get_connection()
    try:
        cats = conn.execute(
            "SELECT id, name, is_default FROM categories ORDER BY is_default DESC, name ASC"
        ).fetchall()
        settings_rows = conn.execute("SELECT key, value FROM settings").fetchall()
        settings_map = {r["key"]: r["value"] for r in settings_rows}
        return {
            "primary_user": PRIMARY_USER,
            "members": HOUSE_MEMBERS,
            "monthly_budget": float(settings_map.get("monthly_budget", "12000")),
            "default_shared_among": json.loads(
                settings_map.get("default_shared_among", json.dumps(HOUSE_MEMBERS))
            ),
            "categories": [
                {"id": c["id"], "name": c["name"], "is_default": bool(c["is_default"])}
                for c in cats
            ],
        }
    finally:
        conn.close()


def update_settings(payload: SettingsUpdate) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.update_settings(payload)
    conn = get_connection()
    try:
        if payload.monthly_budget is not None:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('monthly_budget', ?)",
                (str(round(payload.monthly_budget, 2)),),
            )
        if payload.default_shared_among is not None:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('default_shared_among', ?)",
                (json.dumps(payload.default_shared_among),),
            )
        conn.commit()
    finally:
        conn.close()
    return get_settings()


def add_category(payload: CategoryCreate) -> Dict[str, Any]:
    if _use_supabase():
        return supabase_backend.add_category(payload)
    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT id FROM categories WHERE LOWER(name) = LOWER(?)", (payload.name,)
        ).fetchone()
        if existing:
            raise ValueError(f"Category '{payload.name}' already exists.")
        cur = conn.execute(
            "INSERT INTO categories (name, is_default) VALUES (?, 0)", (payload.name,)
        )
        conn.commit()
        return {"id": cur.lastrowid, "name": payload.name, "is_default": False}
    finally:
        conn.close()


def delete_category(category_id: int) -> bool:
    if _use_supabase():
        return supabase_backend.delete_category(category_id)
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT is_default FROM categories WHERE id = ?", (category_id,)
        ).fetchone()
        if not row:
            return False
        if row["is_default"]:
            raise ValueError("Default categories cannot be deleted.")
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def reset_to_sample_data() -> None:
    if _use_supabase():
        supabase_backend.reset_to_sample_data()
        return
    conn = get_connection()
    try:
        conn.execute("DELETE FROM settlements")
        conn.execute("DELETE FROM expenses")
        conn.execute("DELETE FROM categories WHERE is_default = 0")
        for cat in DEFAULT_CATEGORIES:
            conn.execute("INSERT OR IGNORE INTO categories (name, is_default) VALUES (?, 1)", (cat,))
        conn.execute("UPDATE settings SET value = '0' WHERE key = 'seeded'")
        conn.commit()
        seed_sample_data(conn)
    finally:
        conn.close()


def clear_all_data() -> None:
    if _use_supabase():
        supabase_backend.clear_all_data()
        return
    conn = get_connection()
    try:
        conn.execute("DELETE FROM settlements")
        conn.execute("DELETE FROM expenses")
        conn.execute("UPDATE settings SET value = '1' WHERE key = 'seeded'")
        conn.commit()
    finally:
        conn.close()


def export_expenses_csv(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    category: Optional[str] = None,
    paid_by: Optional[str] = None,
    expense_type: Optional[str] = None,
    search: Optional[str] = None,
) -> bytes:
    expenses = list_expenses(
        year=year,
        month=month,
        category=category,
        paid_by=paid_by,
        expense_type=expense_type,
        search=search,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Date",
            "Expense Name",
            "Category",
            "Expense Type",
            "Total Bill (INR)",
            "Paid By",
            "Split Type",
            "Shared Among",
            "My Share (INR)",
            "My Payment Status",
            "Notes",
        ]
    )
    total_share = 0.0
    for exp in expenses:
        total_share += exp["swathi_share"]
        writer.writerow(
            [
                exp["date"],
                exp["name"],
                exp["category"],
                "Shared Expense" if exp["expense_type"] == "shared" else "Personal Expense",
                f"{exp['total_amount']:.2f}",
                exp["paid_by"],
                exp["split_type"].replace("_", " ").title(),
                ", ".join(exp["shared_among"]),
                f"{exp['swathi_share']:.2f}",
                exp["my_payment_status"],
                exp["notes"],
            ]
        )
    writer.writerow(["", "", "", "", "", "", "", "TOTAL MY SPENDING", f"{total_share:.2f}", "", ""])
    return buf.getvalue().encode("utf-8-sig")


def export_expenses_xlsx(
    *,
    year: Optional[str] = None,
    month: Optional[str] = None,
    category: Optional[str] = None,
    paid_by: Optional[str] = None,
    expense_type: Optional[str] = None,
    search: Optional[str] = None,
) -> bytes:
    expenses = list_expenses(
        year=year,
        month=month,
        category=category,
        paid_by=paid_by,
        expense_type=expense_type,
        search=search,
    )
    settlements_data = list_settlements(year=year, month=month)

    wb = Workbook()
    ws = wb.active
    ws.title = "My Expense History"

    header_fill = PatternFill(start_color="6366F1", end_color="6366F1", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    total_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    bold_font = Font(bold=True)
    inr_format = "₹#,##0.00"

    headers = [
        "Date",
        "Expense Name",
        "Category",
        "Expense Type",
        "Total Bill (₹)",
        "Paid By",
        "Split Type",
        "Shared Among",
        "My Share (₹)",
        "My Payment Status",
        "Notes",
    ]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center" if col_idx in (1, 5, 9) else "left")

    total_share = 0.0
    for exp in expenses:
        total_share += exp["swathi_share"]
        ws.append(
            [
                exp["date"],
                exp["name"],
                exp["category"],
                "Shared Expense" if exp["expense_type"] == "shared" else "Personal Expense",
                exp["total_amount"],
                exp["paid_by"],
                exp["split_type"].replace("_", " ").title(),
                ", ".join(exp["shared_among"]),
                exp["swathi_share"],
                exp["my_payment_status"],
                exp["notes"],
            ]
        )
        row_idx = ws.max_row
        ws.cell(row=row_idx, column=5).number_format = inr_format
        ws.cell(row=row_idx, column=9).number_format = inr_format

    total_row_idx = ws.max_row + 1
    ws.cell(row=total_row_idx, column=8, value="Total My Spending").font = bold_font
    total_cell = ws.cell(row=total_row_idx, column=9, value=round(total_share, 2))
    total_cell.font = bold_font
    total_cell.number_format = inr_format
    for col_idx in range(1, len(headers) + 1):
        ws.cell(row=total_row_idx, column=col_idx).fill = total_fill

    for col_idx, col in enumerate(ws.columns, start=1):
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 36)

    # Sheet 2: My Settlements
    ws2 = wb.create_sheet("My Settlements")
    s_headers = [
        "Expense Date",
        "Expense Name",
        "Category",
        "Type",
        "Friend",
        "Amount (₹)",
        "Status",
        "Payment Date",
    ]
    ws2.append(s_headers)
    for col_idx in range(1, len(s_headers) + 1):
        cell = ws2.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for item in settlements_data["items"]:
        ws2.append(
            [
                item["expense_date"],
                item["expense_name"],
                item["expense_category"],
                "I Need to Pay" if item["direction"] == "payable" else "Owes Me",
                item["other_member"],
                item["amount"],
                item["status"].title(),
                item["payment_date"] or "-",
            ]
        )
        ws2.cell(row=ws2.max_row, column=6).number_format = inr_format

    for col_idx, col in enumerate(ws2.columns, start=1):
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws2.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 34)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
