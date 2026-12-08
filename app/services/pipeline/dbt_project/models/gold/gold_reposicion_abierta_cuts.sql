with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
ranked as (
    select
        c.cut_t,
        po.purchase_order_id,
        po.pool_id,
        po.variant_id,
        po.supplier_id,
        po.quantity,
        po.unit_cost_usd_cents,
        po.terms_days,
        strftime(timezone('UTC', po.ordered_at), '%Y-%m-%dT%H:%M:%SZ') as ordered_at,
        strftime(timezone('UTC', po.expected_at), '%Y-%m-%dT%H:%M:%SZ') as expected_at,
        po.status,
        strftime(timezone('UTC', po.known_at), '%Y-%m-%dT%H:%M:%SZ') as known_at,
        strftime(timezone('UTC', po.extracted_at), '%Y-%m-%dT%H:%M:%SZ') as extracted_at,
        po.source_path,
        po.source_row,
        row_number() over (
            partition by c.cut_t, po.purchase_order_id
            order by po.known_at desc, po.extracted_at desc, po.source_row desc
        ) as rn
    from cuts c
    join {{ ref('stg_purchase_orders') }} po
      on po.known_at <= c.cut_ts
     and po.extracted_at <= c.cut_ts
)
select
    r.cut_t,
    r.purchase_order_id,
    r.pool_id,
    r.variant_id,
    v.sku,
    v.title,
    r.supplier_id,
    r.quantity,
    r.unit_cost_usd_cents,
    r.terms_days,
    r.ordered_at,
    r.expected_at,
    r.status,
    r.known_at,
    r.extracted_at,
    r.source_path,
    r.source_row
from ranked r
join {{ ref('stg_variant_mapping') }} v
  on v.variant_id = r.variant_id
where r.rn = 1
order by r.cut_t, r.purchase_order_id
