from typing import Annotated
from uuid import UUID

import duckdb
from fastapi import APIRouter, Depends, Query

from spend_memory.api.contracts import (
    HeldStatementResponse,
    HeldStatementsResponse,
    HeldTransactionResponse,
    Page,
    PageRequest,
    ReviewedStatementResponse,
    ReviewedTransactionResponse,
    TransactionReviewRequest,
    TransactionReviewResponse,
)
from spend_memory.api.dependencies import (
    LocalSettings,
    get_local_settings,
    get_local_workspace_refresh,
    get_verification_repository,
)
from spend_memory.api.errors import ApiError
from spend_memory.local_refresh import LocalRefreshError, LocalWorkspaceRefresh
from spend_memory.storage.database import workspace_job
from spend_memory.verification import NotReviewableError, VerificationRepository

router = APIRouter()


def _records_unavailable() -> ApiError:
    return ApiError("trusted_records_unavailable", "Trusted records are not ready.", 503)


@router.get("/unverified-statements", response_model=HeldStatementsResponse)
def list_unverified_statements(
    repository: Annotated[VerificationRepository, Depends(get_verification_repository)],
) -> HeldStatementsResponse:
    try:
        statements = repository.list_statements()
        reviewed = repository.list_reviewed_statements()
        has_imports = repository.has_imports()
    except RuntimeError:
        raise _records_unavailable() from None
    return HeldStatementsResponse(
        has_imports=has_imports,
        statements=tuple(HeldStatementResponse.model_validate(item) for item in statements),
        reviewed=tuple(ReviewedStatementResponse.model_validate(item) for item in reviewed),
    )


@router.get("/unverified-transactions", response_model=Page[HeldTransactionResponse])
def list_unverified_transactions(
    page: Annotated[PageRequest, Depends()],
    repository: Annotated[VerificationRepository, Depends(get_verification_repository)],
    import_run_id: Annotated[UUID | None, Query()] = None,
) -> Page[HeldTransactionResponse]:
    try:
        items, total = repository.list_transactions(import_run_id, page.limit, page.offset)
    except RuntimeError:
        raise _records_unavailable() from None
    return Page(
        items=[HeldTransactionResponse.model_validate(item) for item in items],
        limit=page.limit,
        offset=page.offset,
        total=total,
    )


@router.get("/reviewed-transactions", response_model=Page[ReviewedTransactionResponse])
def list_reviewed_transactions(
    page: Annotated[PageRequest, Depends()],
    repository: Annotated[VerificationRepository, Depends(get_verification_repository)],
    import_run_id: Annotated[UUID, Query()],
) -> Page[ReviewedTransactionResponse]:
    try:
        items, total = repository.list_reviewed_transactions(
            import_run_id, page.limit, page.offset
        )
    except RuntimeError:
        raise _records_unavailable() from None
    return Page(
        items=[ReviewedTransactionResponse.model_validate(item) for item in items],
        limit=page.limit,
        offset=page.offset,
        total=total,
    )


@router.post("/transaction-reviews", response_model=TransactionReviewResponse)
def review_transactions(
    request: TransactionReviewRequest,
    settings: Annotated[LocalSettings, Depends(get_local_settings)],
    repository: Annotated[VerificationRepository, Depends(get_verification_repository)],
    refresh: Annotated[LocalWorkspaceRefresh, Depends(get_local_workspace_refresh)],
) -> TransactionReviewResponse:
    with workspace_job(settings.database_path):
        try:
            transaction_ids = repository.review(
                request.decision,
                transaction_ids=request.transaction_ids,
                import_run_id=request.import_run_id,
            )
        except NotReviewableError:
            raise ApiError(
                "transaction_not_reviewable",
                "One of these transactions cannot be reviewed this way.",
                422,
            ) from None
        except duckdb.CatalogException:
            raise _records_unavailable() from None
        try:
            refresh.refresh()
        except LocalRefreshError:
            raise ApiError(
                "local_refresh_failed",
                "The review was saved, but local activity could not be refreshed.",
                503,
            ) from None
    return TransactionReviewResponse(transaction_ids=transaction_ids)
