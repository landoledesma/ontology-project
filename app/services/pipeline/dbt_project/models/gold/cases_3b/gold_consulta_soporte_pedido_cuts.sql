{{ config(tags=['block3b']) }}

-- Vista de solo lectura para rol Soporte: SIN COGS, SIN margen, SIN QuickBooks, SIN facturas de proveedor
with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
orders_latest as (
    select
        c.cut_t,
        o.order_id,
        o.order_name,
        o.route_id,
        o.status,
        o.financial_status,
        o.fulfillment_status,
        o.effective_at as ordered_at,
        row_number() over (partition by c.cut_t, o.order_id order by cast(o.extracted_at as timestamptz) desc) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet') o
      on cast(o.extracted_at as timestamptz) <= c.cut_ts
    where o.order_id in ('gid://shopify/Order/61000044156', 'gid://shopify/Order/61000042265')
),
ship_latest as (
    select
        order_id,
        min(cast(shipped_at as timestamptz)) as shipped_at_ts,
        max(case when delivered_at <> '' then cast(delivered_at as timestamptz) end) as delivered_at_ts
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_shipments.parquet')
    group by order_id
),
seg_latest as (
    select order_id, max(segment) as segment
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/crm_order_segments.parquet')
    group by order_id
),
tkt_at_cut as (
    select
        c.cut_t,
        t.order_id,
        t.ticket_id,
        t.category as ticket_category,
        t.subject as ticket_subject,
        row_number() over (partition by c.cut_t, t.order_id order by cast(t.known_at as timestamptz) desc) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/support_tickets.parquet') t
      on cast(t.known_at as timestamptz) <= c.cut_ts
     and cast(t.extracted_at as timestamptz) <= c.cut_ts
),
ref_at_cut as (
    select cut_t, order_id, refund_id, variant_id, restock_type
    from {{ ref('gold_reembolsos_shopify_cuts') }}
)
select
    ol.cut_t,
    ol.order_id,
    ol.order_name,
    ol.route_id,
    ol.status as order_status,
    ol.financial_status,
    ol.fulfillment_status,
    ol.ordered_at,
    strftime(timezone('UTC', sh.shipped_at_ts), '%Y-%m-%dT%H:%M:%SZ') as shipped_at,
    strftime(timezone('UTC', sh.delivered_at_ts), '%Y-%m-%dT%H:%M:%SZ') as delivered_at,
    datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) as transit_days,
    case when ol.route_id = 'SHOP-MX' then '4-8 dias estandar (hasta 10 dias en pico avisado)' else '2-6 dias' end as sla_window,
    case
        when ol.route_id = 'SHOP-MX' and datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) <= 8 then true
        when ol.route_id = 'SHOP-US' and datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) <= 6 then true
        else false
    end as within_standard_sla,
    coalesce(seg.segment, 'retail') as customer_segment,
    r.refund_id,
    r.variant_id,
    r.restock_type,
    t.ticket_id,
    t.ticket_category,
    t.ticket_subject,
    case
        when t.ticket_category = 'damaged' then 'Absorcion de flete por dano conforme a return_and_refund_policy.md (NO_RESTOCK).'
        when t.ticket_category = 'late_delivery' and datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) <= 8
            then 'Entrega en 5 dias dentro de SLA estandar SHOP-MX (4-8 dias) y cuenta reseller: requiere verificacion de excepcion aprobada.'
        else 'Revisar ventana de 30 dias desde entrega segun return_and_refund_policy.md.'
    end as policy_guidance
from orders_latest ol
left join ship_latest sh on sh.order_id = ol.order_id
left join seg_latest seg on seg.order_id = ol.order_id
left join tkt_at_cut t on t.cut_t = ol.cut_t and t.order_id = ol.order_id and t.rn = 1
left join ref_at_cut r on r.cut_t = ol.cut_t and r.order_id = ol.order_id
where ol.rn = 1
order by ol.cut_t, ol.order_id
