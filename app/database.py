from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .calculations import compute_expense_breakdown
from .models import DEFAULT_CATEGORIES, HOUSE_MEMBERS

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "my_expense_tracker.db"


def get_db_path() -> Path:
    override = os.environ.get("MY_EXPENSE_DB_PATH")
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: Path | None = None, seed: bool = True) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                total_amount REAL NOT NULL,
                date TEXT NOT NULL,
                category TEXT NOT NULL,
                paid_by TEXT NOT NULL,
                expense_type TEXT NOT NULL CHECK (expense_type IN ('shared', 'personal')),
                split_type TEXT NOT NULL CHECK (split_type IN ('equal', 'custom_amount', 'custom_percentage')),
                shared_among TEXT NOT NULL,
                split_details TEXT NOT NULL,
                swathi_share REAL NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                expense_id INTEGER NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('payable', 'receivable')),
                other_member TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'received')),
                payment_date TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (expense_id) REFERENCES expenses(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                is_default INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(date);
            CREATE INDEX IF NOT EXISTS idx_settlements_expense_id ON settlements(expense_id);
            """
        )

        for cat in DEFAULT_CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, is_default) VALUES (?, 1)",
                (cat,),
            )

        default_settings = {
            "monthly_budget": "12000",
            "default_shared_among": json.dumps(HOUSE_MEMBERS),
            "seeded": "0",
        }
        for key, val in default_settings.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, val),
            )

        conn.commit()

        if seed:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'seeded'"
            ).fetchone()
            expense_count = conn.execute("SELECT COUNT(*) AS cnt FROM expenses").fetchone()["cnt"]
            if row and row["value"] == "0" and expense_count == 0:
                seed_sample_data(conn)
    finally:
        conn.close()


def _insert_seed_expense(
    conn: sqlite3.Connection,
    *,
    name: str,
    total_amount: float,
    date: str,
    category: str,
    paid_by: str,
    expense_type: str,
    shared_among: List[str],
    split_type: str = "equal",
    custom_values: Dict[str, float] | None = None,
    notes: str = "",
    settled_members: Dict[str, str] | None = None,
) -> None:
    computed = compute_expense_breakdown(
        total_amount=total_amount,
        paid_by=paid_by,
        expense_type=expense_type,  # type: ignore[arg-type]
        shared_among=shared_among,
        split_type=split_type,  # type: ignore[arg-type]
        custom_values=custom_values or {},
    )
    now = _now_iso()
    cur = conn.execute(
        """
        INSERT INTO expenses (
            name, total_amount, date, category, paid_by, expense_type,
            split_type, shared_among, split_details, swathi_share, notes,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            round(total_amount, 2),
            date,
            category,
            computed.paid_by,
            computed.expense_type,
            computed.split_type,
            json.dumps(computed.shared_among),
            json.dumps(computed.split_details),
            computed.swathi_share,
            notes,
            now,
            now,
        ),
    )
    expense_id = cur.lastrowid
    settled_map = settled_members or {}

    for draft in computed.settlements:
        payment_date = settled_map.get(draft.other_member)
        if payment_date:
            status = "paid" if draft.direction == "payable" else "received"
        else:
            status = "pending"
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


