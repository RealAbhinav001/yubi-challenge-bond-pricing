"""Reproducible throughput / latency benchmark.

A synthetic book is generated from a *seeded* RNG (bit-identical across runs),
covering every day count and frequency, tenors from 3 months to 40 years and
coupons from 0% to 12%. We measure:

* scalar engine latency per full analytics call (p50 / p99),
* batch setup cost (schedule + cash-flow matrix build),
* batch kernel throughput for price, risk and yield solve,
* scalar <-> batch numerical parity on the whole book.
"""

from __future__ import annotations

import platform
import time
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import List

import numpy as np

from bondengine.conventions.daycount import DayCount
from bondengine.instruments.bond import FixedRateBond
from bondengine.pricing.vectorized import BondBatch
from bondengine.pricing.yield_pricer import analyze, dirty_price_from_state, settlement_state

SETTLEMENT = date(2026, 12, 8)


def synthetic_book(n: int, seed: int = 7) -> List[FixedRateBond]:
    rng = np.random.default_rng(seed)
    day_counts = list(DayCount)
    freqs = np.array([1, 2, 2, 2, 4, 12])
    bonds = []
    for i in range(n):
        tenor_days = int(rng.integers(90, 365 * 40))
        age_days = int(rng.integers(1, 365 * 10))
        issue = SETTLEMENT - timedelta(days=age_days)
        maturity = SETTLEMENT + timedelta(days=tenor_days)
        bonds.append(
            FixedRateBond(
                identifier=f"SYN-{i:07d}",
                coupon_rate=round(float(rng.uniform(0.0, 0.12)), 5),
                frequency=int(rng.choice(freqs)),
                issue_date=issue,
                maturity_date=maturity,
                day_count=day_counts[int(rng.integers(0, len(day_counts)))],
            )
        )
    return bonds


@dataclass(frozen=True)
class BenchmarkReport:
    bonds: int
    total_cashflows: int
    scalar_samples: int
    scalar_p50_us: float
    scalar_p99_us: float
    scalar_throughput_per_s: float
    batch_setup_s: float
    batch_price_throughput_per_s: float
    batch_risk_throughput_per_s: float
    batch_yield_solve_throughput_per_s: float
    speedup_vs_scalar: float
    parity_max_abs_diff: float
    yield_roundtrip_max_abs_diff_bp: float
    python: str
    numpy: str
    machine: str

    def to_dict(self) -> dict:
        return asdict(self)


def _best_of(fn, repeats: int) -> float:
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def run_benchmark(n_bonds: int = 20_000, scalar_samples: int = 2_000, seed: int = 7) -> BenchmarkReport:
    bonds = synthetic_book(n_bonds, seed)
    rng = np.random.default_rng(seed + 1)
    yields = rng.uniform(0.01, 0.12, size=n_bonds)

    # Scalar latency: full analytics (schedule cached after first touch, like production).
    sample_idx = np.linspace(0, n_bonds - 1, min(scalar_samples, n_bonds)).astype(int)
    for i in sample_idx[:50]:  # warm-up
        analyze(bonds[i], SETTLEMENT, yield_to_maturity=float(yields[i]))
    lat = []
    for i in sample_idx:
        t0 = time.perf_counter()
        analyze(bonds[i], SETTLEMENT, yield_to_maturity=float(yields[i]))
        lat.append(time.perf_counter() - t0)
    lat_us = np.array(lat) * 1e6

    t0 = time.perf_counter()
    batch = BondBatch.from_bonds(bonds, SETTLEMENT)
    setup = time.perf_counter() - t0

    t_price = _best_of(lambda: batch.dirty_prices(yields), 5)
    t_risk = _best_of(lambda: batch.risk(yields), 3)
    clean = batch.clean_prices(yields)
    t_solve = _best_of(lambda: batch.yields_from_clean(clean), 3)

    # Parity: scalar reference vs batch on a sample, and price->yield round trip on the whole book.
    dirty_batch = batch.dirty_prices(yields)
    parity = max(
        abs(dirty_price_from_state(settlement_state(bonds[i], SETTLEMENT), float(yields[i])) - dirty_batch[i])
        for i in sample_idx
    )
    roundtrip = float(np.max(np.abs(batch.yields_from_clean(clean) - yields))) * 1e4

    scalar_mean = float(lat_us.mean())
    return BenchmarkReport(
        bonds=n_bonds,
        total_cashflows=batch.total_cashflows,
        scalar_samples=len(sample_idx),
        scalar_p50_us=float(np.percentile(lat_us, 50)),
        scalar_p99_us=float(np.percentile(lat_us, 99)),
        scalar_throughput_per_s=1e6 / scalar_mean,
        batch_setup_s=setup,
        batch_price_throughput_per_s=n_bonds / t_price,
        batch_risk_throughput_per_s=n_bonds / t_risk,
        batch_yield_solve_throughput_per_s=n_bonds / t_solve,
        speedup_vs_scalar=(n_bonds / t_risk) / (1e6 / scalar_mean),
        parity_max_abs_diff=float(parity),
        yield_roundtrip_max_abs_diff_bp=roundtrip,
        python=platform.python_version(),
        numpy=np.__version__,
        machine=f"{platform.system()} {platform.machine()}",
    )
