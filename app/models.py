from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

PRIMARY_USER = "Swathi"
HOUSE_MEMBERS = ["Swathi", "Vaishali", "Kaviya", "Elakiya"]

DEFAULT_CATEGORIES = [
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
]

ExpenseType = Literal["shared", "personal"]
SplitType = Literal["equal", "custom_amount", "custom_percentage"]
SettlementDirection = Literal["payable", "receivable"]
SettlementStatus = Literal["pending", "paid", "received"]


class ExpenseCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    total_amount: float = Field(..., gt=0, le=10_000_000)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    category: str = Field(..., min_length=1, max_length=60)
    paid_by: str
    expense_type: ExpenseType
    shared_among: List[str] = Field(default_factory=list)
    split_type: SplitType = "equal"
    custom_values: Dict[str, float] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=300)

    @field_validator("name", "category", "notes", mode="before")
    @classmethod
    def strip_text(cls, v: object) -> str:
        return str(v or "").strip()

    @field_validator("paid_by")
    @classmethod
    def valid_payer(cls, v: str) -> str:
        if v not in HOUSE_MEMBERS:
            raise ValueError(f"paid_by must be one of {HOUSE_MEMBERS}")
        return v

    @field_validator("shared_among")
    @classmethod
    def valid_members(cls, v: List[str]) -> List[str]:
        seen: List[str] = []
        for m in v:
            if m not in HOUSE_MEMBERS:
                raise ValueError(f"Invalid member '{m}'. Must be one of {HOUSE_MEMBERS}")
            if m not in seen:
                seen.append(m)
        return seen


class ExpenseUpdate(ExpenseCreate):
    pass


class SettlementAction(BaseModel):
    status: SettlementStatus
    payment_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, v: object) -> str:
        val = str(v or "").strip()
        if not val:
            raise ValueError("Category name cannot be empty")
        return val


class SettingsUpdate(BaseModel):
    monthly_budget: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    default_shared_among: Optional[List[str]] = None

    @field_validator("default_shared_among")
    @classmethod
    def validate_default_members(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        cleaned: List[str] = []
        for m in v:
            if m not in HOUSE_MEMBERS:
                raise ValueError(f"Invalid member '{m}'")
            if m not in cleaned:
                cleaned.append(m)
        if not cleaned:
            raise ValueError("At least one default member must be selected")
        return cleaned
