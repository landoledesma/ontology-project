{{ config(tags=['block3a']) }}

with sh_orders_latest as (
    select
        order_id,
        route_id,
        status,
        subtotal_presentment_minor,
        effective_at,
        row_number() over (
            partition by order_id
            order by cast(extracted_at as timestamptz) desc, source_row desc
        ) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet')
),
amz_orders_latest as (
    select
        order_id,
        route_id,
        status,
        merchandise_minor,
        effective_at,
        row_number() over (
            partition by order_id
            order by cast(extracted_at as timestamptz) desc, source_row desc
        ) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_orders.parquet')
),
shop_mx as (
    select
        'SHOP-MX' as route_id,
        count(*) as paid_orders,
        sum(subtotal_presentment_minor) as net_merchandise_before_refunds_minor
    from sh_orders_latest
    where rn = 1
      and route_id = 'SHOP-MX'
      and status = 'paid'
      and substr(effective_at, 1, 10) between '2026-11-13' and '2026-11-17'
),
amz_mx as (
    select
        'AMZ-MX-REMOTE' as route_id,
        count(*) as paid_orders,
        sum(merchandise_minor) as net_merchandise_before_refunds_minor
    from amz_orders_latest
    where rn = 1
      and route_id = 'AMZ-MX-REMOTE'
      and status = 'paid'
      and substr(effective_at, 1, 10) between '2026-11-13' and '2026-11-17'
)
select * from shop_mx
union all
select * from amz_mx
