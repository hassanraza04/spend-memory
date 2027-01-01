from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import duckdb

from spend_memory.enrichment.counterparties import summarize_lens
from spend_memory.enrichment.models import (
    Category,
    CategoryDecision,
    Counterparty,
    CurrencyFlow,
    DuplicateCandidate,
    Merchant,
    MerchantMatch,
    MonthlyCategory,
    MonthlyInsight,
    RecurringCandidate,
    SearchQuery,
    TrustedTransaction,
    UnusualSpendCandidate,
)
from spend_memory.enrichment.normalization import normalize_descriptor
from spend_memory.enrichment.periods import PeriodRow
from spend_memory.enrichment.search import SearchRow, search_transactions
from spend_memory.storage.database import (
    database_write_lock,
    insert_rows,
    open_database,
)
from spend_memory.storage.repository import apply_migrations

if TYPE_CHECKING:
    from spend_memory.enrichment.service import RefreshResult


@dataclass(frozen=True)
class MerchantEvidence:
    transaction_id: UUID
    merchant_id: UUID | None
    merchant_name: str | None
    status: str
    confidence: float
    method: str
    evidence: dict[str, str | int | float]
    transaction_date: date


@dataclass(frozen=True)
class RecurringEvidence:
    candidate_id: UUID
    label: str
    cadence: str
    status: str
    confidence: float
    evidence: dict[str, str | int | float]
    transaction_ids: tuple[UUID, ...]
    expected_next_start: date
    expected_next_end: date
    currency: str
    amount_min_minor: int
    amount_max_minor: int
    observation_count: int


@dataclass(frozen=True)
class CategorySummary:
    category: Category
    lens: tuple[CurrencyFlow, ...]


@dataclass(frozen=True)
class BalancePoint:
    transaction_id: UUID
    transaction_date: date
    account: str | None
    currency: str
    balance_minor: int


@dataclass(frozen=True)
class ReviewEvidence:
    candidate_id: UUID
    kind: str
    status: str
    confidence: float
    evidence: dict[str, str | int | float]
    transaction_ids: tuple[UUID, ...]
    currency: str
    amount_minor: int
    observation_count: int
    date_distance_days: int | None


