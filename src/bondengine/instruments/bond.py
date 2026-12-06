"""Fixed-rate bond term sheet.

The bond is an immutable value object: validated once at construction, then
safe to share across threads and to use as a cache key. All prices produced by
the engine are quoted per 100 of face value; ``face`` only scales currency
amounts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from typing import Tuple

from bondengine.conventions.calendar import (
    WEEKENDS_ONLY,
    BusinessCalendar,
    BusinessDayConvention,
)
from bondengine.conventions.daycount import DayCount, year_fraction
from bondengine.errors import InvalidTermSheetError
from bondengine.instruments.schedule import CouponPeriod, generate_periods

_MAX_TENOR_YEARS = 100


@dataclass(frozen=True)
class FixedRateBond:
    identifier: str
    coupon_rate: float          # annual, decimal (0.0575 == 5.75%)
    frequency: int              # coupons per year: 1, 2, 4, 12
    issue_date: date
    maturity_date: date
    day_count: DayCount = DayCount.ACT_ACT_ICMA
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: BusinessCalendar = field(default=WEEKENDS_ONLY)
    redemption: float = 100.0   # per 100 face
    face: float = 100.0
    end_of_month: bool = True
    currency: str = "INR"

    def __post_init__(self) -> None:
        # Normalise enum-like inputs so callers may pass strings.
        object.__setattr__(self, "day_count", DayCount.parse(self.day_count))
        object.__setattr__(
            self,
            "business_day_convention",
            BusinessDayConvention.parse(self.business_day_convention),
        )
        if not self.identifier:
            raise InvalidTermSheetError("identifier must be non-empty")
        if self.frequency not in (1, 2, 4, 12):
            raise InvalidTermSheetError("frequency must be 1, 2, 4 or 12")
        if not (0.0 <= self.coupon_rate < 1.0):
            raise InvalidTermSheetError("coupon_rate must be a decimal in [0, 1)")
        if self.maturity_date <= self.issue_date:
            raise InvalidTermSheetError("maturity_date must be after issue_date")
        if (self.maturity_date - self.issue_date).days > 366 * _MAX_TENOR_YEARS:
            raise InvalidTermSheetError(f"tenor exceeds {_MAX_TENOR_YEARS} years")
        if not (self.redemption > 0.0):
            raise InvalidTermSheetError("redemption must be positive")
        if not (self.face > 0.0):
            raise InvalidTermSheetError("face must be positive")

    @property
    def periods(self) -> Tuple[CouponPeriod, ...]:
        return _periods(self)

    def coupon_amount(self, period: CouponPeriod) -> float:
        """Coupon paid for ``period`` per 100 face.

        Regular periods pay exactly ``coupon/frequency`` (market convention:
        coupons do not wobble with the calendar). A front stub pays the coupon
        accrued over its actual length under the bond's day count.
        """
        regular = 100.0 * self.coupon_rate / self.frequency
        if not period.is_stub:
            return regular
        return 100.0 * self.coupon_rate * year_fraction(
            self.day_count,
            period.accrual_start,
            period.accrual_end,
            period.ref_start,
            period.ref_end,
            self.frequency,
        )


@lru_cache(maxsize=4096)
def _periods(bond: FixedRateBond) -> Tuple[CouponPeriod, ...]:
    return generate_periods(
        bond.issue_date,
        bond.maturity_date,
        bond.frequency,
        end_of_month=bond.end_of_month,
        calendar_=bond.calendar,
        convention=bond.business_day_convention,
    )
