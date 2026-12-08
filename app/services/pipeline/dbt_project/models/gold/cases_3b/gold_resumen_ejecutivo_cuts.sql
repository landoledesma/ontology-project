{{ config(tags=['block3b']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t
    union all
    select '2026-11-23T18:30:00Z' as cut_t
),
fx as (
    select date, max(rate) as rate
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_fx.parquet')
    group by date
),
sh_dedup as (
    select
        c.cut_t,
        o.order_id,
        o.route_id,
        o.market,
        o.status,
        o.subtotal_usd_cents,
        substr(o.effective_at, 1, 10) as order_day,
        row_number() over (
            partition by c.cut_t, o.order_id
            order by cast(o.extracted_at as timestamptz) desc, cast(o.known_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet') o
      on cast(o.known_at as timestamptz) <= cast(c.cut_t as timestamptz)
     and cast(o.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
    where o.effective_at >= '2026-11-01'
),
amz_dedup as (
    select
        c.cut_t,
        o.order_id,
        o.route_id,
        o.market,
        o.status,
        o.currency,
        o.merchandise_minor,
        substr(o.effective_at, 1, 10) as order_day,
        row_number() over (
            partition by c.cut_t, o.order_id
            order by cast(o.extracted_at as timestamptz) desc, cast(o.known_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_orders.parquet') o
      on cast(o.known_at as timestamptz) <= cast(c.cut_t as timestamptz)
     and cast(o.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
    where o.effective_at >= '2026-11-01'
),
unified_orders as (
    select
        cut_t,
        route_id,
        market,
        order_day,
        subtotal_usd_cents as merch_usd_cents
    from sh_dedup
    where rn = 1 and status = 'paid'
    union all
    select
        a.cut_t,
        a.route_id,
        a.market,
        a.order_day,
        case
            when a.currency = 'MXN' then cast(round(cast(a.merchandise_minor as double) / coalesce(f.rate, 18.2)) as bigint)
            else a.merchandise_minor
        end as merch_usd_cents
    from amz_dedup a
    left join fx f on f.date = a.order_day
    where a.rn = 1 and a.status = 'paid'
)
select
    cut_t,
    route_id,
    market,
    count(*) as mtd_paid_orders,
    sum(merch_usd_cents) as mtd_merchandise_usd_cents,
    sum(case when order_day = '2026-11-22' then 1 else 0 end) as yesterday_paid_orders,
    sum(case when order_day = '2026-11-22' then merch_usd_cents else 0 end) as yesterday_merchandise_usd_cents,
    round(cast(sum(case when order_day between '2026-11-16' and '2026-11-22' then merch_usd_cents else 0 end) as double) / 7.0, 0) as avg_daily_7d_merchandise_usd_cents
from unified_orders
group by 1, 2, 3
order by cut_t, mtd_merchandise_usd_cents desc
