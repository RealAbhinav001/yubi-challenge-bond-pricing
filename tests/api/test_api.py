import pytest
from fastapi.testclient import TestClient

from bondengine.api.app import create_app

client = TestClient(create_app())

BOND = {
    "id": "GSEC",
    "coupon_pct": 7.18,
    "frequency": 2,
    "issue_date": "2023-07-24",
    "maturity_date": "2033-07-24",
    "day_count": "30/360 US",
    "face": 10_000_000,
}


def test_health_and_meta():
    assert client.get("/api/health").json()["status"] == "ok"
    meta = client.get("/api/meta").json()
    assert "ACT/ACT ICMA" in meta["day_counts"]


def test_analyze_yield_and_price_agree():
    r1 = client.post("/api/analyze", json={"bond": BOND, "settlement": "2026-12-08", "quote_type": "yield", "quote": 6.52})
    assert r1.status_code == 200
    a = r1.json()
    r2 = client.post("/api/analyze", json={"bond": BOND, "settlement": "2026-12-08", "quote_type": "price", "quote": a["clean_price"]})
    assert r2.json()["yield_pct"] == pytest.approx(6.52, abs=1e-9)
    assert a["dirty_price"] == pytest.approx(a["clean_price"] + a["accrued_interest"], abs=1e-12)
    assert len(a["scenario"]) > 10 and a["cashflows"][-1]["principal"] == 100.0
    assert "Server-Timing" in r1.headers


def test_analyze_with_curve_returns_z_spread():
    body = {"bond": BOND, "settlement": "2026-12-08", "quote": 6.52,
            "curve": {"tenors": [1, 5, 10], "par_yields_pct": [6.0, 6.4, 6.6]}}
    out = client.post("/api/analyze", json=body).json()
    assert isinstance(out["z_spread_bps"], float)


@pytest.mark.parametrize(
    "patch,status",
    [
        ({"settlement": "2040-01-01"}, 422),                               # domain error
        ({"quote": float("nan")}, 422),
        ({"bond": {**BOND, "frequency": 3}}, 422),                         # schema error
        ({"bond": {**BOND, "day_count": "nonsense"}}, 422),
        ({"bond": {**BOND, "unknown_field": 1}}, 422),                     # extra=forbid
    ],
)
def test_bad_requests_are_422(patch, status):
    body = {"bond": BOND, "settlement": "2026-12-08", "quote": 6.5}
    body.update(patch)
    try:
        r = client.post("/api/analyze", json=body)
    except ValueError:  # NaN is not valid JSON: the client itself refuses, which is also fine
        return
    assert r.status_code == status
    assert "detail" in r.json()


def test_demand_endpoints():
    est = client.post("/api/demand/estimate", json={"prices": [99, 100, 101, 102], "quantities": [4000, 3000, 2300, 1800]}).json()
    assert est["elasticity"] > 0
    out = client.post("/api/demand", json={
        "bond": BOND, "settlement": "2026-12-08", "reference_price": 103.5,
        "reference_quantity": 3000, "elasticity": 50, "points": 20, "highlight_multiple": 1.0,
    }).json()
    assert len(out["points"]) == 20
    assert out["highlight"]["concession_bps"] == pytest.approx(0.0, abs=1e-8)


def test_batch_endpoint_and_length_validation():
    ok = client.post("/api/batch", json={"bonds": [BOND, BOND], "settlement": "2026-12-08", "yields_pct": [6.5, 7.0]})
    assert ok.status_code == 200 and len(ok.json()["clean"]) == 2
    bad = client.post("/api/batch", json={"bonds": [BOND, BOND], "settlement": "2026-12-08", "yields_pct": [6.5, 7.0, 7.5]})
    assert bad.status_code == 422


def test_portfolio_and_dashboard():
    book = client.get("/api/portfolio").json()
    assert len(book["rows"]) == 12 and all(r["error"] is None for r in book["rows"])
    html = client.get("/")
    assert html.status_code == 200 and "Meridian" in html.text
    assert client.get("/static/js/app.js").status_code == 200


def test_benchmark_bounds():
    assert client.get("/api/benchmark?bonds=10").status_code == 422
