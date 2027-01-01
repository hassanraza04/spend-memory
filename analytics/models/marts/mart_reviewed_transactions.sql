select
  transactions.raw_transaction_id,
  transactions.import_run_id,
  transactions.original_filename,
  transactions.source_ordinal,
  transactions.date_text,
  transactions.description_text,
  transactions.amount_text,
  transactions.transaction_date,
  transactions.currency,
  transactions.amount_minor,
  transactions.direction,
  verification.verification_status as decision
from {{ ref('stg_transactions') }} as transactions
join {{ ref('int_transaction_verification') }} as verification
  on transactions.raw_transaction_id = verification.raw_transaction_id
where verification.verification_status in ('accepted', 'dismissed')
