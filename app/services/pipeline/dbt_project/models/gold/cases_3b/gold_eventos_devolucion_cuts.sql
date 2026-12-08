{{ config(tags=['block3b']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
ret_freight as (
    select
        c.cut_t,
        inv.invoice_line_id,
        inv.order_id,
        inv.amount_usd_cents as return_freight_usd_cents,
        inv.effective_at,
        inv.known_at,
        inv.extracted_at,
        inv.source_path,
        inv.source_row
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_shipping_invoices.parquet') inv
      on inv.fee_type = 'return_freight'
     and inv.source_path like '%delta-2026-11-23T183000Z%'
     and cast(inv.known_at as timestamptz) <= c.cut_ts
     and cast(inv.extracted_at as timestamptz) <= c.cut_ts
),
orders_latest as (
    select
        c.cut_t,
        o.order_id,
        o.route_id,
        o.status,
        o.financial_status,
        row_number() over (partition by c.cut_t, o.order_id order by cast(o.extracted_at as timestamptz) desc) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_orders.parquet') o
      on cast(o.extracted_at as timestamptz) <= c.cut_ts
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
    select
        cut_t,
        order_id,
        refund_id,
        variant_id,
        restock_type,
        restock,
        amount_minor,
        amount_usd_cents,
        currency
    from {{ ref('gold_reembolsos_shopify_cuts') }}
)
select
    rf.cut_t,
    rf.invoice_line_id,
    rf.order_id,
    ol.route_id,
    r.refund_id,
    r.variant_id,
    r.amount_minor as refund_amount_minor,
    r.currency as refund_currency,
    r.amount_usd_cents as refund_usd_cents,
    rf.return_freight_usd_cents,
    r.restock_type,
    case when r.restock then 1 else 0 end as restocked_units,
    coalesce(seg.segment, 'retail') as segment,
    t.ticket_id,
    t.ticket_category,
    t.ticket_subject,
    datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) as transit_days,
    case
        when t.ticket_category = 'damaged' and r.restock_type = 'NO_RESTOCK' then 'esperado'
        when t.ticket_category = 'late_delivery'
             and ol.route_id = 'SHOP-MX'
             and datediff('day', sh.shipped_at_ts, sh.delivered_at_ts) <= 8
             then 'revisar_excepcion'
        when coalesce(seg.segment, 'retail') = 'reseller' then 'revisar_excepcion'
        else 'esperado'
    end as policy_verdict,
    'CARRIER-2026-11-23-DELTA' as freight_invoice_ref,
    rf.known_at,
    rf.source_path,
    rf.source_row
from ret_freight rf
join orders_latest ol on ol.cut_t = rf.cut_t and ol.order_id = rf.order_id and ol.rn = 1
left join ref_at_cut r on r.cut_t = rf.cut_t and r.order_id = rf.order_id
left join ship_latest sh on sh.order_id = rf.order_id
left join seg_latest seg on seg.order_id = rf.order_id
left join tkt_at_cut t on t.cut_t = rf.cut_t and t.order_id = rf.order_id and t.rn = 1
order by rf.cut_t, rf.invoice_line_id
