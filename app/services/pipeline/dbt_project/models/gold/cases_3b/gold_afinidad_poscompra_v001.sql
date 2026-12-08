{{ config(tags=['block3b']) }}

with paid_orders as (
    select
        order_id,
        row_number() over (partition by order_id order by cast(extracted_at as timestamptz) desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet')
    where status = 'paid'
),
order_variants as (
    select distinct
        l.order_id,
        l.variant_id,
        v.product_id,
        v.title
    from (
        select
            order_id,
            line_item_id,
            variant_id,
            row_number() over (partition by order_id, line_item_id order by cast(extracted_at as timestamptz) desc) as rn
        from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_order_lines.parquet')
    ) l
    join paid_orders o on o.order_id = l.order_id and o.rn = 1
    join {{ ref('stg_variant_mapping') }} v on v.variant_id = l.variant_id
    where l.rn = 1
),
v001_orders as (
    select distinct order_id from order_variants where variant_id = 'V-001'
)
select
    ov.variant_id,
    ov.product_id,
    ov.title,
    count(distinct ov.order_id) as shared_shopify_orders
from order_variants ov
join v001_orders v1 on v1.order_id = ov.order_id
where ov.product_id <> 'P-01'
group by ov.variant_id, ov.product_id, ov.title
order by shared_shopify_orders desc, ov.variant_id asc
