{{ config(tags=['block3b']) }}

with agg as (
    select
        case when product_id = 'P-01' then 'P-01' else 'peers' end as product_group,
        device,
        sum(pdp_views) as pdp_views,
        sum(add_to_cart) as add_to_cart,
        sum(begin_checkout) as begin_checkout,
        sum(purchases) as purchases
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/analytics_store_funnel_daily.parquet')
    where route_id = 'SHOP-US'
      and date between '2026-10-25' and '2026-11-23'
    group by 1, 2
)
select
    product_group || '_' || device as group_device,
    product_group,
    device,
    pdp_views,
    add_to_cart,
    begin_checkout,
    purchases,
    round(cast(add_to_cart as double) / nullif(pdp_views, 0) * 100.0, 2) as pdp_to_atc_pct,
    round(cast(begin_checkout as double) / nullif(add_to_cart, 0) * 100.0, 2) as atc_to_checkout_pct,
    round(cast(purchases as double) / nullif(begin_checkout, 0) * 100.0, 2) as checkout_to_purchase_pct,
    round(cast(purchases as double) / nullif(pdp_views, 0) * 100.0, 2) as session_to_purchase_pct
from agg
order by group_device
