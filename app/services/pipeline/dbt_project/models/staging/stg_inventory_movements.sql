select
    movement_id,
    cast(effective_at as timestamptz) as effective_at,
    cast(known_at as timestamptz) as known_at,
    cast(extracted_at as timestamptz) as extracted_at,
    pool_id,
    variant_id,
    movement_type,
    cast(on_hand_delta as bigint) as on_hand_delta,
    cast(committed_delta as bigint) as committed_delta,
    reference_id,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/fulfillment_inventory_movements.parquet')
