"""Coupon schedule generation.

Schedules are generated *backward from maturity*, the market convention for
bullet bonds: every coupon date is ``maturity - k * (12 / frequency)`` months,
computed directly from maturity (never by repeated stepping) so that a
31st-of-month maturity does not drift to the 30th and then the 28th.

If the first notional coupon date falls before the issue date, the first period
is a *short front stub* that accrues from the issue date while keeping the full
notional period as its ACT/ACT ICMA reference period.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Tuple

from bondengine.conventions.calendar import BusinessCalendar, BusinessDayConvention

_VALID_FREQUENCIES = (1, 2, 4, 12)


@dataclass(frozen=True)
class CouponPeriod:
    """One accrual period.

    ``ref_start``/``ref_end`` is the regular (notional) period used by ACT/ACT
    ICMA and by the yield-discounting fraction; for a regular period it equals
    the accrual period.
    """

    accrual_start: date
    accrual_end: date
    ref_start: date
    ref_end: date
    payment_date: date

    @property
    def is_stub(self) -> bool:
        return self.accrual_start != self.ref_start


_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _days_in_month(year: int, month: int) -> int:
    if month == 2 and calendar.isleap(year):
        return 29
    return _DAYS_IN_MONTH[month - 1]


def _is_month_end(d: date) -> bool:
    return d.day == _days_in_month(d.year, d.month)


def add_months(d: date, months: int, end_of_month: bool = False) -> date:
    """Shift ``d`` by ``months``, clamping to month end (and snapping to it if EOM)."""
    year, month = divmod(d.year * 12 + (d.month - 1) + months, 12)
    month += 1
    last = _days_in_month(year, month)
    if end_of_month and _is_month_end(d):
        return date(year, month, last)
    return date(year, month, d.day if d.day < last else last)


def generate_periods(
    issue_date: date,
    maturity_date: date,
    frequency: int,
    *,
    end_of_month: bool = True,
    calendar_: BusinessCalendar,
    convention: BusinessDayConvention,
) -> Tuple[CouponPeriod, ...]:
    """Return the ordered accrual periods covering ``[issue_date, maturity_date]``."""
    if frequency not in _VALID_FREQUENCIES:
        raise ValueError(f"frequency must be one of {_VALID_FREQUENCIES}")
    step = 12 // frequency

    # Unadjusted coupon dates, newest first, until we reach / pass the issue date.
    snap_eom = end_of_month and _is_month_end(maturity_date)  # hoisted: maturity is fixed
    dates = [maturity_date]
    k = 1
    while True:
        d = add_months(maturity_date, -k * step, snap_eom)
        dates.append(d)
        if d <= issue_date:
            break
        k += 1
    dates.reverse()  # ascending: dates[0] <= issue_date < dates[1] ... dates[-1] == maturity

    periods = []
    for i in range(len(dates) - 1):
        ref_start, ref_end = dates[i], dates[i + 1]
        accrual_start = issue_date if i == 0 else ref_start
        periods.append(
            CouponPeriod(
                accrual_start=accrual_start,
                accrual_end=ref_end,
                ref_start=ref_start,
                ref_end=ref_end,
                payment_date=calendar_.adjust(ref_end, convention),
            )
        )
    return tuple(periods)
