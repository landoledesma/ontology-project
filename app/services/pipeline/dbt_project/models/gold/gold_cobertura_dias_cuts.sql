with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
ship_7d as (
    select
        c.cut_t,
        s.variant_id,
        s.pool_id,
        sum(case when s.route_id = 'AMZ-US' then s.quantity else 0 end) as shipments_7d_amz_us,
        sum(case when s.route_id = 'AMZ-MX-REMOTE' then s.quantity else 0 end) as shipments_7d_amz_mx,
        sum(s.quantity) as shipments_7d_total
    from cuts c
    join {{ ref('stg_fba_shipments') }} s
      on s.known_at <= c.cut_ts
     and s.extracted_at <= c.cut_ts
     and cast(timezone('UTC', s.effective_at) as date) >= cast(timezone('UTC', c.cut_ts) as date) - interval 7 day
     and cast(timezone('UTC', s.effective_at) as date) < cast(timezone('UTC', c.cut_ts) as date)
    group by c.cut_t, s.variant_id, s.pool_id
)
select
    st.cut_t,
    st.variant_id,
    st.sku,
    st.title,
    st.pool_id,
    st.on_hand,
    st.committed,
    st.available,
    coalesce(sh.shipments_7d_amz_us, 0) as shipments_7d_amz_us,
    coalesce(sh.shipments_7d_amz_mx, 0) as shipments_7d_amz_mx,
    coalesce(sh.shipments_7d_total, 0) as shipments_7d_total,
    cast(coalesce(sh.shipments_7d_total, 0) as double) / 7.0 as daily_rate_7d,
    case
        when coalesce(sh.shipments_7d_total, 0) = 0 then null
        else round(cast(st.available as double) / (cast(sh.shipments_7d_total as double) / 7.0), 2)
    end as coverage_days,
    case
        when coalesce(sh.shipments_7d_total, 0) = 0 then 'sin ritmo observable'
        else 'ok'
    end as coverage_status,
    st.freshness_at
from {{ ref('gold_stock_vendible_cuts') }} st
left join ship_7d sh
  on sh.cut_t = st.cut_t
 and sh.variant_id = st.variant_id
 and sh.pool_id = st.pool_id
order by st.cut_t, st.pool_id, st.variant_id
