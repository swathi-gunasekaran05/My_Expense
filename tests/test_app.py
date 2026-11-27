from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from app import main as api_routes
from app.calculations import compute_expense_breakdown
from app.database import init_db
from app.models import ExpenseCreate, ExpenseUpdate, SettlementAction


class ExpenseTrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_expenses.db"
        os.environ["MY_EXPENSE_DB_PATH"] = str(self.db_path)
        init_db(self.db_path, seed=False)

    def tearDown(self) -> None:
        os.environ.pop("MY_EXPENSE_DB_PATH", None)
        self.tmp_dir.cleanup()

    def test_scenario_1_swathi_paid_shared_among_four(self) -> None:
        data = api_routes.api_create_expense(
            ExpenseCreate(
                name="Groceries",
                total_amount=1200,
                date="2026-11-10",
                category="Groceries",
                paid_by="Swathi",
                expense_type="shared",
                shared_among=["Swathi", "Vaishali", "Kaviya", "Elakiya"],
                split_type="equal",
            )
        )
        self.assertEqual(data["swathi_share"], 300.0)
        self.assertEqual(len(data["settlements"]), 3)
        self.assertTrue(
            all(s["direction"] == "receivable" and s["amount"] == 300.0 for s in data["settlements"])
        )

        dash = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash["cards"]["total_monthly_spending"], 300.0)
        self.assertEqual(dash["cards"]["total_shared_expenses"], 300.0)
        self.assertEqual(dash["cards"]["amount_others_owe_me"], 900.0)
        self.assertEqual(dash["cards"]["pending_amount_to_pay"], 0.0)

    def test_scenario_2_friend_paid_shared_among_four(self) -> None:
        data = api_routes.api_create_expense(
            ExpenseCreate(
                name="Electricity Bill",
                total_amount=2000,
                date="2026-11-12",
                category="Electricity",
                paid_by="Vaishali",
                expense_type="shared",
                shared_among=["Swathi", "Vaishali", "Kaviya", "Elakiya"],
                split_type="equal",
            )
        )
        self.assertEqual(data["swathi_share"], 500.0)
        # Only Swathi's payable settlement to Vaishali is stored (never Kaviya/Elakiya balances)
        self.assertEqual(len(data["settlements"]), 1)
        self.assertEqual(data["settlements"][0]["direction"], "payable")
        self.assertEqual(data["settlements"][0]["other_member"], "Vaishali")
        self.assertEqual(data["settlements"][0]["amount"], 500.0)

        dash = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash["cards"]["total_monthly_spending"], 500.0)
        self.assertEqual(dash["cards"]["pending_amount_to_pay"], 500.0)
        self.assertEqual(dash["cards"]["amount_others_owe_me"], 0.0)

    def test_scenario_3_personal_expense(self) -> None:
        data = api_routes.api_create_expense(
            ExpenseCreate(
                name="Personal Skincare",
                total_amount=400,
                date="2026-11-15",
                category="Personal",
                paid_by="Swathi",
                expense_type="personal",
                shared_among=["Swathi"],
                split_type="equal",
            )
        )
        self.assertEqual(data["swathi_share"], 400.0)
        self.assertEqual(data["settlements"], [])

        dash = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash["cards"]["total_monthly_spending"], 400.0)
        self.assertEqual(dash["cards"]["total_personal_expenses"], 400.0)
        self.assertEqual(dash["cards"]["total_shared_expenses"], 0.0)

    def test_custom_amount_and_percentage_splits(self) -> None:
        calc_amt = compute_expense_breakdown(
            total_amount=1500,
            paid_by="Swathi",
            expense_type="shared",
            shared_among=["Swathi", "Vaishali", "Kaviya"],
            split_type="custom_amount",
            custom_values={"Swathi": 600, "Vaishali": 450, "Kaviya": 450},
        )
        self.assertEqual(calc_amt.swathi_share, 600.0)
        self.assertEqual(sum(s.amount for s in calc_amt.settlements), 900.0)

        calc_pct = compute_expense_breakdown(
            total_amount=1000,
            paid_by="Kaviya",
            expense_type="shared",
            shared_among=["Swathi", "Vaishali", "Kaviya"],
            split_type="custom_percentage",
            custom_values={"Swathi": 40, "Vaishali": 30, "Kaviya": 30},
        )
        self.assertEqual(calc_pct.swathi_share, 400.0)
        self.assertEqual(len(calc_pct.settlements), 1)
        self.assertEqual(calc_pct.settlements[0].other_member, "Kaviya")
        self.assertEqual(calc_pct.settlements[0].amount, 400.0)

    def test_settlement_mark_paid_does_not_change_original_expense(self) -> None:
        exp = api_routes.api_create_expense(
            ExpenseCreate(
                name="Electricity",
                total_amount=2000,
                date="2026-11-12",
                category="Electricity",
                paid_by="Vaishali",
                expense_type="shared",
                shared_among=["Swathi", "Vaishali", "Kaviya", "Elakiya"],
                split_type="equal",
            )
        )
        settlement_id = exp["settlements"][0]["id"]

        patch = api_routes.api_update_settlement(
            settlement_id,
            SettlementAction(status="paid", payment_date="2026-11-20"),
        )
        self.assertEqual(patch["status"], "paid")
        self.assertEqual(patch["payment_date"], "2026-11-20")

        dash = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash["cards"]["pending_amount_to_pay"], 0.0)
        # Original expense & Swathi's share remain unchanged
        self.assertEqual(dash["cards"]["total_monthly_spending"], 500.0)
        self.assertEqual(dash["cards"]["total_shared_expenses"], 500.0)

    def test_edit_and_delete_expense_updates_balances(self) -> None:
        exp = api_routes.api_create_expense(
            ExpenseCreate(
                name="Water",
                total_amount=800,
                date="2026-11-05",
                category="Water",
                paid_by="Elakiya",
                expense_type="shared",
                shared_among=["Swathi", "Vaishali", "Kaviya", "Elakiya"],
                split_type="equal",
            )
        )

        updated = api_routes.api_update_expense(
            exp["id"],
            ExpenseUpdate(
                name="Water & Gas",
                total_amount=1200,
                date="2026-11-05",
                category="Water",
                paid_by="Elakiya",
                expense_type="shared",
                shared_among=["Swathi", "Vaishali", "Kaviya", "Elakiya"],
                split_type="equal",
            ),
        )
        self.assertEqual(updated["swathi_share"], 300.0)

        dash = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash["cards"]["pending_amount_to_pay"], 300.0)

        del_res = api_routes.api_delete_expense(exp["id"])
        self.assertTrue(del_res["deleted"])

        dash_after = api_routes.api_dashboard(year="2026", month="11")
        self.assertEqual(dash_after["cards"]["total_monthly_spending"], 0.0)
        self.assertEqual(dash_after["cards"]["pending_amount_to_pay"], 0.0)

    def test_analytics_and_exports(self) -> None:
        api_routes.api_reset_sample()
        ana = api_routes.api_analytics(year="2026", month="11")
        self.assertGreater(ana["total_spending"], 0)
        self.assertEqual(ana["highest_category"]["category"], "Rent")
        self.assertIsNotNone(ana["lowest_category"])
        self.assertEqual(len(ana["monthly_series"]), 12)

        csv_res = api_routes.api_export_csv(
            year="2026", month="11", category=None, paid_by=None, expense_type=None, search=None
        )
        self.assertIn("House Rent - November", csv_res.body.decode("utf-8"))

        xlsx_res = api_routes.api_export_xlsx(
            year="2026", month="11", category=None, paid_by=None, expense_type=None, search=None
        )
        wb = load_workbook(io.BytesIO(xlsx_res.body))
        self.assertIn("My Expense History", wb.sheetnames)
        self.assertIn("My Settlements", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
