"""Zero curve, par-curve bootstrapping, curve pricing and Z-spread.

Representation
--------------
Pillars hold continuously-compounded zero rates ``r(t)``. Interpolation is
linear in ``r(t) * t`` (i.e. log-discount-factor), which gives piecewise-flat
instantaneous forwards: no spurious oscillation, cheap to evaluate, and
discount factors are always positive and monotone when forwards are positive.
Beyond the last pillar the last forward is held flat; before the first pillar
the first zero rate is held flat.

Time is measured ACT/365F from settlement to the *adjusted* payment date, so
the business-day calendar matters here (unlike in yield pricing).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import date
from typing import List, Sequence, Tuple

from bondengine.errors import MarketDataError
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.solvers import brent
from bondengine.pricing.yield_pricer import settlement_state


@dataclass(frozen=True)
class ZeroCurve:
    times: Tuple[float, ...]
    zero_rates: Tuple[float, ...]   # continuously compounded

    def __post_init__(self) -> None:
        if len(self.times) == 0 or len(self.times) != len(self.zero_rates):
            raise MarketDataError("curve needs equal, non-empty times and zero_rates")
        if any(t <= 0 for t in self.times):
            raise MarketDataError("curve pillar times must be positive")
        if any(b <= a for a, b in zip(self.times, self.times[1:])):
            raise MarketDataError("curve pillar times must be strictly increasing")
        if any(not math.isfinite(r) or abs(r) > 1.0 for r in self.zero_rates):
            raise MarketDataError("zero rates must be finite and within +/-100%")

    def zero_rate(self, t: float) -> float:
        if t <= self.times[0]:
            return self.zero_rates[0]
        if t >= self.times[-1]:
            if len(self.times) == 1:
                return self.zero_rates[0]
            # flat last forward
            t1, t2 = self.times[-2], self.times[-1]
            r1, r2 = self.zero_rates[-2], self.zero_rates[-1]
            fwd = (r2 * t2 - r1 * t1) / (t2 - t1)
            return (r2 * t2 + fwd * (t - t2)) / t
        i = bisect.bisect_right(self.times, t)
        t1, t2 = self.times[i - 1], self.times[i]
        r1, r2 = self.zero_rates[i - 1], self.zero_rates[i]
        rt = r1 * t1 + (r2 * t2 - r1 * t1) * (t - t1) / (t2 - t1)
        return rt / t

    def discount(self, t: float) -> float:
        if t <= 0.0:
            return 1.0
        return math.exp(-self.zero_rate(t) * t)

    def forward_rate(self, t1: float, t2: float) -> float:
        """Continuously-compounded forward between t1 and t2."""
        if t2 <= t1:
            raise MarketDataError("forward interval must be increasing")
        return (self.zero_rate(t2) * t2 - (self.zero_rate(t1) * t1 if t1 > 0 else 0.0)) / (t2 - t1)


def bootstrap_par_curve(
    tenors: Sequence[float],
    par_yields: Sequence[float],
    frequency: int = 2,
) -> ZeroCurve:
    """Bootstrap a zero curve from par yields.

    Tenors up to one coupon period are treated as money-market (simple
    interest) instruments; longer tenors are par bonds paying ``par/frequency``
    each period, priced on the curve built so far plus the new pillar.
    """
    if len(tenors) != len(par_yields) or not tenors:
        raise MarketDataError("tenors and par_yields must be equal-length and non-empty")
    pairs = sorted(zip(map(float, tenors), map(float, par_yields)))
    if any(b[0] <= a[0] for a, b in zip(pairs, pairs[1:])):
        raise MarketDataError("tenors must be unique")
    times: List[float] = []
    zeros: List[float] = []
    period = 1.0 / frequency
    for tenor, par in pairs:
        if tenor <= 0:
            raise MarketDataError("tenors must be positive")
        if tenor <= period + 1e-12:
            df = 1.0 / (1.0 + par * tenor)
            times.append(tenor)
            zeros.append(-math.log(df) / tenor)
            continue
        coupon_times = []
        t = tenor
        while t > 1e-9:
            coupon_times.append(t)
            t -= period
        coupon_times.reverse()
        first_accrual = coupon_times[0]  # may be a short first period
        coupons = [par * period] * len(coupon_times)
        coupons[0] = par * first_accrual if first_accrual < period - 1e-12 else par * period

        def residual(r: float, _tenor: float = tenor, _times=coupon_times, _cpns=coupons) -> float:
            trial = ZeroCurve(tuple(times + [_tenor]), tuple(zeros + [r]))
            pv = math.fsum(c * trial.discount(tc) for c, tc in zip(_cpns, _times))
            return pv + trial.discount(_tenor) - 1.0

        r = brent(residual, -0.5, 1.0, xtol=1e-14, ftol=1e-14)
        times.append(tenor)
        zeros.append(r)
    return ZeroCurve(tuple(times), tuple(zeros))


def _curve_cashflows(bond: FixedRateBond, settlement: date) -> Tuple[float, List[Tuple[float, float]]]:
    state = settlement_state(bond, settlement)
    flows = [
        (max((cf.payment_date - settlement).days, 0) / 365.0, cf.amount)
        for cf in state.cashflows
    ]
    return state.accrued, flows


def price_on_curve(
    bond: FixedRateBond, settlement: date, curve: ZeroCurve, spread: float = 0.0
) -> Tuple[float, float]:
    """(clean, dirty) price per 100 discounting on ``curve`` shifted by ``spread``."""
    accrued, flows = _curve_cashflows(bond, settlement)
    dirty = math.fsum(a * math.exp(-(curve.zero_rate(t) + spread) * t) for t, a in flows)
    return dirty - accrued, dirty


def z_spread(bond: FixedRateBond, settlement: date, clean_price: float, curve: ZeroCurve) -> float:
    """Constant continuously-compounded spread over ``curve`` that reprices the bond."""
    accrued, flows = _curve_cashflows(bond, settlement)
    target = clean_price + accrued
    zr = [(t, a, curve.zero_rate(t)) for t, a in flows]

    def residual(s: float) -> float:
        return math.fsum(a * math.exp(-(r + s) * t) for t, a, r in zr) - target

    return brent(residual, -0.5, 2.0, xtol=1e-14, ftol=1e-12)
