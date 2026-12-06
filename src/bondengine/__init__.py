"""Meridian - a deterministic, high-throughput fixed-income pricing engine."""

from bondengine.conventions import BusinessCalendar, BusinessDayConvention, DayCount
from bondengine.errors import BondEngineError
from bondengine.instruments import FixedRateBond
from bondengine.pricing import (
    BondBatch,
    DemandCurve,
    ZeroCurve,
    analyze,
    bootstrap_par_curve,
    price,
    yield_to_maturity,
    z_spread,
)

__version__ = "1.0.0"

__all__ = [
    "BondBatch",
    "BondEngineError",
    "BusinessCalendar",
    "BusinessDayConvention",
    "DayCount",
    "DemandCurve",
    "FixedRateBond",
    "ZeroCurve",
    "analyze",
    "bootstrap_par_curve",
    "price",
    "yield_to_maturity",
    "z_spread",
    "__version__",
]
