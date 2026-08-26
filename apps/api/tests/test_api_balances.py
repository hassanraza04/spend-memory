from datetime import date
from pathlib import Path
from uuid import UUID

from app.main import create_app
from fastapi.testclient import TestClient
from spend_memory.api.dependencies import get_enrichment_repository
from spend_memory.enrichment.repository import BalancePoint


class _Balances:
    def __init__(self) -> None:
        self.scope = None

    def list_verified_balance_points(self, *, after, before, account, currency):
        self.scope = {"after": after, "before": before, "account": account, "currency": currency}
        return [
            BalancePoint(
                transaction_id=UUID(int=1),
                transaction_date=date(2026, 4, 12),
                account="Daily",
                currency="AED",
                balance_minor=128_110_55,
            )
        ]


def test_balances_return_only_verified_account_currency_points(tmp_path: Path) -> None:
    balances = _Balances()
    app = create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data")
    app.dependency_overrides[get_enrichment_repository] = lambda: balances

    response = TestClient(app).get(
        "/api/v1/balances?after=2026-04-01&before=2026-05-01&account=Daily&currency=AED"
    )

    assert response.status_code == 200
    assert response.json() == {
        "points": [{
            "transaction_id": "00000000-0000-0000-0000-000000000001",
            "transaction_date": "2026-04-12",
            "account": "Daily",
            "currency": "AED",
            "balance_minor": 128_110_55,
        }],
    }
    assert balances.scope == {
        "after": date(2026, 4, 1), "before": date(2026, 5, 1), "account": "Daily", "currency": "AED",
    }
