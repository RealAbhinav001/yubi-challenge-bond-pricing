"""Price elasticity: of price to yield, and of demand to price.

Two distinct quantities, both called "price elasticity" on a desk:

1. **Yield elasticity of price** - ``E_y = (dP/P) / (dy/y) = -D_mod * y``.
   Unit-free sensitivity of a bond's price to *relative* moves in yield.
   Computed analytically in :mod:`bondengine.pricing.yield_pricer`.

2. **Price elasticity of demand** - how much investor demand for an issue
   changes when its price changes. Modelled as a constant-elasticity curve

       Q(P) = Q_ref * (P / P_ref) ** (-epsilon)        epsilon > 0

   so ``P(Q) = P_ref * (Q / Q_ref) ** (-1 / epsilon)``. Given a target issue
   size, the curve yields the clearing price; re-solving the bond for yield at
   that price gives the *new-issue concession* in basis points. ``epsilon``
   can be estimated from observed (price, quantity) points with a log-log OLS
   regression, which is exactly linear for this functional form.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import List, Sequence

import numpy as np

from bondengine.errors import MarketDataError
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.yield_pricer import settlement_state, yield_from_dirty


@dataclass(frozen=True)
class DemandCurve:
    reference_price: float      # clean price per 100 at which reference_quantity clears
    reference_quantity: float   # e.g. crore / million of face
    elasticity: float           # epsilon > 0

    def __post_init__(self) -> None:
        if not (self.reference_price > 0 and self.reference_quantity > 0):
            raise MarketDataError("reference price and quantity must be positive")
        if not (0.0 < self.elasticity < 1e6) or not math.isfinite(self.elasticity):
            raise MarketDataError("elasticity must be a positive finite number")

    def quantity(self, price: float) -> float:
        if price <= 0:
            raise MarketDataError("price must be positive")
        return self.reference_quantity * (price / self.reference_price) ** (-self.elasticity)

    def clearing_price(self, quantity: float) -> float:
        if quantity <= 0:
            raise MarketDataError("quantity must be positive")
        return self.reference_price * (quantity / self.reference_quantity) ** (-1.0 / self.elasticity)


@dataclass(frozen=True)
class IssuanceImpact:
    quantity: float
    clearing_price: float
    clearing_yield: float
    reference_yield: float
    concession_bps: float       # yield given up vs. the reference level
    proceeds: float             # quantity * clean price / 100


def issuance_impact(
    bond: FixedRateBond,
    settlement: date,
    demand: DemandCurve,
    quantities: Sequence[float],
) -> List[IssuanceImpact]:
    state = settlement_state(bond, settlement)
    ref_yield = yield_from_dirty(state, demand.reference_price + state.accrued)
    out = []
    guess = ref_yield
    for q in quantities:
        p = demand.clearing_price(q)
        y = yield_from_dirty(state, p + state.accrued, guess=guess)
        guess = y
        out.append(
            IssuanceImpact(
                quantity=q,
                clearing_price=p,
                clearing_yield=y,
                reference_yield=ref_yield,
                concession_bps=(y - ref_yield) * 1e4,
                proceeds=q * p / 100.0,
            )
        )
    return out


@dataclass(frozen=True)
class ElasticityEstimate:
    elasticity: float
    reference_price: float
    reference_quantity: float
    r_squared: float
    standard_error: float
    observations: int

    def curve(self) -> DemandCurve:
        return DemandCurve(self.reference_price, self.reference_quantity, self.elasticity)


def estimate_demand_elasticity(prices: Sequence[float], quantities: Sequence[float]) -> ElasticityEstimate:
    """Fit ``ln Q = a - epsilon * ln P`` by OLS; reference point is the geometric-mean price."""
    p = np.asarray(prices, dtype=np.float64)
    q = np.asarray(quantities, dtype=np.float64)
    if p.shape != q.shape or p.ndim != 1 or p.size < 3:
        raise MarketDataError("need at least 3 matching (price, quantity) observations")
    if np.any(~np.isfinite(p)) or np.any(~np.isfinite(q)) or np.any(p <= 0) or np.any(q <= 0):
        raise MarketDataError("prices and quantities must be positive and finite")
    x, y = np.log(p), np.log(q)
    x_mean, y_mean = x.mean(), y.mean()
    sxx = float(np.sum((x - x_mean) ** 2))
    if sxx <= 1e-18:
        raise MarketDataError("prices have no variation; elasticity is unidentified")
    slope = float(np.sum((x - x_mean) * (y - y_mean)) / sxx)
    intercept = y_mean - slope * x_mean
    resid = y - (intercept + slope * x)
    ss_res = float(np.sum(resid ** 2))
    ss_tot = float(np.sum((y - y_mean) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    dof = p.size - 2
    se = math.sqrt(ss_res / dof / sxx) if dof > 0 else float("nan")
    epsilon = -slope
    if epsilon <= 0:
        raise MarketDataError(
            f"estimated elasticity {epsilon:.4f} is non-positive: demand does not fall with price"
        )
    ref_price = float(math.exp(x_mean))
    ref_qty = float(math.exp(intercept + slope * x_mean))
    return ElasticityEstimate(epsilon, ref_price, ref_qty, r2, se, int(p.size))
