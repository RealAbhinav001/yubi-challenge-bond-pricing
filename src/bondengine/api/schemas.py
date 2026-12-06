"""HTTP request models.

Rates cross the API boundary in **percent** (6.52 == 6.52%) because that is
how desks quote them; the engine works in decimals internally. Conversion
happens in exactly one place: :func:`BondIn.to_domain` and the route handlers.
"""

from __future__ import annotations

from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bondengine.conventions.calendar import BusinessCalendar, BusinessDayConvention
from bondengine.conventions.daycount import DayCount
from bondengine.instruments.bond import FixedRateBond


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BondIn(_Strict):
    id: str = Field("BOND", min_length=1, max_length=64)
    coupon_pct: float = Field(..., ge=0, lt=100)
    frequency: Literal[1, 2, 4, 12] = 2
    issue_date: date
    maturity_date: date
    day_count: DayCount = DayCount.ACT_ACT_ICMA
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    redemption: float = Field(100.0, gt=0, le=1000)
    face: float = Field(100.0, gt=0, le=1e13)
    currency: str = Field("INR", min_length=3, max_length=3)
    end_of_month: bool = True
    holidays: List[date] = Field(default_factory=list, max_length=5000)

    @field_validator("day_count", mode="before")
    @classmethod
    def _dc(cls, v):
        return DayCount.parse(v)

    @field_validator("business_day_convention", mode="before")
    @classmethod
    def _bdc(cls, v):
        return BusinessDayConvention.parse(v)

    def to_domain(self) -> FixedRateBond:
        cal = BusinessCalendar.with_holidays("CUSTOM", self.holidays) if self.holidays else BusinessCalendar()
        return FixedRateBond(
            identifier=self.id,
            coupon_rate=self.coupon_pct / 100.0,
            frequency=self.frequency,
            issue_date=self.issue_date,
            maturity_date=self.maturity_date,
            day_count=self.day_count,
            business_day_convention=self.business_day_convention,
            calendar=cal,
            redemption=self.redemption,
            face=self.face,
            end_of_month=self.end_of_month,
            currency=self.currency.upper(),
        )


class CurveIn(_Strict):
    tenors: List[float] = Field(..., min_length=1, max_length=200)
    par_yields_pct: List[float] = Field(..., min_length=1, max_length=200)
    frequency: Literal[1, 2, 4, 12] = 2


class AnalyzeRequest(_Strict):
    bond: BondIn
    settlement: date
    quote_type: Literal["yield", "price"] = "yield"
    quote: float = Field(..., description="yield in % or clean price per 100")
    curve: Optional[CurveIn] = None
    scenario_range_bps: float = Field(300.0, gt=0, le=2000)


class DemandRequest(_Strict):
    bond: BondIn
    settlement: date
    reference_price: float = Field(..., gt=0)
    reference_quantity: float = Field(..., gt=0)
    elasticity: float = Field(..., gt=0, le=1000)
    max_multiple: float = Field(3.0, gt=1, le=20)
    points: int = Field(60, ge=5, le=400)
    highlight_multiple: float = Field(1.0, gt=0, le=20)


class ElasticityRequest(_Strict):
    prices: List[float] = Field(..., min_length=3, max_length=10_000)
    quantities: List[float] = Field(..., min_length=3, max_length=10_000)


class BatchRequest(_Strict):
    bonds: List[BondIn] = Field(..., min_length=1, max_length=10_000)
    settlement: date
    yields_pct: List[float] = Field(..., min_length=1, max_length=10_000)
