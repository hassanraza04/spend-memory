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
