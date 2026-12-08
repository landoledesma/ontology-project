{{ config(tags=['block3a']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
bs_ranked as (
    select
        c.cut_t,
        b.account_id,
        b.account_name,
        b.balance_usd_cents,
        b.as_of,
        row_number() over (
            partition by c.cut_t, b.account_id
            order by cast(b.extracted_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/quickbooks_balance_sheet.parquet') b
      on cast(b.extracted_at as timestamptz) <= c.cut_ts
     and b.account_id in ('100', '110', '111', '112')
),
bills_ranked as (
    select
        c.cut_t,
        b.bill_id,
        b.vendor_id,
        b.private_note,
        b.due_date,
        b.total_usd_cents,
        b.balance_usd_cents,
        b.known_at,
        b.extracted_at,
        row_number() over (
            partition by c.cut_t, b.bill_id
            order by cast(b.extracted_at as timestamptz) desc, cast(b.known_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/quickbooks_bills.parquet') b
      on cast(b.known_at as timestamptz) <= c.cut_ts
     and cast(b.extracted_at as timestamptz) <= c.cut_ts
),
bill_1608 as (
    select
        cut_t,
        bill_id,
        due_date,
        total_usd_cents,
        balance_usd_cents,
        known_at
    from bills_ranked
    where rn = 1 and bill_id = 'BILL-01608'
),
open_bills_due_25 as (
    select
        cut_t,
        count(*) as open_bills_count_due_by_25,
        coalesce(sum(balance_usd_cents), 0) as open_bills_due_by_25_usd_cents
    from bills_ranked
    where rn = 1 and balance_usd_cents > 0 and due_date <= '2026-11-25'
    group by cut_t
),
est_amz_mx as (
    select
        c.cut_t,
        e.expected_at,
        e.expected_net_minor,
        e.expected_net_usd_cents,
        e.estimate_basis,
        row_number() over (
            partition by c.cut_t
            order by cast(e.extracted_at as timestamptz) desc, e.expected_at asc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_settlement_estimates.parquet') e
      on e.account = 'amazon-mx'
     and cast(e.known_at as timestamptz) <= c.cut_ts
     and cast(e.extracted_at as timestamptz) <= c.cut_ts
)
select
    c.cut_t,
    max(case when bs.account_id = '100' then bs.balance_usd_cents end) as checking_usd_cents,
    max(case when bs.account_id = '110' then bs.balance_usd_cents end) as shopify_clearing_usd_cents,
    max(case when bs.account_id = '111' then bs.balance_usd_cents end) as amazon_us_clearing_usd_cents,
    max(case when bs.account_id = '112' then bs.balance_usd_cents end) as amazon_mx_clearing_usd_cents,
    max(b16.bill_id) as late_cost_bill_id,
    max(b16.due_date) as late_cost_due_date,
    max(b16.total_usd_cents) as late_cost_amount_usd_cents,
    max(b16.known_at) as late_cost_known_at,
    max(ob.open_bills_count_due_by_25) as open_bills_count_due_by_25,
    max(ob.open_bills_due_by_25_usd_cents) as open_bills_due_by_25_usd_cents,
    max(e.expected_at) as next_amazon_mx_estimate_at,
    max(e.expected_net_minor) as next_amazon_mx_estimate_mxn_minor,
    max(e.expected_net_usd_cents) as next_amazon_mx_estimate_usd_cents,
    max(e.estimate_basis) as amazon_mx_estimate_basis,
    true as amazon_mx_is_estimate
from cuts c
left join bs_ranked bs on bs.cut_t = c.cut_t and bs.rn = 1
left join bill_1608 b16 on b16.cut_t = c.cut_t
left join open_bills_due_25 ob on ob.cut_t = c.cut_t
left join est_amz_mx e on e.cut_t = c.cut_t and e.rn = 1
group by c.cut_t
order by c.cut_t
