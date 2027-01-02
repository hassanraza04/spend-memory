from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ErrorDetail(BaseModel):
    field: str
    code: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorBody


class HealthResponse(BaseModel):
    status: str


class Page[Item](BaseModel):
    items: list[Item]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    total: int = Field(ge=0)


class PageRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class TransactionSort(StrEnum):
    date = "date"
    amount = "amount"
    merchant = "merchant"
    confidence = "confidence"


class SortOrder(StrEnum):
    ascending = "asc"
    descending = "desc"


class EntitySort(StrEnum):
    label = "label"
    status = "status"
    confidence = "confidence"


class EntityStatus(StrEnum):
    candidate = "candidate"
    confirmed = "confirmed"
    suggested = "suggested"
    unresolved = "unresolved"


class Direction(StrEnum):
    debit = "debit"
    credit = "credit"


class TransactionQuery(PageRequest):
    sort: TransactionSort = TransactionSort.date
    order: SortOrder = SortOrder.descending


class EntityQuery(PageRequest):
    sort: EntitySort = EntitySort.label
    order: SortOrder = SortOrder.ascending
    status: EntityStatus | None = None
    after: date | None = None
    before: date | None = None
    account: str | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=12)
    direction: Direction | None = None
    amount_min_minor: int | None = Field(default=None, ge=0)
    amount_max_minor: int | None = Field(default=None, ge=0)
    merchant: str | None = None
    category: str | None = None
    counterparty: str | None = None
    state: str | None = None
    unresolved_group: UUID | None = None
    query: str | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> "EntityQuery":
        if self.after is not None and self.before is not None and self.after >= self.before:
            raise ValueError("after_must_precede_before")
        if (
            self.amount_min_minor is not None
            and self.amount_max_minor is not None
            and self.amount_min_minor > self.amount_max_minor
        ):
            raise ValueError("amount_min_must_not_exceed_max")
        return self


class CategoryQuery(EntityQuery):
    pass


class TransactionPath(BaseModel):
    transaction_id: UUID


class BalanceQuery(BaseModel):
    after: date | None = None
    before: date | None = None
    account: str | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_date_range(self) -> "BalanceQuery":
        if self.after is not None and self.before is not None and self.after >= self.before:
            raise ValueError("after_must_precede_before")
        return self


class BalancePointResponse(BaseModel):
    transaction_id: UUID
    transaction_date: date
    account: str | None
    currency: str
    balance_minor: int


class BalanceResponse(BaseModel):
    points: tuple[BalancePointResponse, ...]


class SourceEvidenceResponse(BaseModel):
    document: str
    ordinal: int
    page: int | None
    row: int | None
    text: str
    extraction_confidence: float


class TransactionResponse(BaseModel):
    transaction_id: UUID
    transaction_date: date
    account: str | None
    description: str
    currency: str
    amount_minor: int
    direction: Direction
    merchant_id: UUID | None
    merchant: str | None
    category: str | None
    counterparty: str | None
    state: str
    verification: Literal["verified", "accepted", "unchecked"]
    source: SourceEvidenceResponse


class TransactionFilters(TransactionQuery):
    after: date | None = None
    before: date | None = None
    account: str | None = None
    currency: str | None = None
    direction: Direction | None = None
    amount_min_minor: int | None = Field(default=None, ge=0)
    amount_max_minor: int | None = Field(default=None, ge=0)
    merchant: str | None = None
    category: str | None = None
    counterparty: str | None = None
    state: str | None = None
    unresolved_group: UUID | None = None
    query: str | None = None

    @model_validator(mode="after")
    def validate_ranges(self) -> "TransactionFilters":
        if self.after is not None and self.before is not None and self.after >= self.before:
            raise ValueError("after_must_precede_before")
        if (
            self.amount_min_minor is not None
            and self.amount_max_minor is not None
            and self.amount_min_minor > self.amount_max_minor
        ):
            raise ValueError("amount_min_must_not_exceed_max")
        return self


class CurrencyFlowResponse(BaseModel):
    currency: str
    sent_minor: int
    received_minor: int
    net_minor: int
    transaction_count: int


class TrendBucketResponse(CurrencyFlowResponse):
    period_start: date


class MonthlyCategoryResponse(CurrencyFlowResponse):
    label: str


