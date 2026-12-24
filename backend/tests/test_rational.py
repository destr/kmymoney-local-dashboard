from fractions import Fraction
from datetime import date
from backend.app.rational import parse_fraction, format_money, parse_date

def test_parse_fraction_exact_and_negative():
    assert parse_fraction("-7369/100") == Fraction(-7369, 100)
    assert parse_fraction("429/2") == Fraction(429, 2)
    assert parse_fraction("0/1") == Fraction(0)
    assert parse_date("2026-12-23T14:49:54+03:00") == date(2026, 12, 23)

def test_format_money_rounds_half_up_for_display():
    assert format_money(Fraction(1, 3)) == "0.33"
    assert format_money(Fraction(-1, 8)) == "-0.13"
