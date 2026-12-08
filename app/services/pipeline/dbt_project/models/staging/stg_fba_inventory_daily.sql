select
    variant_id,
    pool_id,
    sku,
    fnsku,
    asin,
    snapshot_date,
    cast(effective_at as timestamptz) as effective_at,
    cast(known_at as timestamptz) as known_at,
    cast(extracted_at as timestamptz) as extracted_at,
    cast(available as bigint) as available,
    cast(reserved as bigint) as reserved,
    cast(on_hand as bigint) as on_hand,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/amazon_fba_inventory_daily.parquet')