class MonthlyInsightResponse(CurrencyFlowResponse):
    period_start: date
    categories: tuple[MonthlyCategoryResponse, ...]


class MonthlyInsightsResponse(BaseModel):
    months: tuple[MonthlyInsightResponse, ...]


class WorkspaceLensResponse(BaseModel):
    lens: tuple[CurrencyFlowResponse, ...]
    trend: tuple[TrendBucketResponse, ...]


class WorkspaceAccountResponse(BaseModel):
    account: str
    currencies: tuple[str, ...]


class WorkspaceContextResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    first_transaction_date: date | None = Field(alias="firstTransactionDate")
    last_transaction_date: date | None = Field(alias="lastTransactionDate")
    latest_month_start: date | None = Field(alias="latestMonthStart")
    latest_month_end: date | None = Field(alias="latestMonthEnd")
    accounts: tuple[WorkspaceAccountResponse, ...]
    is_demo: bool = Field(default=False, alias="isDemo")


class SearchResponse(BaseModel):
    query: str
    items: list[TransactionResponse]
    lens: tuple[CurrencyFlowResponse, ...]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    total: int = Field(ge=0)


class ImportResponse(BaseModel):
    document_id: UUID
    run_id: UUID
    transaction_count: int
    was_already_imported: bool
    parser_id: str
    parser_version: str


class ImportInspectionResponse(BaseModel):
    document_id: UUID
    run_id: UUID
    original_filename: str
    mime_type: str
    byte_size: int
    transaction_count: int
    parser_id: str
    parser_version: str
    is_demo: bool


class CounterpartyAssignmentRequest(BaseModel):
    transaction_ids: list[UUID] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def reject_duplicate_transactions(self) -> "CounterpartyAssignmentRequest":
        if len(set(self.transaction_ids)) != len(self.transaction_ids):
            raise ValueError("duplicate_transaction_ids")
        return self


class CounterpartyScope(PageRequest):
    after: date | None = None
    before: date | None = None
    account: str | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=12)
    direction: Direction | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> "CounterpartyScope":
        if self.after is not None and self.before is not None and self.after >= self.before:
            raise ValueError("after_must_precede_before")
        return self


class CounterpartyLensResponse(BaseModel):
    counterparty_id: UUID
    label: str
    lens: tuple[CurrencyFlowResponse, ...]


class CounterpartyResponse(BaseModel):
    counterparty_id: UUID
    label: str


class CounterpartyDetailResponse(CounterpartyLensResponse):
    trend: tuple[TrendBucketResponse, ...]


class CounterpartyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=200)

    @field_validator("label")
    @classmethod
    def strip_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("label_required")
        return value


class CounterpartyAliasRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    descriptor: str = Field(min_length=1, max_length=500)

    @field_validator("descriptor")
    @classmethod
    def strip_descriptor(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("descriptor_required")
        return value


class MerchantEvidenceResponse(BaseModel):
    transaction_id: UUID
    merchant_id: UUID | None
    merchant_name: str | None
    status: str
    confidence: float = Field(ge=0, le=1)
    method: str
    evidence: dict[str, str | int | float]


class CategoryResponse(BaseModel):
    category_id: UUID
    label: str
    lens: tuple[CurrencyFlowResponse, ...]


class CategoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=100)

    @field_validator("label")
    @classmethod
    def strip_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("label_required")
        return value


class CategoryCreateResponse(BaseModel):
    category_id: UUID
    label: str


class PeoplePlaceResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    key: str
    label: str
    kind: Literal["person", "place", "unresolved"]
    status: Literal["confirmed", "unresolved"]
    transaction_count: int = Field(alias="transactionCount", ge=1)
    last_activity_date: date = Field(alias="lastActivityDate")
    flows: tuple[CurrencyFlowResponse, ...]
    recent_transaction_ids: tuple[UUID, ...] = Field(alias="recentTransactionIds")


class RecurringCandidateResponse(BaseModel):
    candidate_id: UUID
    label: str
    cadence: str
    status: str
    confidence: float = Field(ge=0, le=1)
    evidence: dict[str, str | int | float]
    transaction_ids: tuple[UUID, ...]
    expected_next_start: date
    expected_next_end: date
    currency: str
    amount_min_minor: int = Field(ge=0)
    amount_max_minor: int = Field(ge=0)
    observation_count: int = Field(ge=1)


