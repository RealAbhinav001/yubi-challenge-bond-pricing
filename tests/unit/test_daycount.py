from datetime import date

import pytest

from bondengine.conventions.daycount import DayCount, day_count, year_fraction
from bondengine.errors import InvalidTermSheetError


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (date(2007, 1, 31), date(2007, 2, 28), 28),     # d1=31 -> 30
        (date(2008, 2, 29), date(2008, 8, 31), 180),    # start EoFeb -> 30, then d2 31 -> 30
        (date(2007, 2, 28), date(2008, 2, 29), 360),    # both EoFeb
        (date(2007, 1, 15), date(2007, 7, 15), 180),
        (date(2007, 3, 31), date(2007, 4, 30), 30),
    ],
)
def test_thirty_360_us(start, end, expected):
    assert day_count(DayCount.THIRTY_360_US, start, end) == expected


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (date(2007, 1, 31), date(2007, 2, 28), 28),
        (date(2008, 2, 29), date(2008, 8, 31), 181),    # no Feb special-casing in 30E
        (date(2007, 3, 31), date(2007, 5, 31), 60),
    ],
)
def test_thirty_e_360(start, end, expected):
    assert day_count(DayCount.THIRTY_E_360, start, end) == expected


def test_act_act_isda_spans_leap_year():
    # ISDA 1998 memo example: 61/365 + 121/366
    yf = year_fraction(DayCount.ACT_ACT_ISDA, date(2003, 11, 1), date(2004, 5, 1))
    assert yf == pytest.approx(61 / 365 + 121 / 366, abs=1e-15)


def test_act_act_icma_uses_reference_period():
    yf = year_fraction(
        DayCount.ACT_ACT_ICMA, date(2003, 11, 1), date(2004, 5, 1),
        date(2003, 11, 1), date(2004, 5, 1), 2,
    )
    assert yf == pytest.approx(0.5, abs=1e-15)


def test_act_act_icma_requires_reference():
    with pytest.raises(InvalidTermSheetError):
        year_fraction(DayCount.ACT_ACT_ICMA, date(2020, 1, 1), date(2020, 7, 1))


@pytest.mark.parametrize("dc,denom", [(DayCount.ACT_360, 360.0), (DayCount.ACT_365F, 365.0)])
def test_act_fixed(dc, denom):
    assert year_fraction(dc, date(2003, 11, 1), date(2004, 5, 1)) == pytest.approx(182 / denom)


@pytest.mark.parametrize(
    "alias,expected",
    [("30/360", DayCount.THIRTY_360_US), ("act/365", DayCount.ACT_365F),
     ("ACT/ACT", DayCount.ACT_ACT_ICMA), ("30E/360", DayCount.THIRTY_E_360)],
)
def test_parse_aliases(alias, expected):
    assert DayCount.parse(alias) is expected


def test_parse_rejects_unknown():
    with pytest.raises(InvalidTermSheetError):
        DayCount.parse("BUS/252")
