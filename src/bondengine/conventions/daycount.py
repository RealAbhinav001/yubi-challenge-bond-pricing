"""Day-count conventions.

A day-count convention turns a pair of dates into (a) a day count and (b) a
year fraction. Bond markets use several incompatible conventions; getting
them wrong produces accrued-interest errors that are small per trade but
systematic across a book, so each one is implemented explicitly and tested
against published reference values.

Supported conventions
---------------------
* ``30/360 US``     - SIA / NASD bond basis (US corporates, munis, Excel basis 0)
* ``30E/360``       - Eurobond basis (ISMA 30/360)
* ``ACT/ACT ICMA``  - government bonds (UST, G-Secs, Gilts); needs the coupon period
* ``ACT/ACT ISDA``  - splits the interval by calendar year (365 / 366)
* ``ACT/360``       - money-market basis
* ``ACT/365F``      - fixed 365 denominator (INR / GBP money markets)
"""

from __future__ import annotations

import calendar
from datetime import date
from enum import Enum
from typing import Optional

from bondengine.errors import InvalidTermSheetError


class DayCount(str, Enum):
    THIRTY_360_US = "30/360 US"
    THIRTY_E_360 = "30E/360"
    ACT_ACT_ICMA = "ACT/ACT ICMA"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"

    @property
    def is_thirty_360(self) -> bool:
        return self in (DayCount.THIRTY_360_US, DayCount.THIRTY_E_360)

    @property
    def is_actual_actual(self) -> bool:
        return self in (DayCount.ACT_ACT_ICMA, DayCount.ACT_ACT_ISDA)

    @classmethod
    def parse(cls, value: "str | DayCount") -> "DayCount":
        """Accept canonical names plus common aliases (``30/360``, ``ACT/365`` ...)."""
        if isinstance(value, DayCount):
            return value
        key = str(value).strip().upper().replace("_", "/").replace(" ", "")
        aliases = {
            "30/360": cls.THIRTY_360_US,
            "30/360US": cls.THIRTY_360_US,
            "30U/360": cls.THIRTY_360_US,
            "BOND": cls.THIRTY_360_US,
            "30E/360": cls.THIRTY_E_360,
            "EUROBOND": cls.THIRTY_E_360,
            "ACT/ACT": cls.ACT_ACT_ICMA,
            "ACT/ACTICMA": cls.ACT_ACT_ICMA,
            "ACTUAL/ACTUAL": cls.ACT_ACT_ICMA,
            "ACT/ACTISDA": cls.ACT_ACT_ISDA,
            "ACT/360": cls.ACT_360,
            "ACTUAL/360": cls.ACT_360,
            "ACT/365": cls.ACT_365F,
            "ACT/365F": cls.ACT_365F,
            "ACTUAL/365": cls.ACT_365F,
        }
        try:
            return aliases[key]
        except KeyError as exc:
            valid = ", ".join(dc.value for dc in cls)
            raise InvalidTermSheetError(
                f"Unknown day-count convention {value!r}; expected one of: {valid}"
            ) from exc


def _is_last_day_of_february(d: date) -> bool:
    return d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]


def _thirty_360_days(start: date, end: date, convention: DayCount) -> int:
    d1, d2 = start.day, end.day
    if convention is DayCount.THIRTY_360_US:
        # SIA rules, applied in this exact order.
        if _is_last_day_of_february(start) and _is_last_day_of_february(end):
            d2 = 30
        if _is_last_day_of_february(start):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
    else:  # 30E/360
        d1 = min(d1, 30)
        d2 = min(d2, 30)
    return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)


def day_count(convention: DayCount, start: date, end: date) -> int:
    """Number of days between ``start`` and ``end`` under ``convention``."""
    if convention.is_thirty_360:
        return _thirty_360_days(start, end, convention)
    return (end - start).days


def _act_act_isda(start: date, end: date) -> float:
    if start == end:
        return 0.0
    sign = 1.0
    if end < start:
        start, end, sign = end, start, -1.0
    total = 0.0
    cursor = start
    while cursor.year < end.year:
        year_end = date(cursor.year + 1, 1, 1)
        total += (year_end - cursor).days / (366.0 if calendar.isleap(cursor.year) else 365.0)
        cursor = year_end
    total += (end - cursor).days / (366.0 if calendar.isleap(end.year) else 365.0)
    return sign * total


def year_fraction(
    convention: DayCount,
    start: date,
    end: date,
    ref_start: Optional[date] = None,
    ref_end: Optional[date] = None,
    frequency: Optional[int] = None,
) -> float:
    """Year fraction between ``start`` and ``end``.

    ``ref_start`` / ``ref_end`` / ``frequency`` describe the (possibly notional)
    coupon period containing the interval and are required for ACT/ACT ICMA,
    where the fraction is ``days / (frequency * days_in_reference_period)``.
    """
    if convention is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not frequency:
            raise InvalidTermSheetError(
                "ACT/ACT ICMA requires the reference coupon period and frequency"
            )
        ref_days = (ref_end - ref_start).days
        if ref_days <= 0:
            raise InvalidTermSheetError("Reference coupon period must have positive length")
        return (end - start).days / (frequency * ref_days)
    if convention is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(start, end)
    if convention.is_thirty_360:
        return day_count(convention, start, end) / 360.0
    if convention is DayCount.ACT_360:
        return (end - start).days / 360.0
    if convention is DayCount.ACT_365F:
        return (end - start).days / 365.0
    raise InvalidTermSheetError(f"Unsupported day-count convention: {convention}")  # pragma: no cover
