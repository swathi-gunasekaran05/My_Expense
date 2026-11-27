from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from .models import HOUSE_MEMBERS, PRIMARY_USER, ExpenseType, SplitType


@dataclass(frozen=True)
class SettlementDraft:
    direction: str  # "payable" | "receivable"
    other_member: str
    amount: float


@dataclass(frozen=True)
class ComputedExpense:
    paid_by: str
    expense_type: ExpenseType
    split_type: SplitType
    shared_among: List[str]
    split_details: Dict[str, Dict[str, float]]
    swathi_share: float
    settlements: List[SettlementDraft]


def _to_paise(amount: float) -> int:
    return int(round(amount * 100))


def _from_paise(paise: int) -> float:
    return round(paise / 100.0, 2)


def compute_expense_breakdown(
    *,
    total_amount: float,
    paid_by: str,
    expense_type: ExpenseType,
    shared_among: List[str],
    split_type: SplitType,
    custom_values: Dict[str, float],
) -> ComputedExpense:
    """Compute member shares, Swathi's personal share, and Swathi-only settlements.

    Rules enforced:
    1. Personal expense: 100% belongs to Swathi, paid_by is Swathi, zero settlements.
    2. Shared expense: split accurately to exact paise using equal, custom_amount, or
       custom_percentage. Only Swathi's share counts as Swathi's expense.
    3. If Swathi paid > Swathi's share, other shared members owe Swathi their shares.
    4. If another member paid, Swathi owes that payer only Swathi's share.
    5. Other members' independent balances with each other are never created or stored.
    """
    if total_amount <= 0:
        raise ValueError("Total amount must be greater than zero.")
    if paid_by not in HOUSE_MEMBERS:
        raise ValueError(f"Unknown payer: {paid_by}")

    total_paise = _to_paise(total_amount)
    if total_paise <= 0:
        raise ValueError("Total amount must be at least ₹0.01.")

    if expense_type == "personal":
        if paid_by != PRIMARY_USER:
            raise ValueError("Personal expenses must be paid by Swathi.")
        exact_total = _from_paise(total_paise)
        return ComputedExpense(
            paid_by=PRIMARY_USER,
            expense_type="personal",
            split_type="equal",
            shared_among=[PRIMARY_USER],
            split_details={PRIMARY_USER: {"amount": exact_total, "percentage": 100.0}},
            swathi_share=exact_total,
            settlements=[],
        )

    members = [m for m in HOUSE_MEMBERS if m in shared_among]
    if not members:
        raise ValueError("Shared expense must include at least one member in 'Shared Among'.")

    member_paise: Dict[str, int] = {}
    member_pct: Dict[str, float] = {}

    if split_type == "equal":
        count = len(members)
        base, rem = divmod(total_paise, count)
        for idx, member in enumerate(members):
            share_p = base + (1 if idx < rem else 0)
            member_paise[member] = share_p
            member_pct[member] = round((share_p / total_paise) * 100.0, 2)

    elif split_type == "custom_amount":
        entered_paise: Dict[str, int] = {}
        for member in members:
            val = float(custom_values.get(member, 0.0))
            if val < 0:
                raise ValueError(f"Custom amount for {member} cannot be negative.")
            entered_paise[member] = _to_paise(val)

        diff = total_paise - sum(entered_paise.values())
        if abs(diff) > 2:
            raise ValueError(
                f"Custom amounts must sum to ₹{_from_paise(total_paise):.2f} "
                f"(currently ₹{_from_paise(sum(entered_paise.values())):.2f})."
            )
        if diff != 0:
            # Adjust the largest share by at most 2 paise if rounding occurred
            target = max(members, key=lambda m: entered_paise[m])
            entered_paise[target] += diff

        for member in members:
            member_paise[member] = entered_paise[member]
            member_pct[member] = round((entered_paise[member] / total_paise) * 100.0, 2)

    elif split_type == "custom_percentage":
        entered_pct: Dict[str, float] = {}
        for member in members:
            pct = float(custom_values.get(member, 0.0))
            if pct < 0 or pct > 100:
                raise ValueError(f"Percentage for {member} must be between 0 and 100.")
            entered_pct[member] = pct

        pct_sum = sum(entered_pct.values())
        if abs(pct_sum - 100.0) > 0.05:
            raise ValueError(f"Custom percentages must sum to 100% (currently {pct_sum:.2f}%).")

        # Largest-remainder method so shares sum exactly to total_paise
        exact_shares: List[Tuple[str, int, float]] = []
        allocated = 0
        for member in members:
            raw = (total_paise * entered_pct[member]) / pct_sum
            floor_p = int(raw)
            allocated += floor_p
            exact_shares.append((member, floor_p, raw - floor_p))

        rem = total_paise - allocated
        by_rem = sorted(exact_shares, key=lambda item: item[2], reverse=True)
        bonus = {item[0]: (1 if i < rem else 0) for i, item in enumerate(by_rem)}

        for member in members:
            floor_p = next(item[1] for item in exact_shares if item[0] == member)
            member_paise[member] = floor_p + bonus[member]
            member_pct[member] = round(entered_pct[member], 2)
    else:
        raise ValueError(f"Unsupported split type: {split_type}")

    split_details: Dict[str, Dict[str, float]] = {
        member: {
            "amount": _from_paise(member_paise[member]),
            "percentage": member_pct[member],
        }
        for member in members
    }

    swathi_share = _from_paise(member_paise.get(PRIMARY_USER, 0))

    settlements: List[SettlementDraft] = []
    if paid_by == PRIMARY_USER:
        for member in members:
            if member != PRIMARY_USER and member_paise[member] > 0:
                settlements.append(
                    SettlementDraft(
                        direction="receivable",
                        other_member=member,
                        amount=_from_paise(member_paise[member]),
                    )
                )
    else:
        swathi_p = member_paise.get(PRIMARY_USER, 0)
        if swathi_p > 0:
            settlements.append(
                SettlementDraft(
                    direction="payable",
                    other_member=paid_by,
                    amount=_from_paise(swathi_p),
                )
            )

    return ComputedExpense(
        paid_by=paid_by,
        expense_type="shared",
        split_type=split_type,
        shared_among=members,
        split_details=split_details,
        swathi_share=swathi_share,
        settlements=settlements,
    )
