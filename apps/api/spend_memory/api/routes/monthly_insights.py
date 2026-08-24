from typing import Annotated

from fastapi import APIRouter, Depends

from spend_memory.api.contracts import (
    MonthlyCategoryResponse,
    MonthlyInsightResponse,
    MonthlyInsightsResponse,
    TransactionFilters,
)
from spend_memory.api.dependencies import get_enrichment_repository
from spend_memory.api.errors import ApiError
from spend_memory.api.routes.transactions import query_from
from spend_memory.enrichment.repository import EnrichmentRepository

router = APIRouter()


@router.get("/monthly-insights", response_model=MonthlyInsightsResponse)
def monthly_insights(
    filters: Annotated[TransactionFilters, Depends()],
    repository: Annotated[EnrichmentRepository, Depends(get_enrichment_repository)],
) -> MonthlyInsightsResponse:
    try:
        insights = repository.list_monthly_insights(query_from(filters))
    except RuntimeError:
        raise ApiError("trusted_records_unavailable", "Trusted records are not ready.", 503) from None
    return MonthlyInsightsResponse(
        months=tuple(
            MonthlyInsightResponse(
                period_start=item.period_start,
                **item.flow.__dict__,
                categories=tuple(
                    MonthlyCategoryResponse(label=category.label, **category.flow.__dict__)
                    for category in item.categories
                ),
            )
            for item in insights
        )
    )
