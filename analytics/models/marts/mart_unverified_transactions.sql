select
  transactions.raw_transaction_id,
  transactions.import_run_id,
  transactions.original_filename,
  transactions.source_ordinal,
  transactions.source_page,
  transactions.source_row,
  transactions.source_text,
  transactions.date_text,
  transactions.description_text,
  transactions.amount_text,
  transactions.currency_text,
  transactions.raw_balance_text,
  transactions.transaction_date,
  transactions.account_identity,
  transactions.currency,
  transactions.amount_minor,
  transactions.direction,
  verification.verification_reason,
  verification.can_accept,
  verification.expected_balance_minor,
  verification.printed_balance_minor
from {{ ref('stg_transactions') }} as transactions
join {{ ref('int_transaction_verification') }} as verification
  on transactions.raw_transaction_id = verification.raw_transaction_id
where verification.verification_status = 'unverified'
