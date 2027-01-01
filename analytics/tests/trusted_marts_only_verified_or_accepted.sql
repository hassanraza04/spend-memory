select transactions.raw_transaction_id
from {{ ref('mart_transactions') }} as transactions
left join {{ ref('int_import_reconciliation') }} as reconciliation
  on transactions.import_run_id = reconciliation.import_run_id
  and transactions.account_identity = reconciliation.account_identity
  and transactions.currency = reconciliation.currency
left join {{ source('spend_memory', 'transaction_reviews') }} as review
  on transactions.raw_transaction_id = review.raw_transaction_id
where coalesce(reconciliation.reconciliation_status, '') <> 'reconciled'
  and coalesce(review.decision, '') <> 'accepted'
