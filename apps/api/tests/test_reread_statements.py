"""Reading a stored file again with a newer reader keeps what a person decided."""

from dataclasses import replace
from pathlib import Path
from uuid import UUID

import duckdb
from spend_memory.ingestion.base import ParsedRawTransaction
from spend_memory.storage.repository import ImportRepository

_CORRECTED = (
    "transaction_reviews",
    "transaction_category_overrides",
    "transaction_counterparty_assignments",
    "transaction_insight_states",
)


def _row(text: str, minor: int) -> ParsedRawTransaction:
    return ParsedRawTransaction(
        date_text="01-Jan-2026",
        description_text=text,
        amount_text=str(minor),
        currency_text="PKR",
        source_page=1,
        source_row=1,
        source_text=f"01-Jan-2026 {text}",
        extraction_method="embedded_text",
        normalized_amount_text=str(minor),
    )


def _store(repository: ImportRepository, version: str, rows: list[ParsedRawTransaction]) -> UUID:
    return repository.store_preparsed_document(
        document=b"%PDF-1.7 statement",
        filename="statement.pdf",
        declared_mime_type="application/pdf",
        parser_id="statement-table-pdf",
        parser_version=version,
        transactions=rows,
    ).run_id


def _correct(repository: ImportRepository, run_id: UUID, ordinal: int) -> None:
    with duckdb.connect(str(repository.database_path)) as connection:
        row_id = connection.execute(
            "SELECT raw_transaction_id FROM raw_transactions "
            "WHERE import_run_id = ? AND source_ordinal = ?",
            [run_id, ordinal],
        ).fetchone()[0]
        for statement in (
            "INSERT OR IGNORE INTO categories (category_id, category_label) VALUES (md5('c')::UUID, 'Food')",
            "INSERT OR IGNORE INTO counterparties (counterparty_id, label) VALUES (md5('p')::UUID, 'Ali')",
        ):
            connection.execute(statement)
        for statement in (
            "INSERT INTO transaction_reviews (raw_transaction_id, decision) VALUES (?, 'accepted')",
            (
                "INSERT INTO transaction_category_overrides (raw_transaction_id, category_id) "
                "VALUES (?, md5('c')::UUID)"
            ),
            (
                "INSERT INTO transaction_counterparty_assignments (transaction_counterparty_assignment_id, "
                "raw_transaction_id, counterparty_id) VALUES (uuid(), ?, md5('p')::UUID)"
            ),
            (
                "INSERT INTO transaction_insight_states (raw_transaction_id, state, reason) "
                "VALUES (?, 'excluded', 'mine')"
            ),
        ):
            connection.execute(statement, [row_id])


def _corrected(repository: ImportRepository, run_id: UUID) -> dict[str, list[int]]:
    with duckdb.connect(str(repository.database_path)) as connection:
        return {
            table: [
                ordinal
                for (ordinal,) in connection.execute(
                    f"SELECT source_ordinal FROM {table} JOIN raw_transactions "
                    "USING (raw_transaction_id) WHERE import_run_id = ? ORDER BY 1",
                    [run_id],
                ).fetchall()
            ]
            for table in _CORRECTED
        }


def test_corrections_move_to_the_same_rows_of_a_newer_reading(tmp_path: Path) -> None:
    repository = ImportRepository(
        database_path=tmp_path / "spend.duckdb", data_directory=tmp_path / "data"
    )
    footer, shop, twin = _row("Page", 1), _row("SHOP", -500), _row("TEA", -50)
    earlier = _store(repository, "1.0", [footer, shop, twin, twin, _row("FUEL", -900)])
    for ordinal in (1, 2, 4, 5):
        _correct(repository, earlier, ordinal)

    other_currency = replace(twin, currency_text="AED")
    misread = replace(_row("FUEL", -9000), source_text="01-Jan-2026 FUEL")
    newer = _store(repository, "1.1", [shop, twin, twin, misread, other_currency])

    # The footer is gone, and a changed amount needs a new decision.
    assert _corrected(repository, newer) == {table: [1, 3] for table in _CORRECTED}
    assert _corrected(repository, earlier) == {table: [1, 2, 4, 5] for table in _CORRECTED}
