from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from spend_memory.enrichment.models import (
    CategoryDecision,
    SearchQuery,
    SearchResult,
    TrustedTransaction,
)
from spend_memory.enrichment.normalization import normalize_descriptor

_FILTERS = {
    "after", "before", "account", "currency", "direction", "merchant", "category",
    "counterparty", "amount", "state",
}


class SearchQueryError(ValueError):
    pass


@dataclass(frozen=True)
class SearchRow:
    transaction: TrustedTransaction
    category: CategoryDecision
    merchant_name: str | None
    state: str
    source_document: str = ""
    source_ordinal: int = 0
    source_page: int | None = None
    source_row: int | None = None
    source_text: str = ""
    extraction_confidence: float = 0.0
    counterparty_label: str | None = None
    merchant_id: UUID | None = None
    verification: str = "verified"


def parse_search_query(query: str) -> SearchQuery:
    values: dict[str, str] = {}
    text: list[str] = []
    for token in query.split():
        if ":" not in token:
            text.append(token)
            continue
        key, value = token.split(":", 1)
        if key not in _FILTERS:
            raise SearchQueryError("unknown_filter")
        if not value or key in values:
            raise SearchQueryError("duplicate_filter" if key in values else "invalid_filter")
        values[key] = value
    after = _date(values.get("after"))
    before = _date(values.get("before"))
    if values.get("direction") not in {None, "debit", "credit"}:
        raise SearchQueryError("invalid_direction")
    amount_min, amount_max = _amount(values.get("amount"))
    return SearchQuery(
        after=after,
        before=before,
        account=values.get("account"),
        currency=values.get("currency"),
        direction=values.get("direction"),
        merchant=values.get("merchant"),
        category=values.get("category"),
        counterparty=values.get("counterparty"),
        amount_min_minor=amount_min,
        amount_max_minor=amount_max,
        state=values.get("state"),
        text=" ".join(text),
    )


def search_transactions(
    rows: Iterable[SearchRow], query: SearchQuery, *, include_all: bool = False
) -> list[SearchResult]:
    if not query.text and not _has_filter(query) and not include_all:
        return []
    rows = list(rows)
    group_descriptor = None
    if query.unresolved_group is not None:
        seed = next(
            (
                row for row in rows
                if row.transaction.raw_transaction_id == query.unresolved_group
                and row.state == "unresolved"
            ),
            None,
        )
        if seed is None:
            return []
        group_descriptor = seed.transaction.normalized_description
    query_normalized = normalize_descriptor(query.text)
    query_tokens = set(query_normalized.split())
    results = []
    for row in rows:
        if not _matches(row, query, group_descriptor):
            continue
        score = _score(row, query_normalized, query_tokens)
        if query_normalized and score == 0:
            continue
        results.append(SearchResult(row.transaction, score))
    return sorted(
        results,
        key=lambda result: (
            -result.score,
            -result.transaction.transaction_date.toordinal(),
            str(result.transaction.raw_transaction_id),
        ),
    )


def _date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise SearchQueryError("invalid_date") from error


def _amount(value: str | None) -> tuple[int | None, int | None]:
    if value is None:
        return None, None
    try:
        lower, upper = (int(part) for part in value.split(".."))
    except ValueError as error:
        raise SearchQueryError("invalid_amount_range") from error
    if lower > upper:
        raise SearchQueryError("invalid_amount_range")
    return lower, upper


def _has_filter(query: SearchQuery) -> bool:
    return any(value is not None for name, value in vars(query).items() if name != "text")


def _matches(row: SearchRow, query: SearchQuery, group_descriptor: str | None) -> bool:
    transaction = row.transaction
    return (
        (query.after is None or transaction.transaction_date >= query.after)
        and (query.before is None or transaction.transaction_date < query.before)
        and (query.account is None or _same_text(transaction.account_identity, query.account))
        and (query.currency is None or transaction.currency == query.currency)
        and (query.direction is None or transaction.direction == query.direction)
        and (query.merchant is None or _same_text(row.merchant_name, query.merchant))
        and (query.category is None or _same_text(row.category.category_label, query.category))
        and (query.counterparty is None or _same_text(row.counterparty_label, query.counterparty))
        and (query.amount_min_minor is None or transaction.amount_minor >= query.amount_min_minor)
        and (query.amount_max_minor is None or transaction.amount_minor <= query.amount_max_minor)
        and (query.state is None or row.state == query.state)
        and (
            group_descriptor is None
            or (
                row.state == "unresolved"
                and transaction.normalized_description == group_descriptor
            )
        )
    )


def _same_text(value: str | None, expected: str) -> bool:
    return value is not None and value.casefold() == expected.casefold()


def _score(row: SearchRow, query: str, query_tokens: set[str]) -> float:
    if not query:
        return 0.0
    transaction = row.transaction
    primary_descriptors = {
        transaction.normalized_description,
        normalize_descriptor(transaction.description),
    }
    secondary_descriptors = {
        normalize_descriptor(value)
        for value in (
            row.merchant_name,
            row.category.category_label,
            row.counterparty_label,
            transaction.account_identity,
            row.state,
        )
        if value
    }
    return max(
        _descriptor_score(primary_descriptors, query, query_tokens, exact=1.0, prefix=0.95),
        _descriptor_score(secondary_descriptors, query, query_tokens, exact=0.9, prefix=0.85),
    )


def _descriptor_score(
    descriptors: set[str], query: str, query_tokens: set[str], *, exact: float, prefix: float
) -> float:
    if query in descriptors:
        return exact
    token_sets = [set(value.split()) for value in descriptors]
    if any(any(token.startswith(query) for token in tokens) for tokens in token_sets):
        return prefix
    if any(query_tokens == tokens for tokens in token_sets):
        return prefix - 0.05
    all_tokens = set().union(*token_sets) if token_sets else set()
    if query_tokens <= all_tokens:
        return prefix - 0.1
    return max((_jaccard(query_tokens, tokens) * (prefix - 0.1) for tokens in token_sets), default=0.0)


def _jaccard(first: set[str], second: set[str]) -> float:
    return len(first & second) / len(first | second) if first and second else 0.0
