select
    promotion_id,
    name,
    channel,
    destination_country,
    variant_id,
    cast(start_at as timestamptz) as start_at,
    cast(end_at as timestamptz) as end_at,
    cast(discount_bps as bigint) as discount_bps,
    cast(effective_at as timestamptz) as effective_at,
    cast(known_at as timestamptz) as known_at,
    cast(extracted_at as timestamptz) as extracted_at,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_promotions.parquet')
