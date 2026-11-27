# My Expense Tracker 🌸

Personal rental-house expense tracker designed exclusively for **Swathi** while sharing a house with **Vaishali**, **Kaviya**, and **Elakiya**.

## Database

All expenses, settlements, custom categories, and preferences are permanently stored in **Supabase Postgres** (`https://jolkotpnbotjvqdkueoh.supabase.co`):
- `expenses`
- `settlements`
- `categories`
- `settings`

Both the **FastAPI backend** and the **GitHub Pages static frontend** connect directly to the same Supabase database so your data stays synced across devices.

## Features

- **Swathi-Only Dashboard**: Shows only Swathi's Total Monthly Spending, Total Shared Expenses, Pending Amount to Pay, Amount Others Owe Me, and Total Personal Expenses with month/year filtering and budget progress.
- **Add & Edit Expenses**: Supports Shared & Personal expenses, quick presets (Rent, Groceries, Electricity, Water, Gas, Internet, Food, Cleaning), Equal / Custom Amount / Custom Percentage splits, and a live Swathi Impact Preview.
- **Accurate Share Calculation**: Automatically computes Swathi's share to the exact paisa without double-counting bills or settlements.
- **My Settlements Tracker**: Tracks whom Swathi needs to pay and who owes Swathi, with Mark as Paid / Mark as Received / Mark Pending and payment dates.
- **Monthly Expense Analysis**: Interactive Pie Chart, Monthly Bar Chart, Spending Trend Line Chart, Month-to-Month comparison, Highest/Lowest spending category cards, and Category Summary Table.
- **Expense History & Exports**: Filter by Year, Month, Category, Paid By, Expense Type, or Search; export filtered records to **CSV** or **Excel**.

## Running Locally

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

## Running Tests

```powershell
python -u -m unittest discover -s tests -v
```
