with parsed as (
  select *,
    {{ parsed_amount("coalesce(normalized_amount_text, amount_text)") }} as parsed_amount
  from ({{ active_raw_transactions() }}) as active_raw_transactions
), evaluated as (
  select *,
    coalesce(
      try_strptime(normalized_date_text, '%Y-%m-%d'),
      try_strptime(date_text, '%Y-%m-%d'),
      try_strptime(date_text, '%d-%b-%Y'),
      try_strptime(date_text, '%d/%m/%Y'),
      try_strptime(date_text, '%d-%m-%Y')
    )::date as transaction_date,
    trim(description_text) as description,
    upper(trim(currency_text)) as currency,
    coalesce(
      nullif(trim(raw_account_identity), ''),
      nullif(trim(raw_account_reference), '')
    ) as printed_account,
    {{ amount_is_integer("coalesce(normalized_amount_text, amount_text)", "parsed_amount") }}
      as amount_is_valid
  from parsed
), validated as (
  select *,
    coalesce(
      transaction_date is not null
      and description <> ''
      and {{ currency_is_supported("currency") }}
      and amount_is_valid,
      false
    ) as is_valid
  from evaluated
)
select * exclude (parsed_amount, printed_account),
  coalesce(
    printed_account,
    'Unidentified account ' || left(document_id::varchar, 8)
  ) as account_identity,
  printed_account is not null as has_account_identity,
  case when is_valid then {{ amount_minor("parsed_amount") }} end as amount_minor,
  case when is_valid then {{ direction("parsed_amount") }} end as direction,
  case when is_valid then parsed_amount end as net_amount_minor
from validated
