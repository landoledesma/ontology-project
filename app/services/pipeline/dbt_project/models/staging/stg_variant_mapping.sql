select
    variant_id,
    product_id,
    sku,
    title,
    shopify_variant_id,
    shopify_inventory_item_id,
    amazon_seller_sku,
    asin,
    fnsku,
    amazon_mx_eligible,
    cost_usd_cents,
    weight_g,
    valid_from,
    cast(extracted_at as timestamptz) as extracted_at,
    source_path,
    source_row
from read_parquet('{{ env_var("ECOM_ONTOLOGY_SILVER_DIR") }}/catalog_variant_mapping.parquet')
