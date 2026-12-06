# Sample evaluation data

All files are **synthetic** and exist only to exercise the engine end to end.
Identifiers are illustrative; quotes are not real market prices.

| File | Purpose |
|---|---|
| `sample_bonds.csv` | 12 term sheets spanning every supported day count, frequencies 1/2/4/12, a zero-coupon bill, a Feb-29 maturity, a month-end EOM schedule and a short front stub. Each row has one quote (`yield` in %, or clean `price` per 100). |
| `sample_curve.csv` | Par yield curve (semi-annual) bootstrapped into a zero curve for curve pricing and Z-spreads. |
| `sample_demand.csv` | Observed (clean price, demand quantity) points from a book-build, used to estimate the price elasticity of demand. |

Run on your own data with the same headers:

```bash
python -m bondengine demo --bonds my_bonds.csv --curve my_curve.csv --demand my_demand.csv --settlement 2026-12-08
```
