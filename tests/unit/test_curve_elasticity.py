import math
from datetime import date

import numpy as np
import pytest

from bondengine.errors import MarketDataError
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.curve import ZeroCurve, bootstrap_par_curve, price_on_curve, z_spread
from bondengine.pricing.elasticity import DemandCurve, estimate_demand_elasticity, issuance_impact

TENORS = [0.25, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 30]
PARS = [0.0562, 0.0571, 0.0586, 0.0604, 0.0615, 0.0634, 0.0648, 0.0658, 0.0683, 0.0694, 0.0704]


def _par_price(curve: ZeroCurve, tenor: float, par: float, f: int = 2) -> float:
    period = 1 / f
    times, t = [], tenor
    while t > 1e-9:
        times.append(t)
        t -= period
    times.reverse()
    cpn = [par * period] * len(times)
    if times[0] < period - 1e-12:
        cpn[0] = par * times[0]
    return sum(c * curve.discount(x) for c, x in zip(cpn, times)) + curve.discount(tenor)


def test_bootstrap_reprices_every_par_instrument():
    curve = bootstrap_par_curve(TENORS, PARS)
    for t, p in zip(TENORS, PARS):
        if t <= 0.5:
            assert curve.discount(t) == pytest.approx(1 / (1 + p * t), abs=1e-14)
        else:
            assert _par_price(curve, t, p) == pytest.approx(1.0, abs=1e-12)


def test_discount_factors_monotone_and_positive():
    curve = bootstrap_par_curve(TENORS, PARS)
    grid = np.linspace(0.01, 45, 500)
    dfs = [curve.discount(t) for t in grid]
    assert all(d > 0 for d in dfs)
    assert all(b < a for a, b in zip(dfs, dfs[1:]))


def test_interpolation_hits_pillars():
    c = ZeroCurve((1.0, 2.0, 5.0), (0.05, 0.055, 0.06))
    for t, r in zip(c.times, c.zero_rates):
        assert c.zero_rate(t) == pytest.approx(r, abs=1e-15)
    assert c.zero_rate(0.1) == 0.05              # flat short end
    assert c.discount(0.0) == 1.0


@pytest.mark.parametrize("times,rates", [((), ()), ((1.0, 1.0), (0.01, 0.02)), ((-1.0,), (0.01,)), ((1.0,), (float("nan"),))])
def test_curve_validation(times, rates):
    with pytest.raises(MarketDataError):
        ZeroCurve(times, rates)


def test_z_spread_round_trip():
    curve = bootstrap_par_curve(TENORS, PARS)
    b = FixedRateBond("B", 0.0745, 2, date(2026, 3, 11), date(2036, 3, 11))
    settle = date(2026, 12, 8)
    for target in (95.0, 100.0, 104.5):
        s = z_spread(b, settle, target, curve)
        clean, _ = price_on_curve(b, settle, curve, s)
        assert clean == pytest.approx(target, abs=1e-9)


def test_demand_curve_inverse():
    d = DemandCurve(100.0, 2500.0, 40.0)
    for p in (98.0, 100.0, 102.5):
        assert d.clearing_price(d.quantity(p)) == pytest.approx(p, rel=1e-14)
    assert d.quantity(100.0) == pytest.approx(2500.0)
    # elasticity: dlnQ/dlnP == -epsilon
    h = 1e-6
    slope = (math.log(d.quantity(100 * (1 + h))) - math.log(d.quantity(100 * (1 - h)))) / (math.log(1 + h) - math.log(1 - h))
    assert slope == pytest.approx(-40.0, rel=1e-6)


def test_elasticity_estimator_recovers_exact_parameters():
    true = DemandCurve(100.0, 3000.0, 55.0)
    prices = np.linspace(98.5, 101.5, 15)
    qty = [true.quantity(p) for p in prices]
    est = estimate_demand_elasticity(prices, qty)
    assert est.elasticity == pytest.approx(55.0, rel=1e-10)
    assert est.r_squared == pytest.approx(1.0, abs=1e-12)
    assert est.curve().quantity(100.0) == pytest.approx(3000.0, rel=1e-9)


def test_elasticity_estimator_rejects_bad_data():
    with pytest.raises(MarketDataError):
        estimate_demand_elasticity([100, 100, 100], [1, 2, 3])        # no price variation
    with pytest.raises(MarketDataError):
        estimate_demand_elasticity([99, 100, 101], [1, 2, 3])         # upward-sloping demand
    with pytest.raises(MarketDataError):
        estimate_demand_elasticity([99, -1, 101], [3, 2, 1])


def test_issuance_concession_is_monotone_in_size():
    b = FixedRateBond("B", 0.07, 2, date(2026, 1, 1), date(2036, 1, 1))
    d = DemandCurve(100.0, 2000.0, 50.0)
    impacts = issuance_impact(b, date(2026, 12, 8), d, [500, 1000, 2000, 4000, 8000])
    conc = [i.concession_bps for i in impacts]
    assert conc == sorted(conc)
    assert impacts[2].concession_bps == pytest.approx(0.0, abs=1e-8)
