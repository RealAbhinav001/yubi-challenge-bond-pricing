"""Yield-based pricing and risk for fixed-rate bonds (street convention).

Formulation
-----------
For settlement inside the quasi-coupon period ``[ref_start, ref_end)`` with
remaining cash flows ``CF_k`` (k = 0..n-1):

    w      = fraction of the current period still to run   (DSC / E)
    t_k    = w + k                                          (in coupon periods)
    v      = 1 / (1 + y / f)
    Dirty  = sum_k CF_k * v ** t_k
    Clean  = Dirty - Accrued

This is the ICMA / Excel ``PRICE`` compounding convention. ``w`` depends on
the day count exactly as in the market standard:

* 30/360 family : w = 1 - A / E  with A = 30/360 days ref_start->settle, E = 360/f
* ACT/ACT       : w = DSC / E    with actual days
* ACT/360, 365F : w = DSC * f / basis

Risk measures are analytic derivatives of the same sum, so price, duration and
convexity are always mutually consistent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple

from bondengine.conventions.daycount import DayCount, day_count, year_fraction
from bondengine.errors import BondEngineError, ConvergenceError, SettlementError
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.solvers import safeguarded_newton

_YIELD_FLOOR_BUFFER = 1e-9   # y must stay strictly above -frequency
_YIELD_CAP = 10.0            # 1000% - anything beyond is a data error, not a market
_YIELD_SOLVER_FLOOR = -0.9   # -90%: lowest yield the solver searches (keeps v**t finite)


@dataclass(frozen=True)
class CashFlow:
    payment_date: date        # adjusted (business-day) payment date
    accrual_end: date         # unadjusted coupon date
    coupon: float             # per 100 face
    principal: float          # per 100 face
    periods: float            # t_k, time in coupon periods from settlement

    @property
    def amount(self) -> float:
        return self.coupon + self.principal


@dataclass(frozen=True)
class SettlementState:
    """Everything about a (bond, settlement date) pair that does not depend on yield."""

    bond: FixedRateBond
    settlement: date
    period_index: int
    accrued: float              # per 100 face
    accrued_days: int
    discount_fraction: float    # w
    cashflows: Tuple[CashFlow, ...]

    @property
    def amounts(self) -> List[float]:
        return [cf.amount for cf in self.cashflows]

    @property
    def times(self) -> List[float]:
        return [cf.periods for cf in self.cashflows]


def _discount_fraction(bond: FixedRateBond, settlement: date, ref_start: date, ref_end: date) -> float:
    dc, f = bond.day_count, bond.frequency
    if dc.is_thirty_360:
        accrued_days = day_count(dc, ref_start, settlement)
        return 1.0 - accrued_days * f / 360.0
    if dc.is_actual_actual:
        return (ref_end - settlement).days / (ref_end - ref_start).days
    basis = 360.0 if dc is DayCount.ACT_360 else 365.0
    return (ref_end - settlement).days * f / basis


def settlement_state(bond: FixedRateBond, settlement: date) -> SettlementState:
    if settlement < bond.issue_date:
        raise SettlementError(f"settlement {settlement} is before issue date {bond.issue_date}")
    if settlement >= bond.maturity_date:
        raise SettlementError(f"settlement {settlement} is on/after maturity {bond.maturity_date}")

    periods = bond.periods
    # Binary search for the period with accrual_start <= settlement < accrual_end.
    lo, hi = 0, len(periods) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if periods[mid].accrual_end <= settlement:
            lo = mid + 1
        else:
            hi = mid
    idx = lo
    current = periods[idx]

    accrued = 100.0 * bond.coupon_rate * year_fraction(
        bond.day_count,
        current.accrual_start,
        settlement,
        current.ref_start,
        current.ref_end,
        bond.frequency,
    )
    w = _discount_fraction(bond, settlement, current.ref_start, current.ref_end)

    flows = []
    last = len(periods) - 1
    for k, p in enumerate(periods[idx:]):
        principal = bond.redemption if idx + k == last else 0.0
        flows.append(
            CashFlow(
                payment_date=p.payment_date,
                accrual_end=p.accrual_end,
                coupon=bond.coupon_amount(p),
                principal=principal,
                periods=w + k,
            )
        )
    return SettlementState(
        bond=bond,
        settlement=settlement,
        period_index=idx,
        accrued=accrued,
        accrued_days=day_count(bond.day_count, current.accrual_start, settlement),
        discount_fraction=w,
        cashflows=tuple(flows),
    )


def _validate_yield(y: float, f: int) -> None:
    if not math.isfinite(y) or y <= -f + _YIELD_FLOOR_BUFFER or y > _YIELD_CAP:
        raise BondEngineError(f"yield {y!r} is outside the supported range (-{f}, {_YIELD_CAP}]")


def dirty_price_from_state(state: SettlementState, y: float) -> float:
    f = state.bond.frequency
    _validate_yield(y, f)
    log_v = -math.log1p(y / f)
    return math.fsum(cf.amount * math.exp(cf.periods * log_v) for cf in state.cashflows)


def _price_and_derivative(state: SettlementState, y: float) -> Tuple[float, float]:
    """Dirty price and dP/dy."""
    f = state.bond.frequency
    base = 1.0 + y / f
    log_v = -math.log(base)
    pv = [cf.amount * math.exp(cf.periods * log_v) for cf in state.cashflows]
    price = math.fsum(pv)
    deriv = -math.fsum(cf.periods * p for cf, p in zip(state.cashflows, pv)) / (f * base)
    return price, deriv


def yield_from_dirty(state: SettlementState, dirty: float, *, guess: Optional[float] = None) -> float:
    if not (math.isfinite(dirty) and dirty > 0.0):
        raise BondEngineError("price must be a positive finite number")
    f = state.bond.frequency
    lo = _YIELD_SOLVER_FLOOR
    hi = _YIELD_CAP
    # Price is strictly decreasing in yield: check the target is attainable.
    if dirty_price_from_state(state, hi) > dirty:
        raise ConvergenceError(f"price {dirty:.6f} implies a yield above {_YIELD_CAP:.0%}")
    if dirty_price_from_state(state, lo) < dirty:
        raise ConvergenceError(f"price {dirty:.6f} implies a yield below the supported floor")
    if guess is None:
        # Current-yield style starting point, robust for any coupon level.
        years = max(state.cashflows[-1].periods / f, 1e-6)
        total = sum(state.amounts)
        guess = (total / dirty) ** (1.0 / years) - 1.0
        guess = f * ((1.0 + guess) ** (1.0 / f) - 1.0)

    def objective(y: float) -> Tuple[float, float]:
        p, dp = _price_and_derivative(state, y)
        return p - dirty, dp

    return safeguarded_newton(objective, guess, lo, hi, ftol=1e-12 * max(1.0, dirty))


@dataclass(frozen=True)
class RiskMeasures:
    macaulay_duration: float      # years
    modified_duration: float      # years
    convexity: float              # years^2
    dv01: float                   # price change per 100 face for a 1bp fall in yield
    yield_elasticity: float       # (dP/P) / (dy/y)


def risk_from_state(state: SettlementState, y: float) -> RiskMeasures:
    f = state.bond.frequency
    _validate_yield(y, f)
    base = 1.0 + y / f
    log_v = -math.log(base)
    pv = [cf.amount * math.exp(cf.periods * log_v) for cf in state.cashflows]
    price = math.fsum(pv)
    t = [cf.periods for cf in state.cashflows]
    mac = math.fsum(ti * p for ti, p in zip(t, pv)) / (price * f)
    mod = mac / base
    conv = math.fsum(ti * (ti + 1.0) * p for ti, p in zip(t, pv)) / (price * f * f * base * base)
    return RiskMeasures(
        macaulay_duration=mac,
        modified_duration=mod,
        convexity=conv,
        dv01=mod * price * 1e-4,
        yield_elasticity=-mod * y,
    )


@dataclass(frozen=True)
class BondAnalytics:
    bond: FixedRateBond
    settlement: date
    yield_to_maturity: float
    clean_price: float
    dirty_price: float
    accrued_interest: float
    accrued_days: int
    risk: RiskMeasures
    cashflows: Tuple[CashFlow, ...]

    @property
    def settlement_amount(self) -> float:
        """Currency amount to settle the full face value."""
        return self.dirty_price * self.bond.face / 100.0


def analyze(
    bond: FixedRateBond,
    settlement: date,
    *,
    yield_to_maturity: Optional[float] = None,
    clean_price: Optional[float] = None,
) -> BondAnalytics:
    """Full analytics from exactly one quote: a yield or a clean price."""
    if (yield_to_maturity is None) == (clean_price is None):
        raise BondEngineError("provide exactly one of yield_to_maturity or clean_price")
    state = settlement_state(bond, settlement)
    if yield_to_maturity is not None:
        y = float(yield_to_maturity)
        dirty = dirty_price_from_state(state, y)
    else:
        assert clean_price is not None
        dirty = float(clean_price) + state.accrued
        y = yield_from_dirty(state, dirty)
        dirty = dirty_price_from_state(state, y)  # re-derive for exact self-consistency
    return BondAnalytics(
        bond=bond,
        settlement=settlement,
        yield_to_maturity=y,
        clean_price=dirty - state.accrued,
        dirty_price=dirty,
        accrued_interest=state.accrued,
        accrued_days=state.accrued_days,
        risk=risk_from_state(state, y),
        cashflows=state.cashflows,
    )


def price(bond: FixedRateBond, settlement: date, yield_to_maturity: float) -> float:
    """Clean price per 100 face."""
    state = settlement_state(bond, settlement)
    return dirty_price_from_state(state, yield_to_maturity) - state.accrued


def yield_to_maturity(bond: FixedRateBond, settlement: date, clean_price: float) -> float:
    state = settlement_state(bond, settlement)
    return yield_from_dirty(state, clean_price + state.accrued)


def accrued_interest(bond: FixedRateBond, settlement: date) -> float:
    return settlement_state(bond, settlement).accrued
