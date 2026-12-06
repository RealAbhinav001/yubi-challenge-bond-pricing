"""CSV loaders for term sheets, par curves and demand observations.

Schemas (header row required, extra columns ignored)
---------------------------------------------------
bonds  : id, coupon_pct, frequency, issue_date, maturity_date, day_count,
         [business_day_convention], [redemption], [face], [currency],
         quote_type (yield|price), quote (yield in % or clean price per 100)
curve  : tenor_years, par_yield_pct
demand : price, quantity
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import List, Tuple

from bondengine.errors import BondEngineError, MarketDataError
from bondengine.instruments.bond import FixedRateBond


@dataclass(frozen=True)
class QuotedBond:
    bond: FixedRateBond
    quote_type: str   # "yield" | "price"
    quote: float      # yield as decimal, or clean price per 100


def _read_rows(path: Path) -> List[dict]:
    if not path.is_file():
        raise BondEngineError(f"file not found: {path}")
    with path.open(newline="", encoding="utf-8") as fh:
        rows = [
            {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            for row in csv.DictReader(fh)
        ]
    if not rows:
        raise BondEngineError(f"{path} contains no data rows")
    return rows


def load_bonds(path: "str | Path") -> List[QuotedBond]:
    out = []
    for line, row in enumerate(_read_rows(Path(path)), start=2):
        try:
            bond = FixedRateBond(
                identifier=row["id"],
                coupon_rate=float(row["coupon_pct"]) / 100.0,
                frequency=int(row["frequency"]),
                issue_date=date.fromisoformat(row["issue_date"]),
                maturity_date=date.fromisoformat(row["maturity_date"]),
                day_count=row.get("day_count") or "ACT/ACT ICMA",
                business_day_convention=row.get("business_day_convention") or "Following",
                redemption=float(row.get("redemption") or 100.0),
                face=float(row.get("face") or 100.0),
                currency=row.get("currency") or "INR",
            )
            qtype = (row.get("quote_type") or "yield").lower()
            if qtype not in ("yield", "price"):
                raise BondEngineError(f"quote_type must be 'yield' or 'price', got {qtype!r}")
            q = float(row["quote"])
            out.append(QuotedBond(bond, qtype, q / 100.0 if qtype == "yield" else q))
        except (KeyError, ValueError) as exc:
            raise BondEngineError(f"{path}:{line}: invalid bond row ({exc})") from exc
    return out


def load_par_curve(path: "str | Path") -> Tuple[List[float], List[float]]:
    tenors, yields = [], []
    for line, row in enumerate(_read_rows(Path(path)), start=2):
        try:
            tenors.append(float(row["tenor_years"]))
            yields.append(float(row["par_yield_pct"]) / 100.0)
        except (KeyError, ValueError) as exc:
            raise MarketDataError(f"{path}:{line}: invalid curve row ({exc})") from exc
    return tenors, yields


def load_demand(path: "str | Path") -> Tuple[List[float], List[float]]:
    prices, qty = [], []
    for line, row in enumerate(_read_rows(Path(path)), start=2):
        try:
            prices.append(float(row["price"]))
            qty.append(float(row["quantity"]))
        except (KeyError, ValueError) as exc:
            raise MarketDataError(f"{path}:{line}: invalid demand row ({exc})") from exc
    return prices, qty
