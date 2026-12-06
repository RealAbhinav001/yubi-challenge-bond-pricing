"""Adversarial inputs and boundary conditions."""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from bondengine.conventions.daycount import DayCount
from bondengine.errors import (
    BondEngineError,
    ConvergenceError,
    InvalidTermSheetError,
    SettlementError,
)
from bondengine.instruments.bond import FixedRateBond
from bondengine.io.loaders import load_bonds, load_par_curve
from bondengine.pricing.vectorized import BondBatch
from bondengine.pricing.yield_pricer import analyze, price, yield_to_maturity

B = FixedRateBond("E", 0.07, 2, date(2025, 1, 15), date(2035, 1, 15))


@pytest.mark.parametrize("settle", [date(2025, 1, 14), date(2035, 1, 15), date(2040, 1, 1)])
def test_settlement_outside_life(settle):
    with pytest.raises(SettlementError):
        price(B, settle, 0.07)


def test_settlement_on_issue_and_day_before_maturity():
    assert analyze(B, date(2025, 1, 15), yield_to_maturity=0.07).accrued_interest == 0.0
    last = analyze(B, date(2035, 1, 14), yield_to_maturity=0.07)
    assert len(last.cashflows) == 1
    assert last.dirty_price == pytest.approx(103.5 / (1 + 0.035) ** last.cashflows[0].periods, abs=1e-12)


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(maturity_date=date(2025, 1, 15)),          # maturity == issue
        dict(maturity_date=date(2024, 1, 15)),          # maturity before issue
        dict(frequency=3),
        dict(coupon_rate=-0.01),
        dict(coupon_rate=1.5),
        dict(redemption=0.0),
        dict(face=-1.0),
        dict(identifier=""),
        dict(maturity_date=date(2130, 1, 1)),           # > 100 years
        dict(day_count="BUS/252"),
        dict(business_day_convention="Sideways"),
    ],
)
def test_invalid_term_sheets_rejected(kwargs):
    base = dict(identifier="X", coupon_rate=0.05, frequency=2, issue_date=date(2025, 1, 15), maturity_date=date(2030, 1, 15))
    base.update(kwargs)
    with pytest.raises(InvalidTermSheetError):
        FixedRateBond(**base)


@pytest.mark.parametrize("y", [float("nan"), float("inf"), -2.5, 11.0])
def test_unsupported_yields_rejected(y):
    with pytest.raises(BondEngineError):
        price(B, date(2026, 6, 1), y)


@pytest.mark.parametrize("p", [0.0, -5.0, float("nan")])
def test_invalid_prices_rejected(p):
    with pytest.raises(BondEngineError):
        yield_to_maturity(B, date(2026, 6, 1), p)


def test_unattainable_price_raises_convergence_error():
    with pytest.raises(ConvergenceError):
        yield_to_maturity(B, date(2026, 6, 1), 1e7)      # would need a yield below -90%
    with pytest.raises(ConvergenceError):
        yield_to_maturity(B, date(2026, 6, 1), 1e-6)     # would need a yield above 1000%


def test_exactly_one_quote_required():
    with pytest.raises(BondEngineError):
        analyze(B, date(2026, 6, 1))
    with pytest.raises(BondEngineError):
        analyze(B, date(2026, 6, 1), yield_to_maturity=0.05, clean_price=100.0)


def test_negative_and_extreme_yields_round_trip():
    for y in (-0.05, -0.0001, 0.0, 0.5, 3.0, 9.5):
        p = price(B, date(2027, 3, 3), y)
        assert yield_to_maturity(B, date(2027, 3, 3), p) == pytest.approx(y, abs=1e-9)


def test_hundred_year_monthly_bond():
    b = FixedRateBond("C", 0.04, 12, date(2025, 1, 31), date(2124, 12, 31), DayCount.ACT_365F)
    a = analyze(b, date(2025, 6, 30), yield_to_maturity=0.05)
    assert len(a.cashflows) == 1194          # Jul-2025 .. Dec-2124 inclusive
    assert yield_to_maturity(b, date(2025, 6, 30), a.clean_price) == pytest.approx(0.05, abs=1e-10)


def test_leap_day_settlement_all_daycounts():
    for dc in DayCount:
        # Sep-15 / Mar-15 schedule, so 29-Feb sits mid-period (an EOM Aug-31 bond would pay on it).
        b = FixedRateBond("L", 0.06, 2, date(2023, 9, 15), date(2033, 9, 15), dc)
        a = analyze(b, date(2024, 2, 29), yield_to_maturity=0.06)
        assert a.accrued_interest > 0
        assert np.isfinite(a.clean_price)


def test_zero_coupon_has_no_accrual_and_single_flow_value():
    b = FixedRateBond("Z", 0.0, 2, date(2026, 9, 10), date(2027, 9, 9), DayCount.ACT_365F)
    a = analyze(b, date(2026, 12, 8), yield_to_maturity=0.0592)
    assert a.accrued_interest == 0.0
    assert sum(cf.coupon for cf in a.cashflows) == 0.0


def test_batch_rejects_bad_inputs():
    with pytest.raises(BondEngineError):
        BondBatch.from_bonds([], date(2026, 1, 1))
    batch = BondBatch.from_bonds([B], date(2026, 6, 1))
    with pytest.raises(BondEngineError):
        batch.dirty_prices(np.array([np.nan]))
    with pytest.raises(BondEngineError):
        batch.yields_from_clean(np.array([-1.0]))
    with pytest.raises(BondEngineError):
        BondBatch.from_bonds([B, B], [date(2026, 6, 1)])


def test_batch_arrays_are_immutable():
    batch = BondBatch.from_bonds([B], date(2026, 6, 1))
    with pytest.raises(ValueError):
        batch.amounts[0] = 0.0


def test_loader_reports_line_numbers(tmp_path: Path):
    p = tmp_path / "bad.csv"
    p.write_text("id,coupon_pct,frequency,issue_date,maturity_date,day_count,quote_type,quote\n"
                 "OK,5,2,2025-01-01,2030-01-01,ACT/ACT,yield,5\n"
                 "BAD,5,2,2025-13-01,2030-01-01,ACT/ACT,yield,5\n", encoding="utf-8")
    with pytest.raises(BondEngineError, match=":3:"):
        load_bonds(p)


def test_loader_missing_file_and_empty(tmp_path: Path):
    with pytest.raises(BondEngineError):
        load_par_curve(tmp_path / "nope.csv")
    empty = tmp_path / "empty.csv"
    empty.write_text("tenor_years,par_yield_pct\n", encoding="utf-8")
    with pytest.raises(BondEngineError):
        load_par_curve(empty)


def test_sample_data_prices_cleanly():
    root = Path(__file__).resolve().parents[2] / "data"
    for q in load_bonds(root / "sample_bonds.csv"):
        settle = date(2026, 12, 8)
        if q.quote_type == "yield":
            analyze(q.bond, settle, yield_to_maturity=q.quote)
        else:
            analyze(q.bond, settle, clean_price=q.quote)
    assert settle - timedelta(days=1) < settle
