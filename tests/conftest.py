from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from bondengine.conventions.daycount import DayCount
from bondengine.instruments.bond import FixedRateBond

# Deterministic, CI-friendly Hypothesis profile (derandomized => reproducible runs).
settings.register_profile(
    "ci",
    max_examples=300,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("ci")


@st.composite
def bonds_with_settlement(draw, day_counts=tuple(DayCount), min_coupon=0.0):
    issue = draw(st.dates(min_value=date(1995, 1, 1), max_value=date(2035, 12, 31)))
    tenor_days = draw(st.integers(min_value=40, max_value=365 * 50))
    maturity = issue + timedelta(days=tenor_days)
    settle_offset = draw(st.integers(min_value=0, max_value=tenor_days - 1))
    bond = FixedRateBond(
        identifier="H",
        coupon_rate=draw(st.floats(min_value=min_coupon, max_value=0.15, allow_nan=False)),
        frequency=draw(st.sampled_from([1, 2, 4, 12])),
        issue_date=issue,
        maturity_date=maturity,
        day_count=draw(st.sampled_from(day_counts)),
        end_of_month=draw(st.booleans()),
    )
    return bond, issue + timedelta(days=settle_offset)


yields = st.floats(min_value=-0.02, max_value=0.25, allow_nan=False, allow_infinity=False)


@pytest.fixture
def ust_like() -> FixedRateBond:
    return FixedRateBond(
        identifier="UST",
        coupon_rate=0.0425,
        frequency=2,
        issue_date=date(2024, 11, 15),
        maturity_date=date(2034, 11, 15),
        day_count=DayCount.ACT_ACT_ICMA,
    )
