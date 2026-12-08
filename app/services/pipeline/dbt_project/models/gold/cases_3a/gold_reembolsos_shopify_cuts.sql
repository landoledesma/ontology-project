{{ config(tags=['block3a']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
raw_refunds as (
    select
        refund_id,
        order_id,
        line_item_id,
        variant_id,
        route_id,
        market,
        quantity,
        restock_type,
        restock,
        currency,
        amount_minor,
        amount_usd_cents,
        restock_cogs_usd_cents,
        cast(effective_at as timestamptz) as effective_at_ts,
        cast(known_at as timestamptz) as known_at_ts,
        cast(extracted_at as timestamptz) as extracted_at_ts,
        effective_at,
        known_at,
        extracted_at,
        source_path,
        source_row
    from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/shopify_refunds.parquet')
),
dedup as (
    select
        c.cut_t,
        r.refund_id,
        r.order_id,
        r.line_item_id,
        r.variant_id,
        r.route_id,
        r.market,
        r.quantity,
        r.restock_type,
        r.restock,
        r.currency,
        r.amount_minor,
        r.amount_usd_cents,
        r.restock_cogs_usd_cents,
        r.effective_at,
        r.known_at,
        r.extracted_at,
        r.source_path,
        r.source_row,
        row_number() over (
            partition by c.cut_t, r.refund_id, r.line_item_id
            order by r.extracted_at_ts asc, r.source_row asc
        ) as rn
    from cuts c
    join raw_refunds r
      on r.known_at_ts <= c.cut_ts
     and r.extracted_at_ts <= c.cut_ts
)
select
    cut_t,
    refund_id,
    order_id,
    line_item_id,
    variant_id,
    route_id,
    market,
    quantity,
    restock_type,
    restock,
    currency,
    amount_minor,
    amount_usd_cents,
    restock_cogs_usd_cents,
    effective_at,
    known_at,
    extracted_at,
    source_path,
    source_row
from dedup
where rn = 1
order by cut_t, refund_id, line_item_id
