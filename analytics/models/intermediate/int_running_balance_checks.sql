-- Banks print rows oldest or newest first, sometimes by posting order, and may
-- leave out decimals. Each statement is checked under every such reading, and
-- the reading that explains the most rows is kept. Two printed balances allow
-- only one check, too little to prove an unusual order, so those statements are
-- read in date order alone.
--
-- A printed balance is compared with the last one before it plus every amount in
-- between. That also proves the rows without a balance that it covers. The first
-- printed balance has nothing before it: without an opening balance, that row's
-- amount cannot be checked.
with printed as (
  select *,
    bool_or(has_decimals) over statement as statement_has_decimals,
    count(whole_amount) over statement as printed_balance_count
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
  where (unit.whole_numbers_are_major or not printed.statement_has_decimals)
    and (row_order.row_order = 1 or printed.printed_balance_count > 2)
), running_totals as (
  select *,
    row_number() over reading as balance_position,
    coalesce(sum(net_amount_minor) over reading, 0) as net_so_far,
    count(*) filter (net_amount_minor is null) over reading as unreadable_so_far
  from readings
  window reading as (
    partition by import_run_id, account_identity, currency, row_order, whole_numbers_are_major
    order by
      case when row_order <= 2 then transaction_date end,
      case when row_order in (1, 3) then source_ordinal else -source_ordinal end
  )
), carried_balances as (
  select *,
    last_value(
      case when current_balance_minor is not null then unreadable_so_far end ignore nulls
    ) over earlier as unreadable_at_last_balance,
    last_value(current_balance_minor - net_so_far ignore nulls) over earlier
      + net_so_far - net_amount_minor as carried_balance_minor
  from running_totals
  window earlier as (
    partition by import_run_id, account_identity, currency, row_order, whole_numbers_are_major
    order by balance_position
    rows between unbounded preceding and 1 preceding
  )
), compared as (
  select * replace (
      case when unreadable_so_far = unreadable_at_last_balance then carried_balance_minor end
        as carried_balance_minor
    ),
    case
      when current_balance_minor is null then null
      when unreadable_so_far is distinct from unreadable_at_last_balance then 'not_available'
      when current_balance_minor = carried_balance_minor + net_amount_minor then 'pass'
      else 'fail'
    end as printed_balance_status
  from carried_balances
), checked as (
  select *,
    coalesce(
      printed_balance_status,
      case when first_value(printed_balance_status ignore nulls) over later = 'pass'
        then 'covered' end,
      'not_available'
    ) as balance_check_status
  from compared
  window later as (
    partition by import_run_id, account_identity, currency, row_order, whole_numbers_are_major
    order by balance_position
    rows between 1 following and unbounded following
  )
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
  checked.carried_balance_minor,
  checked.current_balance_minor,
  checked.balance_check_status
from checked
join scored
  on checked.import_run_id = scored.import_run_id
  and checked.account_identity = scored.account_identity
  and checked.currency is not distinct from scored.currency
  and checked.row_order = scored.row_order
  and checked.whole_numbers_are_major = scored.whole_numbers_are_major
