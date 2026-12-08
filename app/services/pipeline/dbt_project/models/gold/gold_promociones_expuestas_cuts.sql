with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
)
select
    c.cut_t,
    p.promotion_id,
    p.name,
    p.channel,
    p.destination_country,
    p.variant_id,
    v.sku,
    v.title,
    strftime(timezone('UTC', p.start_at), '%Y-%m-%dT%H:%M:%SZ') as start_at,
    strftime(timezone('UTC', p.end_at), '%Y-%m-%dT%H:%M:%SZ') as end_at,
    p.discount_bps,
    strftime(timezone('UTC', p.known_at), '%Y-%m-%dT%H:%M:%SZ') as known_at,
    p.source_path,
    p.source_row
from cuts c
join {{ ref('stg_promotions') }} p
  on p.known_at <= c.cut_ts
 and p.extracted_at <= c.cut_ts
join {{ ref('stg_variant_mapping') }} v
  on v.variant_id = p.variant_id
order by c.cut_t, p.promotion_id, p.variant_id
