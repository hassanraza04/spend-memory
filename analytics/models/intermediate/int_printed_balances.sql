-- Splits each printed balance into whole and decimal digits. Text without
-- decimals stays ambiguous here: "9,875" can be 9,875.00 or 9875 minor units.
with balance_text as (
  select
    raw_transaction_id,
    import_run_id,
    account_identity,
    currency,
    transaction_date,
    source_ordinal,
    net_amount_minor,
    upper(trim(raw_balance_text)) as balance_text,
    {{ currency_exponent("currency") }} as currency_exponent
  from {{ ref('stg_transactions') }}
), separated as (
  select *,
    coalesce(
      nullif(regexp_extract(balance_text, '[.,]([0-9]{1,2})[^0-9]*$', 1), ''),
      case when currency_exponent = 3
        then nullif(regexp_extract(balance_text, '[.]([0-9]{3})[^0-9]*$', 1), '')
      end
    ) as decimal_digits
  from balance_text
), digits as (
  select *,
    regexp_replace(
      case when decimal_digits is null then balance_text
        else regexp_replace(balance_text, '[.,][0-9]+[^0-9]*$', '')
      end,
      '[^0-9]', '', 'g'
    ) as whole_digits,
    regexp_matches(balance_text, '[-−–(]|DR[^A-Z]*$') as is_negative
  from separated
)
select
  raw_transaction_id,
  import_run_id,
  account_identity,
  currency,
  transaction_date,
  source_ordinal,
  net_amount_minor,
  currency_exponent,
  decimal_digits is not null as has_decimals,
  case when is_negative then -1 else 1 end as sign,
  case when length(whole_digits) <= 13 then try_cast(whole_digits as bigint) end as whole_amount,
  coalesce(
    try_cast(left(rpad(decimal_digits, currency_exponent, '0'), currency_exponent) as bigint), 0
  ) as decimal_minor
from digits
