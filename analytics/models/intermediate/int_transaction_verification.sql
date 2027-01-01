-- One row per active transaction with the reason it is not trusted, if any.
with evidence as (
  select
    transactions.raw_transaction_id,
    transactions.import_run_id,
    transactions.original_filename,
    transactions.source_ordinal,
    transactions.account_identity,
    transactions.currency,
    transactions.is_valid as can_accept,
    checks.carried_balance_minor + transactions.net_amount_minor as expected_balance_minor,
    checks.current_balance_minor as printed_balance_minor,
    review.decision,
    case
      when not transactions.is_valid then rejections.rejection_reason
      when checks.balance_check_status = 'fail' then 'balance_mismatch'
      when reconciliation.has_failed_balance_check then 'statement_balance_mismatch'
      when reconciliation.reconciliation_status = 'unreconciled' then 'statement_total_mismatch'
      when transactions.extraction_confidence <= 0.5 then 'uncertain_reading'
      when not transactions.has_account_identity then 'missing_account'
      when reconciliation.reconciliation_status = 'reconciled'
        and reconciliation.expected_net_amount_minor is null
        and checks.balance_check_status = 'not_available'
        and (checks.balance_position > 1 or checks.current_balance_minor is null)
        then 'missing_balance'
      when reconciliation.reconciliation_status = 'reconciled' then null
      when reconciliation.transaction_count = 1 then 'single_transaction'
      else 'no_running_balance'
    end as verification_reason
  from {{ ref('stg_transactions') }} as transactions
  left join {{ ref('stg_transaction_rejections') }} as rejections
    on transactions.raw_transaction_id = rejections.raw_transaction_id
  left join {{ ref('int_running_balance_checks') }} as checks
    on transactions.raw_transaction_id = checks.raw_transaction_id
  left join {{ ref('int_import_reconciliation') }} as reconciliation
    on transactions.import_run_id = reconciliation.import_run_id
    and transactions.account_identity = reconciliation.account_identity
    and transactions.currency = reconciliation.currency
  left join {{ source('spend_memory', 'transaction_reviews') }} as review
    on transactions.raw_transaction_id = review.raw_transaction_id
)
select
  * exclude (decision),
  case
    when verification_reason is null then 'verified'
    when decision = 'accepted' and can_accept then 'accepted'
    when decision = 'dismissed' then 'dismissed'
    else 'unverified'
  end as verification_status
from evidence
