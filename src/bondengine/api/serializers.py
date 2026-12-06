"""Domain object -> JSON-ready dict conversion (rates in percent)."""

from __future__ import annotations

import math
from typing import Any, Dict, List

from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.curve import ZeroCurve
from bondengine.pricing.yield_pricer import BondAnalytics, SettlementState, dirty_price_from_state
from bondengine.services.portfolio import PortfolioRow


def bond_dict(b: FixedRateBond) -> Dict[str, Any]:
    return {
        "id": b.identifier,
        "coupon_pct": b.coupon_rate * 100.0,
        "frequency": b.frequency,
        "issue_date": b.issue_date.isoformat(),
        "maturity_date": b.maturity_date.isoformat(),
        "day_count": b.day_count.value,
        "business_day_convention": b.business_day_convention.value,
        "redemption": b.redemption,
        "face": b.face,
        "currency": b.currency,
        "front_stub": b.periods[0].is_stub,
    }


def analytics_dict(a: BondAnalytics) -> Dict[str, Any]:
    f = a.bond.frequency
    return {
        "bond": bond_dict(a.bond),
        "settlement": a.settlement.isoformat(),
        "yield_pct": a.yield_to_maturity * 100.0,
        "clean_price": a.clean_price,
        "dirty_price": a.dirty_price,
        "accrued_interest": a.accrued_interest,
        "accrued_days": a.accrued_days,
        "settlement_amount": a.settlement_amount,
        "macaulay_duration": a.risk.macaulay_duration,
        "modified_duration": a.risk.modified_duration,
        "convexity": a.risk.convexity,
        "dv01": a.risk.dv01,
        "dv01_position": a.risk.dv01 * a.bond.face / 100.0,
        "yield_elasticity": a.risk.yield_elasticity,
        "cashflows": [
            {
                "payment_date": cf.payment_date.isoformat(),
                "coupon_date": cf.accrual_end.isoformat(),
                "coupon": cf.coupon,
                "principal": cf.principal,
                "amount": cf.amount,
                "periods": cf.periods,
                "years": cf.periods / f,
                "present_value": cf.amount * (1.0 + a.yield_to_maturity / f) ** (-cf.periods),
            }
            for cf in a.cashflows
        ],
    }


def scenario_curve(a: BondAnalytics, state: SettlementState, range_bps: float, points: int = 81) -> List[Dict[str, float]]:
    """Exact price vs duration and duration+convexity approximations across a yield shock grid."""
    y0, p0 = a.yield_to_maturity, a.dirty_price
    d, c = a.risk.modified_duration, a.risk.convexity
    out = []
    for i in range(points):
        shock = -range_bps + 2.0 * range_bps * i / (points - 1)
        dy = shock * 1e-4
        y = y0 + dy
        if y <= -0.9:
            continue
        exact = dirty_price_from_state(state, y) - a.accrued_interest
        out.append(
            {
                "shock_bps": shock,
                "yield_pct": y * 100.0,
                "price": exact,
                "duration_approx": p0 * (1 - d * dy) - a.accrued_interest,
                "convexity_approx": p0 * (1 - d * dy + 0.5 * c * dy * dy) - a.accrued_interest,
            }
        )
    return out


def curve_dict(curve: ZeroCurve, tenors: List[float], par_pct: List[float]) -> Dict[str, Any]:
    t_max = max(curve.times)
    grid = []
    n = 120
    for i in range(1, n + 1):
        t = t_max * i / n
        prev = t_max * (i - 1) / n
        grid.append(
            {
                "t": t,
                "zero_pct": curve.zero_rate(t) * 100.0,
                "forward_pct": curve.forward_rate(prev, t) * 100.0,
                "discount": curve.discount(t),
            }
        )
    return {
        "pillars": [
            {"t": t, "zero_pct": r * 100.0, "discount": math.exp(-r * t)}
            for t, r in zip(curve.times, curve.zero_rates)
        ],
        "par": [{"t": t, "par_pct": p} for t, p in sorted(zip(tenors, par_pct))],
        "grid": grid,
    }


def portfolio_row_dict(r: PortfolioRow) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "id": r.identifier,
        "quote_type": r.quote_type,
        "quote": r.quote * 100.0 if r.quote_type == "yield" else r.quote,
        "z_spread_bps": r.z_spread_bps,
        "curve_clean_price": r.curve_clean_price,
        "error": r.error,
    }
    if r.analytics is not None:
        a = analytics_dict(r.analytics)
        a.pop("cashflows")
        base.update(a)
    return base
