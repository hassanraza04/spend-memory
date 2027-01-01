select *,
  case
    when transaction_date is null then 'invalid_date'
    when description is null or description = '' then 'missing_description'
    when ({{ currency_is_supported("currency") }}) is not true then 'unsupported_currency'
    when amount_is_valid is not true then 'invalid_amount'
  end as rejection_reason
from {{ ref('stg_transactions') }}
where not is_valid
