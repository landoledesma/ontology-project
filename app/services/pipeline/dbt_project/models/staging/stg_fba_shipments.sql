select
    amazon_order_id,
    route_id,
    pool_id,
    variant_id,
    sku,
    fnsku,
    asin,
    cast(quantity as bigint) as quantity,
    currency,
    cast(effective_at as timestamptz) as effective_at,
    cast(known_at as timestamptz) as known_at,
    cast(extracted_at as timestamptz) as extracted_at,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_fba_customer_shipments.parquet')
