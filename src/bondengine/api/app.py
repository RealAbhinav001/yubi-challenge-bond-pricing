"""FastAPI service: JSON pricing API + the Meridian dashboard (static SPA).

Handlers are thin: validate (pydantic) -> call the engine -> serialize. All
CPU-bound handlers are plain ``def`` so Starlette runs them in its worker
thread pool instead of blocking the event loop. The engine is pure and
immutable, so concurrent requests need no locking (the benchmark endpoint
takes a lock only to stop benchmark storms from skewing each other).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from bondengine import __version__
from bondengine.api.schemas import (
    AnalyzeRequest,
    BatchRequest,
    CurveIn,
    DemandRequest,
    ElasticityRequest,
)
from bondengine.api.serializers import (
    analytics_dict,
    curve_dict,
    portfolio_row_dict,
    scenario_curve,
)
from bondengine.conventions.calendar import BusinessDayConvention
from bondengine.conventions.daycount import DayCount
from bondengine.errors import BondEngineError
from bondengine.io.loaders import load_bonds, load_demand, load_par_curve
from bondengine.pricing.curve import bootstrap_par_curve, price_on_curve, z_spread
from bondengine.pricing.elasticity import DemandCurve, estimate_demand_elasticity, issuance_impact
from bondengine.pricing.vectorized import BondBatch
from bondengine.pricing.yield_pricer import analyze, settlement_state
from bondengine.services.benchmark import run_benchmark
from bondengine.services.portfolio import evaluate_portfolio

log = logging.getLogger("bondengine.api")

_PKG_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = _PKG_DIR / "web"
DATA_DIR = Path(os.environ.get("MERIDIAN_DATA_DIR", _PKG_DIR.parent.parent / "data"))
SAMPLE_SETTLEMENT = os.environ.get("MERIDIAN_SETTLEMENT", "2026-12-08")

_bench_lock = threading.Lock()


def _curve_from(c: CurveIn):
    return bootstrap_par_curve(c.tenors, [p / 100.0 for p in c.par_yields_pct], c.frequency)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Meridian Bond Pricing Engine",
        version=__version__,
        description="Deterministic, high-throughput fixed-income pricing.",
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.exception_handler(BondEngineError)
    async def _domain_error(_: Request, exc: BondEngineError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc), "type": type(exc).__name__})

    @app.middleware("http")
    async def _timing(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - t0) * 1e3
        response.headers["Server-Timing"] = f"engine;dur={elapsed_ms:.3f}"
        if request.url.path == "/" or request.url.path.startswith("/static"):
            # Unversioned assets: always revalidate (ETag makes this a cheap 304).
            response.headers["Cache-Control"] = "no-cache"
        if request.url.path.startswith("/api"):
            log.info("%s %s %d %.2fms", request.method, request.url.path, response.status_code, elapsed_ms)
        return response

    # ------------------------------------------------------------- meta
    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/meta")
    def meta() -> Dict[str, Any]:
        return {
            "version": __version__,
            "day_counts": [d.value for d in DayCount],
            "business_day_conventions": [c.value for c in BusinessDayConvention],
            "frequencies": [1, 2, 4, 12],
            "sample_settlement": SAMPLE_SETTLEMENT,
        }

    # ---------------------------------------------------------- pricing
    @app.post("/api/analyze")
    def analyze_bond(req: AnalyzeRequest) -> Dict[str, Any]:
        bond = req.bond.to_domain()
        if req.quote_type == "yield":
            a = analyze(bond, req.settlement, yield_to_maturity=req.quote / 100.0)
        else:
            a = analyze(bond, req.settlement, clean_price=req.quote)
        state = settlement_state(bond, req.settlement)
        out = analytics_dict(a)
        out["scenario"] = scenario_curve(a, state, req.scenario_range_bps)
        if req.curve is not None:
            curve = _curve_from(req.curve)
            out["z_spread_bps"] = z_spread(bond, req.settlement, a.clean_price, curve) * 1e4
            out["curve_clean_price"] = price_on_curve(bond, req.settlement, curve)[0]
        return out

    @app.post("/api/curve")
    def curve(req: CurveIn) -> Dict[str, Any]:
        c = _curve_from(req)
        return curve_dict(c, list(req.tenors), list(req.par_yields_pct))

    @app.post("/api/batch")
    def batch(req: BatchRequest) -> Dict[str, Any]:
        if len(req.yields_pct) not in (1, len(req.bonds)):
            raise BondEngineError("yields_pct must have length 1 or match bonds")
        b = BondBatch.from_bonds([x.to_domain() for x in req.bonds], req.settlement)
        y = np.asarray(req.yields_pct) / 100.0
        t0 = time.perf_counter()
        r = b.risk(y)
        kernel_us = (time.perf_counter() - t0) * 1e6
        return {
            "kernel_us": kernel_us,
            "clean": r.clean.tolist(),
            "dirty": r.dirty.tolist(),
            "modified_duration": r.modified_duration.tolist(),
            "convexity": r.convexity.tolist(),
            "dv01": r.dv01.tolist(),
        }

    # ------------------------------------------------------- elasticity
    @app.post("/api/demand")
    def demand(req: DemandRequest) -> Dict[str, Any]:
        bond = req.bond.to_domain()
        curve = DemandCurve(req.reference_price, req.reference_quantity, req.elasticity)
        lo = req.reference_quantity / req.max_multiple
        hi = req.reference_quantity * req.max_multiple
        qs = [lo * (hi / lo) ** (i / (req.points - 1)) for i in range(req.points)]
        qs.append(req.reference_quantity * req.highlight_multiple)
        impacts = issuance_impact(bond, req.settlement, curve, qs)
        rows = [
            {
                "quantity": i.quantity,
                "price": i.clearing_price,
                "yield_pct": i.clearing_yield * 100.0,
                "concession_bps": i.concession_bps,
                "proceeds": i.proceeds,
            }
            for i in impacts
        ]
        return {
            "points": rows[:-1],
            "highlight": rows[-1],
            "reference_yield_pct": impacts[0].reference_yield * 100.0,
        }

    @app.post("/api/demand/estimate")
    def estimate(req: ElasticityRequest) -> Dict[str, Any]:
        e = estimate_demand_elasticity(req.prices, req.quantities)
        return {
            "elasticity": e.elasticity,
            "reference_price": e.reference_price,
            "reference_quantity": e.reference_quantity,
            "r_squared": e.r_squared,
            "standard_error": e.standard_error,
            "observations": e.observations,
        }

    # ------------------------------------------------- sample workflows
    @app.get("/api/portfolio")
    def portfolio() -> Dict[str, Any]:
        return _sample_portfolio()

    @app.get("/api/benchmark")
    def benchmark(bonds: int = Query(20_000, ge=1_000, le=200_000)) -> Dict[str, Any]:
        if not _bench_lock.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="a benchmark is already running")
        try:
            return run_benchmark(n_bonds=bonds, scalar_samples=1_000).to_dict()
        finally:
            _bench_lock.release()

    # ------------------------------------------------------------- web
    if WEB_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(WEB_DIR / "index.html")

    return app


@lru_cache(maxsize=1)
def _sample_portfolio() -> Dict[str, Any]:
    from datetime import date

    settle = date.fromisoformat(SAMPLE_SETTLEMENT)
    tenors, pars = load_par_curve(DATA_DIR / "sample_curve.csv")
    curve = bootstrap_par_curve(tenors, pars, 2)
    rows = evaluate_portfolio(load_bonds(DATA_DIR / "sample_bonds.csv"), settle, curve)
    prices, qty = load_demand(DATA_DIR / "sample_demand.csv")
    est = estimate_demand_elasticity(prices, qty)
    return {
        "settlement": settle.isoformat(),
        "rows": [portfolio_row_dict(r) for r in rows],
        "curve": {"tenors": tenors, "par_yields_pct": [p * 100 for p in pars]},
        "demand": {
            "prices": prices,
            "quantities": qty,
            "elasticity": est.elasticity,
            "reference_price": est.reference_price,
            "reference_quantity": est.reference_quantity,
            "r_squared": est.r_squared,
            "standard_error": est.standard_error,
        },
    }


app = create_app()
