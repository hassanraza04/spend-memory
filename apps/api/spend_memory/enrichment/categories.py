from __future__ import annotations

from spend_memory.enrichment.models import (
    CategoryDecision,
    MerchantMatch,
    TrustedTransaction,
)
from spend_memory.enrichment.repository import EnrichmentRepository


class CategoryResolver:
    def __init__(self, repository: EnrichmentRepository) -> None:
        self.repository = repository

    def resolve(
        self, transaction: TrustedTransaction, merchant_match: MerchantMatch
    ) -> CategoryDecision:
        override = self.repository.find_transaction_category_override(
            transaction.raw_transaction_id
        )
        if override is not None:
            return CategoryDecision(
                override.category_id, override.category_label, "transaction_override"
            )
        return CategoryDecision(None, None, "none")
