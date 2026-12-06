"""Vectorized batch pricing engine (NumPy, ragged / CSR layout).

Design
------
Calendar logic (schedules, stubs, accrual) is inherently branchy and stays in
the scalar engine. It runs **once per (bond, settlement)** to flatten every
remaining cash flow of the book into three contiguous arrays:

    amounts[j], times[j], row[j]       j = 0 .. total_cashflows-1

This is a CSR-style ragged layout: no zero padding, so a book mixing 3-month
bills with 40-year monthly-pay bonds costs ``O(total cash flows)`` rather than
``O(N * max_flows)``. Every yield-dependent operation - price, yield solve,
duration, convexity - is then elementwise arithmetic followed by a segmented
sum (``np.add.reduceat``), with no Python loop over bonds.

Parity contract: for every bond the batch engine reproduces the scalar engine
to within 1e-9 per 100 face (asserted in ``tests/invariants``). The scalar
path is the reference implementation; this one is the throughput path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence, Tuple

import numpy as np

from bondengine.errors import BondEngineError, ConvergenceError
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.yield_pricer import settlement_state

_MAX_NEWTON_ITER = 60
_YIELD_LO, _YIELD_HI = -0.9, 10.0


@dataclass(frozen=True)
class BatchRisk:
    dirty: np.ndarray
    clean: np.ndarray
    macaulay_duration: np.ndarray
    modified_duration: np.ndarray
    convexity: np.ndarray
    dv01: np.ndarray


class BondBatch:
    """An immutable book of N bonds, each with its own settlement date."""

    __slots__ = ("amounts", "times", "row", "offsets", "frequency", "accrued", "size", "total_cashflows")

    def __init__(
        self,
        amounts: np.ndarray,
        times: np.ndarray,
        row: np.ndarray,
        offsets: np.ndarray,
        frequency: np.ndarray,
        accrued: np.ndarray,
    ):
        self.amounts = amounts        # (C,) cash-flow amounts per 100 face
        self.times = times            # (C,) t_k in coupon periods
        self.row = row                # (C,) owning bond index
        self.offsets = offsets        # (N,) start of each bond's segment (reduceat indices)
        self.frequency = frequency    # (N,)
        self.accrued = accrued        # (N,)
        self.size = int(frequency.shape[0])
        self.total_cashflows = int(amounts.shape[0])
        for arr in (amounts, times, row, offsets, frequency, accrued):
            arr.setflags(write=False)

    @classmethod
    def from_bonds(cls, bonds: Sequence[FixedRateBond], settlement: "date | Sequence[date]") -> "BondBatch":
        if not bonds:
            raise BondEngineError("batch must contain at least one bond")
        settles = [settlement] * len(bonds) if isinstance(settlement, date) else list(settlement)
        if len(settles) != len(bonds):
            raise BondEngineError("one settlement date per bond is required")
        states = [settlement_state(b, s) for b, s in zip(bonds, settles)]
        counts = np.fromiter((len(s.cashflows) for s in states), dtype=np.int64, count=len(states))
        offsets = np.zeros(len(states), dtype=np.int64)
        np.cumsum(counts[:-1], out=offsets[1:])
        amounts = np.fromiter((a for s in states for a in s.amounts), dtype=np.float64, count=int(counts.sum()))
        times = np.fromiter((t for s in states for t in s.times), dtype=np.float64, count=int(counts.sum()))
        row = np.repeat(np.arange(len(states), dtype=np.int64), counts)
        frequency = np.array([b.frequency for b in bonds], dtype=np.float64)
        accrued = np.array([s.accrued for s in states], dtype=np.float64)
        return cls(amounts, times, row, offsets, frequency, accrued)

    # ------------------------------------------------------------------ core
    def _segment_sum(self, values: np.ndarray) -> np.ndarray:
        return np.add.reduceat(values, self.offsets)

    def _check_yields(self, yields: "float | np.ndarray") -> np.ndarray:
        y = np.broadcast_to(np.asarray(yields, dtype=np.float64), (self.size,)).copy()
        if not np.all(np.isfinite(y)) or np.any(y <= _YIELD_LO - 1e-12) or np.any(y > _YIELD_HI):
            raise BondEngineError(f"yields must be finite and within ({_YIELD_LO}, {_YIELD_HI}]")
        return y

    def _present_values(self, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Per-cash-flow PV and the per-bond log(1 + y/f)."""
        log_base = np.log1p(y / self.frequency)
        pv = self.amounts * np.exp(-self.times * log_base[self.row])
        return pv, log_base

    def dirty_prices(self, yields: "float | np.ndarray") -> np.ndarray:
        pv, _ = self._present_values(self._check_yields(yields))
        return self._segment_sum(pv)

    def clean_prices(self, yields: "float | np.ndarray") -> np.ndarray:
        return self.dirty_prices(yields) - self.accrued

    def risk(self, yields: "float | np.ndarray") -> BatchRisk:
        y = self._check_yields(yields)
        pv, _ = self._present_values(y)
        f = self.frequency
        base = 1.0 + y / f
        p = self._segment_sum(pv)
        tpv = self.times * pv
        mac = self._segment_sum(tpv) / (p * f)
        conv = self._segment_sum(tpv * (self.times + 1.0)) / (p * f * f * base * base)
        mod = mac / base
        return BatchRisk(
            dirty=p,
            clean=p - self.accrued,
            macaulay_duration=mac,
            modified_duration=mod,
            convexity=conv,
            dv01=mod * p * 1e-4,
        )

    # ----------------------------------------------------------- yield solve
    def _price_and_slope(self, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        pv, _ = self._present_values(y)
        p = self._segment_sum(pv)
        dp = -self._segment_sum(self.times * pv) / (self.frequency + y)
        return p, dp

    def yields_from_clean(self, clean_prices: "float | np.ndarray", *, tol: float = 1e-12) -> np.ndarray:
        """Vectorized safeguarded Newton: every lane keeps its own monotone bracket."""
        clean = np.broadcast_to(np.asarray(clean_prices, dtype=np.float64), (self.size,))
        target = clean + self.accrued
        if not np.all(np.isfinite(target)) or np.any(target <= 0):
            raise BondEngineError("prices must be positive and finite")

        lo = np.full(self.size, _YIELD_LO)
        hi = np.full(self.size, _YIELD_HI)
        p_lo, _ = self._price_and_slope(lo)
        p_hi, _ = self._price_and_slope(hi)
        if np.any(p_hi > target) or np.any(p_lo < target):
            raise ConvergenceError("one or more prices imply a yield outside the supported range")

        # Starting point: yield of a single equivalent payment at the weighted horizon.
        f = self.frequency
        last_t = self.times[np.append(self.offsets[1:], self.total_cashflows) - 1]
        total = self._segment_sum(self.amounts)
        y = f * ((total / target) ** (1.0 / np.maximum(last_t, 1e-6)) - 1.0)
        y = np.clip(y, lo + 1e-9, hi - 1e-9)
        scale = np.maximum(1.0, target)

        for _ in range(_MAX_NEWTON_ITER):
            p, dp = self._price_and_slope(y)
            err = p - target
            done = np.abs(err) <= tol * scale
            if np.all(done):
                return y
            lo = np.where(err > 0, y, lo)
            hi = np.where(err > 0, hi, y)
            with np.errstate(divide="ignore", invalid="ignore"):
                y_new = y - err / dp
            bad = ~np.isfinite(y_new) | (y_new <= lo) | (y_new >= hi)
            y_new = np.where(bad, 0.5 * (lo + hi), y_new)
            y = np.where(done, y, y_new)
        p, _ = self._price_and_slope(y)
        if np.any(np.abs(p - target) > 1e-8 * scale):
            raise ConvergenceError("vectorized yield solver did not converge")
        return y
