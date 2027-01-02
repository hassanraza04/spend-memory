from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from spend_memory.ingestion.base import ParsedRawTransaction
from spend_memory.storage.repository import ImportRepository

from apps.api.tests.test_analytics_models import _dbt_build


def _row(
    ordinal: int,
    date: str,
    amount_minor: int | None,
    balance: str | None,
    *,
    account: str | None = "ACCOUNT-1",
    reference: str | None = None,
    currency: str = "AED",
    confidence: float = 1.0,
) -> ParsedRawTransaction:
    return ParsedRawTransaction(
        date_text=date,
        description_text=f"ENTRY {ordinal}",
        amount_text="unreadable" if amount_minor is None else str(amount_minor),
        normalized_amount_text=None if amount_minor is None else str(amount_minor),
        currency_text=currency,
        source_page=1,
        source_row=ordinal,
        source_text=f"{date} ENTRY {ordinal}",
        extraction_method="embedded_text",
        raw_account_identity=account,
        raw_account_reference=reference,
        raw_balance_text=balance,
        extraction_confidence=confidence,
    )


def _statement(rows: list[tuple], **options) -> list[ParsedRawTransaction]:
    return [_row(index, *row, **options) for index, row in enumerate(rows, start=1)]


_OLDEST_FIRST = [
    ("2026-01-01", 100000, "1,000.00"),
    ("2026-01-02", -2500, "975.00"),
    ("2026-01-02", -1000, "965.00"),
]

