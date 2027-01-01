from pathlib import Path
from threading import Event, Thread

import duckdb
from app.main import create_app
from fastapi.testclient import TestClient
from spend_memory.api.dependencies import (
    LocalDataService,
    LocalSettings,
    get_ingestion_service,
    get_local_data_service,
)
from spend_memory.storage.database import workspace_job
from spend_memory.storage.repository import database_write_lock


class _LocalData:
    def __init__(self, real_import: bool = False) -> None:
        self.real_import = real_import
        self.deleted = False
        self.reset = False

    def reset_demo(self) -> None:
        if self.real_import:
            raise ValueError("non_demo_imports_present")
        self.reset = True

    def delete(self) -> None:
        self.deleted = True


def _client(tmp_path: Path, service: _LocalData) -> TestClient:
    app = create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data")
    app.dependency_overrides[get_local_data_service] = lambda: service
    return TestClient(app)


def test_demo_reset_rejects_workspace_with_a_real_import(tmp_path: Path) -> None:
    response = _client(tmp_path, _LocalData(real_import=True)).post("/api/v1/demo/reset")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "non_demo_imports_present"


def test_demo_reset_creates_marked_synthetic_records(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    client = TestClient(create_app(database_path, tmp_path / "data"))

    response = client.post("/api/v1/demo/reset")

    assert response.status_code == 200
    with duckdb.connect(str(database_path), read_only=True) as connection:
        document = connection.execute(
            "SELECT original_filename, is_demo FROM source_documents"
        ).fetchone()
    assert document == ("aed_demo_insights_2026.csv", True)

    context = client.get("/api/v1/workspace-context")
    transactions = client.get("/api/v1/transactions?limit=100")

    assert context.status_code == transactions.status_code == 200
    assert context.json() == {
        "firstTransactionDate": "2026-01-01",
        "lastTransactionDate": "2026-06-27",
        "latestMonthStart": "2026-06-01",
        "latestMonthEnd": "2026-07-01",
        "accounts": [{"account": "AED-SYNTH-001", "currencies": ["AED"]}],
        "isDemo": True,
    }
    assert transactions.json()["total"] == 41
    assert {
        item["transaction_date"] for item in transactions.json()["items"]
    } >= {"2026-01-01", "2026-04-30"}


_REAL_STATEMENT = (
    b"transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type\n"
    b"SYN-00001,2026-01-05,DAILY-001,AED,-4250,CORNER CAFE,debit\n"
)
_REAL_FILES = {"file": ("real.csv", _REAL_STATEMENT, "text/csv")}


def test_demo_workspace_refuses_a_real_statement_until_it_is_cleared(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    assert client.post("/api/v1/demo/reset").status_code == 200

    refused = client.post("/api/v1/imports", files=_REAL_FILES)
    total = client.get("/api/v1/transactions").json()["total"]
    cleared = client.delete("/api/v1/demo")
    imported = client.post("/api/v1/imports", files=_REAL_FILES)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "demo_workspace"
    assert total == 41
    assert cleared.status_code == 200
    assert imported.status_code == 201
    assert client.get("/api/v1/workspace-context").json()["isDemo"] is False


def test_clearing_the_demo_never_removes_a_real_statement(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    document_id = client.post("/api/v1/imports", files=_REAL_FILES).json()["document_id"]

    cleared = client.delete("/api/v1/demo")

    assert cleared.status_code == 409
    assert cleared.json()["error"]["code"] == "non_demo_imports_present"
    assert client.get(f"/api/v1/imports/{document_id}").status_code == 200


def test_clearing_an_empty_workspace_succeeds(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))

    assert client.delete("/api/v1/demo").status_code == 200


def test_an_import_queued_ahead_of_a_demo_clear_survives(tmp_path: Path) -> None:
    settings = LocalSettings(tmp_path / "spend-memory.duckdb", tmp_path / "data", tmp_path)
    import_holds_the_job = Event()
    release_import = Event()
    clear_finished = Event()
    outcome: list[str] = []

    def import_statement() -> None:
        with workspace_job(settings.database_path):
            import_holds_the_job.set()
            release_import.wait(10)
            get_ingestion_service(settings).import_document(
                document=_REAL_STATEMENT, filename="real.csv", declared_mime_type="text/csv"
            )

    def clear_demo() -> None:
        try:
            LocalDataService(settings).clear_demo()
        except ValueError as error:
            outcome.append(str(error))
        clear_finished.set()

    importer = Thread(target=import_statement)
    importer.start()
    assert import_holds_the_job.wait(5)
    clearer = Thread(target=clear_demo)
    clearer.start()
    try:
        assert not clear_finished.wait(0.2)
    finally:
        release_import.set()
        importer.join()
        clearer.join()

    assert outcome == ["non_demo_imports_present"]
    with duckdb.connect(str(settings.database_path), read_only=True) as connection:
        assert connection.execute("SELECT count(*) FROM source_documents").fetchone() == (1,)


def test_demo_reset_builds_meaningful_enrichment_evidence(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    client = TestClient(create_app(database_path, tmp_path / "data"))

    response = client.post("/api/v1/demo/reset")

    assert response.status_code == 200
    transactions = client.get("/api/v1/transactions?limit=100").json()["items"]
    merchant_evidence = client.get("/api/v1/merchants?limit=100").json()["items"]
    categories = client.get("/api/v1/categories?limit=100").json()["items"]
    recurring = client.get("/api/v1/recurring?limit=100").json()["items"]
    review = client.get("/api/v1/review?limit=100").json()["items"]
    comparison = client.get(
        "/api/v1/comparisons"
        "?before_start=2026-03-01&before_end=2026-04-01"
        "&after_start=2026-04-01&after_end=2026-05-01"
        "&account=AED-SYNTH-001&currency=AED"
    )

    confirmed_names = {
        item["merchant_name"]
        for item in merchant_evidence
        if item["status"] == "confirmed"
    }
    streambox = sorted(
        (item for item in transactions if item["merchant"] == "Streambox"),
        key=lambda item: item["transaction_date"],
    )
    duplicates = [item for item in review if item["kind"] == "duplicate"]

    assert confirmed_names == {
        "Account transfer",
        "Brew Lab",
        "Harbor Pharmacy",
        "MetroMart",
        "Nova Bazaar",
        "Orbit Fuel",
        "PixelBooks",
        "Quick Cart",
        "Streambox",
    }
    assert {item["label"] for item in categories} == {
        "Books",
        "Dining",
        "Entertainment",
        "Groceries",
        "Marketplace",
        "Pharmacy",
        "Shopping",
        "Transport",
        "Transfers",
    }
    assert all(item["merchant"] or item["counterparty"] for item in transactions)
    assert len(streambox) == 6
    assert [item["transaction_date"] for item in streambox] == [
        "2026-01-03",
        "2026-02-03",
        "2026-03-03",
        "2026-04-03",
        "2026-05-03",
        "2026-06-03",
    ]
    assert max(item["amount_minor"] for item in streambox) * 10 >= (
        max(item["amount_minor"] for item in streambox)
        - min(item["amount_minor"] for item in streambox)
    ) * 100
    assert len(recurring) == 1
    assert recurring[0]["label"] == "Streambox"
    assert recurring[0]["cadence"] == "monthly"
    assert recurring[0]["evidence"]["observation_count"] == 6
    assert len(recurring[0]["transaction_ids"]) == 6
    assert len(duplicates) == 1
    duplicate = duplicates[0]
    duplicate_rows = [
        item for item in transactions if item["transaction_id"] in duplicate["transaction_ids"]
    ]
    assert len(duplicate_rows) == 2
    assert {item["transaction_date"] for item in duplicate_rows} == {"2026-04-12"}
    assert {item["amount_minor"] for item in duplicate_rows} == {12500}
    assert {item["merchant"] for item in duplicate_rows} == {"MetroMart"}
    assert comparison.status_code == 200
    assert comparison.json()["difference_net_amount_minor"] != 0
    assert comparison.json()["contributions"]


def test_demo_reset_meets_the_full_insight_contract(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    client = TestClient(create_app(database_path, tmp_path / "data"))

    assert client.post("/api/v1/demo/reset").status_code == 200
    rows = client.get("/api/v1/transactions?limit=100").json()["items"]
    review = client.get("/api/v1/review?limit=100").json()["items"]
    monthly = client.get("/api/v1/monthly-insights").json()["months"]

    assert len({row["transaction_date"][:7] for row in rows}) >= 6
    assert all(row["merchant"] or row["counterparty"] for row in rows)
    assert client.get("/api/v1/recurring?limit=100").json()["total"] >= 1
    assert {item["kind"] for item in review} >= {"duplicate", "unusual_spend"}
    assert monthly


def test_demo_reset_twice_does_not_duplicate_seeded_records(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    client = TestClient(create_app(database_path, tmp_path / "data"))

    assert client.post("/api/v1/demo/reset").status_code == 200
    assert client.post("/api/v1/demo/reset").status_code == 200

    with duckdb.connect(str(database_path), read_only=True) as connection:
        counts = connection.execute(
            """
            SELECT
                (SELECT count(*) FROM source_documents),
                (SELECT count(*) FROM raw_transactions),
                (SELECT count(*) FROM merchants),
                (SELECT count(*) FROM merchant_aliases),
                (SELECT count(*) FROM merchant_currency_observations),
                (SELECT count(*) FROM categories),
                (SELECT count(*) FROM merchant_category_assignments)
            """
        ).fetchone()
        distinct_counts = connection.execute(
            """
            SELECT
                (SELECT count(DISTINCT merchant_name) FROM merchants),
                (SELECT count(DISTINCT normalized_descriptor) FROM merchant_aliases),
                (SELECT count(DISTINCT category_label) FROM categories)
            """
        ).fetchone()

    assert counts == (1, 41, 9, 13, 9, 9, 0)
    assert distinct_counts == (9, 13, 9)


def test_demo_reset_rejects_a_user_imported_canonical_csv(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    document = (
        b"transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type\n"
        b"SYN-00001,2026-01-01,AED-SYNTH-001,AED,-1200,User imported row,debit\n"
    )

    imported = client.post(
        "/api/v1/imports",
        files={"file": ("user.csv", document, "text/csv")},
    )
    reset = client.post("/api/v1/demo/reset")

    assert imported.status_code == 201
    assert reset.status_code == 409
    assert reset.json()["error"]["code"] == "non_demo_imports_present"


def test_local_data_deletion_requires_the_exact_confirmation(tmp_path: Path) -> None:
    service = _LocalData()
    client = _client(tmp_path, service)

    rejected = client.request("DELETE", "/api/v1/local-data", json={"confirmation": "delete local data"})
    extra = client.request(
        "DELETE",
        "/api/v1/local-data",
        json={"confirmation": "DELETE LOCAL DATA", "also_delete": "no"},
    )
    accepted = client.request("DELETE", "/api/v1/local-data", json={"confirmation": "DELETE LOCAL DATA"})

    assert rejected.status_code == 422
    assert extra.status_code == 422
    assert accepted.status_code == 200
    assert accepted.json() == {"status": "deleted"}
    assert service.deleted is True


def test_local_deletion_waits_for_an_active_database_writer(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    service = LocalDataService(LocalSettings(database_path, tmp_path / "data", tmp_path))
    writer_started = Event()
    release_writer = Event()
    deletion_finished = Event()

    def hold_writer() -> None:
        with database_write_lock(database_path):
            writer_started.set()
            release_writer.wait()

    writer = Thread(target=hold_writer)
    writer.start()
    assert writer_started.wait(1)

    deleter = Thread(target=lambda: (service.delete(), deletion_finished.set()))
    deleter.start()
    try:
        assert not deletion_finished.wait(0.1)
    finally:
        release_writer.set()
        writer.join()
        deleter.join()

    assert deletion_finished.is_set()
    assert database_path.with_name(f".{database_path.name}.write.lock").exists()


def test_local_deletion_rejects_outside_or_symlinked_data_paths(tmp_path: Path) -> None:
    root = tmp_path / "app-data"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    for data_directory in (outside, root / "link"):
        if data_directory.name == "link":
            data_directory.symlink_to(outside, target_is_directory=True)
        service = LocalDataService(
            LocalSettings(root / "spend-memory.duckdb", data_directory, root)
        )

        try:
            service.delete()
        except ValueError as error:
            assert str(error) == "unsafe_local_data_path"
        else:
            raise AssertionError("outside path was deleted")
        assert sentinel.read_text(encoding="utf-8") == "keep"
