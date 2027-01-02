-- Trusted rows need a person's decision, or evidence from balances or a control total.
-- Unchecked rows may only come from statements that print no balance.
select transactions.raw_transaction_id
from {{ ref('mart_transactions') }} as transactions
left join {{ ref('int_running_balance_checks') }} as checks
  on transactions.raw_transaction_id = checks.raw_transaction_id
left join {{ ref('int_import_reconciliation') }} as reconciliation
  on transactions.import_run_id = reconciliation.import_run_id
  and transactions.account_identity = reconciliation.account_identity
  and transactions.currency = reconciliation.currency
left join {{ source('spend_memory', 'transaction_reviews') }} as review
  on transactions.raw_transaction_id = review.raw_transaction_id
where coalesce(review.decision, '') <> 'accepted'
  and (
    checks.balance_check_status = 'fail'
    or transactions.verification_status = 'unchecked'
      and transactions.import_run_id in (
        select import_run_id from {{ ref('stg_transactions') }}
        where regexp_matches(raw_balance_text, '[0-9]')
      )
    or transactions.verification_status <> 'unchecked' and not (
      coalesce(reconciliation.has_verified_balance_check, false)
      or coalesce(
        reconciliation.net_amount_minor = reconciliation.expected_net_amount_minor, false
      )
    )
  )