_STATEMENTS = {
    "verified": _statement(_OLDEST_FIRST),
    "newest-first": _statement(list(reversed(_OLDEST_FIRST))),
    "same-day-newest-first": _statement([_OLDEST_FIRST[i] for i in (0, 2, 1)]),
    "posting-order": _statement(
        [
            ("2026-01-05", 100000, "1,000.00"),
            ("2026-01-03", -2500, "975.00"),
            ("2026-01-04", -1000, "965.00"),
        ]
    ),
    "whole-units": _statement(
        [("2026-01-01", 100000, "1,000"), ("2026-01-02", -2500, "975"), ("2026-01-03", -1000, "965")]
    ),
    "minor-units": _statement(
        [("2026-01-01", 100000, "100000"), ("2026-01-02", -2500, "97500")]
    ),
    "one-decimal": _statement(
        [("2026-01-01", 100000, "1,000.5"), ("2026-01-02", -2500, "975.5")]
    ),
    "decimal-comma": _statement(
        [("2026-01-01", 100000, "1.000,50"), ("2026-01-02", -2500, "975,50")]
    ),
    "overdrawn": _statement(
        [
            ("2026-01-01", 1000, "10.00 CR"),
            ("2026-01-02", -2500, "15.00 DR"),
            ("2026-01-03", -500, "(20.00)"),
            ("2026-01-04", -500, "25.00-"),
        ]
    ),
    "three-decimals": _statement(
        [("2026-01-01", 1000500, "1,000.500"), ("2026-01-02", -500, "1,000.000")], currency="KWD"
    ),
    "no-decimals-currency": _statement(
        [("2026-01-01", 1000, "1,000"), ("2026-01-02", -25, "975")], currency="JPY"
    ),
    "reference-only": _statement(_OLDEST_FIRST, account=None, reference="AE070331234567890123456"),
    "missing-account": _statement(_OLDEST_FIRST, account=None),
    "single": _statement([("2026-01-01", -2500, "975.00")]),
    "single-without-balance": _statement([("2026-01-01", -2500, None)]),
    **{
        name: [
            *_statement(_OLDEST_FIRST[:2]),
            _row(3, "2026-01-02", -1000, "965.00", **stray),
            _row(4, "2026-01-03", -500, "960.00"),
        ]
        for name, stray in {
            "stray-account": {"account": "ACCOUNT-2"},
            "stray-currency": {"currency": "USD"},
        }.items()
    },
    "no-balances": _statement([("2026-01-01", -2500, None), ("2026-01-02", -100, None)]),
    "mismatch": _statement(
        [
            ("2026-01-01", 100000, "1,000.00"),
            ("2026-01-02", -2500, "975.00"),
            ("2026-01-03", -9999, "965.00"),
            ("2026-01-04", -500, "960.00"),
        ]
    ),
    "false-rows": _statement(  # page footers read as entries
        [
            ("2026-01-01", 1000, "10.00"),
            ("2026-01-02", -100, "9.00"),
            ("2026-01-02", 178678600, "1"),
            ("2026-01-03", -100, "8.00"),
            ("2026-01-04", -100, "7.00"),
            ("2026-01-04", 178678600, "2"),
        ]
    ),
    "no-balance-agrees": _statement(
        [
            ("2026-01-01", 100000, "1,000.00"),
            ("2026-01-02", -2500, "900.00"),
            ("2026-01-03", -9999, "965.00"),
            ("2026-01-04", -500, "100.00"),
        ]
    ),
    "mismatch-at-the-start": _statement(
        [
            ("2026-01-01", 1000, "70.00"),
            ("2026-01-02", -100, "9.00"),
            ("2026-01-03", -100, "8.00"),
            ("2026-01-04", -100, "7.00"),
        ]
    ),
    "doubtful": [
        _row(index, *row, confidence=0.5 if index == 2 else 0.9)
        for index, row in enumerate(_OLDEST_FIRST, start=1)
    ],
    "doubtful-without-balances": [
        _row(1, "2026-01-01", -2500, None),
        _row(2, "2026-01-02", -100, None, confidence=0.5),
    ],
    "covered-gap": _statement(
        [
            ("2026-01-01", 1000, "10.00"),
            ("2026-01-02", -100, None),
            ("2026-01-02", -100, None),
            ("2026-01-02", -100, "7.00"),
        ]
    ),
    "covered-gap-newest-first": _statement(
        [
            ("2026-01-03", -100, "7.00"),
            ("2026-01-02", -100, None),
            ("2026-01-02", -200, "9.00"),
            ("2026-01-01", 1000, "11.00"),
        ]
    ),
    "contradicted-gap": _statement(
        [
            ("2026-01-01", 1000, "10.00"),
            ("2026-01-02", -500, "5.00"),
            ("2026-01-03", -99900, None),
            ("2026-01-04", -100, "3.00"),
            ("2026-01-05", -100, "2.00"),
        ]
    ),
    "open-gaps": _statement(
        [
            ("2026-01-01", 500, None),
            ("2026-01-02", 500, "10.00"),
            ("2026-01-03", -100, "9.00"),
            ("2026-01-04", -100, None),
        ]
    ),
    "unreadable-in-gap": _statement(
        [
            ("2026-01-01", 1000, "10.00"),
            ("2026-01-02", -100, "9.00"),
            ("2026-01-03", None, None),
            ("2026-01-04", -100, "3.00"),
            ("2026-01-05", -100, "2.00"),
        ]
    ),
    "two-rows-only-reversed": _statement(
        [("2026-01-01", 50000, "1,500.00"), ("2026-01-02", -500000, "1,000.00")]
    ),
    "two-rows-newest-first": _statement(
        [("2026-01-02", -50000, "1,000.00"), ("2026-01-01", 50000, "1,500.00")]
    ),
    "unreadable": _statement([("2026-01-01", None, None), ("not a date", -100, None)]),
}


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[tuple]]:
    root = tmp_path_factory.mktemp("verification")
    database_path = root / "spend-memory.duckdb"
    repository = ImportRepository(database_path=database_path, data_directory=root / "documents")
    for name, transactions in _STATEMENTS.items():
        repository.store_preparsed_document(
            document=f"%PDF-1.7 {name}".encode(),
            filename=f"{name}.pdf",
            declared_mime_type="application/pdf",
            parser_id="any-new-parser",
            parser_version="1",
            transactions=transactions,
        )
    _dbt_build(database_path)
    with duckdb.connect(str(database_path), read_only=True) as connection:
        rows = connection.execute(
            """
            select original_filename, verification_status, verification_reason, can_accept
            from analytics.int_transaction_verification
            order by original_filename, source_ordinal
            """
        ).fetchall()
        trusted = connection.execute(
            "select original_filename, count(*) from analytics.mart_transactions group by 1"
        ).fetchall()
        queue = connection.execute(
            "select original_filename, count(*) from analytics.mart_unverified_transactions group by 1"
        ).fetchall()
        accounts = connection.execute(
            """
            select distinct original_filename, account_identity
            from analytics.int_transaction_verification
            """
        ).fetchall()
    result: dict[str, list[tuple]] = {name: [] for name in _STATEMENTS}
    for filename, *outcome in rows:
        result[Path(filename).stem].append(tuple(outcome))
    return {
        "rows": result,
        "trusted": {Path(name).stem: count for name, count in trusted},
        "queue": {Path(name).stem: count for name, count in queue},
        "accounts": {Path(name).stem: account for name, account in accounts},
    }


