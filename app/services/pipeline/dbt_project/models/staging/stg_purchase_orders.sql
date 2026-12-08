select
    purchase_order_id,
    pool_id,
    variant_id,
    supplier_id,
    cast(ordered_at as timestamptz) as ordered_at,
    cast(quantity as bigint) as quantity,
    cast(unit_cost_usd_cents as bigint) as unit_cost_usd_cents,
    cast(terms_days as bigint) as terms_days,
    cast(expected_at as timestamptz) as expected_at,
    status,
    cast(effective_at as timestamptz) as effective_at,
    cast(known_at as timestamptz) as known_at,
    cast(extracted_at as timestamptz) as extracted_at,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_purchase_orders.parquet')
