from __future__ import annotations

from pathlib import Path
from shutil import copy2

import duckdb
import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from spend_memory.local_refresh import LocalWorkspaceRefresh
from spend_memory.storage.repository import ImportRepository

from apps.api.tests.test_transaction_verification import _STATEMENTS


def _store(database_path: Path, *names: str) -> None:
    repository = ImportRepository(
        database_path=database_path, data_directory=database_path.parent / "data"
    )
    for name in names:
        repository.store_preparsed_document(
            document=f"%PDF-1.7 {name}".encode(),
            filename=f"{name}.pdf",
            declared_mime_type="application/pdf",
            parser_id="any-new-parser",
            parser_version="1",
            transactions=_STATEMENTS[name],
        )


@pytest.fixture(scope="module")
def prepared_workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    database_path = tmp_path_factory.mktemp("prepared") / "spend-memory.duckdb"
    _store(database_path, "verified", "no-balance-agrees", "unreadable")
    LocalWorkspaceRefresh(database_path).refresh()
    return database_path


@pytest.fixture
def client(prepared_workspace: Path, tmp_path: Path) -> TestClient:
    database_path = Path(copy2(prepared_workspace, tmp_path))
    return TestClient(create_app(database_path, tmp_path / "data"))


def _statements(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/v1/unverified-statements")
    assert response.status_code == 200
    return {item["document"]: item for item in response.json()["statements"]}


def _rows(client: TestClient, import_run_id: str) -> list[dict]:
    response = client.get(f"/api/v1/unverified-transactions?import_run_id={import_run_id}")
    assert response.status_code == 200
    return response.json()["items"]


def _review(client: TestClient, decision: str, **selection: object):
    return client.post("/api/v1/transaction-reviews", json={"decision": decision, **selection})


def test_held_statements_are_summarized_with_their_reasons(client: TestClient) -> None:
    statements = _statements(client)

    assert set(statements) == {"no-balance-agrees.pdf", "unreadable.pdf"}
    held = statements["no-balance-agrees.pdf"]
    assert held["transaction_count"] == held["acceptable_count"] == 4
    assert held["reasons"] == [
        {"reason": "balance_mismatch", "transaction_count": 3},
        {"reason": "statement_balance_mismatch", "transaction_count": 1},
    ]
    assert statements["unreadable.pdf"]["acceptable_count"] == 0


def test_a_failing_row_shows_both_balances(client: TestClient) -> None:
    run_id = _statements(client)["no-balance-agrees.pdf"]["import_run_id"]

    row = _rows(client, run_id)[2]

    assert row["reason"] == "balance_mismatch"
    assert row["description"] == "ENTRY 3"
    assert row["can_accept"] is True
    assert (row["amount_minor"], row["direction"]) == (9999, "debit")
    assert (row["expected_balance_minor"], row["printed_balance_minor"]) == (80001, 96500)


def test_unreadable_rows_keep_their_printed_text(client: TestClient) -> None:
    run_id = _statements(client)["unreadable.pdf"]["import_run_id"]

    row = _rows(client, run_id)[0]

    assert row["reason"] == "invalid_amount"
    assert row["amount_minor"] is None
    assert row["amount_text"] == "unreadable"


def test_held_rows_join_trusted_totals_only_after_acceptance(client: TestClient) -> None:
    assert client.get("/api/v1/transactions").json()["total"] == 3
    run_id = _statements(client)["no-balance-agrees.pdf"]["import_run_id"]
    row = _rows(client, run_id)[0]

    accepted = _review(client, "accepted", transaction_ids=[row["transaction_id"]])

    assert accepted.status_code == 200
    assert accepted.json() == {"transaction_ids": [row["transaction_id"]]}
    page = client.get("/api/v1/transactions").json()
    assert page["total"] == 4
    assert {item["transaction_id"]: item["verification"] for item in page["items"]}[
        row["transaction_id"]
    ] == "accepted"
    assert _statements(client)["no-balance-agrees.pdf"]["transaction_count"] == 3
    lens = client.get("/api/v1/lens").json()["lens"]
    assert lens[0]["transaction_count"] == 4


def test_a_whole_statement_can_be_accepted_and_undone(client: TestClient) -> None:
    run_id = _statements(client)["no-balance-agrees.pdf"]["import_run_id"]

    accepted = _review(client, "accepted", import_run_id=run_id).json()["transaction_ids"]
    assert len(accepted) == 4
    assert client.get("/api/v1/transactions").json()["total"] == 7

    assert _review(client, "pending", transaction_ids=accepted).status_code == 200
    assert client.get("/api/v1/transactions").json()["total"] == 3
    assert _statements(client)["no-balance-agrees.pdf"]["transaction_count"] == 4


def test_dismissed_rows_leave_the_queue_without_being_trusted(client: TestClient) -> None:
    run_id = _statements(client)["unreadable.pdf"]["import_run_id"]

    assert len(_review(client, "dismissed", import_run_id=run_id).json()["transaction_ids"]) == 2

    assert "unreadable.pdf" not in _statements(client)
    assert client.get("/api/v1/transactions").json()["total"] == 3


def test_decided_rows_stay_listed_and_can_move_back_to_review(client: TestClient) -> None:
    run_id = _statements(client)["no-balance-agrees.pdf"]["import_run_id"]
    row_ids = [row["transaction_id"] for row in _rows(client, run_id)]
    _review(client, "accepted", transaction_ids=row_ids[:1])
    _review(client, "dismissed", import_run_id=run_id)

    listed = client.get("/api/v1/unverified-statements").json()
    assert listed["reviewed"] == [
        {
            "import_run_id": run_id,
            "document": "no-balance-agrees.pdf",
            "accepted_count": 1,
            "dismissed_count": 3,
        }
    ]
    page = client.get(f"/api/v1/reviewed-transactions?import_run_id={run_id}").json()
    assert page["total"] == 4
    assert {item["transaction_id"]: item["decision"] for item in page["items"]} == {
        row_ids[0]: "accepted",
        **dict.fromkeys(row_ids[1:], "dismissed"),
    }

    moved = _review(client, "pending", import_run_id=run_id).json()["transaction_ids"]

    assert set(moved) == set(row_ids)
    assert client.get("/api/v1/unverified-statements").json()["reviewed"] == []
    assert _statements(client)["no-balance-agrees.pdf"]["transaction_count"] == 4
    assert client.get("/api/v1/transactions").json()["total"] == 3


def test_stored_imports_are_reported_when_every_row_is_dismissed(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    LocalWorkspaceRefresh(database_path).refresh()
    client = TestClient(create_app(database_path, tmp_path / "data"))
    assert client.get("/api/v1/unverified-statements").json()["has_imports"] is False

    _store(database_path, "unreadable")
    run_id = _statements(client)["unreadable.pdf"]["import_run_id"]
    _review(client, "dismissed", import_run_id=run_id)

    listed = client.get("/api/v1/unverified-statements").json()
    assert listed["statements"] == []
    assert listed["has_imports"] is True


def test_rows_that_cannot_be_read_cannot_be_accepted(client: TestClient) -> None:
    run_id = _statements(client)["unreadable.pdf"]["import_run_id"]
    row = _rows(client, run_id)[0]

    response = _review(client, "accepted", transaction_ids=[row["transaction_id"]])

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "transaction_not_reviewable"
    assert _review(client, "accepted", import_run_id=run_id).json() == {"transaction_ids": []}


def test_verified_rows_cannot_be_reviewed(client: TestClient) -> None:
    trusted = client.get("/api/v1/transactions").json()["items"][0]
    assert trusted["verification"] == "verified"

    response = _review(client, "dismissed", transaction_ids=[trusted["transaction_id"]])

    assert response.status_code == 422


@pytest.mark.parametrize(
    "selection",
    [{}, {"transaction_ids": []}, {"transaction_ids": ["00000000-0000-0000-0000-000000000001"], "import_run_id": "00000000-0000-0000-0000-000000000001"}],
)
def test_a_review_names_rows_or_one_statement(client: TestClient, selection: dict) -> None:
    assert _review(client, "accepted", **selection).status_code == 422


def test_a_dismissed_row_stays_out_even_when_its_balance_agrees(client: TestClient) -> None:
    """Rows dismissed while a whole statement was held must not come back by themselves."""
    row_id = client.get("/api/v1/transactions").json()["items"][0]["transaction_id"]
    database_path = client.app.state.settings.database_path
    with duckdb.connect(str(database_path)) as connection:
        connection.execute("INSERT INTO transaction_reviews VALUES (?, 'dismissed', now())", [row_id])

    assert client.get("/api/v1/transactions").json()["total"] == 2
    reviewed = client.get("/api/v1/unverified-statements").json()["reviewed"]
    assert [(item["document"], item["dismissed_count"]) for item in reviewed] == [("verified.pdf", 1)]

    assert _review(client, "pending", transaction_ids=[row_id]).status_code == 200
    assert client.get("/api/v1/transactions").json()["total"] == 3


def test_entries_without_a_balance_are_labelled_as_unchecked(client: TestClient) -> None:
    _store(client.app.state.settings.database_path, "no-balances")

    page = client.get("/api/v1/transactions").json()

    assert sorted(item["verification"] for item in page["items"]) == [
        "unchecked", "unchecked", "verified", "verified", "verified",
    ]  # fmt: skip
    assert "no-balances.pdf" not in _statements(client)