def seed_sample_data(conn: sqlite3.Connection) -> None:
    """Seed realistic rental-house expenses across Aug–Nov 2026."""
    all_four = list(HOUSE_MEMBERS)
    sample_items: List[Dict[str, Any]] = [
        # August 2026
        {
            "name": "House Rent - August",
            "total_amount": 16000,
            "date": "2026-08-03",
            "category": "Rent",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "notes": "Monthly 2BHK rental share",
            "settled_members": {"Vaishali": "2026-08-05"},
        },
        {
            "name": "Supermarket Groceries",
            "total_amount": 3200,
            "date": "2026-08-10",
            "category": "Groceries",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "notes": "Rice, oil, vegetables, dairy",
            "settled_members": {
                "Vaishali": "2026-08-12",
                "Kaviya": "2026-08-12",
                "Elakiya": "2026-08-13",
            },
        },
        {
            "name": "TNEB Electricity Bill",
            "total_amount": 1800,
            "date": "2026-08-16",
            "category": "Electricity",
            "paid_by": "Kaviya",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Kaviya": "2026-08-18"},
        },
        {
            "name": "ACT Fibernet Wi-Fi",
            "total_amount": 1000,
            "date": "2026-08-20",
            "category": "Internet",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {
                "Vaishali": "2026-08-22",
                "Kaviya": "2026-08-22",
                "Elakiya": "2026-08-23",
            },
        },
        {
            "name": "Skincare & Pharmacy",
            "total_amount": 650,
            "date": "2026-08-24",
            "category": "Personal",
            "paid_by": "Swathi",
            "expense_type": "personal",
            "shared_among": ["Swathi"],
            "notes": "Personal care essentials",
        },
        # September 2026
        {
            "name": "House Rent - September",
            "total_amount": 16000,
            "date": "2026-09-03",
            "category": "Rent",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Vaishali": "2026-09-04"},
        },
        {
            "name": "Monthly Pantry & Produce",
            "total_amount": 3600,
            "date": "2026-09-09",
            "category": "Groceries",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {
                "Vaishali": "2026-09-11",
                "Kaviya": "2026-09-12",
                "Elakiya": "2026-09-12",
            },
        },
        {
            "name": "Indane Cooking Gas Cylinder",
            "total_amount": 920,
            "date": "2026-09-14",
            "category": "Gas",
            "paid_by": "Elakiya",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Elakiya": "2026-09-15"},
        },
        {
            "name": "Weekend Biryani & Dinner",
            "total_amount": 1400,
            "date": "2026-09-19",
            "category": "Food",
            "paid_by": "Kaviya",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Kaviya": "2026-09-20"},
        },
        {
            "name": "Metro Card Recharge & Books",
            "total_amount": 950,
            "date": "2026-09-25",
            "category": "Personal",
            "paid_by": "Swathi",
            "expense_type": "personal",
            "shared_among": ["Swathi"],
        },
        # October 2026
        {
            "name": "House Rent - October",
            "total_amount": 16000,
            "date": "2026-10-03",
            "category": "Rent",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Vaishali": "2026-10-05"},
        },
        {
            "name": "Electricity Bill - October",
            "total_amount": 2200,
            "date": "2026-10-11",
            "category": "Electricity",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Vaishali": "2026-10-14"},
        },
        {
            "name": "Groceries & Fresh Fruits",
            "total_amount": 2800,
            "date": "2026-10-14",
            "category": "Groceries",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {
                "Vaishali": "2026-10-16",
                "Kaviya": "2026-10-17",
            },
        },
        {
            "name": "Drinking Water Cans & Cleaning",
            "total_amount": 1100,
            "date": "2026-10-20",
            "category": "Cleaning",
            "paid_by": "Elakiya",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Elakiya": "2026-10-22"},
        },
        {
            "name": "ACT Fibernet Wi-Fi",
            "total_amount": 1000,
            "date": "2026-10-22",
            "category": "Internet",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {
                "Vaishali": "2026-10-23",
                "Kaviya": "2026-10-24",
                "Elakiya": "2026-10-24",
            },
        },
        {
            "name": "Diwali Outfit Accessories",
            "total_amount": 1250,
            "date": "2026-10-28",
            "category": "Personal",
            "paid_by": "Swathi",
            "expense_type": "personal",
            "shared_among": ["Swathi"],
        },
        # November 2026 (Current Month - mix of settled and pending)
        {
            "name": "House Rent - November",
            "total_amount": 16000,
            "date": "2026-11-03",
            "category": "Rent",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "notes": "Paid via UPI on 4th",
            "settled_members": {"Vaishali": "2026-11-04"},
        },
        {
            "name": "Monthly Groceries & Staples",
            "total_amount": 2400,
            "date": "2026-11-07",
            "category": "Groceries",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "notes": "BigBasket monthly order",
            "settled_members": {"Vaishali": "2026-11-09"},
        },
        {
            "name": "Electricity Bill - November",
            "total_amount": 2000,
            "date": "2026-11-12",
            "category": "Electricity",
            "paid_by": "Vaishali",
            "expense_type": "shared",
            "shared_among": all_four,
            "notes": "AC & geyser usage",
        },
        {
            "name": "Maid & House Cleaning Supplies",
            "total_amount": 1200,
            "date": "2026-11-14",
            "category": "Cleaning",
            "paid_by": "Kaviya",
            "expense_type": "shared",
            "shared_among": all_four,
        },
        {
            "name": "ACT Fibernet Wi-Fi",
            "total_amount": 1000,
            "date": "2026-11-18",
            "category": "Internet",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": all_four,
            "settled_members": {"Kaviya": "2026-11-19"},
        },
        {
            "name": "Drinking Water & Kitchen Gas",
            "total_amount": 1000,
            "date": "2026-11-20",
            "category": "Water",
            "paid_by": "Elakiya",
            "expense_type": "shared",
            "shared_among": all_four,
            "split_type": "custom_percentage",
            "custom_values": {
                "Swathi": 25,
                "Vaishali": 25,
                "Kaviya": 25,
                "Elakiya": 25,
            },
        },
        {
            "name": "Team Lunch & Coffee",
            "total_amount": 1500,
            "date": "2026-11-22",
            "category": "Food",
            "paid_by": "Swathi",
            "expense_type": "shared",
            "shared_among": ["Swathi", "Vaishali", "Kaviya"],
            "split_type": "custom_amount",
            "custom_values": {"Swathi": 600, "Vaishali": 450, "Kaviya": 450},
            "notes": "Weekend cafe order (Elakiya was away)",
        },
        {
            "name": "Personal Headphones & Coffee Mug",
            "total_amount": 800,
            "date": "2026-11-24",
            "category": "Personal",
            "paid_by": "Swathi",
            "expense_type": "personal",
            "shared_among": ["Swathi"],
            "notes": "Bought for desk setup",
        },
    ]

    for item in sample_items:
        _insert_seed_expense(conn, **item)

    conn.execute("UPDATE settings SET value = '1' WHERE key = 'seeded'")
    conn.commit()
