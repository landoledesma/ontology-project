{{ config(tags=['block3b']) }}

select
    '2026-11-01' as window_start,
    '2026-11-12' as window_end,
    'SHOP-US' as route_id,
    'P-02' as affected_product,
    count(*) filter (where fee_type = 'oversize_weight_surcharge') as oversize_miscalibrated_lines,
    coalesce(sum(overcharge_usd_cents) filter (where fee_type = 'oversize_weight_surcharge'), 0) as oversize_overcharge_usd_cents,
    coalesce(max(actual_weight_g) filter (where fee_type = 'oversize_weight_surcharge'), 0) as max_actual_weight_g,
    count(*) filter (where fee_type = 'cancelled_order_pick_fee') as cancelled_pick_fee_lines,
    coalesce(sum(overcharge_usd_cents) filter (where fee_type = 'cancelled_order_pick_fee'), 0) as cancelled_overcharge_usd_cents,
    count(*) as total_disputable_lines,
    coalesce(sum(overcharge_usd_cents), 0) as total_disputable_usd_cents
from {{ ref('gold_auditoria_3pl_lineas') }}
