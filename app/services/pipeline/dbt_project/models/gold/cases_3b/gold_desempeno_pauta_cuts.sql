{{ config(tags=['block3b']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t
    union all
    select '2026-11-23T18:30:00Z' as cut_t
),
ads_nov as (
    select
        c.cut_t,
        a.platform,
        a.account_id,
        a.market,
        a.campaign_id,
        max(a.campaign_name) as campaign_name,
        sum(a.spend_usd_cents) as nov_spend_usd_cents,
        sum(a.impressions) as nov_impressions,
        sum(a.clicks) as nov_clicks
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/ads_daily_spend.parquet') a
      on cast(a.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
    where a.date between '2026-11-01' and '2026-11-23'
    group by 1, 2, 3, 4, 5
),
ads_oct as (
    select
        campaign_id,
        sum(spend_usd_cents) as oct_spend_usd_cents,
        sum(clicks) as oct_clicks
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/ads_daily_spend.parquet')
    where date between '2026-10-01' and '2026-10-23'
    group by 1
),
sh_dedup as (
    select
        c.cut_t,
        o.order_id,
        o.status,
        o.utm_source,
        o.utm_campaign,
        o.subtotal_usd_cents,
        o.effective_at,
        row_number() over (
            partition by c.cut_t, o.order_id
            order by cast(o.extracted_at as timestamptz) desc, cast(o.known_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet') o
      on cast(o.known_at as timestamptz) <= cast(c.cut_t as timestamptz)
     and cast(o.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
    where o.effective_at >= '2026-10-01'
),
sh_nov_attr as (
    select
        cut_t,
        utm_campaign as campaign_id,
        count(*) as nov_attributed_orders,
        sum(subtotal_usd_cents) as nov_attributed_subtotal_usd_cents
    from sh_dedup
    where rn = 1
      and status = 'paid'
      and effective_at >= '2026-11-01'
      and utm_campaign <> ''
    group by 1, 2
),
sh_oct_attr as (
    select
        cut_t,
        utm_campaign as campaign_id,
        count(*) as oct_attributed_orders,
        sum(subtotal_usd_cents) as oct_attributed_subtotal_usd_cents
    from sh_dedup
    where rn = 1
      and status = 'paid'
      and effective_at >= '2026-10-01'
      and effective_at < '2026-10-24'
      and utm_campaign <> ''
    group by 1, 2
),
sh_nov_totals as (
    select
        cut_t,
        count(*) as total_shopify_paid_orders_nov,
        sum(case when utm_campaign <> '' then 1 else 0 END) as utm_attributed_orders_nov,
        sum(subtotal_usd_cents) as total_shopify_subtotal_usd_cents_nov
    from sh_dedup
    where rn = 1
      and status = 'paid'
      and effective_at >= '2026-11-01'
    group by 1
)
select
    a.cut_t,
    a.platform,
    a.account_id,
    a.market,
    a.campaign_id,
    a.campaign_name,
    a.nov_spend_usd_cents,
    a.nov_impressions,
    a.nov_clicks,
    round(cast(a.nov_clicks as double) / nullif(a.nov_impressions, 0) * 100.0, 2) as ctr_pct,
    round(cast(a.nov_spend_usd_cents as double) / nullif(a.nov_clicks, 0), 0) as cpc_usd_cents,
    coalesce(sn.nov_attributed_orders, 0) as nov_attributed_orders,
    coalesce(sn.nov_attributed_subtotal_usd_cents, 0) as nov_attributed_subtotal_usd_cents,
    round(cast(coalesce(sn.nov_attributed_subtotal_usd_cents, 0) as double) / nullif(a.nov_spend_usd_cents, 0), 2) as nov_attributed_roas,
    coalesce(ao.oct_spend_usd_cents, 0) as oct_spend_usd_cents,
    coalesce(so.oct_attributed_orders, 0) as oct_attributed_orders,
    coalesce(so.oct_attributed_subtotal_usd_cents, 0) as oct_attributed_subtotal_usd_cents,
    round(cast(coalesce(so.oct_attributed_subtotal_usd_cents, 0) as double) / nullif(ao.oct_spend_usd_cents, 0), 2) as oct_attributed_roas,
    t.total_shopify_paid_orders_nov,
    t.utm_attributed_orders_nov,
    round(cast(t.utm_attributed_orders_nov as double) / nullif(t.total_shopify_paid_orders_nov, 0) * 100.0, 2) as utm_coverage_pct
from ads_nov a
left join sh_nov_attr sn on sn.cut_t = a.cut_t and sn.campaign_id = a.campaign_id
left join ads_oct ao on ao.campaign_id = a.campaign_id
left join sh_oct_attr so on so.cut_t = a.cut_t and so.campaign_id = a.campaign_id
join sh_nov_totals t on t.cut_t = a.cut_t
order by a.cut_t, nov_attributed_subtotal_usd_cents desc
