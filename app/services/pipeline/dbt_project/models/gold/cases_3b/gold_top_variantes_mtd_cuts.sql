{{ config(tags=['block3b']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t
    union all
    select '2026-11-23T18:30:00Z' as cut_t
),
sh_orders as (
    select
        c.cut_t,
        o.order_id,
        o.status,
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
sh_lines_dedup as (
    select
        c.cut_t,
        l.order_id,
        l.line_item_id,
        l.variant_id,
        l.quantity,
        l.discounted_usd_cents,
        row_number() over (
            partition by c.cut_t, l.line_item_id
            order by cast(l.extracted_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_order_lines.parquet') l
      on cast(l.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
),
sh_var as (
    select
        l.cut_t,
        l.variant_id,
        sum(l.quantity) as shopify_units,
        sum(l.discounted_usd_cents) as shopify_rev_usd_cents
    from sh_lines_dedup l
    join sh_orders o on o.cut_t = l.cut_t and o.order_id = l.order_id and o.rn = 1
    where l.rn = 1 and o.status = 'paid'
    group by 1, 2
),
amz_orders as (
    select
        c.cut_t,
        o.order_id,
        o.status,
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
amz_lines_dedup as (
    select
        c.cut_t,
        l.order_id,
        l.order_item_id,
        l.variant_id,
        l.quantity,
        row_number() over (
            partition by c.cut_t, l.order_item_id
            order by cast(l.extracted_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_order_lines.parquet') l
      on cast(l.extracted_at as timestamptz) <= cast(c.cut_t as timestamptz)
),
amz_var as (
    select
        l.cut_t,
        l.variant_id,
        sum(l.quantity) as amazon_units
    from amz_lines_dedup l
    join amz_orders o on o.cut_t = l.cut_t and o.order_id = l.order_id and o.rn = 1
    where l.rn = 1 and o.status = 'paid'
    group by 1, 2
),
cov as (
    select
        cut_t,
        variant_id,
        max(case when pool_id = 'FBA-US' then available end) as available_fba_us,
        max(case when pool_id = '3PL-US' then available end) as available_3pl_us,
        max(case when pool_id = 'FBA-US' then coverage_days end) as coverage_days_fba_us
    from {{ ref('gold_cobertura_dias_cuts') }}
    group by 1, 2
)
select
    c.cut_t,
    v.variant_id,
    v.sku,
    v.title,
    coalesce(s.shopify_units, 0) as shopify_units,
    coalesce(a.amazon_units, 0) as amazon_units,
    coalesce(s.shopify_units, 0) + coalesce(a.amazon_units, 0) as total_units,
    coalesce(s.shopify_rev_usd_cents, 0) as shopify_rev_usd_cents,
    coalesce(cv.available_fba_us, 0) as available_fba_us,
    coalesce(cv.available_3pl_us, 0) as available_3pl_us,
    cv.coverage_days_fba_us
from cuts c
cross join {{ ref('stg_variant_mapping') }} v
left join sh_var s on s.cut_t = c.cut_t and s.variant_id = v.variant_id
left join amz_var a on a.cut_t = c.cut_t and a.variant_id = v.variant_id
left join cov cv on cv.cut_t = c.cut_t and cv.variant_id = v.variant_id
order by c.cut_t, total_units desc, v.variant_id asc
