from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


def test_monthly_insights_returns_currency_safe_category_totals(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    assert client.post("/api/v1/demo/reset").status_code == 200

    response = client.get(
        "/api/v1/monthly-insights?after=2026-01-01&before=2026-03-01"
    )

    assert response.status_code == 200
    months = response.json()["months"]
    assert [month["period_start"] for month in months] == ["2026-01-01", "2026-02-01"]
    assert all(month["currency"] == "AED" for month in months)
    assert all(month["transaction_count"] > 0 for month in months)
    assert "Groceries" in {category["label"] for category in months[0]["categories"]}
