"""Property-based invariants over randomly generated term sheets.

Each property must hold for *every* bond the generator can produce: all day
counts, all frequencies, stubs, EOM / non-EOM schedules, leap years, tenors
from 40 days to 50 years and yields from -2% to 25%.
"""

from __future__ import annotations

import math
import random
from datetime import date

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from bondengine.conventions.daycount import DayCount
from bondengine.pricing.curve import bootstrap_par_curve, price_on_curve, z_spread
from bondengine.pricing.vectorized import BondBatch
from bondengine.pricing.yield_pricer import (
    analyze,
    dirty_price_from_state,
    settlement_state,
    yield_from_dirty,
)
from tests.conftest import bonds_with_settlement, yields


@given(bonds_with_settlement(), yields)
def test_price_yield_round_trip(bs, y):
    bond, settle = bs
    state = settlement_state(bond, settle)
    dirty = dirty_price_from_state(state, y)
    y2 = yield_from_dirty(state, dirty)
    assert abs(y2 - y) < 1e-9
    assert abs(dirty_price_from_state(state, y2) - dirty) < 1e-9 * max(1.0, dirty)


@given(bonds_with_settlement(), yields)
def test_dirty_equals_clean_plus_accrued(bs, y):
    bond, settle = bs
    a = analyze(bond, settle, yield_to_maturity=y)
    assert a.dirty_price == a.clean_price + a.accrued_interest or math.isclose(
        a.dirty_price, a.clean_price + a.accrued_interest, rel_tol=0, abs_tol=1e-12
    )


@given(bonds_with_settlement())
def test_accrued_is_bounded_and_non_negative(bs):
    bond, settle = bs
    state = settlement_state(bond, settle)
    regular = 100.0 * bond.coupon_rate / bond.frequency
    assert state.accrued >= 0.0
    # ACT/360 and ACT/365F can accrue slightly more than a nominal coupon over a long period.
    assert state.accrued <= regular * 1.03 + 1e-12
    # ACT/360 measures the remaining period as days*f/360 (Excel basis 2), which can
    # exceed one period by up to 6/360; every other convention is bounded by 1.
    cap = 1.0 + 6.0 / 360.0 if bond.day_count is DayCount.ACT_360 else 1.0
    assert 0.0 < state.discount_fraction <= cap + 1e-12


