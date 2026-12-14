from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GLOSSARY_DIR = Path(__file__).resolve().parents[1] / "glossary"
SEMANTIC_CATALOG_PATH = GLOSSARY_DIR / "semantic_catalog.json"
LEGACY_GLOSSARY_PATH = GLOSSARY_DIR / "evontology_v1.json"


def load_semantic_catalog(path: Path = SEMANTIC_CATALOG_PATH) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(LEGACY_GLOSSARY_PATH.read_text(encoding="utf-8"))


def load_glossary(path: Path = SEMANTIC_CATALOG_PATH) -> dict[str, Any]:
    return load_semantic_catalog(path)


def get_role_catalog(role: str, domain_filter: str | None = None, path: Path = SEMANTIC_CATALOG_PATH) -> dict[str, Any]:
    """Return role-filtered business glossary, Gold table schemas, and Apache AGE graph schema."""
    data = load_semantic_catalog(path)
    filt = (domain_filter or "").strip().lower()

    terms: dict[str, Any] = {}
    for key, entry in data.get("terms", {}).items():
        if role not in entry.get("allowed_roles", []):
            continue
        if filt and filt not in key.lower() and filt not in json.dumps(entry, ensure_ascii=False).lower():
            continue
        terms[key] = entry

    gold_tables: dict[str, Any] = {}
    for tname, tmeta in data.get("gold_tables", {}).items():
        if role not in tmeta.get("allowed_roles", []):
            continue
        if filt and filt not in tname.lower() and filt not in json.dumps(tmeta, ensure_ascii=False).lower():
            continue
        gold_tables[tname] = {
            "description": tmeta.get("description", ""),
            "grain": tmeta.get("grain", ""),
            "has_cut_t": bool(tmeta.get("has_cut_t", False)),
            "unit_currency": tmeta.get("unit_currency", ""),
            "key_columns": tmeta.get("key_columns", []),
            "columns": tmeta.get("columns", {}),
        }

    schema = data.get("graph_schema", {})
    allowed_labels = {
        n["label"]
        for n in schema.get("node_labels", [])
        if role in n.get("allowed_roles", [])
    }
    node_labels = [
        {
            "label": n["label"],
            "group": n.get("group", ""),
            "description": n.get("description", ""),
        }
        for n in schema.get("node_labels", [])
        if n["label"] in allowed_labels
    ]
    edge_types = [
        {
            "edge_type": e["edge_type"],
            "predicate": e.get("predicate", e["edge_type"]),
            "from": e.get("from", ""),
            "to": e.get("to", ""),
            "description": e.get("description", ""),
        }
        for e in schema.get("edge_types", [])
        if e.get("from") in allowed_labels or e.get("to") in allowed_labels or e["edge_type"] == "WAS_DERIVED_FROM"
    ]

    return {
        "version": data.get("version", "4.0.0"),
        "domain": data.get("domain", "Taller Brumaveta"),
        "role": role,
        "graph_backend": data.get("graph_backend", "postgresql_apache_age"),
        "terms": terms,
        "gold_tables": gold_tables,
        "graph_schema": {
            "node_labels": node_labels,
            "edge_types": edge_types,
        },
    }


def glossary_prompt_block(role: str, path: Path = SEMANTIC_CATALOG_PATH) -> str:
    """Compact role-filtered semantic summary for ontologia system prompt."""
    cat = get_role_catalog(role, path=path)
    lines = [f"Catalogo Semantico EvoOntology v{cat['version']} (rol={role}, motor grafo=PostgreSQL+Apache AGE):"]
    lines.append("Reglas de negocio clave:")
    for key, entry in cat["terms"].items():
        tbl = entry.get("sql_table") or entry.get("sql_view") or ""
        lines.append(f"- {key} ({entry['label']}): {entry['definition']} [Tabla: {tbl}]")
    lines.append("Tablas Gold autorizadas (ya pre-filtradas por corte T en query_gold_sql):")
    for tname, tmeta in cat["gold_tables"].items():
        cols = ", ".join(tmeta.get("key_columns") or list(tmeta.get("columns", {}).keys())[:8])
        lines.append(f"- {tname} ({tmeta['unit_currency']}): {tmeta['description']} | Columnas clave: {cols}")
    labels = ", ".join(n["label"] for n in cat["graph_schema"]["node_labels"])
    lines.append(f"Etiquetas del grafo AGE autorizadas: {labels}")
    return "\n".join(lines)


def gold_metadata_prompt_block(role: str, path: Path = SEMANTIC_CATALOG_PATH) -> str:
    """Schema/column metadata block ONLY (like Unity Catalog table comments) for fair text_to_sql_gold baseline.

    Intentionally excludes business glossary rules, Apache AGE graph schema, and PROV-O evidence pointers.
    """
    cat = get_role_catalog(role, path=path)
    lines = [
        f"Metadatos de tablas Gold autorizadas en DuckDB (rol={role}; estilo Unity Catalog):",
        "Nota: Las tablas *_cuts contienen multiples cortes en la columna cut_t; debes filtrar manualmente si corresponde.",
    ]
    for tname, tmeta in cat["gold_tables"].items():
        col_desc = "; ".join(f"{k} ({v})" for k, v in tmeta.get("columns", {}).items())
        lines.append(f"- {tname} [grano: {tmeta['grain']} | unidad: {tmeta['unit_currency']}]: {tmeta['description']}")
        lines.append(f"  Columnas: {col_desc}")
    return "\n".join(lines)
