{{ config(tags=['block3b']) }}

with orders_latest as (
    select
        order_id,
        route_id,
        status,
        row_number() over (partition by order_id order by cast(extracted_at as timestamptz) desc, source_row desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet')
),
lines_dedup as (
    select
        order_id,
        line_item_id,
        variant_id,
        quantity,
        row_number() over (partition by order_id, line_item_id order by cast(extracted_at as timestamptz) desc) as rn
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_order_lines.parquet')
),
order_weights as (
    select
        l.order_id,
        sum(l.quantity * v.weight_g) as actual_weight_g,
        min(v.product_id) as primary_product_id,
        bool_or(v.product_id = 'P-02') as contains_p02
    from lines_dedup l
    join {{ ref('stg_variant_mapping') }} v on v.variant_id = l.variant_id
    where l.rn = 1
    group by l.order_id
),
rate_limits as (
    select
        max(case when route_id = 'SHOP-US' and tier = 'standard_parcel' then max_weight_g end) as shop_us_standard_max_g
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_3pl_rate_card.parquet')
)
select
    inv.invoice_line_id,
    inv.order_id,
    inv.shipment_id,
    coalesce(nullif(inv.route_id, ''), o.route_id) as route_id,
    inv.fee_type,
    o.status as order_status,
    coalesce(w.actual_weight_g, 0) as actual_weight_g,
    w.contains_p02,
    inv.amount_usd_cents as billed_usd_cents,
    0 as contractual_usd_cents,
    inv.amount_usd_cents as overcharge_usd_cents,
    case
        when inv.fee_type = 'oversize_weight_surcharge' and coalesce(w.actual_weight_g, 0) <= rl.shop_us_standard_max_g
            then 'oversize_below_300g_threshold'
        when inv.fee_type = 'cancelled_order_pick_fee' and o.status = 'cancelled'
            then 'cancelled_order_billed_pick_fee'
        else null
    end as dispute_reason,
    'detectada' as dispute_status,
    inv.effective_at,
    inv.known_at,
    inv.source_path,
    inv.source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_shipping_invoices.parquet') inv
join orders_latest o on o.order_id = inv.order_id and o.rn = 1
left join order_weights w on w.order_id = inv.order_id
cross join rate_limits rl
where (
    (inv.fee_type = 'oversize_weight_surcharge' and coalesce(w.actual_weight_g, 0) <= rl.shop_us_standard_max_g)
    or (inv.fee_type = 'cancelled_order_pick_fee' and o.status = 'cancelled')
)
order by inv.invoice_line_id
