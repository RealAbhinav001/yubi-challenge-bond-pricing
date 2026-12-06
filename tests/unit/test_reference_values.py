"""Exact numerical parity against published reference implementations.

Reference values are the worked examples from Microsoft Excel's documentation
for PRICE, YIELD, DURATION and MDURATION (the de-facto desk reference for
street-convention bond math).
"""

from datetime import date

import pytest

from bondengine.conventions.daycount import DayCount
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.yield_pricer import analyze, price, yield_to_maturity


def test_excel_price_basis0():
    b = FixedRateBond("X", 0.0575, 2, date(2007, 11, 15), date(2017, 11, 15), DayCount.THIRTY_360_US)
    assert price(b, date(2008, 2, 15), 0.065) == pytest.approx(94.63436162, abs=5e-9)


def test_excel_yield_basis0():
    b = FixedRateBond("X", 0.0575, 2, date(2006, 11, 15), date(2016, 11, 15), DayCount.THIRTY_360_US)
    # Excel's input price is rounded to 5 dp, so its 6.5% is itself rounded.
    assert yield_to_maturity(b, date(2008, 2, 15), 95.04287) == pytest.approx(0.065, abs=1e-7)


def test_excel_duration_basis1():
    b = FixedRateBond("X", 0.08, 2, date(2018, 1, 1), date(2048, 1, 1), DayCount.ACT_ACT_ICMA)
    a = analyze(b, date(2018, 7, 1), yield_to_maturity=0.09)
    assert a.risk.macaulay_duration == pytest.approx(10.9191453, abs=5e-8)


def test_excel_mduration_basis1():
    b = FixedRateBond("X", 0.08, 2, date(2007, 7, 1), date(2016, 1, 1), DayCount.ACT_ACT_ICMA)
    a = analyze(b, date(2008, 1, 1), yield_to_maturity=0.09)
    assert a.risk.modified_duration == pytest.approx(5.73567, abs=5e-6)


def test_zero_coupon_closed_form():
    b = FixedRateBond("Z", 0.0, 2, date(2026, 1, 15), date(2031, 1, 15), DayCount.ACT_ACT_ICMA)
    y = 0.061
    assert price(b, date(2026, 1, 15), y) == pytest.approx(100 / (1 + y / 2) ** 10, abs=1e-12)


def test_par_bond_on_coupon_date(ust_like):
    assert price(ust_like, date(2025, 5, 15), 0.0425) == pytest.approx(100.0, abs=1e-12)


def test_accrued_interest_act_act(ust_like):
    a = analyze(ust_like, date(2024, 12, 8), yield_to_maturity=0.044)
    # 23 days of a 181-day period of a 2.125 coupon
    assert a.accrued_interest == pytest.approx(2.125 * 23 / 181, abs=1e-12)
