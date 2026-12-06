from datetime import date

import pytest

from bondengine.conventions.calendar import BusinessCalendar, BusinessDayConvention as BDC
from bondengine.errors import InvalidTermSheetError
from bondengine.instruments.bond import FixedRateBond
from bondengine.instruments.schedule import add_months

CAL = BusinessCalendar()


@pytest.mark.parametrize(
    "d,conv,expected",
    [
        (date(2027, 1, 24), BDC.FOLLOWING, date(2027, 1, 25)),            # Sunday -> Monday
        (date(2027, 1, 24), BDC.PRECEDING, date(2027, 1, 22)),            # Sunday -> Friday
        (date(2026, 5, 31), BDC.FOLLOWING, date(2026, 6, 1)),
        (date(2026, 5, 31), BDC.MODIFIED_FOLLOWING, date(2026, 5, 29)),   # would cross month
        (date(2026, 8, 1), BDC.MODIFIED_PRECEDING, date(2026, 8, 3)),     # Saturday 1st
        (date(2027, 1, 24), BDC.UNADJUSTED, date(2027, 1, 24)),
    ],
)
def test_adjust(d, conv, expected):
    assert CAL.adjust(d, conv) == expected


def test_holidays_are_respected():
    cal = BusinessCalendar.with_holidays("X", [date(2026, 12, 25)])
    assert cal.adjust(date(2026, 12, 25), BDC.FOLLOWING) == date(2026, 12, 28)
    assert cal.add_business_days(date(2026, 12, 24), 1) == date(2026, 12, 28)


def test_pathological_calendar_raises():
    cal = BusinessCalendar(weekend=frozenset(range(7)))
    with pytest.raises(InvalidTermSheetError):
        cal.adjust(date(2026, 1, 1), BDC.FOLLOWING)


def test_add_months_clamps_and_snaps():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 2, 29), -3, end_of_month=True) == date(2027, 11, 30)
    assert add_months(date(2026, 2, 28), 6, end_of_month=True) == date(2026, 8, 31)
    assert add_months(date(2026, 2, 28), 6, end_of_month=False) == date(2026, 8, 28)


def test_schedule_generated_backward_without_drift():
    b = FixedRateBond("X", 0.05, 2, date(2020, 1, 1), date(2030, 8, 31), end_of_month=False)
    ends = [p.accrual_end for p in b.periods]
    assert ends[-1] == date(2030, 8, 31)
    assert date(2029, 8, 31) in ends        # computed from maturity: never drifts to the 28th
    assert date(2030, 2, 28) in ends


def test_eom_quarterly_leap_maturity():
    b = FixedRateBond("X", 0.091, 4, date(2025, 2, 28), date(2028, 2, 29))
    ends = [p.accrual_end for p in b.periods]
    assert ends[-4:] == [date(2027, 5, 31), date(2027, 8, 31), date(2027, 11, 30), date(2028, 2, 29)]


def test_short_front_stub():
    b = FixedRateBond("S", 0.068, 2, date(2026, 1, 20), date(2030, 6, 15))
    first = b.periods[0]
    assert first.is_stub
    assert first.accrual_start == date(2026, 1, 20)
    assert first.ref_start == date(2025, 12, 15)
    assert not any(p.is_stub for p in b.periods[1:])
    # Stub coupon is pro-rated by actual days over the notional period (ACT/ACT ICMA).
    expected = 100 * 0.068 / 2 * (date(2026, 6, 15) - date(2026, 1, 20)).days / (date(2026, 6, 15) - date(2025, 12, 15)).days
    assert b.coupon_amount(first) == pytest.approx(expected, abs=1e-12)


def test_periods_are_contiguous():
    b = FixedRateBond("C", 0.07, 12, date(2021, 3, 31), date(2031, 3, 31))
    for a, c in zip(b.periods, b.periods[1:]):
        assert a.accrual_end == c.accrual_start


def test_payment_dates_adjusted_accrual_not():
    b = FixedRateBond("A", 0.0718, 2, date(2023, 7, 24), date(2033, 7, 24))
    p = next(p for p in b.periods if p.accrual_end == date(2027, 1, 24))
    assert p.payment_date == date(2027, 1, 25)
