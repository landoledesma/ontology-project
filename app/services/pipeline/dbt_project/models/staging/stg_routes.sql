select
    route_id,
    channel,
    marketplace_id,
    destination_country,
    origin_country,
    pool_id,
    service,
    customer_import_payer,
    cast(extracted_at as timestamptz) as extracted_at,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/operations_routes.parquet')
