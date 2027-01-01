"""Statements go in through the public service and come out stored or explained."""

from dataclasses import replace
from pathlib import Path

import duckdb
import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from spend_memory.api.dependencies import LocalSettings, get_ingestion_service
from spend_memory.ingestion.base import ParsedRawTransaction
from spend_memory.ingestion.service import IngestionService
from spend_memory.storage.repository import ImportRepositoryError

from apps.api.tests.test_analytics_models import _dbt_build
from evaluations.statement_layouts import (
    DEVELOPMENT_LAYOUTS,
    draw_statement,
    ledger,
    scan,
)

CSV = b"Date,Description,Amount\n2026-01-05,COFFEE,-4.50\n2026-01-06,PAY,10.00\n"


@pytest.fixture
def service(tmp_path: Path) -> IngestionService:
    settings = LocalSettings(tmp_path / "test.duckdb", tmp_path / "data", tmp_path)
    return get_ingestion_service(settings)


def _query(service: IngestionService, sql: str) -> list[tuple]:
    with duckdb.connect(str(service.repository.database_path), read_only=True) as connection:
        return connection.execute(sql).fetchall()


def test_imports_a_scanned_statement(service: IngestionService) -> None:
    layout = replace(DEVELOPMENT_LAYOUTS[0], count=18)

    result = service.import_document(
        document=scan(draw_statement(layout)),
        filename="scan.pdf",
        declared_mime_type="application/pdf",
    )

    assert (result.parser_id, result.transaction_count) == ("statement-table-pdf", 18)
    assert _query(
        service,
        "SELECT count(*) FROM raw_transactions WHERE normalized_date_text LIKE '202_-__-__'",
    ) == [(18,)]


@pytest.mark.parametrize("mime_type", ["text/csv", "application/vnd.ms-excel", "text/plain"])
def test_asks_for_a_currency_then_imports_with_it(
    service: IngestionService, mime_type: str
) -> None:
    upload = {"document": CSV, "filename": "export.csv", "declared_mime_type": mime_type}

    with pytest.raises(ImportRepositoryError, match="currency_not_found"):
        service.import_document(**upload)
    result = service.import_document(**upload, currency="GBP")

    assert result.transaction_count == 2
    assert _query(service, "SELECT DISTINCT currency_text FROM raw_transactions") == [("GBP",)]


def test_choosing_an_earlier_currency_again_makes_it_the_active_one(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "test.duckdb", tmp_path / "data"))

    def upload(currency: str) -> bool:
        response = client.post(
            "/api/v1/imports",
            files={"file": ("export.csv", CSV, "text/csv")},
            data={"currency": currency},
        )
        assert response.status_code == 201
        return response.json()["was_already_imported"]

    assert [upload(currency) for currency in ("GBP", "USD", "GBP")] == [False, False, True]
    with duckdb.connect(str(tmp_path / "test.duckdb"), read_only=True) as connection:
        assert connection.execute(
            "SELECT currency, count(*) FROM analytics.mart_unverified_transactions GROUP BY ALL"
        ).fetchall() == [("GBP", 2)]
        assert connection.execute(
            "SELECT parser_version FROM import_runs WHERE is_active"
        ).fetchall() == [("1.0+GBP",)]


def test_a_statement_read_by_the_retired_ubl_parser_keeps_its_corrections(
    service: IngestionService,
) -> None:
    upload = {
        "document": draw_statement(DEVELOPMENT_LAYOUTS[0]),
        "filename": "statement.pdf",
        "declared_mime_type": "application/pdf",
    }
    original = service.repository.store_preparsed_document(
        **upload,
        parser_id="ubl-account-statement-pdf",
        parser_version="1.1",
        transactions=[
            ParsedRawTransaction(
                date_text="01-Jan-2026",
                description_text="SHOP",
                amount_text="5.00",
                currency_text="PKR",
                source_page=1,
                source_row=1,
                source_text="01-Jan-2026 SHOP 5.00",
                extraction_method="embedded_text",
                normalized_amount_text="-500",
            )
        ],
    )
    with duckdb.connect(str(service.repository.database_path)) as connection:
        connection.execute(
            "INSERT INTO transaction_reviews (raw_transaction_id, decision) "
            "SELECT raw_transaction_id, 'accepted' FROM raw_transactions"
        )

    repeated = service.import_document(**upload)
    _dbt_build(service.repository.database_path)

    assert repeated == replace(original, was_already_imported=True)
    assert _query(
        service, "SELECT net_amount_minor, verification_status FROM analytics.mart_transactions"
    ) == [(-500, "accepted")]


def test_the_apps_own_csv_may_have_a_quoted_header(service: IngestionService) -> None:
    result = service.import_document(
        document=(
            b'"transaction_id","posted_date","account_id","currency","amount_minor",'
            b'"description","transaction_type"\n'
            b"SYN-00001,2026-01-01,AED-SYNTH-001,AED,-1200,LUNCH,debit\n"
        ),
        filename="own.csv",
        declared_mime_type="text/csv",
    )

    assert (result.parser_id, result.transaction_count) == ("canonical-csv", 1)


def test_refuses_an_unknown_currency(service: IngestionService) -> None:
    with pytest.raises(ImportRepositoryError, match="unknown_currency"):
        service.import_document(
            document=CSV, filename="export.csv", declared_mime_type="text/csv", currency="ZZZ"
        )


def test_records_the_reason_a_file_was_refused(service: IngestionService) -> None:
    with pytest.raises(ImportRepositoryError, match="no_transaction_table"):
        service.import_document(
            document=b"name,colour\napple,red\n",
            filename="fruit.csv",
            declared_mime_type="text/csv",
        )

    assert _query(service, "SELECT parser_id, error_type FROM import_errors") == [
        ("bank-csv", "no_transaction_table")
    ]


@pytest.mark.parametrize(
    "name",
    ["debit credit balance", "decimal comma, newest first", "value date with dr cr balance"],
)
def test_an_imported_statement_reaches_the_trusted_transactions(
    service: IngestionService, name: str
) -> None:
    layout = next(layout for layout in DEVELOPMENT_LAYOUTS if layout.name == name)

    service.import_document(
        document=draw_statement(layout),
        filename="statement.pdf",
        declared_mime_type="application/pdf",
    )
    _dbt_build(service.repository.database_path)

    trusted = _query(
        service,
        """
        SELECT transaction_date, CASE direction WHEN 'debit' THEN -amount_minor ELSE amount_minor END
        FROM analytics.mart_transactions
        """,
    )
    assert sorted(trusted) == sorted((entry.posted, entry.minor) for entry in ledger(layout))
