{{ config(tags=['block3b']) }}

with meta_nov as (
    select
        account_id,
        currency,
        sum(spend_minor) as spend_origin_minor,
        sum(spend_usd_cents) as spend_usd_cents
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/ads_daily_spend.parquet')
    where platform = 'meta_ads'
      and date between '2026-11-01' and '2026-11-23'
    group by account_id, currency
),
meta_bill as (
    select
        bill_id,
        private_note,
        total_usd_cents,
        known_at,
        row_number() over (partition by bill_id order by cast(extracted_at as timestamptz) desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/quickbooks_bills.parquet')
    where private_note = 'META-2026-11'
)
select
    '2026-11' as period,
    'META-2026-11' as invoice_reference,
    max(b.bill_id) as bill_id,
    max(case when m.account_id = 'meta-us' then m.spend_usd_cents end) as meta_us_usd_cents,
    max(case when m.account_id = 'meta-mx' then m.spend_origin_minor end) as meta_mx_mxn_minor,
    max(case when m.account_id = 'meta-mx' then m.spend_usd_cents end) as meta_mx_usd_cents,
    sum(m.spend_usd_cents) as daily_spend_total_usd_cents,
    max(b.total_usd_cents) as bill_total_usd_cents,
    sum(m.spend_usd_cents) - max(b.total_usd_cents) as reconciliation_diff_usd_cents,
    max(b.known_at) as bill_known_at
from meta_nov m
cross join (select * from meta_bill where rn = 1) b
