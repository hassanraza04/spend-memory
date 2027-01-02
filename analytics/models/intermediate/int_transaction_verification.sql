-- One row per active transaction with the reason it is not trusted, if any.
--
-- Each row is judged on its own evidence. A printed balance that follows from the one
-- before it proves the amounts between them, whatever went wrong elsewhere in the
-- statement. The first printed balance has nothing before it, so its row is trusted
-- when the next printed balance follows from it.
--
-- A statement that prints no balance has nothing to check its rows against. They
-- count, marked as unchecked, unless the reading itself was doubtful.
with checks as (
  select *,
    first_value(
      case when current_balance_minor is not null then balance_check_status end ignore nulls
    ) over (
      partition by import_run_id, account_identity, currency
      order by balance_position
      rows between 1 following and unbounded following
    ) as next_balance_status
  from {{ ref('int_running_balance_checks') }}
), evidence as (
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
    coalesce(
      bool_or(regexp_matches(transactions.raw_balance_text, '[0-9]')) over (
        partition by transactions.import_run_id
      ), false
    ) as statement_prints_balance,
    case
      when not transactions.is_valid then rejections.rejection_reason
      when checks.balance_check_status = 'fail' then 'balance_mismatch'
      when reconciliation.net_amount_minor <> reconciliation.expected_net_amount_minor
        then 'statement_total_mismatch'
      when transactions.extraction_confidence <= 0.5 then 'uncertain_reading'
      when checks.balance_check_status in ('pass', 'covered') then null
      when checks.balance_position = 1 and checks.current_balance_minor is not null
        and checks.next_balance_status = 'pass' then null
      when checks.balance_position = 1 and checks.current_balance_minor is not null
        and checks.next_balance_status = 'fail' then 'statement_balance_mismatch'
      when reconciliation.expected_net_amount_minor is not null
        and not reconciliation.has_failed_balance_check then null
      when reconciliation.has_failed_balance_check or reconciliation.has_verified_balance_check
        then 'missing_balance'
      when reconciliation.transaction_count = 1 then 'single_transaction'
      else 'no_running_balance'
    end as verification_reason
  from {{ ref('stg_transactions') }} as transactions
  left join {{ ref('stg_transaction_rejections') }} as rejections
    on transactions.raw_transaction_id = rejections.raw_transaction_id
  left join checks
    on transactions.raw_transaction_id = checks.raw_transaction_id
  left join {{ ref('int_import_reconciliation') }} as reconciliation
    on transactions.import_run_id = reconciliation.import_run_id
    and transactions.account_identity = reconciliation.account_identity
    and transactions.currency = reconciliation.currency
  left join {{ source('spend_memory', 'transaction_reviews') }} as review
    on transactions.raw_transaction_id = review.raw_transaction_id
)
select
  * exclude (decision, statement_prints_balance),
  case
    when decision = 'dismissed' then 'dismissed'
    when verification_reason is null then 'verified'
    when decision = 'accepted' and can_accept then 'accepted'
    when verification_reason in ('no_running_balance', 'single_transaction')
      and not statement_prints_balance then 'unchecked'
    else 'unverified'
  end as verification_status
from evidence