class EnrichmentRepository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        apply_migrations(self.database_path)

    def create_merchant(self, merchant_name: str) -> Merchant:
        merchant = Merchant(uuid4(), _required_text(merchant_name, "merchant_name"))
        self._write(
            "INSERT INTO merchants (merchant_id, merchant_name) VALUES (?, ?)",
            [merchant.merchant_id, merchant.merchant_name],
        )
        return merchant

    def get_merchant(self, merchant_id: UUID) -> Merchant | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                "SELECT merchant_id, merchant_name FROM merchants WHERE merchant_id = ?",
                [merchant_id],
            ).fetchone()
        return None if row is None else Merchant(*row)

    def create_counterparty(self, label: str) -> Counterparty:
        counterparty = Counterparty(uuid4(), _required_text(label, "label"))
        self._write(
            "INSERT INTO counterparties (counterparty_id, label) VALUES (?, ?)",
            [counterparty.counterparty_id, counterparty.label],
        )
        return counterparty

    def confirm_counterparty_alias(self, descriptor: str, counterparty_id: UUID) -> None:
        self._write(
            """
            INSERT INTO counterparty_aliases (
                counterparty_alias_id, normalized_descriptor, counterparty_id
            ) VALUES (?, ?, ?)
            ON CONFLICT (normalized_descriptor) DO UPDATE SET
                counterparty_id = excluded.counterparty_id,
                confirmed_at = now()
            """,
            [uuid4(), _normalized_descriptor(descriptor), counterparty_id],
        )

    def assign_counterparty_transactions(
        self, counterparty_id: UUID, raw_transaction_ids: list[UUID]
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                for raw_transaction_id in raw_transaction_ids:
                    trusted = connection.execute(
                        """
                        SELECT 1 FROM analytics.mart_transactions
                        WHERE raw_transaction_id = ?
                        """,
                        [raw_transaction_id],
                    ).fetchone()
                    if trusted is None:
                        raise ValueError("trusted_transaction_required")
                if raw_transaction_ids:
                    insert_rows(
                        connection,
                        "transaction_counterparty_assignments",
                        (
                            "transaction_counterparty_assignment_id",
                            "raw_transaction_id",
                            "counterparty_id",
                        ),
                        [
                            [uuid4(), raw_transaction_id, counterparty_id]
                            for raw_transaction_id in dict.fromkeys(raw_transaction_ids)
                        ],
                        "ON CONFLICT (raw_transaction_id) DO UPDATE SET counterparty_id = excluded.counterparty_id, confirmed_at = now()",
                    )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def find_counterparty(self, descriptor: str) -> Counterparty | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT counterparties.counterparty_id, counterparties.label
                FROM counterparty_aliases
                JOIN counterparties USING (counterparty_id)
                WHERE normalized_descriptor = ?
                """,
                [_normalized_descriptor(descriptor)],
            ).fetchone()
        return None if row is None else Counterparty(*row)

    def apply_counterparty_aliases(self, transactions: list[TrustedTransaction]) -> None:
        with open_database(self.database_path) as connection:
            aliases = dict(connection.execute(
                "SELECT normalized_descriptor, counterparty_id FROM counterparty_aliases"
            ).fetchall())
        rows = [
            [uuid4(), transaction.raw_transaction_id, aliases[transaction.normalized_description]]
            for transaction in transactions
            if transaction.normalized_description in aliases
        ]
        if not rows:
            return
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            insert_rows(
                connection,
                "transaction_counterparty_assignments",
                (
                    "transaction_counterparty_assignment_id",
                    "raw_transaction_id",
                    "counterparty_id",
                ),
                rows,
                "ON CONFLICT (raw_transaction_id) DO NOTHING",
            )

    def list_counterparties(self) -> list[Counterparty]:
        with open_database(self.database_path) as connection:
            rows = connection.execute(
                "SELECT counterparty_id, label FROM counterparties ORDER BY label, counterparty_id"
            ).fetchall()
        return [Counterparty(*row) for row in rows]

    def list_counterparty_assignments(self) -> dict[UUID, UUID]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT assignments.raw_transaction_id, assignments.counterparty_id
                    FROM transaction_counterparty_assignments AS assignments
                    JOIN analytics.mart_transactions AS transactions
                        USING (raw_transaction_id)
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    """
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return dict(rows)

    def list_counterparty_transactions(
        self, counterparty_id: UUID
    ) -> list[TrustedTransaction]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT transactions.raw_transaction_id, transactions.account_identity,
                        transactions.transaction_date, transactions.description,
                        transactions.currency, transactions.amount_minor,
                        transactions.direction
                    FROM analytics.mart_transactions AS transactions
                    JOIN transaction_counterparty_assignments AS assignments
                        USING (raw_transaction_id)
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE assignments.counterparty_id = ?
                        AND coalesce(insight.state, 'included') = 'included'
                    ORDER BY transactions.transaction_date, transactions.raw_transaction_id
                    """,
                    [counterparty_id],
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            TrustedTransaction(
                raw_transaction_id=raw_transaction_id,
                account_identity=account_identity,
                transaction_date=transaction_date,
                description=description,
                normalized_description=normalize_descriptor(description),
                currency=currency,
                amount_minor=amount_minor,
                direction=direction,
            )
            for (
                raw_transaction_id,
                account_identity,
                transaction_date,
                description,
                currency,
                amount_minor,
                direction,
            ) in rows
        ]

    def get_counterparty(self, counterparty_id: UUID) -> Counterparty | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                "SELECT counterparty_id, label FROM counterparties WHERE counterparty_id = ?",
                [counterparty_id],
            ).fetchone()
        return None if row is None else Counterparty(*row)

    def list_search_rows(self) -> list[SearchRow]:
        return self._list_search_rows("included")

    def list_verified_balance_points(
        self,
        *,
        after: date | None = None,
        before: date | None = None,
        account: str | None = None,
        currency: str | None = None,
    ) -> list[BalancePoint]:
        conditions = ["checks.balance_check_status = 'pass'"]
        values: list[object] = []
        for condition, value in (
            ("checks.transaction_date >= ?", after),
            ("checks.transaction_date < ?", before),
            ("checks.account_identity = ?", account),
            ("checks.currency = ?", currency),
        ):
            if value is not None:
                conditions.append(condition)
                values.append(value)
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT checks.raw_transaction_id, checks.transaction_date,
                        checks.account_identity, checks.currency,
                        checks.current_balance_minor
                    FROM analytics.int_running_balance_checks AS checks
                    JOIN analytics.mart_transactions AS transactions
                      ON checks.raw_transaction_id = transactions.raw_transaction_id
                    WHERE """ + " AND ".join(conditions) + """
                    ORDER BY checks.account_identity, checks.currency,
                        checks.transaction_date, checks.balance_position,
                        checks.raw_transaction_id
                    """,
                    values,
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_balance_unavailable") from error
        return [BalancePoint(*row) for row in rows]

    def list_excluded_search_rows(self) -> list[SearchRow]:
        return self._list_search_rows("excluded")

    def _list_search_rows(self, insight_state: str) -> list[SearchRow]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT transactions.raw_transaction_id, transactions.account_identity,
                        transactions.transaction_date, transactions.description,
                        transactions.currency, transactions.amount_minor,
                        transactions.direction, transactions.category_id,
                        categories.category_label,
                        annotations.merchant_id, merchants.merchant_name,
                        coalesce(annotations.resolution_status, 'unresolved'),
                        transactions.original_filename, transactions.source_ordinal,
                        transactions.source_page, transactions.source_row,
                        transactions.source_text, transactions.extraction_confidence,
                        counterparties.label, transactions.verification_status
                    FROM analytics.mart_transactions AS transactions
                    LEFT JOIN categories ON transactions.category_id = categories.category_id
                    LEFT JOIN merchants ON transactions.merchant_id = merchants.merchant_id
                    LEFT JOIN transaction_merchant_annotations AS annotations
                        ON transactions.raw_transaction_id = annotations.raw_transaction_id
                    LEFT JOIN transaction_counterparty_assignments AS assignments
                        ON transactions.raw_transaction_id = assignments.raw_transaction_id
                    LEFT JOIN counterparties ON assignments.counterparty_id = counterparties.counterparty_id
                    LEFT JOIN transaction_insight_states AS insight
                        ON transactions.raw_transaction_id = insight.raw_transaction_id
                    WHERE coalesce(insight.state, 'included') = ?
                    """,
                    [insight_state],
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            SearchRow(
                transaction=TrustedTransaction(
                    raw_transaction_id, account_identity, transaction_date, description,
                    normalize_descriptor(description), currency, amount_minor, direction,
                ),
                category=CategoryDecision(category_id, category_label, "transaction_override" if category_id else "none"),
                merchant_name=merchant_name,
                state=state,
                source_document=source_document,
                source_ordinal=source_ordinal,
                source_page=source_page,
                source_row=source_row,
                source_text=source_text,
                extraction_confidence=extraction_confidence,
                counterparty_label=counterparty_label,
                merchant_id=merchant_id,
                verification=verification,
            )
            for (
                raw_transaction_id, account_identity, transaction_date, description, currency,
                amount_minor, direction, category_id, category_label, merchant_id,
                merchant_name, state,
                source_document, source_ordinal, source_page, source_row, source_text,
                extraction_confidence, counterparty_label, verification,
            ) in rows
        ]

    def set_trusted_transaction_insight_state(
        self, raw_transaction_id: UUID, state: str, reason: str | None
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                if connection.execute(
                    "SELECT 1 FROM analytics.mart_transactions WHERE raw_transaction_id = ?",
                    [raw_transaction_id],
                ).fetchone() is None:
                    raise ValueError("trusted_transaction_required")
                connection.execute(
                    """
                    INSERT INTO transaction_insight_states (raw_transaction_id, state, reason)
                    VALUES (?, ?, ?)
                    ON CONFLICT (raw_transaction_id) DO UPDATE SET
                        state = excluded.state,
                        reason = excluded.reason,
                        updated_at = now()
                    """,
                    [raw_transaction_id, state, reason],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def confirm_alias(self, descriptor: str, merchant_id: UUID) -> None:
        self._write(
            """
            INSERT INTO merchant_aliases (merchant_alias_id, normalized_descriptor, merchant_id)
            VALUES (?, ?, ?)
            ON CONFLICT (normalized_descriptor) DO UPDATE SET
                merchant_id = excluded.merchant_id,
                confirmed_at = now()
            """,
            [uuid4(), _normalized_descriptor(descriptor), merchant_id],
        )

    def record_confirmed_merchant_currency(
        self, merchant_id: UUID, currency: str
    ) -> None:
        self._write(
            """
            INSERT INTO merchant_currency_observations (merchant_id, currency)
            VALUES (?, ?) ON CONFLICT DO NOTHING
            """,
            [merchant_id, _required_text(currency, "currency")],
        )

    def find_confirmed_alias(self, descriptor: str) -> Merchant | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT merchants.merchant_id, merchants.merchant_name
                FROM merchant_aliases JOIN merchants USING (merchant_id)
                WHERE normalized_descriptor = ?
                """,
                [_normalized_descriptor(descriptor)],
            ).fetchone()
        return None if row is None else Merchant(*row)

    def confirmed_aliases(self) -> dict[str, Merchant]:
        with open_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT normalized_descriptor, merchants.merchant_id, merchants.merchant_name
                FROM merchant_aliases JOIN merchants USING (merchant_id)
                """
            ).fetchall()
        return {alias: Merchant(merchant_id, name) for alias, merchant_id, name in rows}

    def confirmed_merchant_candidates(self) -> list[tuple[Merchant, str]]:
        with open_database(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT merchants.merchant_id, merchants.merchant_name,
                    merchant_aliases.normalized_descriptor
                FROM merchant_aliases JOIN merchants USING (merchant_id)
                UNION ALL
                SELECT merchant_id, merchant_name, merchant_name FROM merchants
                """
            ).fetchall()
        return [
            (Merchant(merchant_id, name), normalize_descriptor(alias))
            for merchant_id, name, alias in rows
        ]

    def confirmed_merchant_currencies(self) -> set[tuple[UUID, str]]:
        with open_database(self.database_path) as connection:
            rows = connection.execute(
                "SELECT merchant_id, currency FROM merchant_currency_observations"
            ).fetchall()
        return set(rows)

    def create_category(self, category_label: str) -> Category:
        category = Category(uuid4(), _required_text(category_label, "category_label"))
        self._write(
            "INSERT INTO categories (category_id, category_label) VALUES (?, ?)",
            [category.category_id, category.category_label],
        )
        return category

    def get_category(self, category_id: UUID) -> Category | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                "SELECT category_id, category_label FROM categories WHERE category_id = ?",
                [category_id],
            ).fetchone()
        return None if row is None else Category(*row)

    def list_categories(self) -> list[Category]:
        with open_database(self.database_path) as connection:
            rows = connection.execute(
                "SELECT category_id, category_label FROM categories ORDER BY category_label, category_id"
            ).fetchall()
        return [Category(*row) for row in rows]

    def list_category_summaries(self, currency: str | None = None) -> list[CategorySummary]:
        rows = self.list_search_rows()
        return [
            CategorySummary(
                category,
                summarize_lens(
                    row.transaction
                    for row in rows
                    if row.category.category_id == category.category_id
                    and (currency is None or row.transaction.currency == currency)
                ),
            )
            for category in self.list_categories()
        ]

    def list_monthly_insights(self, query: SearchQuery) -> list[MonthlyInsight]:
        rows = self.list_search_rows()
        rows_by_id = {row.transaction.raw_transaction_id: row for row in rows}
        scoped_rows = [
            rows_by_id[result.transaction.raw_transaction_id]
            for result in search_transactions(rows, query, include_all=True)
        ]
        by_month_currency: dict[tuple[date, str], list[SearchRow]] = {}
        for row in scoped_rows:
            key = (row.transaction.transaction_date.replace(day=1), row.transaction.currency)
            by_month_currency.setdefault(key, []).append(row)
        insights = []
        for (period_start, _currency), month_rows in sorted(by_month_currency.items()):
            flow = summarize_lens(row.transaction for row in month_rows)[0]
            by_category: dict[str, list[SearchRow]] = {}
            for row in month_rows:
                if row.category.category_id is not None:
                    by_category.setdefault(row.category.category_label, []).append(row)
            categories = tuple(
                MonthlyCategory(
                    label,
                    summarize_lens(row.transaction for row in category_rows)[0],
                )
                for label, category_rows in sorted(by_category.items())
            )
            insights.append(MonthlyInsight(period_start, flow, categories))
        return insights

    def assign_merchant_category(self, merchant_id: UUID, category_id: UUID) -> None:
        self._write(
            """
            INSERT INTO merchant_category_assignments (merchant_id, category_id)
            VALUES (?, ?)
            ON CONFLICT (merchant_id) DO UPDATE SET
                category_id = excluded.category_id, confirmed_at = now()
            """,
            [merchant_id, category_id],
        )

    def find_merchant_category(self, merchant_id: UUID) -> Category | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT categories.category_id, categories.category_label
                FROM merchant_category_assignments
                JOIN categories USING (category_id)
                WHERE merchant_id = ?
                """,
                [merchant_id],
            ).fetchone()
        return None if row is None else Category(*row)

    def set_transaction_category_override(
        self, raw_transaction_id: UUID, category_id: UUID
    ) -> None:
        self._write(
            """
            INSERT INTO transaction_category_overrides (raw_transaction_id, category_id)
            VALUES (?, ?)
            ON CONFLICT (raw_transaction_id) DO UPDATE SET
                category_id = excluded.category_id, confirmed_at = now()
            """,
            [raw_transaction_id, category_id],
        )

    def set_trusted_transaction_category_override(
        self, raw_transaction_id: UUID, category_id: UUID
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                if connection.execute(
                    "SELECT 1 FROM analytics.mart_transactions WHERE raw_transaction_id = ?",
                    [raw_transaction_id],
                ).fetchone() is None:
                    raise ValueError("trusted_transaction_required")
                connection.execute(
                    """
                    INSERT INTO transaction_category_overrides (raw_transaction_id, category_id)
                    VALUES (?, ?)
                    ON CONFLICT (raw_transaction_id) DO UPDATE SET
                        category_id = excluded.category_id, confirmed_at = now()
                    """,
                    [raw_transaction_id, category_id],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def clear_trusted_transaction_category_override(self, raw_transaction_id: UUID) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                if connection.execute(
                    "SELECT 1 FROM analytics.mart_transactions WHERE raw_transaction_id = ?",
                    [raw_transaction_id],
                ).fetchone() is None:
                    raise ValueError("trusted_transaction_required")
                connection.execute(
                    "DELETE FROM transaction_category_overrides WHERE raw_transaction_id = ?",
                    [raw_transaction_id],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def find_transaction_category_override(
        self, raw_transaction_id: UUID
    ) -> Category | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT categories.category_id, categories.category_label
                FROM transaction_category_overrides
                JOIN categories USING (category_id)
                WHERE raw_transaction_id = ?
                """,
                [raw_transaction_id],
            ).fetchone()
        return None if row is None else Category(*row)

    def save_merchant_annotation(
        self, raw_transaction_id: UUID, match: MerchantMatch
    ) -> None:
        self._write(
            """
            INSERT INTO transaction_merchant_annotations (
                raw_transaction_id, merchant_id, resolution_status, confidence,
                method, evidence_json, enrichment_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (raw_transaction_id) DO UPDATE SET
                merchant_id = excluded.merchant_id,
                resolution_status = excluded.resolution_status,
                confidence = excluded.confidence,
                method = excluded.method,
                evidence_json = excluded.evidence_json,
                enrichment_version = excluded.enrichment_version,
                updated_at = now()
            """,
            [
                raw_transaction_id,
                match.merchant_id,
                match.status,
                match.confidence,
                match.method,
                json.dumps(match.evidence, sort_keys=True),
                "v1",
            ],
        )

    def list_trusted_transactions(self) -> list[TrustedTransaction]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT raw_transaction_id, account_identity, transaction_date,
                        description, currency, amount_minor, direction
                    FROM analytics.mart_transactions AS transactions
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    ORDER BY transaction_date, raw_transaction_id
                    """
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            TrustedTransaction(
                raw_transaction_id=raw_transaction_id,
                account_identity=account_identity,
                transaction_date=transaction_date,
                description=description,
                normalized_description=normalize_descriptor(description),
                currency=currency,
                amount_minor=amount_minor,
                direction=direction,
            )
            for (
                raw_transaction_id,
                account_identity,
                transaction_date,
                description,
                currency,
                amount_minor,
                direction,
            ) in rows
        ]

    def workspace_context(self) -> dict[str, object]:
        try:
            with open_database(self.database_path) as connection:
                has_transaction_ids = connection.execute(
                    """
                    SELECT count(*) > 0
                    FROM information_schema.columns
                    WHERE table_schema = 'analytics'
                      AND table_name = 'mart_transactions'
                      AND column_name = 'raw_transaction_id'
                    """
                ).fetchone()[0]
                scope = (
                    """
                    FROM analytics.mart_transactions AS transactions
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    """
                    if has_transaction_ids
                    else "FROM analytics.mart_transactions AS transactions"
                )
                first_date, last_date = connection.execute(
                    f"SELECT min(transactions.transaction_date), max(transactions.transaction_date) {scope}"
                ).fetchone()
                rows = connection.execute(
                    f"SELECT account_identity, currency {scope} GROUP BY account_identity, currency ORDER BY account_identity, currency"
                ).fetchall()
        except duckdb.CatalogException:
            return {
                "first_transaction_date": None,
                "last_transaction_date": None,
                "latest_month_start": None,
                "latest_month_end": None,
                "accounts": (),
                "is_demo": self._holds_only_demo_data(),
            }
        accounts: dict[str, list[str]] = {}
        for account, currency in rows:
            accounts.setdefault(account, []).append(currency)
        latest_month_start = None if last_date is None else last_date.replace(day=1)
        latest_month_end = (
            None
            if latest_month_start is None
            else date(
                latest_month_start.year + (latest_month_start.month == 12),
                latest_month_start.month % 12 + 1,
                1,
            )
        )
        return {
            "first_transaction_date": first_date,
            "last_transaction_date": last_date,
            "latest_month_start": latest_month_start,
            "latest_month_end": latest_month_end,
            "accounts": tuple(
                {"account": account, "currencies": tuple(currencies)}
                for account, currencies in accounts.items()
            ),
            "is_demo": self._holds_only_demo_data(),
        }

    def _holds_only_demo_data(self) -> bool:
        try:
            with open_database(self.database_path) as connection:
                return connection.execute(
                    "SELECT coalesce(bool_and(coalesce(is_demo, false)), false) FROM source_documents"
                ).fetchone()[0]
        except duckdb.CatalogException:
            return False

    def replace_merchant_annotations(
        self, matches: dict[UUID, MerchantMatch]
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                connection.execute("DELETE FROM transaction_merchant_annotations")
                rows = [
                    [
                        raw_transaction_id,
                        match.merchant_id,
                        match.status,
                        match.confidence,
                        match.method,
                        json.dumps(match.evidence, sort_keys=True),
                        "v1",
                    ]
                    for raw_transaction_id, match in matches.items()
                ]
                if rows:
                    insert_rows(
                        connection,
                        "transaction_merchant_annotations",
                        (
                            "raw_transaction_id",
                            "merchant_id",
                            "resolution_status",
                            "confidence",
                            "method",
                            "evidence_json",
                            "enrichment_version",
                        ),
                        rows,
                    )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def record_confirmed_currencies(
        self,
        transactions: list[TrustedTransaction],
        matches: dict[UUID, MerchantMatch],
    ) -> None:
        rows = sorted(
            {
                (match.merchant_id, transaction.currency)
                for transaction in transactions
                if (match := matches[transaction.raw_transaction_id]).status
                == "confirmed"
                and match.merchant_id is not None
            },
            key=lambda row: (str(row[0]), row[1]),
        )
        if not rows:
            return
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                insert_rows(
                    connection,
                    "merchant_currency_observations",
                    (
                        "merchant_id",
                        "currency",
                    ),
                    rows,
                    "ON CONFLICT DO NOTHING",
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def replace_recurring_candidates(
        self, candidates: list[RecurringCandidate]
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                generation_id = uuid4()
                candidate_rows: list[list[object]] = []
                member_rows: list[list[object]] = []
                for candidate in candidates:
                    recurring_candidate_id = uuid4()
                    candidate_rows.append(
                        [
                            recurring_candidate_id,
                            generation_id,
                            candidate.candidate_key,
                            candidate.account_identity,
                            candidate.merchant_id,
                            candidate.normalized_descriptor,
                            candidate.currency,
                            candidate.direction,
                            candidate.cadence,
                            candidate.first_transaction_date,
                            candidate.last_transaction_date,
                            candidate.amount_min_minor,
                            candidate.amount_max_minor,
                            candidate.expected_next_start,
                            candidate.expected_next_end,
                            candidate.confidence,
                            json.dumps(candidate.evidence, sort_keys=True),
                            "candidate",
                            "v1",
                        ]
                    )
                    member_rows.extend(
                        [recurring_candidate_id, raw_transaction_id]
                        for raw_transaction_id in candidate.raw_transaction_ids
                    )
                connection.execute(
                    """
                    INSERT INTO recurring_candidate_generations (
                        generation_id, candidate_count, member_count
                    ) VALUES (?, ?, ?)
                    """,
                    [generation_id, len(candidate_rows), len(member_rows)],
                )
                if candidate_rows:
                    insert_rows(
                        connection,
                        "recurring_candidates",
                        (
                            "recurring_candidate_id",
                            "generation_id",
                            "candidate_key",
                            "account_identity",
                            "merchant_id",
                            "normalized_descriptor",
                            "currency",
                            "direction",
                            "cadence",
                            "first_transaction_date",
                            "last_transaction_date",
                            "amount_min_minor",
                            "amount_max_minor",
                            "expected_next_start",
                            "expected_next_end",
                            "confidence",
                            "evidence_json",
                            "status",
                            "enrichment_version",
                        ),
                        candidate_rows,
                    )
                if member_rows:
                    insert_rows(
                        connection,
                        "recurring_candidate_members",
                        (
                            "recurring_candidate_id",
                            "raw_transaction_id",
                        ),
                        member_rows,
                    )
                stored_counts = connection.execute(
                    """
                    SELECT
                        count(DISTINCT c.recurring_candidate_id),
                        count(m.raw_transaction_id)
                    FROM recurring_candidate_generations g
                    LEFT JOIN recurring_candidates c USING (generation_id)
                    LEFT JOIN recurring_candidate_members m USING (recurring_candidate_id)
                    WHERE g.generation_id = ?
                    """,
                    [generation_id],
                ).fetchone()
                if stored_counts != (len(candidate_rows), len(member_rows)):
                    raise RuntimeError("recurring_generation_incomplete")
                connection.execute(
                    """
                    UPDATE recurring_candidate_state
                    SET active_generation_id = ?, updated_at = now()
                    WHERE state_key = 'active'
                    """,
                    [generation_id],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def replace_duplicate_candidates(
        self, candidates: list[DuplicateCandidate]
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                connection.execute("DELETE FROM duplicate_review_candidates")
                rows = [
                    [
                        uuid4(),
                        *sorted(candidate.raw_transaction_ids),
                        candidate.confidence,
                        json.dumps(candidate.evidence, sort_keys=True),
                        "v1",
                    ]
                    for candidate in candidates
                ]
                if rows:
                    insert_rows(
                        connection,
                        "duplicate_review_candidates",
                        (
                            "duplicate_candidate_id",
                            "first_raw_transaction_id",
                            "second_raw_transaction_id",
                            "confidence",
                            "evidence_json",
                            "enrichment_version",
                        ),
                        rows,
                    )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def replace_unusual_spend_candidates(
        self, candidates: list[UnusualSpendCandidate]
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                connection.execute("DELETE FROM unusual_spend_candidates")
                rows = [
                    [
                        uuid4(),
                        candidate.raw_transaction_id,
                        candidate.confidence,
                        json.dumps(candidate.evidence, sort_keys=True),
                        "v1",
                    ]
                    for candidate in candidates
                ]
                if rows:
                    insert_rows(
                        connection,
                        "unusual_spend_candidates",
                        (
                            "unusual_candidate_id",
                            "raw_transaction_id",
                            "confidence",
                            "evidence_json",
                            "enrichment_version",
                        ),
                        rows,
                    )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def summarize_refresh(
        self, matches: dict[UUID, MerchantMatch]
    ) -> RefreshResult:
        from spend_memory.enrichment.service import RefreshResult

        with open_database(self.database_path) as connection:
            recurring_count, duplicate_count, unusual_count = connection.execute(
                """
                SELECT
                    (SELECT count(*)
                     FROM recurring_candidates c
                     JOIN recurring_candidate_state s
                       ON s.active_generation_id = c.generation_id),
                    (SELECT count(*) FROM duplicate_review_candidates),
                    (SELECT count(*) FROM unusual_spend_candidates)
                """
            ).fetchone()
        status_counts = {
            status: sum(match.status == status for match in matches.values())
            for status in ("confirmed", "suggested", "unresolved")
        }
        return RefreshResult(
            transaction_count=len(matches),
            confirmed_merchant_count=status_counts["confirmed"],
            suggested_merchant_count=status_counts["suggested"],
            unresolved_merchant_count=status_counts["unresolved"],
            recurring_candidate_count=recurring_count,
            duplicate_candidate_count=duplicate_count,
            unusual_spend_candidate_count=unusual_count,
        )

    def list_merchant_evidence(self) -> list[MerchantEvidence]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT transactions.raw_transaction_id, annotations.merchant_id AS merchant_id,
                        merchants.merchant_name, annotations.resolution_status,
                        annotations.confidence, annotations.method, annotations.evidence_json,
                        transactions.transaction_date
                    FROM analytics.mart_transactions AS transactions
                    JOIN transaction_merchant_annotations AS annotations
                        USING (raw_transaction_id)
                    LEFT JOIN merchants
                        ON merchants.merchant_id = annotations.merchant_id
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    ORDER BY transactions.transaction_date, transactions.raw_transaction_id
                    """
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            MerchantEvidence(
                transaction_id, merchant_id, merchant_name, status, confidence, method,
                json.loads(evidence), transaction_date,
            )
            for (
                transaction_id, merchant_id, merchant_name, status, confidence, method,
                evidence, transaction_date,
            ) in rows
        ]

    def list_recurring_evidence(self) -> list[RecurringEvidence]:
        try:
            with open_database(self.database_path) as connection:
                candidates = connection.execute(
                    """
                    SELECT candidates.recurring_candidate_id,
                        coalesce(merchants.merchant_name, 'Unresolved statement label'),
                        candidates.cadence, candidates.status, candidates.confidence,
                        candidates.evidence_json, candidates.expected_next_start,
                        candidates.expected_next_end, candidates.currency,
                        candidates.amount_min_minor, candidates.amount_max_minor
                    FROM recurring_candidates AS candidates
                    JOIN recurring_candidate_state AS state
                        ON state.active_generation_id = candidates.generation_id
                    LEFT JOIN merchants
                        ON merchants.merchant_id = candidates.merchant_id
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM recurring_candidate_members AS members
                        LEFT JOIN transaction_insight_states AS insight
                            ON insight.raw_transaction_id = members.raw_transaction_id
                        WHERE members.recurring_candidate_id = candidates.recurring_candidate_id
                            AND coalesce(insight.state, 'included') = 'excluded'
                    )
                    ORDER BY candidates.first_transaction_date, candidates.recurring_candidate_id
                    """
                ).fetchall()
                memberships: dict[UUID, list[UUID]] = {
                    candidate_id: [] for candidate_id, *_ in candidates
                }
                for candidate_id, raw_transaction_id in connection.execute(
                    """
                    SELECT members.recurring_candidate_id, members.raw_transaction_id
                    FROM recurring_candidate_members AS members
                    JOIN analytics.mart_transactions AS transactions
                        USING (raw_transaction_id)
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    ORDER BY transactions.transaction_date, members.raw_transaction_id
                    """
                ).fetchall():
                    if candidate_id in memberships:
                        memberships[candidate_id].append(raw_transaction_id)
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            RecurringEvidence(
                candidate_id, label, cadence, status, confidence, json.loads(evidence),
                tuple(memberships[candidate_id]), expected_next_start, expected_next_end,
                currency, amount_min_minor, amount_max_minor,
                len(memberships[candidate_id]),
            )
            for (
                candidate_id, label, cadence, status, confidence, evidence,
                expected_next_start, expected_next_end, currency,
                amount_min_minor, amount_max_minor,
            ) in candidates
        ]

    def list_review_evidence(self) -> list[ReviewEvidence]:
        try:
            with open_database(self.database_path) as connection:
                duplicates = connection.execute(
                    """
                    SELECT candidates.duplicate_candidate_id, candidates.confidence,
                        candidates.evidence_json, candidates.first_raw_transaction_id,
                        candidates.second_raw_transaction_id
                    FROM duplicate_review_candidates AS candidates
                    JOIN analytics.mart_transactions AS first_transaction
                        ON first_transaction.raw_transaction_id = candidates.first_raw_transaction_id
                    JOIN analytics.mart_transactions AS second_transaction
                        ON second_transaction.raw_transaction_id = candidates.second_raw_transaction_id
                    LEFT JOIN transaction_insight_states AS first_insight
                        ON first_insight.raw_transaction_id = candidates.first_raw_transaction_id
                    LEFT JOIN transaction_insight_states AS second_insight
                        ON second_insight.raw_transaction_id = candidates.second_raw_transaction_id
                    WHERE coalesce(first_insight.state, 'included') = 'included'
                        AND coalesce(second_insight.state, 'included') = 'included'
                    ORDER BY candidates.duplicate_candidate_id
                    """
                ).fetchall()
                unusual = connection.execute(
                    """
                    SELECT candidates.unusual_candidate_id, candidates.confidence,
                        candidates.evidence_json, candidates.raw_transaction_id,
                        transactions.currency, transactions.amount_minor
                    FROM unusual_spend_candidates AS candidates
                    JOIN analytics.mart_transactions AS transactions
                        USING (raw_transaction_id)
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE coalesce(insight.state, 'included') = 'included'
                    ORDER BY candidates.unusual_candidate_id
                    """
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        items = []
        for candidate_id, confidence, evidence_json, first_id, second_id in duplicates:
            evidence = json.loads(evidence_json)
            items.append(ReviewEvidence(
                candidate_id, "duplicate", "candidate", confidence, evidence,
                (first_id, second_id), str(evidence["currency"]),
                int(evidence["amount_minor"]), 2,
                int(evidence["date_distance_days"]),
            ))
        for (
            candidate_id, confidence, evidence_json, transaction_id,
            currency, amount_minor,
        ) in unusual:
            evidence = json.loads(evidence_json)
            items.append(ReviewEvidence(
                candidate_id, "unusual_spend", "candidate", confidence, evidence,
                (transaction_id,), currency, amount_minor,
                int(evidence["sample_size"]) + 1, None,
            ))
        return items

    def list_period_rows(
        self, start: date, end: date, account: str, currency: str
    ) -> list[PeriodRow]:
        try:
            with open_database(self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT transactions.raw_transaction_id, transactions.account_identity,
                        transactions.transaction_date, transactions.description,
                        transactions.currency, transactions.amount_minor,
                        transactions.direction, merchants.merchant_name,
                        categories.category_label, recurring.normalized_descriptor
                    FROM analytics.mart_transactions AS transactions
                    LEFT JOIN merchants ON transactions.merchant_id = merchants.merchant_id
                    LEFT JOIN categories ON transactions.category_id = categories.category_id
                    LEFT JOIN (
                        SELECT members.raw_transaction_id,
                            min(candidates.normalized_descriptor) AS normalized_descriptor
                        FROM recurring_candidate_members AS members
                        JOIN recurring_candidates AS candidates
                            USING (recurring_candidate_id)
                        JOIN recurring_candidate_state AS state
                            ON state.active_generation_id = candidates.generation_id
                        GROUP BY members.raw_transaction_id
                    ) AS recurring USING (raw_transaction_id)
                    LEFT JOIN transaction_insight_states AS insight
                        USING (raw_transaction_id)
                    WHERE transactions.transaction_date >= ? AND transactions.transaction_date < ?
                        AND transactions.account_identity = ? AND transactions.currency = ?
                        AND coalesce(insight.state, 'included') = 'included'
                    ORDER BY transactions.transaction_date, transactions.raw_transaction_id
                    """,
                    [start, end, account, currency],
                ).fetchall()
        except duckdb.CatalogException as error:
            raise RuntimeError("trusted_mart_unavailable") from error
        return [
            PeriodRow(
                TrustedTransaction(
                    raw_transaction_id, account_identity, transaction_date, description,
                    normalize_descriptor(description), row_currency, amount_minor, direction,
                ),
                merchant_name=merchant_name,
                category_label=category_label,
                recurring_group=recurring_group,
            )
            for (
                raw_transaction_id, account_identity, transaction_date, description,
                row_currency, amount_minor, direction, merchant_name, category_label,
                recurring_group,
            ) in rows
        ]

    def _write(self, query: str, parameters: list[object]) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("BEGIN TRANSACTION")
            try:
                connection.execute(query, parameters)
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise


def _required_text(value: str, field: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{field}_required")
    return value


def _normalized_descriptor(descriptor: str) -> str:
    return _required_text(normalize_descriptor(descriptor), "descriptor")
