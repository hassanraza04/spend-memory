"""Transactions held out of trusted totals, and a person's decisions on them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID

import duckdb

from spend_memory.storage.database import (
    database_write_lock,
    insert_rows,
    open_database,
)
from spend_memory.storage.repository import apply_migrations


@dataclass(frozen=True)
class HeldReason:
    reason: str
    transaction_count: int


@dataclass(frozen=True)
class HeldStatement:
    import_run_id: UUID
    document: str
    transaction_count: int
    acceptable_count: int
    reasons: tuple[HeldReason, ...]


@dataclass(frozen=True)
class HeldTransaction:
    transaction_id: UUID
    import_run_id: UUID
    document: str
    source_ordinal: int
    source_page: int | None
    source_row: int | None
    source_text: str | None
    date_text: str
    description: str
    amount_text: str
    currency_text: str | None
    balance_text: str | None
    transaction_date: date | None
    account: str
    currency: str | None
    amount_minor: int | None
    direction: str | None
    reason: str
    can_accept: bool
    expected_balance_minor: int | None
    printed_balance_minor: int | None


@dataclass(frozen=True)
class ReviewedStatement:
    import_run_id: UUID
    document: str
    accepted_count: int
    dismissed_count: int


@dataclass(frozen=True)
class ReviewedTransaction:
    transaction_id: UUID
    import_run_id: UUID
    document: str
    date_text: str
    description: str
    amount_text: str
    transaction_date: date | None
    currency: str | None
    amount_minor: int | None
    direction: str | None
    decision: str


class NotReviewableError(ValueError):
    pass


class VerificationRepository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        apply_migrations(self.database_path)

    def list_statements(self) -> list[HeldStatement]:
        rows = self._read(
            """
            SELECT import_run_id, original_filename, verification_reason,
                count(*), count(*) FILTER (can_accept)
            FROM analytics.mart_unverified_transactions
            GROUP BY ALL
            ORDER BY original_filename, import_run_id, count(*) DESC, verification_reason
            """
        )
        statements: dict[UUID, HeldStatement] = {}
        for run_id, document, reason, count, acceptable in rows:
            held = statements.get(run_id, HeldStatement(run_id, document, 0, 0, ()))
            statements[run_id] = HeldStatement(
                run_id,
                document,
                held.transaction_count + count,
                held.acceptable_count + acceptable,
                (*held.reasons, HeldReason(reason, count)),
            )
        return list(statements.values())

    def list_transactions(
        self, import_run_id: UUID | None, limit: int, offset: int
    ) -> tuple[list[HeldTransaction], int]:
        """List held rows, starting with the ones that explain the hold."""
        rows = self._read(
            """
            SELECT raw_transaction_id, import_run_id, original_filename, source_ordinal,
                source_page, source_row, source_text, date_text, description_text,
                amount_text, currency_text, raw_balance_text, transaction_date,
                account_identity, currency, amount_minor, direction, verification_reason,
                can_accept, expected_balance_minor, printed_balance_minor,
                count(*) OVER ()
            FROM analytics.mart_unverified_transactions
            WHERE ?::UUID IS NULL OR import_run_id = ?
            ORDER BY original_filename, import_run_id,
                verification_reason = 'statement_balance_mismatch', source_ordinal
            LIMIT ? OFFSET ?
            """,
            [import_run_id, import_run_id, limit, offset],
        )
        if not rows and offset:
            return [], self.list_transactions(import_run_id, 1, 0)[1]
        return [HeldTransaction(*row[:-1]) for row in rows], rows[0][-1] if rows else 0

    def has_imports(self) -> bool:
        return self._read("SELECT EXISTS (SELECT 1 FROM import_runs WHERE is_active)")[0][0]

    def list_reviewed_statements(self) -> list[ReviewedStatement]:
        rows = self._read(
            """
            SELECT import_run_id, original_filename,
                count(*) FILTER (decision = 'accepted'),
                count(*) FILTER (decision = 'dismissed')
            FROM analytics.mart_reviewed_transactions
            GROUP BY ALL
            ORDER BY original_filename, import_run_id
            """
        )
        return [ReviewedStatement(*row) for row in rows]

    def list_reviewed_transactions(
        self, import_run_id: UUID, limit: int, offset: int
    ) -> tuple[list[ReviewedTransaction], int]:
        rows = self._read(
            """
            SELECT raw_transaction_id, import_run_id, original_filename, date_text,
                description_text, amount_text, transaction_date, currency, amount_minor,
                direction, decision, count(*) OVER ()
            FROM analytics.mart_reviewed_transactions
            WHERE import_run_id = ?
            ORDER BY source_ordinal
            LIMIT ? OFFSET ?
            """,
            [import_run_id, limit, offset],
        )
        if not rows and offset:
            return [], self.list_reviewed_transactions(import_run_id, 1, 0)[1]
        return [ReviewedTransaction(*row[:-1]) for row in rows], rows[0][-1] if rows else 0

    def review(
        self,
        decision: str,
        *,
        transaction_ids: list[UUID] | None = None,
        import_run_id: UUID | None = None,
    ) -> list[UUID]:
        """Save a decision for the named rows, or for every held row in a statement.

        "pending" clears an earlier decision, or every decision in a statement.
        """
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            if transaction_ids is None and decision == "pending":
                selected = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT raw_transaction_id FROM analytics.mart_reviewed_transactions
                        WHERE import_run_id = ?
                        ORDER BY source_ordinal
                        """,
                        [import_run_id],
                    ).fetchall()
                ]
            elif transaction_ids is None:
                selected = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT raw_transaction_id FROM analytics.mart_unverified_transactions
                        WHERE import_run_id = ? AND (can_accept OR ? <> 'accepted')
                        ORDER BY source_ordinal
                        """,
                        [import_run_id, decision],
                    ).fetchall()
                ]
            else:
                selected = list(dict.fromkeys(transaction_ids))
                reviewable = connection.execute(
                    """
                    SELECT count(*) FROM analytics.int_transaction_verification
                    WHERE raw_transaction_id IN (SELECT unnest(?::VARCHAR[])::UUID)
                        AND verification_reason IS NOT NULL
                        AND (can_accept OR ? <> 'accepted')
                    """,
                    [[str(transaction_id) for transaction_id in selected], decision],
                ).fetchone()[0]
                if reviewable != len(selected):
                    raise NotReviewableError
            if decision == "pending":
                connection.execute(
                    """
                    DELETE FROM transaction_reviews
                    WHERE raw_transaction_id IN (SELECT unnest(?::VARCHAR[])::UUID)
                    """,
                    [[str(transaction_id) for transaction_id in selected]],
                )
            else:
                insert_rows(
                    connection,
                    "transaction_reviews",
                    ("raw_transaction_id", "decision"),
                    [[transaction_id, decision] for transaction_id in selected],
                    "ON CONFLICT (raw_transaction_id) DO UPDATE SET "
                    "decision = excluded.decision, decided_at = now()",
                )
        return selected

    def _read(self, query: str, parameters: list[object] | None = None) -> list[tuple]:
        try:
            with open_database(self.database_path) as connection:
                return connection.execute(query, parameters or []).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
