"""Domain configuration types without I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from fractions import Fraction
from typing import Any, Literal


class AccountRole(StrEnum):
    PORTFOLIO = "portfolio"
    DEPOSIT = "deposit"
    OTHER = "other"


DepositFrequency = Literal["monthly", "quarterly", "semiannual", "end"]


@dataclass
class DepositParams:
    rate_annual: Fraction
    start_date: date
    end_date: date
    frequency: DepositFrequency
    capitalization: bool
    note: str = ""


@dataclass
class AppConfig:
    roles: dict[str, str] = field(default_factory=dict)
    deposits: dict[str, DepositParams] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)
