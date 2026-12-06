**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine  
**Candidate Name:** Abhinav Chaubey  
**Institution & Roll Identifier:** VIT Bhopal University | 23BSA10065  
**GitHub Repository Link:** https://github.com/RealAbhinav001/yubi-challenge-bond-pricing  
**Target Commit Hash:** the submission commit on `main`, as given to the campus coordinator

## 1. Problem Definition
Price fixed-rate bonds deterministically and at scale. From a term sheet, a settlement date and one quote (a yield or a price), return exact price, accrued interest, cash flows and risk under real market conventions. Value the bond against a curve and model price elasticity.

## 2. Solution Approach with use case
1. The user enters a term sheet and a yield or price.
2. The engine builds the schedule (EOM rule, stubs, business days) and solves the other side of the quote.
3. It returns price, accrued interest, duration, convexity, DV01 and yield elasticity.
4. A bootstrapped curve gives the Z-spread and fair value. A demand curve fitted on book-build data gives the clearing price and concession for any issue size.
5. The batch engine reprices a whole book in one vectorized call.

**Trade-offs:** float64 with `math.fsum` instead of `Decimal`: Excel parity to 1e-9, about 100× faster. A scalar reference engine and a NumPy batch engine are bound by a parity contract, for auditability plus speed.

## 3. User Interface
A zero-build single-page app: live yield scrubber, risk tiles, five SVG charts, a clickable book and a one-click benchmark.

## 4. System Architecture & Technical Approach
- **Pricing:** `Dirty = Σ CF_k·(1+y/f)^-(w+k)`, where `w` is the fraction of the current period still to run, per day count (30/360: `1−A/E`; ACT/ACT: `DSC/E`; ACT/360 and 365F: `DSC·f/basis`). Duration and convexity are analytic derivatives of the same sum. Yield comes from Newton's method inside a monotone bisection-safeguarded bracket.
- **Curve:** zero rates interpolated linearly in `r·t` (piecewise-flat forwards), Brent bootstrap, Z-spread to the adjusted payment dates.
- **Elasticity:** yield elasticity is `−D_mod·y`. Demand follows `Q=Q₀(P/P₀)^−ε`, with ε estimated by log-log OLS, then inverted to a clearing yield and concession.
- **Data structures:** immutable bonds with LRU-cached schedules. The batch path uses a **CSR ragged layout** (`amount, t, row` plus `np.add.reduceat`): O(cash flows), no padding, **5× faster** than a padded matrix.

## 5. Invariants, Concurrency & Edge Conditions
108 tests; Hypothesis properties run 300 derandomized random term sheets each.
- Matches Excel PRICE/YIELD/DURATION/MDURATION; price → yield round-trips to <1e-9.
- `dirty = clean + accrued`; accrued is bounded and zero on coupon dates.
- Price falls as yield rises; DV01 and convexity match finite differences.
- A par-coupon bond prices at 100 on coupon dates; the curve reprices its inputs to 1e-12; Z-spread round-trips.
- Scalar and batch agree to 1e-9; results are bit-identical after shuffling the book and across repeated calls.
- **Concurrency:** everything is immutable with no shared mutable state; API handlers run in a thread pool.
- **Adversarial cases:** out-of-life settlement, invalid term sheets, NaN or unreachable quotes, a 100-year monthly bond, leap days, zero coupons, stubs, holidays, malformed CSVs, extra API fields.

## 6. Empirical Benchmarks
Windows 11 laptop, Python 3.10.8, NumPy 1.26.4, single thread. Seeded book of **50,000 bonds** (3.86M flows): all day counts, frequencies 1/2/4/12, tenors 3m–40y.

| Metric | Result |
|---|---|
| Scalar full analytics | p50 **197 µs**, p99 1.9 ms |
| Batch price | **649k bonds/s** |
| Batch price + full risk | **445k bonds/s** (**166×** scalar) |
| Batch yield solve | 70k bonds/s |
| Scalar vs batch parity | max \|Δ\| 5.7e-14 |
| Yield round-trip | 1.8e-8 bp |

## 7. Trade-Off Analysis & Scalability Limits
Flattened arrays cost about 24 B per cash flow. Readable Python dataclasses make **schedule setup** (~0.6 ms/bond) the bottleneck. **At 10×** (500k bonds), setup takes about 5 minutes and memory about 1 GB. Remedies:
1. Persist schedules keyed by term-sheet hash, since they are static intraday.
2. Vectorize date generation with `datetime64`.
3. Shard the book across processes.
4. Price in fixed-size chunks to bound memory.
5. Move the kernel to Numba or Rust for tick-level latency.

## 8. AI Assistance Audit Log
Tool: Claude (Anthropic) for scaffolding, UI and tests; all math was verified independently. Flaws found:
1. **Solver overflow:** the lower bracket `−f+1e-6` made `exp(t·log v)` overflow for 1,200-period bonds. Fixed with a −90% floor.
2. **Wrong invariant:** it assumed the discount fraction `w ≤ 1` for every day count. Hypothesis found that ACT/360 annual bonds give 365/360, which is correct per Excel basis 2, so the bound was fixed rather than the engine.
3. **UI readout:** it used the nearest grid point, so the concession at the reference size showed −0.43 bp instead of 0. The API now returns the exact point.
4. Test bugs: an off-by-one flow count and a finite-difference step that was too coarse.