class ReviewCandidateResponse(BaseModel):
    candidate_id: UUID
    kind: Literal["duplicate", "unusual_spend"]
    status: str
    confidence: float = Field(ge=0, le=1)
    evidence: dict[str, str | int | float]
    transaction_ids: tuple[UUID, ...]
    currency: str
    amount_minor: int = Field(ge=0)
    observation_count: int = Field(ge=1)
    date_distance_days: int | None = Field(default=None, ge=0)


class MerchantCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    descriptor: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def requires_a_change(self) -> "MerchantCorrectionRequest":
        if self.descriptor is None:
            raise ValueError("merchant_correction_required")
        return self


class TransactionCorrectionRequest(BaseModel):
    category_id: UUID


class InsightStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["included", "excluded"]
    reason: str | None = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None


VerificationReason = Literal[
    "invalid_date",
    "missing_description",
    "unsupported_currency",
    "invalid_amount",
    "balance_mismatch",
    "statement_balance_mismatch",
    "missing_account",  # from views built before version 1.1 of the PDF reader
    "statement_total_mismatch",
    "uncertain_reading",
    "missing_balance",
    "single_transaction",
    "no_running_balance",
]


class HeldReasonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reason: VerificationReason
    transaction_count: int = Field(ge=1)


class HeldStatementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    import_run_id: UUID
    document: str
    transaction_count: int = Field(ge=1)
    acceptable_count: int = Field(ge=0)
    reasons: tuple[HeldReasonResponse, ...]


class ReviewedStatementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    import_run_id: UUID
    document: str
    accepted_count: int = Field(ge=0)
    dismissed_count: int = Field(ge=0)


class HeldStatementsResponse(BaseModel):
    has_imports: bool
    statements: tuple[HeldStatementResponse, ...]
    reviewed: tuple[ReviewedStatementResponse, ...]


class ReviewedTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transaction_id: UUID
    import_run_id: UUID
    document: str
    date_text: str
    description: str
    amount_text: str
    transaction_date: date | None
    currency: str | None
    amount_minor: int | None
    direction: Direction | None
    decision: Literal["accepted", "dismissed"]


class HeldTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    direction: Direction | None
    reason: VerificationReason
    can_accept: bool
    expected_balance_minor: int | None
    printed_balance_minor: int | None


class TransactionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accepted", "dismissed", "pending"]
    transaction_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=10_000)
    import_run_id: UUID | None = None

    @model_validator(mode="after")
    def names_rows_or_one_statement(self) -> "TransactionReviewRequest":
        if (self.transaction_ids is None) == (self.import_run_id is None):
            raise ValueError("transaction_ids_or_import_run_id_required")
        return self


class TransactionReviewResponse(BaseModel):
    transaction_ids: list[UUID]


class MutationResponse(BaseModel):
    status: Literal["saved"] = "saved"


class ComparisonQuery(BaseModel):
    before_start: date
    before_end: date
    after_start: date
    after_end: date
    account: str = Field(min_length=1, max_length=500)
    currency: str = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def requires_non_overlapping_ranges(self) -> "ComparisonQuery":
        if self.before_start >= self.before_end or self.after_start >= self.after_end:
            raise ValueError("invalid_period_range")
        if self.before_start < self.after_end and self.after_start < self.before_end:
            raise ValueError("overlapping_period_ranges")
        return self


class PeriodContributionResponse(BaseModel):
    label: str
    amount_minor: int
    before_transaction_ids: tuple[UUID, ...]
    after_transaction_ids: tuple[UUID, ...]


class PeriodExplanationResponse(BaseModel):
    before_net_amount_minor: int
    after_net_amount_minor: int
    difference_net_amount_minor: int
    contribution_total_minor: int
    remainder_minor: int
    text: str
    contributions: tuple[PeriodContributionResponse, ...]
    before_transaction_ids: tuple[UUID, ...]
    after_transaction_ids: tuple[UUID, ...]


class LocalDataConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["DELETE LOCAL DATA"]


class LocalDataResponse(BaseModel):
    status: Literal["deleted", "reset"]
