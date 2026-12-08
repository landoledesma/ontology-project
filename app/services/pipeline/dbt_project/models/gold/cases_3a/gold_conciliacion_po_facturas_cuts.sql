{{ config(tags=['block3a']) }}

with cuts as (
    select '2026-11-23T14:00:00Z' as cut_t, cast('2026-11-23T14:00:00Z' as timestamptz) as cut_ts
    union all
    select '2026-11-23T18:30:00Z' as cut_t, cast('2026-11-23T18:30:00Z' as timestamptz) as cut_ts
),
bills_ranked as (
    select
        c.cut_t,
        b.bill_id,
        b.vendor_id,
        b.private_note as receipt_id,
        b.due_date,
        b.total_usd_cents,
        b.balance_usd_cents,
        b.known_at,
        b.extracted_at,
        b.source_path,
        b.source_row,
        row_number() over (
            partition by c.cut_t, b.bill_id
            order by cast(b.extracted_at as timestamptz) desc, cast(b.known_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/quickbooks_bills.parquet') b
      on cast(b.known_at as timestamptz) <= c.cut_ts
     and cast(b.extracted_at as timestamptz) <= c.cut_ts
),
payments_at_cut as (
    select
        c.cut_t,
        p.payment_id,
        p.linked_bill_id,
        p.total_usd_cents as paid_usd_cents,
        p.known_at as paid_at,
        p.source_path as payment_source_path,
        row_number() over (
            partition by c.cut_t, p.linked_bill_id
            order by cast(p.extracted_at as timestamptz) desc
        ) as rn
    from cuts c
    join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/quickbooks_bill_payments.parquet') p
      on cast(p.known_at as timestamptz) <= c.cut_ts
     and cast(p.extracted_at as timestamptz) <= c.cut_ts
)
select
    c.cut_t,
    r.purchase_order_id,
    r.receipt_id,
    r.pool_id,
    r.variant_id,
    r.quantity as receipt_quantity,
    r.effective_at as received_at,
    b.bill_id,
    b.vendor_id,
    b.due_date,
    b.total_usd_cents,
    b.balance_usd_cents,
    p.payment_id,
    p.paid_at,
    b.source_path as bill_source_path,
    p.payment_source_path
from cuts c
join read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_receipts.parquet') r
  on cast(r.known_at as timestamptz) <= c.cut_ts
 and cast(r.extracted_at as timestamptz) <= c.cut_ts
join bills_ranked b
  on b.cut_t = c.cut_t
 and b.rn = 1
 and b.receipt_id = r.receipt_id
left join payments_at_cut p
  on p.cut_t = c.cut_t
 and p.rn = 1
 and p.linked_bill_id = b.bill_id
order by c.cut_t, r.purchase_order_id, r.receipt_id, b.bill_id
