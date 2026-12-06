# Meridian: High-Precision Bond Pricing Engine

> Yubi Engineering Campus Challenge: **Problem 1, High-Precision Bond Pricing Engine**

A deterministic, high-throughput fixed-income pricing engine with a live web console.
It handles term-sheet conventions (6 day counts, 5 business-day rules, EOM, front stubs),
cash-flow schedules, street-convention yield and price, analytic risk, curve bootstrapping,
Z-spreads and **price elasticity**: both the yield elasticity of price and the price
elasticity of *demand* for new issuance.

---

## Run it: one command

```bash
make run                      # Linux / macOS / WSL
```
```powershell
.\run.ps1                     # Windows PowerShell
```
```bash
docker compose up --build     # anywhere with Docker
```

All three build the container, **price the sample book end to end** (printed table and
`out/results.json`), then serve the dashboard at **http://localhost:8000**.
Cold build plus run takes well under 3 minutes.

| Task | Command |
|---|---|
| Tests inside the container build | `make docker-test` (or `docker build --target test .`) |
| Local tests, no Docker | `pip install --no-deps -r requirements.lock` then `PYTHONPATH=src python -m pytest` |
| Your own data | `python -m bondengine demo --bonds my.csv --curve curve.csv --demand demand.csv --settlement 2026-12-08` |
| Benchmark | `python -m bondengine bench --bonds 100000` |
| API + dashboard | `python -m bondengine serve` · OpenAPI docs at `/docs` |

---

## Architecture & execution flow

```mermaid
flowchart LR
  subgraph Inputs
    TS[Term sheets CSV / JSON]
    MD[Par curve]
    BB[Book-build P,Q]
  end
  subgraph Conventions["conventions/"]
    DC[Day counts<br/>30/360 US · 30E/360 · ACT/ACT ICMA/ISDA · ACT/360 · ACT/365F]
    CAL[Business calendar<br/>Following · ModFollowing · Preceding · T+n]
  end
  subgraph Instruments["instruments/"]
    SCH[Backward schedule gen<br/>EOM · front stubs · no date drift]
    BOND[FixedRateBond<br/>immutable, validated]
  end
  subgraph Pricing["pricing/"]
    ST[SettlementState<br/>accrued · w · cash flows]
    YP[Scalar yield pricer<br/>reference path, fsum]
    VB[BondBatch<br/>NumPy CSR, throughput path]
    CV[Zero curve bootstrap<br/>log-linear DF · Z-spread]
    EL[Elasticity<br/>yield and demand]
  end
  subgraph Delivery
    CLI[CLI demo / bench]
    API[FastAPI service]
    UI[Meridian console]
  end
  TS --> BOND --> SCH --> ST
  DC --> ST
  CAL --> SCH
  ST --> YP & VB
  MD --> CV
  BB --> EL
  YP --> CV & EL
  YP & VB & CV & EL --> CLI & API --> UI
```

**Flow of one pricing request**
1. The `FixedRateBond` is validated once and is immutable, so it is safe to share and to use as a cache key.
2. The schedule is generated backward from maturity (each date computed directly from maturity, so dates never drift), with EOM snapping and a short front stub if the issue date is off-cycle. It is LRU-cached per bond.
3. `settlement_state` finds the period by binary search, then computes accrued interest, the discount fraction `w` (per day count) and the remaining cash flows at `t_k = w + k`.
4. Price = `Σ CF_k · (1+y/f)^(−t_k)` with compensated summation (`math.fsum`). Yield is found by a safeguarded Newton solver with a monotone bracket (it never diverges). Duration and convexity are analytic derivatives of the same sum.
5. The batch path flattens N bonds into contiguous `(amount, t, row)` arrays. Price, risk and yield-solve are then vectorized plus a segmented `reduceat`, with no Python loop over bonds.

## Repository layout

```
src/bondengine/
  conventions/   daycount.py · calendar.py
  instruments/   bond.py · schedule.py
  pricing/       yield_pricer.py · vectorized.py · curve.py · elasticity.py · solvers.py
  services/      portfolio.py (shared CLI/API workflow) · benchmark.py (seeded)
  api/           app.py (FastAPI) · schemas.py (pydantic, extra=forbid) · serializers.py
  io/            loaders.py (CSV, line-numbered errors)
  web/           index.html · css/ · js/  (zero-build SPA, hand-rolled SVG charts)
  cli.py
tests/
  unit/          day counts, calendars, schedules, Excel reference parity, curve, elasticity
  invariants/    Hypothesis property tests (300 derandomized examples each)
  edge/          adversarial inputs, 100-year monthly bond, leap days, loaders
  api/           HTTP contract, validation, dashboard serving
data/            synthetic sample book, par curve, book-build observations
```

## Conventions & units
* Prices are **per 100 face**; `face` only scales currency amounts (settlement amount, position DV01).
* The API uses **percent** for rates (`6.52` means 6.52%); the engine uses decimals internally.
* Accrual uses **unadjusted** coupon dates; cash moves on **adjusted** business days (used for curve discounting).
* The compounding convention is ICMA / Excel `PRICE`. In the final period it stays compounded (no switch to simple yield).

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/meta` | liveness, supported conventions |
| POST | `/api/analyze` | full analytics from a yield **or** a clean price (+ optional curve → Z-spread) |
| POST | `/api/curve` | bootstrap a par curve → zeros, forwards, DFs |
| POST | `/api/batch` | vectorized price + risk for up to 10k bonds |
| POST | `/api/demand` · `/api/demand/estimate` | issuance demand curve · OLS elasticity fit |
| GET | `/api/portfolio` · `/api/benchmark` | sample book · live benchmark |

Domain errors return `422 {"detail", "type"}`. Every response carries a `Server-Timing` header.
