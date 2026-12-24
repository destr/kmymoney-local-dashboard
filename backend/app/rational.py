"""Exact rational parsing and display formatting helpers."""

from __future__ import annotations

from datetime import date
from fractions import Fraction


def parse_fraction(text: str) -> Fraction:
    """Parse a KMyMoney rational string such as "-7369/100" or "429/2"."""
    value = text.strip()
    if "/" in value:
        parts = value.split("/")
        if len(parts) != 2:
            raise ValueError(f"invalid fraction: {text!r}")
        numerator = int(parts[0].strip())
        denominator = int(parts[1].strip())
        if denominator == 0:
            raise ValueError("fraction denominator must not be zero")
        return Fraction(numerator, denominator)
    return Fraction(int(value))


def parse_date(text: str) -> date:
    """Parse the YYYY-MM-DD prefix of an ISO date or timestamp."""
    prefix = text.strip()[:10]
    if len(prefix) != 10 or prefix[4] != "-" or prefix[7] != "-":
        raise ValueError(f"invalid ISO date: {text!r}")
    return date.fromisoformat(prefix)


def month_key(d: date) -> str:
    """Return the YYYY-MM key for a date."""
    return f"{d.year:04d}-{d.month:02d}"


def format_money(value: Fraction, digits: int = 2) -> str:
    """Format a Fraction with half-away-from-zero rounding for display."""
    if digits < 0:
        raise ValueError("digits must be non-negative")

    scale = 10 ** digits
    scaled = value * scale
    numerator = scaled.numerator
    denominator = scaled.denominator
    quotient, remainder = divmod(abs(numerator), denominator)
    if 2 * remainder >= denominator:
        quotient += 1
    rounded = -quotient if numerator < 0 else quotient

    sign = "-" if rounded < 0 else ""
    whole, fractional = divmod(abs(rounded), scale)
    if digits == 0:
        return f"{sign}{whole}"
    return f"{sign}{whole}.{fractional:0{digits}d}"
