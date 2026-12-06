"""Command-line entry point.

    python -m bondengine demo   [--bonds CSV] [--curve CSV] [--demand CSV] [--settlement YYYY-MM-DD] [--out DIR]
    python -m bondengine bench  [--bonds N]
    python -m bondengine serve  [--host H] [--port P]
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import List, Optional, Sequence

from bondengine import __version__
from bondengine.errors import BondEngineError

_ROOT = Path(__file__).resolve().parent.parent.parent
_DATA = Path(os.environ.get("MERIDIAN_DATA_DIR", _ROOT / "data"))

_USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _USE_COLOR else text


def _banner(title: str) -> None:
    print()
    print(_c(f"  ◆ {title}", "1;38;5;209"))
    print(_c("  " + "─" * 108, "38;5;240"))


def _fmt(v: Optional[float], spec: str) -> str:
    return "—" if v is None else format(v, spec)


def _table(headers: Sequence[str], rows: List[Sequence[str]]) -> None:
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    print("  " + _c("  ".join(h.rjust(w) if i else h.ljust(w) for i, (h, w) in enumerate(zip(headers, widths))), "38;5;110"))
    for r in rows:
        print("  " + "  ".join(c.rjust(w) if i else c.ljust(w) for i, (c, w) in enumerate(zip(r, widths))))


def cmd_demo(args: argparse.Namespace) -> int:
    from bondengine.api.serializers import portfolio_row_dict
    from bondengine.io.loaders import load_bonds, load_demand, load_par_curve
    from bondengine.pricing.curve import bootstrap_par_curve
    from bondengine.pricing.elasticity import estimate_demand_elasticity, issuance_impact
    from bondengine.services.benchmark import run_benchmark
    from bondengine.services.portfolio import evaluate_portfolio

    t_start = time.perf_counter()
    settle = date.fromisoformat(args.settlement)
    print(_c(f"\n  MERIDIAN  ·  fixed-income pricing engine v{__version__}", "1;38;5;223"))
    print(_c(f"  settlement {settle}  ·  bonds {args.bonds}", "38;5;245"))

    tenors, pars = load_par_curve(args.curve)
    curve = bootstrap_par_curve(tenors, pars, 2)
    _banner("Zero curve (bootstrapped from par, log-linear DF)")
    _table(
        ["tenor (y)", "par %", "zero %", "DF"],
        [[f"{t:g}", f"{p*100:.3f}", f"{curve.zero_rate(t)*100:.4f}", f"{curve.discount(t):.6f}"] for t, p in zip(tenors, pars)],
    )

    quoted = load_bonds(args.bonds)
    rows = evaluate_portfolio(quoted, settle, curve)
    _banner("Portfolio analytics (per 100 face)")
    table = []
    for r in rows:
        a = r.analytics
        if a is None:
            table.append([r.identifier, _c("ERROR: " + (r.error or ""), "31")] + [""] * 8)
            continue
        table.append(
            [
                r.identifier,
                a.bond.day_count.value,
                f"{a.yield_to_maturity*100:.4f}",
                f"{a.clean_price:.6f}",
                f"{a.accrued_interest:.6f}",
                f"{a.dirty_price:.6f}",
                f"{a.risk.modified_duration:.4f}",
                f"{a.risk.convexity:.3f}",
                f"{a.risk.dv01:.5f}",
                _fmt(r.z_spread_bps, ".1f"),
            ]
        )
    _table(["id", "day count", "yield %", "clean", "accrued", "dirty", "mod dur", "convexity", "DV01", "Z-spr bp"], table)

    prices, qty = load_demand(args.demand)
    est = estimate_demand_elasticity(prices, qty)
    _banner("Price elasticity of demand (log-log OLS on book-build)")
    print(f"  ε = {est.elasticity:.3f} ± {est.standard_error:.3f}   R² = {est.r_squared:.4f}   "
          f"ref ({est.reference_price:.3f}, {est.reference_quantity:,.0f})  n={est.observations}")
    # Illustrate issuance impact on the coupon bond trading closest to the book-build price level.
    priced = [r for r in rows if r.analytics is not None and r.analytics.bond.coupon_rate > 0
              and r.analytics.risk.modified_duration >= 2.0]
    first_ok = min(priced, key=lambda r: abs(r.analytics.clean_price - est.reference_price), default=None)
    impacts = []
    if first_ok is not None:
        demand_curve = est.curve()
        sizes = [est.reference_quantity * m for m in (0.5, 1.0, 1.5, 2.0, 3.0)]
        impacts = issuance_impact(first_ok.analytics.bond, settle, demand_curve, sizes)
        _table(
            [f"size ({first_ok.identifier})", "clear px", "yield %", "concession bp"],
            [[f"{i.quantity:,.0f}", f"{i.clearing_price:.4f}", f"{i.clearing_yield*100:.4f}", f"{i.concession_bps:+.2f}"] for i in impacts],
        )

    bench = None
    if not args.skip_bench:
        _banner(f"Throughput benchmark ({args.bench_bonds:,} synthetic bonds, seeded)")
        bench = run_benchmark(n_bonds=args.bench_bonds, scalar_samples=500)
        print(f"  scalar analytics   p50 {bench.scalar_p50_us:8.1f} µs   p99 {bench.scalar_p99_us:8.1f} µs")
        print(f"  batch price        {bench.batch_price_throughput_per_s:>12,.0f} bonds/s")
        print(f"  batch full risk    {bench.batch_risk_throughput_per_s:>12,.0f} bonds/s   ({bench.speedup_vs_scalar:.0f}× scalar)")
        print(f"  batch yield solve  {bench.batch_yield_solve_throughput_per_s:>12,.0f} bonds/s")
        print(f"  parity |scalar-batch| max {bench.parity_max_abs_diff:.2e}   yield round-trip max {bench.yield_roundtrip_max_abs_diff_bp:.2e} bp")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": __version__,
        "settlement": settle.isoformat(),
        "portfolio": [portfolio_row_dict(r) for r in rows],
        "elasticity": {
            "epsilon": est.elasticity,
            "standard_error": est.standard_error,
            "r_squared": est.r_squared,
            "issuance": [i.__dict__ for i in impacts],
        },
        "benchmark": bench.to_dict() if bench else None,
    }
    (out / "results.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    with (out / "portfolio.csv").open("w", newline="", encoding="utf-8") as fh:
        fields = ["id", "yield_pct", "clean_price", "accrued_interest", "dirty_price",
                  "modified_duration", "convexity", "dv01", "z_spread_bps", "error"]
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in payload["portfolio"]:
            w.writerow(r)
    errors = sum(1 for r in rows if r.error)
    print(_c(f"\n  ✓ {len(rows) - errors}/{len(rows)} bonds priced · results → {out}/results.json, portfolio.csv"
             f" · {time.perf_counter() - t_start:.2f}s\n", "1;38;5;114"))
    return 1 if errors else 0


def cmd_bench(args: argparse.Namespace) -> int:
    from bondengine.services.benchmark import run_benchmark

    report = run_benchmark(n_bonds=args.bonds)
    print(json.dumps(report.to_dict(), indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    print(_c(f"\n  MERIDIAN dashboard → http://localhost:{args.port}\n", "1;38;5;209"))
    uvicorn.run("bondengine.api.app:app", host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bondengine", description="Meridian fixed-income pricing engine")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("demo", help="price the sample (or your) portfolio end to end")
    d.add_argument("--bonds", default=str(_DATA / "sample_bonds.csv"))
    d.add_argument("--curve", default=str(_DATA / "sample_curve.csv"))
    d.add_argument("--demand", default=str(_DATA / "sample_demand.csv"))
    d.add_argument("--settlement", default=os.environ.get("MERIDIAN_SETTLEMENT", "2026-12-08"))
    d.add_argument("--out", default="out")
    d.add_argument("--bench-bonds", type=int, default=20_000)
    d.add_argument("--skip-bench", action="store_true")
    d.set_defaults(func=cmd_demo)

    b = sub.add_parser("bench", help="run the throughput / latency benchmark")
    b.add_argument("--bonds", type=int, default=100_000)
    b.set_defaults(func=cmd_bench)

    s = sub.add_parser("serve", help="start the API + dashboard")
    s.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except BondEngineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
