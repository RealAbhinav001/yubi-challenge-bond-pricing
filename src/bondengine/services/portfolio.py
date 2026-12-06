"""End-to-end evaluation of a quoted portfolio against a market curve.

This is the workflow the CLI ``demo`` command and the ``/api/portfolio``
endpoint share, so the dashboard and the batch run can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Sequence

from bondengine.errors import BondEngineError
from bondengine.io.loaders import QuotedBond
from bondengine.pricing.curve import ZeroCurve, price_on_curve, z_spread
from bondengine.pricing.yield_pricer import BondAnalytics, analyze


@dataclass(frozen=True)
class PortfolioRow:
    analytics: Optional[BondAnalytics]
    identifier: str
    quote_type: str
    quote: float
    z_spread_bps: Optional[float]
    curve_clean_price: Optional[float]
    error: Optional[str] = None


def evaluate_portfolio(
    quoted: Sequence[QuotedBond], settlement: date, curve: Optional[ZeroCurve] = None
) -> List[PortfolioRow]:
    rows = []
    for q in quoted:
        try:
            if q.quote_type == "yield":
                a = analyze(q.bond, settlement, yield_to_maturity=q.quote)
            else:
                a = analyze(q.bond, settlement, clean_price=q.quote)
            zs = cp = None
            if curve is not None:
                zs = z_spread(q.bond, settlement, a.clean_price, curve) * 1e4
                cp = price_on_curve(q.bond, settlement, curve)[0]
            rows.append(PortfolioRow(a, q.bond.identifier, q.quote_type, q.quote, zs, cp))
        except BondEngineError as exc:  # one bad row must not sink the book
            rows.append(PortfolioRow(None, q.bond.identifier, q.quote_type, q.quote, None, None, str(exc)))
    return rows