@given(bonds_with_settlement())
def test_accrued_is_zero_on_coupon_dates(bs):
    bond, _ = bs
    regular_dates = [p.accrual_start for p in bond.periods if not p.is_stub]
    if not regular_dates:
        return
    settle = regular_dates[len(regular_dates) // 2]
    assert settlement_state(bond, settle).accrued == 0.0


@given(bonds_with_settlement(), yields)
def test_price_strictly_decreasing_in_yield(bs, y):
    bond, settle = bs
    state = settlement_state(bond, settle)
    assert dirty_price_from_state(state, y + 1e-4) < dirty_price_from_state(state, y)


@given(bonds_with_settlement(), st.floats(min_value=0.0, max_value=0.25))
def test_risk_measures_are_sane(bs, y):
    bond, settle = bs
    a = analyze(bond, settle, yield_to_maturity=y)
    years_left = (bond.maturity_date - settle).days / 365.0
    assert a.risk.convexity > 0.0
    assert 0.0 < a.risk.macaulay_duration <= a.cashflows[-1].periods / bond.frequency + 1e-12
    assert a.risk.macaulay_duration <= years_left * 1.03 + 0.02
    assert a.risk.modified_duration <= a.risk.macaulay_duration + 1e-15


@given(bonds_with_settlement(), st.floats(min_value=0.0, max_value=0.2))
def test_dv01_and_convexity_match_finite_differences(bs, y):
    bond, settle = bs
    state = settlement_state(bond, settle)
    a = analyze(bond, settle, yield_to_maturity=y)
    # Small step for the first derivative, larger for the second (rounding ~ eps / h^2).
    h1, h2 = 1e-6, 1e-4
    up1, dn1 = (dirty_price_from_state(state, y + s) for s in (h1, -h1))
    up, mid, dn = (dirty_price_from_state(state, y + s) for s in (h2, 0.0, -h2))
    fd_dv01 = (dn1 - up1) / 2 * 1e-4 / h1
    fd_conv = (up - 2 * mid + dn) / (h2 * h2) / mid
    assert a.risk.dv01 == pytest.approx(fd_dv01, rel=1e-6, abs=1e-12)
    assert a.risk.convexity == pytest.approx(fd_conv, rel=1e-4, abs=1e-6)


@given(bonds_with_settlement(day_counts=(DayCount.THIRTY_360_US, DayCount.THIRTY_E_360,
                                         DayCount.ACT_ACT_ICMA, DayCount.ACT_ACT_ISDA), min_coupon=0.001))
def test_par_coupon_bond_prices_at_par_on_coupon_dates(bs):
    bond, _ = bs
    dates = [p.accrual_start for p in bond.periods if not p.is_stub]
    if not dates:
        return
    settle = dates[0]
    a = analyze(bond, settle, yield_to_maturity=bond.coupon_rate)
    assert a.clean_price == pytest.approx(100.0, abs=1e-9)


@given(bonds_with_settlement(), yields)
def test_pricing_is_bitwise_deterministic(bs, y):
    bond, settle = bs
    a1 = analyze(bond, settle, yield_to_maturity=y)
    a2 = analyze(bond, settle, yield_to_maturity=y)
    assert a1 == a2


@given(st.lists(bonds_with_settlement(), min_size=1, max_size=40), st.integers(min_value=0, max_value=10_000))
def test_scalar_batch_parity_and_permutation_invariance(book, seed):
    rng = random.Random(seed)
    ys = np.array([rng.uniform(-0.01, 0.2) for _ in book])
    bonds = [b for b, _ in book]
    settles = [s for _, s in book]
    batch = BondBatch.from_bonds(bonds, settles)
    risk = batch.risk(ys)
    for i, (b, s) in enumerate(book):
        a = analyze(b, s, yield_to_maturity=float(ys[i]))
        assert risk.dirty[i] == pytest.approx(a.dirty_price, abs=1e-9)
        assert risk.clean[i] == pytest.approx(a.clean_price, abs=1e-9)
        assert risk.modified_duration[i] == pytest.approx(a.risk.modified_duration, rel=1e-10)
        assert risk.convexity[i] == pytest.approx(a.risk.convexity, rel=1e-10)
    # Reordering the book must not change any bond's numbers by a single bit.
    perm = list(range(len(book)))
    rng.shuffle(perm)
    shuffled = BondBatch.from_bonds([bonds[i] for i in perm], [settles[i] for i in perm])
    np.testing.assert_array_equal(shuffled.dirty_prices(ys[perm]), batch.dirty_prices(ys)[perm])


@given(st.lists(bonds_with_settlement(), min_size=1, max_size=40), st.integers(min_value=0, max_value=10_000))
def test_batch_yield_solver_round_trip(book, seed):
    rng = random.Random(seed)
    ys = np.array([rng.uniform(-0.01, 0.2) for _ in book])
    batch = BondBatch.from_bonds([b for b, _ in book], [s for _, s in book])
    solved = batch.yields_from_clean(batch.clean_prices(ys))
    np.testing.assert_allclose(solved, ys, rtol=0, atol=1e-9)


CURVE = bootstrap_par_curve([0.5, 1, 2, 5, 10, 30, 50], [0.055, 0.057, 0.06, 0.063, 0.066, 0.07, 0.071])


@given(bonds_with_settlement(), st.floats(min_value=-0.02, max_value=0.05))
def test_z_spread_reprices_exactly(bs, spread):
    bond, settle = bs
    if bond.maturity_date > date(2085, 1, 1):
        return
    clean, _ = price_on_curve(bond, settle, CURVE, spread)
    assert z_spread(bond, settle, clean, CURVE) == pytest.approx(spread, abs=1e-9)
