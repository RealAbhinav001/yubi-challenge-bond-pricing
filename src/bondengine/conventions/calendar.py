"""Business-day calendars and adjustment conventions.

Accrual in the bond market runs on *unadjusted* coupon dates, but cash is paid
on *adjusted* business days. The calendar is therefore used for payment dates,
settlement lags (T+n) and curve discounting - never to change accrual.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import FrozenSet, Iterable

from bondengine.errors import InvalidTermSheetError


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "Unadjusted"
    FOLLOWING = "Following"
    MODIFIED_FOLLOWING = "Modified Following"
    PRECEDING = "Preceding"
    MODIFIED_PRECEDING = "Modified Preceding"

    @classmethod
    def parse(cls, value: "str | BusinessDayConvention") -> "BusinessDayConvention":
        if isinstance(value, BusinessDayConvention):
            return value
        key = str(value).strip().lower().replace("_", " ").replace("-", " ")
        for member in cls:
            if member.value.lower() == key or member.name.lower().replace("_", " ") == key:
                return member
        valid = ", ".join(m.value for m in cls)
        raise InvalidTermSheetError(
            f"Unknown business-day convention {value!r}; expected one of: {valid}"
        )


_MAX_ROLL_DAYS = 31  # guards against a pathological calendar where every day is a holiday


@dataclass(frozen=True)
class BusinessCalendar:
    """A weekend rule plus an explicit holiday set. Immutable and hashable."""

    name: str = "WEEKENDS"
    holidays: FrozenSet[date] = field(default_factory=frozenset)
    weekend: FrozenSet[int] = frozenset({5, 6})  # Saturday, Sunday (date.weekday())

    @classmethod
    def with_holidays(cls, name: str, holidays: Iterable[date]) -> "BusinessCalendar":
        return cls(name=name, holidays=frozenset(holidays))

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def _roll(self, d: date, step: int) -> date:
        cursor = d
        for _ in range(_MAX_ROLL_DAYS):
            if self.is_business_day(cursor):
                return cursor
            cursor += timedelta(days=step)
        raise InvalidTermSheetError(
            f"Calendar {self.name!r} has no business day within {_MAX_ROLL_DAYS} days of {d}"
        )

    def adjust(self, d: date, convention: BusinessDayConvention) -> date:
        if convention is BusinessDayConvention.UNADJUSTED:
            return d
        if convention is BusinessDayConvention.FOLLOWING:
            return self._roll(d, +1)
        if convention is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if convention is BusinessDayConvention.MODIFIED_FOLLOWING:
            rolled = self._roll(d, +1)
            return rolled if rolled.month == d.month else self._roll(d, -1)
        if convention is BusinessDayConvention.MODIFIED_PRECEDING:
            rolled = self._roll(d, -1)
            return rolled if rolled.month == d.month else self._roll(d, +1)
        raise InvalidTermSheetError(f"Unsupported convention {convention}")  # pragma: no cover

    def add_business_days(self, d: date, n: int) -> date:
        """Move ``n`` business days from ``d`` (used for T+n settlement)."""
        if n < 0:
            raise InvalidTermSheetError("Settlement lag must be non-negative")
        cursor = d
        moved = 0
        while moved < n:
            cursor += timedelta(days=1)
            if self.is_business_day(cursor):
                moved += 1
        return cursor


WEEKENDS_ONLY = BusinessCalendar()
