from typing import Annotated

from fastapi import APIRouter, Depends

from spend_memory.api.contracts import (
    BalancePointResponse,
    BalanceQuery,
    BalanceResponse,
)
from spend_memory.api.dependencies import get_enrichment_repository
from spend_memory.api.errors import ApiError
from spend_memory.enrichment.repository import EnrichmentRepository

router = APIRouter()


@router.get("/balances", response_model=BalanceResponse)
def list_verified_balances(
    query: Annotated[BalanceQuery, Depends()],
    repository: Annotated[EnrichmentRepository, Depends(get_enrichment_repository)],
) -> BalanceResponse:
    try:
        points = repository.list_verified_balance_points(
            after=query.after,
            before=query.before,
            account=query.account,
            currency=query.currency,
        )
    except RuntimeError:
        raise ApiError("trusted_records_unavailable", "Trusted records are not ready.", 503) from None
    return BalanceResponse(
        points=tuple(BalancePointResponse(**point.__dict__) for point in points)
    )
