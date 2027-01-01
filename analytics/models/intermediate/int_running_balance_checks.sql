-- Banks print rows oldest or newest first, sometimes by posting order, and may
-- leave out decimals. Each statement is checked under every such reading, and
-- the reading that explains the most rows is kept.
with printed as (
  select *,
    bool_or(has_decimals) over statement as statement_has_decimals
  from {{ ref('int_printed_balances') }}
  window statement as (partition by import_run_id, account_identity, currency)
), readings as (
  select
    printed.*,
    row_order.row_order,
    unit.whole_numbers_are_major,
    sign * (
      whole_amount
        * case when whole_numbers_are_major then (10 ** currency_exponent)::bigint else 1 end
      + decimal_minor
    ) as current_balance_minor
  from printed
  cross join (values (1), (2), (3), (4)) as row_order(row_order)
  cross join (values (true), (false)) as unit(whole_numbers_are_major)
  where unit.whole_numbers_are_major or not printed.statement_has_decimals
), adjacent_balances as (
  select *,
    row_number() over reading as balance_position,
    lag(raw_transaction_id) over reading as previous_raw_transaction_id,
    lag(current_balance_minor) over reading as previous_balance_minor
  from readings
  window reading as (
    partition by import_run_id, account_identity, currency, row_order, whole_numbers_are_major
    order by
      case when row_order <= 2 then transaction_date end,
      case when row_order in (1, 3) then source_ordinal else -source_ordinal end
  )
), checked as (
  select *,
    case
      when previous_balance_minor is null or current_balance_minor is null then 'not_available'
      when current_balance_minor = previous_balance_minor + net_amount_minor then 'pass'
      else 'fail'
    end as balance_check_status
  from adjacent_balances
), scored as (
  select
    import_run_id,
    account_identity,
    currency,
    row_order,
    whole_numbers_are_major
  from checked
  group by import_run_id, account_identity, currency, row_order, whole_numbers_are_major
  qualify row_number() over (
    partition by import_run_id, account_identity, currency
    order by
      count(*) filter (balance_check_status = 'pass') desc,
      count(*) filter (balance_check_status = 'fail'),
      row_order,
      whole_numbers_are_major desc
  ) = 1
)
select
  checked.raw_transaction_id,
  checked.import_run_id,
  checked.account_identity,
  checked.currency,
  checked.transaction_date,
  checked.source_ordinal,
  checked.balance_position,
  checked.net_amount_minor,
  checked.previous_raw_transaction_id,
  checked.previous_balance_minor,
  checked.current_balance_minor,
  checked.balance_check_status
from checked
join scored
  on checked.import_run_id = scored.import_run_id
  and checked.account_identity = scored.account_identity
  and checked.currency is not distinct from scored.currency
  and checked.row_order = scored.row_order
  and checked.whole_numbers_are_major = scored.whole_numbers_are_major
