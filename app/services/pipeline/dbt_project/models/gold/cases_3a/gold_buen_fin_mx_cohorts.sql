{{ config(tags=['block3a']) }}

with cohorts as (
    select 2025 as cohort_year, '2025-11-13' as win_start, '2025-11-17' as win_end, cast('2025-11-23T18:30:00Z' as timestamptz) as cutoff_ts
    union all
    select 2026 as cohort_year, '2026-11-13' as win_start, '2026-11-17' as win_end, cast('2026-11-23T18:30:00Z' as timestamptz) as cutoff_ts
),
-- Latest order header per order_id (Shopify)
sh_orders_dedup as (
    select
        order_id,
        route_id,
        status,
        shipping_usd_cents,
        effective_at,
        row_number() over (partition by order_id order by cast(extracted_at as timestamptz) desc, source_row desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet')
),
sh_cohort_orders as (
    select
        c.cohort_year,
        c.cutoff_ts,
        o.order_id,
        o.route_id,
        o.shipping_usd_cents
    from cohorts c
    join sh_orders_dedup o
      on o.rn = 1
     and o.route_id = 'SHOP-MX'
     and o.status = 'paid'
     and substr(o.effective_at, 1, 10) between c.win_start and c.win_end
),
-- Deduplicated Shopify order lines per order_id -> COGS
sh_lines_dedup as (
    select
        order_id,
        line_item_id,
        cost_usd_cents,
        row_number() over (partition by order_id, line_item_id order by cast(extracted_at as timestamptz) desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_order_lines.parquet')
),
sh_order_cogs as (
    select order_id, sum(cost_usd_cents) as cogs_usd_cents
    from sh_lines_dedup
    where rn = 1
    group by order_id
),
-- Latest order header per order_id (Amazon MX)
amz_orders_dedup as (
    select
        order_id,
        route_id,
        status,
        effective_at,
        row_number() over (partition by order_id order by cast(extracted_at as timestamptz) desc, source_row desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_orders.parquet')
),
amz_cohort_orders as (
    select
        c.cohort_year,
        c.cutoff_ts,
        o.order_id,
        o.route_id
    from cohorts c
    join amz_orders_dedup o
      on o.rn = 1
     and o.route_id = 'AMZ-MX-REMOTE'
     and o.status = 'paid'
     and substr(o.effective_at, 1, 10) between c.win_start and c.win_end
),
amz_lines_dedup as (
    select
        order_id,
        order_item_id,
        cost_usd_cents,
        row_number() over (partition by order_id, order_item_id order by cast(extracted_at as timestamptz) desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_order_lines.parquet')
),
amz_order_cogs as (
    select order_id, sum(cost_usd_cents) as cogs_usd_cents
    from amz_lines_dedup
    where rn = 1
    group by order_id
),
-- Shipped orders (dedup by order_id, earliest shipped_at)
shipped_orders as (
    select
        order_id,
        min(cast(shipped_at as timestamptz)) as shipped_at_ts
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_shipments.parquet')
    where shipped_at is not null and shipped_at <> ''
    group by order_id
),
-- Deduplicated Shopify balance transactions per tx_id
sh_btx_dedup as (
    select
        tx_id,
        order_id,
        tx_type,
        amount_usd_cents,
        net_usd_cents,
        cast(known_at as timestamptz) as known_at_ts,
        row_number() over (partition by tx_id order by cast(extracted_at as timestamptz) asc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_balance_transactions.parquet')
),
sh_pay as (
    select
        o.cohort_year,
        sum(b.amount_usd_cents - case when b.tx_type = 'CHARGE' then o.shipping_usd_cents else 0 end) as merchandise_after_refunds_usd_cents,
        sum(b.net_usd_cents) as net_usd_cents
    from sh_cohort_orders o
    join sh_btx_dedup b
      on b.rn = 1
     and b.order_id = o.order_id
     and b.known_at_ts <= o.cutoff_ts
    group by o.cohort_year
),
-- Shopify restock COGS recovery within maturity cutoff
sh_restock_dedup as (
    select
        refund_id,
        line_item_id,
        order_id,
        restock,
        restock_cogs_usd_cents,
        cast(known_at as timestamptz) as known_at_ts,
        row_number() over (partition by refund_id, line_item_id order by cast(extracted_at as timestamptz) asc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_refunds.parquet')
),
sh_restock as (
    select
        o.cohort_year,
        coalesce(sum(r.restock_cogs_usd_cents), 0) as restock_cogs_usd_cents
    from sh_cohort_orders o
    left join sh_restock_dedup r
      on r.rn = 1
     and r.order_id = o.order_id
     and r.restock = true
     and r.known_at_ts <= o.cutoff_ts
    group by o.cohort_year
),
-- Shopify shipped COGS + shipping invoices
sh_costs as (
    select
        o.cohort_year,
        count(*) as paid_orders,
        coalesce(sum(case when s.shipped_at_ts <= o.cutoff_ts then cg.cogs_usd_cents else 0 end), 0) as shipped_cogs_usd_cents
    from sh_cohort_orders o
    left join shipped_orders s on s.order_id = o.order_id
    left join sh_order_cogs cg on cg.order_id = o.order_id
    group by o.cohort_year
),
sh_carrier as (
    select
        o.cohort_year,
        coalesce(sum(inv.amount_usd_cents), 0) as carrier_usd_cents
    from sh_cohort_orders o
    left join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_shipping_invoices.parquet') inv
      on inv.order_id = o.order_id
     and cast(inv.known_at as timestamptz) <= o.cutoff_ts
    group by o.cohort_year
),
-- Deduplicated Amazon financial transactions per transaction_id
amz_tx_dedup as (
    select
        transaction_id,
        order_id,
        gross_usd_cents,
        net_usd_cents,
        cast(known_at as timestamptz) as known_at_ts,
        row_number() over (partition by transaction_id order by cast(extracted_at as timestamptz) asc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_financial_transactions.parquet')
),
amz_pay as (
    select
        o.cohort_year,
        sum(t.gross_usd_cents) as merchandise_after_refunds_usd_cents,
        sum(t.net_usd_cents) as net_usd_cents
    from amz_cohort_orders o
    join amz_tx_dedup t
      on t.rn = 1
     and t.order_id = o.order_id
     and t.known_at_ts <= o.cutoff_ts
    group by o.cohort_year
),
amz_refund_known as (
    select
        order_id,
        min(known_at_ts) as refund_known_at_ts
    from (
        select
            transaction_id,
            order_id,
            transaction_type,
            cast(known_at as timestamptz) as known_at_ts,
            row_number() over (partition by transaction_id order by cast(extracted_at as timestamptz) asc) as rn
        from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_financial_transactions.parquet')
    )
    where rn = 1 and transaction_type = 'Refund'
    group by order_id
),
amz_restock as (
    select
        o.cohort_year,
        coalesce(sum(case when r.restock and rk.refund_known_at_ts <= o.cutoff_ts then r.restock_cogs_usd_cents else 0 end), 0) as restock_cogs_usd_cents
    from amz_cohort_orders o
    left join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_fba_returns.parquet') r
      on r.order_id = o.order_id
    left join amz_refund_known rk
      on rk.order_id = o.order_id
    group by o.cohort_year
),
amz_costs as (
    select
        o.cohort_year,
        count(*) as paid_orders,
        coalesce(sum(case when s.shipped_at_ts <= o.cutoff_ts then cg.cogs_usd_cents else 0 end), 0) as shipped_cogs_usd_cents
    from amz_cohort_orders o
    left join shipped_orders s on s.order_id = o.order_id
    left join amz_order_cogs cg on cg.order_id = o.order_id
    group by o.cohort_year
),
-- Market media MX (Meta + Google daily spend in USD cents)
media_mx as (
    select
        c.cohort_year,
        coalesce(sum(a.spend_usd_cents), 0) as market_media_usd_cents
    from cohorts c
    left join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/ads_daily_spend.parquet') a
      on a.market = 'MX'
     and a.date between c.win_start and c.win_end
    group by c.cohort_year
),
-- Aggregate carrier surcharge (ONLY subtracted once at consolidated level, NEVER prorated!)
surcharge_mx as (
    select
        c.cohort_year,
        coalesce(sum(cs.amount_usd_cents), 0) as aggregate_carrier_surcharge_usd_cents
    from cohorts c
    left join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_carrier_surcharges.parquet') cs
      on cs.scope = 'SHOP-MX'
     and cs.service_period_start = c.win_start
     and cast(cs.known_at as timestamptz) <= c.cutoff_ts
    group by c.cohort_year
)
select
    c.cohort_year,
    c.win_start,
    c.win_end,
    strftime(timezone('UTC', c.cutoff_ts), '%Y-%m-%dT%H:%M:%SZ') as cutoff_at,
    sc.paid_orders as shop_mx_paid_orders,
    sp.merchandise_after_refunds_usd_cents as shop_mx_merchandise_after_refunds_usd_cents,
    (sp.net_usd_cents - (sc.shipped_cogs_usd_cents - sr.restock_cogs_usd_cents) - scar.carrier_usd_cents) as shop_mx_contribution_usd_cents,
    ac.paid_orders as amz_mx_paid_orders,
    ap.merchandise_after_refunds_usd_cents as amz_mx_merchandise_after_refunds_usd_cents,
    (ap.net_usd_cents - (ac.shipped_cogs_usd_cents - ar.restock_cogs_usd_cents)) as amz_mx_contribution_usd_cents,
    (sp.merchandise_after_refunds_usd_cents + ap.merchandise_after_refunds_usd_cents) as total_merchandise_after_refunds_usd_cents,
    mm.market_media_usd_cents,
    sm.aggregate_carrier_surcharge_usd_cents,
    (
        (sp.net_usd_cents - (sc.shipped_cogs_usd_cents - sr.restock_cogs_usd_cents) - scar.carrier_usd_cents)
        + (ap.net_usd_cents - (ac.shipped_cogs_usd_cents - ar.restock_cogs_usd_cents))
        - mm.market_media_usd_cents
        - sm.aggregate_carrier_surcharge_usd_cents
    ) as consolidated_contribution_usd_cents
from cohorts c
join sh_costs sc on sc.cohort_year = c.cohort_year
join sh_pay sp on sp.cohort_year = c.cohort_year
join sh_restock sr on sr.cohort_year = c.cohort_year
join sh_carrier scar on scar.cohort_year = c.cohort_year
join amz_costs ac on ac.cohort_year = c.cohort_year
join amz_pay ap on ap.cohort_year = c.cohort_year
join amz_restock ar on ar.cohort_year = c.cohort_year
join media_mx mm on mm.cohort_year = c.cohort_year
join surcharge_mx sm on sm.cohort_year = c.cohort_year
order by c.cohort_year
