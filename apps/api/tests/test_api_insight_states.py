from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient

from apps.api.tests.test_analytics_models import _build_fixture_database, _dbt_build


def test_excluding_a_transaction_hides_it_from_normal_activity(tmp_path: Path) -> None:
    database_path = _build_fixture_database(tmp_path)
    _dbt_build(database_path, "mart_transactions")
    client = TestClient(create_app(database_path, tmp_path / "documents"))

    before = client.get("/api/v1/transactions?limit=1")
    transaction_id = before.json()["items"][0]["transaction_id"]
    saved = client.patch(
        f"/api/v1/transactions/{transaction_id}/insight-state",
        json={"state": "excluded", "reason": "Personal transfer"},
    )

    assert saved.status_code == 200
    assert client.get("/api/v1/transactions?limit=1").json()["total"] == before.json()["total"] - 1
    excluded = client.get("/api/v1/excluded-transactions?limit=100")
    assert [item["transaction_id"] for item in excluded.json()["items"]] == [transaction_id]


def test_excluding_transactions_removes_them_from_every_normal_insight(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    client = TestClient(create_app(database_path, tmp_path / "documents"))
    assert client.post("/api/v1/demo/reset").status_code == 200

    transactions = client.get("/api/v1/transactions?limit=100").json()["items"]
    recurring = client.get("/api/v1/recurring?limit=100").json()["items"]
    review = client.get("/api/v1/review?limit=100").json()["items"]
    streambox_id = next(
        item["transaction_id"]
        for item in transactions
        if item["merchant"] == "Streambox"
    )
    duplicate_id = review[0]["transaction_ids"][0]
    excluded_ids = {streambox_id, duplicate_id}

    for transaction_id in excluded_ids:
        response = client.patch(
            f"/api/v1/transactions/{transaction_id}/insight-state",
            json={"state": "excluded"},
        )
        assert response.status_code == 200

    comparison = client.get(
        "/api/v1/comparisons"
        "?before_start=2026-03-01&before_end=2026-04-01"
        "&after_start=2026-04-01&after_end=2026-05-01"
        "&account=AED-SYNTH-001&currency=AED"
    )
    export = client.get("/api/v1/exports/transactions.csv")

    assert excluded_ids.isdisjoint(
        item["transaction_id"]
        for item in client.get("/api/v1/transactions?limit=100").json()["items"]
    )
    assert client.get("/api/v1/recurring?limit=100").json()["items"] == []
    assert all(
        excluded_ids.isdisjoint(candidate["transaction_ids"])
        for candidate in client.get("/api/v1/review?limit=100").json()["items"]
    )
    assert excluded_ids.isdisjoint(
        item["transaction_id"]
        for item in client.get("/api/v1/merchants?limit=100").json()["items"]
    )
    assert excluded_ids.isdisjoint(comparison.json()["before_transaction_ids"])
    assert excluded_ids.isdisjoint(comparison.json()["after_transaction_ids"])
    assert all(transaction_id not in export.text for transaction_id in excluded_ids)
    assert recurring and review