@pytest.mark.parametrize(
    "name",
    [
        "verified",
        "newest-first",
        "same-day-newest-first",
        "posting-order",
        "whole-units",
        "minor-units",
        "one-decimal",
        "decimal-comma",
        "overdrawn",
        "three-decimals",
        "no-decimals-currency",
        "reference-only",
        "covered-gap",
        "covered-gap-newest-first",
        "two-rows-newest-first",
        "missing-account",
    ],
)
def test_statements_with_consistent_balances_are_trusted(outcomes, name: str) -> None:
    expected = len(_STATEMENTS[name])
    assert outcomes["rows"][name] == [("verified", None, True)] * expected
    assert outcomes["trusted"][name] == expected
    assert name not in outcomes["queue"]


@pytest.mark.parametrize(
    ("name", "reasons"),
    [
        ("single", ["single_transaction"]),
        ("no-balance-agrees", ["statement_balance_mismatch", *["balance_mismatch"] * 3]),
        ("two-rows-only-reversed", ["statement_balance_mismatch", "balance_mismatch"]),
    ],
)
def test_unproven_rows_wait_for_review_with_a_reason(outcomes, name: str, reasons: list[str]) -> None:
    assert outcomes["rows"][name] == [("unverified", reason, True) for reason in reasons]
    assert outcomes["queue"][name] == len(reasons)
    assert name not in outcomes["trusted"]


@pytest.mark.parametrize(
    ("name", "reason"),
    [("single-without-balance", "single_transaction"), ("no-balances", "no_running_balance")],
)
def test_rows_of_a_statement_without_balances_count_as_unchecked(
    outcomes, name: str, reason: str
) -> None:
    expected = len(_STATEMENTS[name])
    assert outcomes["rows"][name] == [("unchecked", reason, True)] * expected
    assert outcomes["trusted"][name] == expected
    assert name not in outcomes["queue"]


@pytest.mark.parametrize("name", ["stray-account", "stray-currency"])
def test_a_stray_row_waits_when_the_statement_prints_balances(outcomes, name: str) -> None:
    assert outcomes["rows"][name][2] == ("unverified", "single_transaction", True)


def test_a_doubtful_row_waits_when_there_is_no_balance(outcomes) -> None:
    assert outcomes["rows"]["doubtful-without-balances"] == [
        ("unchecked", "no_running_balance", True),
        ("unverified", "uncertain_reading", True),
    ]


def test_only_the_doubtful_row_waits_when_the_balances_agree(outcomes) -> None:
    assert outcomes["rows"]["doubtful"] == [
        ("verified", None, True),
        ("unverified", "uncertain_reading", True),
        ("verified", None, True),
    ]


@pytest.mark.parametrize(
    ("name", "reasons"),
    [
        ("mismatch", [None, None, "balance_mismatch", None]),
        ("contradicted-gap", [None, None, "missing_balance", "balance_mismatch", None]),
        (
            "false-rows",
            [None, None, "balance_mismatch", "balance_mismatch", None, "balance_mismatch"],
        ),
        ("mismatch-at-the-start", ["statement_balance_mismatch", "balance_mismatch", None, None]),
        ("open-gaps", ["missing_balance", "missing_balance", None, "missing_balance"]),
        ("unreadable-in-gap", [None, None, "invalid_amount", "missing_balance", None]),
    ],
)
def test_only_rows_that_no_balance_proves_are_held(outcomes, name: str, reasons: list) -> None:
    assert [reason for _, reason, _ in outcomes["rows"][name]] == reasons


def test_unreadable_rows_are_listed_but_cannot_be_accepted(outcomes) -> None:
    assert outcomes["rows"]["unreadable"] == [
        ("unverified", "invalid_amount", False),
        ("unverified", "invalid_date", False),
    ]


def test_account_identity_falls_back_to_the_reference_then_the_document(outcomes) -> None:
    assert outcomes["accounts"]["reference-only"] == "AE070331234567890123456"
    assert outcomes["accounts"]["missing-account"].startswith("Unidentified account ")
