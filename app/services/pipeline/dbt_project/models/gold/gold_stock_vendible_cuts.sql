with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
mv_agg as (
    select
        c.cut_t,
        m.variant_id,
        m.pool_id,
        sum(m.on_hand_delta) as on_hand,
        sum(m.committed_delta) as committed,
        sum(m.on_hand_delta) - sum(m.committed_delta) as available,
        max(m.known_at) as last_movement_known_at,
        max(m.extracted_at) as freshness_at
    from cuts c
    join {{ ref('stg_inventory_movements') }} m
      on m.known_at <= c.cut_ts
     and m.extracted_at <= c.cut_ts
    group by c.cut_t, m.variant_id, m.pool_id
),
fba_latest as (
    select
        c.cut_t,
        f.variant_id,
        f.pool_id,
        f.available as fba_daily_available,
        f.reserved as fba_daily_reserved,
        f.on_hand as fba_daily_on_hand,
        row_number() over (
            partition by c.cut_t, f.variant_id, f.pool_id
            order by f.known_at desc, f.extracted_at desc
        ) as rn
    from cuts c
    join {{ ref('stg_fba_inventory_daily') }} f
      on f.known_at <= c.cut_ts
     and f.extracted_at <= c.cut_ts
)
select
    a.cut_t,
    a.variant_id,
    v.product_id,
    v.sku,
    v.title,
    v.asin,
    v.fnsku,
    v.amazon_mx_eligible,
    a.pool_id,
    a.on_hand,
    a.committed,
    a.available,
    fl.fba_daily_available,
    case
        when a.pool_id = 'FBA-US' and fl.fba_daily_available is not null
        then (a.available = fl.fba_daily_available and a.on_hand = fl.fba_daily_on_hand)
        else null
    end as reconciled_with_fba_daily,
    strftime(timezone('UTC', a.freshness_at), '%Y-%m-%dT%H:%M:%SZ') as freshness_at
from mv_agg a
join {{ ref('stg_variant_mapping') }} v
  on v.variant_id = a.variant_id
left join fba_latest fl
  on fl.cut_t = a.cut_t
 and fl.variant_id = a.variant_id
 and fl.pool_id = a.pool_id
 and fl.rn = 1
order by a.cut_t, a.pool_id, a.variant_id
