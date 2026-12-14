{{ config(tags=['block3b']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
stock_by_var as (
    select
        cut_t,
        variant_id,
        sum(case when pool_id = '3PL-US' then available else 0 end) as available_3pl_us,
        sum(case when pool_id = 'FBA-US' then available else 0 end) as available_fba_us,
        sum(available) as available_total
    from {{ ref('gold_stock_vendible_cuts') }}
    group by cut_t, variant_id
),
last_ship as (
    select
        c.cut_t,
        m.variant_id,
        max(m.effective_at) as last_shipment_at,
        count(*) as total_shipment_movements
    from cuts c
    join {{ ref('stg_inventory_movements') }} m
      on m.movement_type = 'shipment'
     and m.known_at <= c.cut_ts
     and m.extracted_at <= c.cut_ts
    group by c.cut_t, m.variant_id
),
ship_7d as (
    select
        cut_t,
        variant_id,
        sum(shipments_7d_total) as fba_shipments_7d
    from {{ ref('gold_cobertura_dias_cuts') }}
    group by cut_t, variant_id
),
obs_price as (
    select
        c.cut_t,
        l.variant_id,
        cast(round(max(l.discounted_usd_cents * 1.0 / nullif(l.quantity, 0))) as bigint) as observed_unit_price_usd_cents
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_order_lines.parquet') l
      on cast(l.extracted_at as timestamptz) <= c.cut_ts
    where l.quantity > 0
      and l.discounted_usd_cents > 0
    group by c.cut_t, l.variant_id
)
select
    s.cut_t,
    s.variant_id,
    v.sku,
    v.title,
    v.cost_usd_cents,
    op.observed_unit_price_usd_cents,
    s.available_3pl_us,
    s.available_fba_us,
    s.available_total,
    s.available_3pl_us * v.cost_usd_cents as inventory_cost_3pl_usd_cents,
    s.available_fba_us * v.cost_usd_cents as inventory_cost_fba_usd_cents,
    s.available_total * v.cost_usd_cents as inventory_cost_total_usd_cents,
    strftime(timezone('UTC', ls.last_shipment_at), '%Y-%m-%d') as last_shipment_date,
    datediff('day', cast(timezone('UTC', ls.last_shipment_at) as date), date '2026-11-23') as days_since_last_shipment,
    coalesce(sh.fba_shipments_7d, 0) as shipments_7d_total,
    case when coalesce(sh.fba_shipments_7d, 0) = 0 then 'sin ritmo observable' else 'ok' end as coverage_status
from stock_by_var s
join {{ ref('stg_variant_mapping') }} v on v.variant_id = s.variant_id
left join last_ship ls on ls.cut_t = s.cut_t and ls.variant_id = s.variant_id
left join ship_7d sh on sh.cut_t = s.cut_t and sh.variant_id = s.variant_id
left join obs_price op on op.cut_t = s.cut_t and op.variant_id = s.variant_id
order by s.cut_t, days_since_last_shipment desc nulls first, inventory_cost_total_usd_cents desc
