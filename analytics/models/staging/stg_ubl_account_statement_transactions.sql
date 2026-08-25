{{ config(materialized='ephemeral') }}

select *
from ({{ active_raw_transactions() }}) as active_raw_transactions
where parser_id = 'ubl-account-statement-pdf'
