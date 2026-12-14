from __future__ import annotations

from typing import Any, Literal

from ecommerce_ontology_core.db import get_latest_published_cut
from ecommerce_ontology_core.graph_store import PostgresAgeGraphStore, age_graph_name_for_tenant
from ecommerce_ontology_core.models import (
    DEFAULT_STORE_ID,
    GRAPH_URI_PREFIX,
    ONTOLOGY_URI_PREFIX,
    Role,
    normalize_cut,
    tenant_graph_uri,
)
from ecommerce_ontology_core.settings import Settings
from ecommerce_ontology_core.storage import StoragePort
from ecommerce_ontology_worker.glossary import load_semantic_catalog

# Visual palette by semantic class (Neo4j Bloom-inspired dark theme)
TYPE_STYLE: dict[str, dict[str, str]] = {
    "Producto": {"color": "#38bdf8", "group": "Catalogo"},
    "Variante": {"color": "#0ea5e9", "group": "Catalogo"},
    "Publicacion": {"color": "#60a5fa", "group": "Catalogo"},
    "Ruta": {"color": "#818cf8", "group": "Operaciones"},
    "GrupoStock": {"color": "#6366f1", "group": "Inventario"},
    "ObservacionStock": {"color": "#2dd4bf", "group": "Inventario"},
    "Promocion": {"color": "#f472b6", "group": "Comercial"},
    "OrdenCompra": {"color": "#fb923c", "group": "Compras"},
    "RevisionETA": {"color": "#f59e0b", "group": "Compras"},
    "Recepcion": {"color": "#facc15", "group": "Compras"},
    "Pedido": {"color": "#a78bfa", "group": "Ventas"},
    "Reembolso": {"color": "#fb7185", "group": "Finanzas"},
    "RecargoRuta": {"color": "#ef4444", "group": "Finanzas"},
    "FacturaProveedor": {"color": "#f97316", "group": "Finanzas"},
    "PagoFactura": {"color": "#22c55e", "group": "Finanzas"},
    "CuentaContable": {"color": "#10b981", "group": "Finanzas"},
    "EstimacionLiquidacion": {"color": "#34d399", "group": "Finanzas"},
    "CargoFleteRetorno": {"color": "#e879f9", "group": "Logistica"},
    "Tarifario3PL": {"color": "#c084fc", "group": "Logistica"},
    "DisputaCargo3PL": {"color": "#f43f5e", "group": "Logistica"},
    "PoliticaOperativa": {"color": "#94a3b8", "group": "Gobierno"},
    "PoliticaComercial": {"color": "#cbd5e1", "group": "Gobierno"},
    "HipotesisExperimento": {"color": "#ec4899", "group": "CRO"},
    "Evidencia": {"color": "#4ade80", "group": "PROV-O"},
    "CorreoOperativo": {"color": "#a3e635", "group": "PROV-O"},
    "TicketSoporte": {"color": "#22d3ee", "group": "Soporte"},
}

ROLE_ALLOWED_TYPES: dict[Role, set[str] | None] = {
    "Finanzas": None,
    "Compras": {
        "Producto",
        "Variante",
        "Publicacion",
        "Ruta",
        "GrupoStock",
        "ObservacionStock",
        "Promocion",
        "OrdenCompra",
        "RevisionETA",
        "Recepcion",
        "PoliticaOperativa",
        "PoliticaComercial",
        "Evidencia",
        "CorreoOperativo",
    },
    "Marketing": {
        "Producto",
        "Variante",
        "Publicacion",
        "Ruta",
        "Promocion",
        "HipotesisExperimento",
        "PoliticaOperativa",
        "Evidencia",
    },
    "Soporte": {
        "Ruta",
        "Pedido",
        "TicketSoporte",
        "PoliticaOperativa",
        "Evidencia",
    },
}


def _human_label(node_id: str, node_type: str, props: dict[str, Any], *, closed: bool = False) -> str:
    base = ""
    for key in ("titulo", "codigoSKU", "folioRecepcion", "rutaFuente", "label"):
        val = props.get(key)
        if val:
            s = str(val)
            if "/" in s:
                s = s.rsplit("/", 1)[-1]
            if key == "titulo" and node_id.startswith("V-"):
                base = f"{node_id}\n{s[:22]}"
            else:
                base = s[:28]
            break
    if not base:
        short = node_id
        for prefix in ("ev-", "obs-", "rev-", "surch-", "est-", "disp-", "hyp-", "pol-", "pub-", "ruta-", "pool-"):
            if short.startswith(prefix) and len(short) > len(prefix) + 2:
                short = short[len(prefix) :]
                break
        if len(short) > 26:
            short = short[:24] + "…"
        base = short
    if closed:
        return f"⊘ {base} (cerrada)"
    return base


def build_schema_graph() -> dict[str, Any]:
    """Build conceptual ontology schema graph directly from semantic_catalog.json (zero RDFLib runtime)."""
    catalog = load_semantic_catalog()
    schema = catalog.get("graph_schema", {})

    classes: dict[str, dict[str, Any]] = {}
    for cls in schema.get("node_labels", []):
        cid = cls["label"]
        st = TYPE_STYLE.get(cid, {"color": cls.get("color", "#64748b"), "group": cls.get("group", "Otros")})
        classes[cid] = {
            "id": cid,
            "uri": f"{ONTOLOGY_URI_PREFIX}{cid}",
            "label": cid,
            "type": cid,
            "group": st["group"],
            "color": st["color"],
            "is_delta_new": False,
            "scd2_status": "schema",
            "properties": {
                "descripcion": cls.get("description", cid),
                "allowed_roles": ", ".join(cls.get("allowed_roles", [])),
            },
        }

    edges: list[dict[str, Any]] = []
    for idx, rel in enumerate(schema.get("edge_types", []), start=1):
        src = rel.get("from", "")
        dst = rel.get("to", "")
        if src in classes and dst in classes:
            edges.append(
                {
                    "id": f"e-schema-{idx}",
                    "from": src,
                    "to": dst,
                    "label": rel.get("predicate") or rel["edge_type"],
                    "predicate": rel["edge_type"],
                    "is_delta_new": False,
                    "scd2_status": "schema",
                    "dashes": rel["edge_type"] == "WAS_DERIVED_FROM",
                }
            )

    nodes = list(classes.values())
    type_counts = {n["group"]: sum(1 for x in nodes if x["group"] == n["group"]) for n in nodes}

    return {
        "view": "schema",
        "backend": "postgresql_apache_age",
        "graph_name": age_graph_name_for_tenant(DEFAULT_STORE_ID),
        "as_of": None,
        "cut_t": None,
        "mode_temporal": "schema",
        "role": "all",
        "scope": "schema",
        "nodes": nodes,
        "edges": edges,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "total_triples": len(nodes) + len(edges),
            "delta_new_nodes": 0,
            "delta_closed_nodes": 0,
            "type_counts": type_counts,
        },
        "legend": [
            {"type": k, "color": v["color"], "group": v["group"]}
            for k, v in TYPE_STYLE.items()
            if k in classes
        ],
    }


def build_instances_graph(
    cfg: Settings,
    store: StoragePort,
    *,
    cut_t: str | None = None,
    as_of: str | None = None,
    role: Role,
    scope: Literal["focus", "full", "delta"] = "focus",
    store_id: str = DEFAULT_STORE_ID,
) -> dict[str, Any]:
    """Build Neo4j-style interactive graph from the single tenant Apache AGE graph (SCD Type 2).

    - Defaults to the current operational state (is_current = true) when cut_t/as_of is None.
    - When as_of/cut_t is specified, renders the exact point-in-time slice on the SAME single graph.
    - In scope='delta', highlights both newly opened versions and versions closed by the latest SCD2 batch.
    """
    _ = store
    raw_ts = as_of if as_of is not None else cut_t
    is_current_mode = raw_ts is None or not str(raw_ts).strip() or str(raw_ts).strip().lower() in ("latest", "current", "now", "hoy")
    latest_batch = get_latest_published_cut(cfg, store_id)
    effective_as_of = None if is_current_mode else normalize_cut(str(raw_ts))
    display_cut = latest_batch if effective_as_of is None else effective_as_of

    graph_store = PostgresAgeGraphStore(cfg)
    gname = age_graph_name_for_tenant(store_id)

    include_closed = latest_batch if (scope == "delta" and display_cut == latest_batch) else None
    raw_nodes, raw_edges = graph_store.get_subgraph(
        as_of=effective_as_of,
        store_id=store_id,
        role=None,
        include_closed_at=include_closed,
    )

    # Key nodes by version_id when closed versions are included so both old and new versions of a node_id can be rendered!
    use_vid_keys = include_closed is not None
    nodes_map: dict[str, dict[str, Any]] = {}
    for nd in raw_nodes:
        is_closed = bool(nd.get("scd2_closed_at_batch", False))
        # Use clean node_id for active nodes, and version_id suffix only for closed historical versions in delta mode
        vis_id = nd["version_id"] if (use_vid_keys and is_closed) else nd["node_id"]
        props = dict(nd.get("properties") or {})
        props["valid_from"] = nd.get("valid_from")
        if nd.get("valid_to"):
            props["valid_to"] = nd.get("valid_to")
        props["is_current"] = nd.get("is_current", True)
        if nd.get("known_at"):
            props["known_at"] = nd.get("known_at")

        is_opened_latest = (not is_closed) and (display_cut == latest_batch) and (str(nd.get("valid_from") or "") == latest_batch)
        scd2_status = "closed" if is_closed else ("opened" if is_opened_latest else "stable")

        nodes_map[vis_id] = {
            "id": vis_id,
            "node_id": nd["node_id"],
            "version_id": nd["version_id"],
            "uri": f"{GRAPH_URI_PREFIX}{nd['node_id']}",
            "primary_type": nd["label"],
            "allowed_roles": list(nd.get("allowed_roles") or []),
            "properties": props,
            "is_delta_new": is_opened_latest,
            "is_scd2_closed": is_closed,
            "scd2_status": scd2_status,
        }

    vid_to_vis_id = {nd["version_id"]: vid for vid, nd in nodes_map.items()}
    delta_new_ids = {vid for vid, nd in nodes_map.items() if nd["is_delta_new"]}
    delta_closed_ids = {vid for vid, nd in nodes_map.items() if nd["is_scd2_closed"]}

    # Remap edges to visual IDs
    mapped_edges: list[dict[str, Any]] = []
    for e in raw_edges:
        a = vid_to_vis_id.get(e.get("src_version_id", ""), e["src_id"])
        b = vid_to_vis_id.get(e.get("dst_version_id", ""), e["dst_id"])
        if a in nodes_map and b in nodes_map:
            mapped_edges.append({**e, "vis_from": a, "vis_to": b})

    # RBAC filtering by role
    allowed_types = ROLE_ALLOWED_TYPES[role]
    if allowed_types is not None:
        keep_ids = {
            vid
            for vid, nd in nodes_map.items()
            if nd["primary_type"] in allowed_types and role in nd["allowed_roles"]
        }
        non_ev_allowed = {
            vid for vid in keep_ids if nodes_map[vid]["primary_type"] not in ("Evidencia", "CorreoOperativo")
        }
        linked_ev: set[str] = set()
        for e in mapped_edges:
            a, b = e["vis_from"], e["vis_to"]
            if a in non_ev_allowed and b in keep_ids:
                linked_ev.add(b)
            if b in non_ev_allowed and a in keep_ids:
                linked_ev.add(a)
        keep_ids = non_ev_allowed | linked_ev
    else:
        keep_ids = set(nodes_map.keys())

    # Scope filtering
    if scope == "delta" and display_cut == latest_batch:
        delta_set = (delta_new_ids | delta_closed_ids) & keep_ids
        one_hop: set[str] = set(delta_set)
        for e in mapped_edges:
            a, b = e["vis_from"], e["vis_to"]
            if a in delta_set and b in keep_ids:
                one_hop.add(b)
            if b in delta_set and a in keep_ids:
                one_hop.add(a)
        keep_ids = one_hop
    elif scope == "focus":
        always_keep_types = {
            "Ruta",
            "GrupoStock",
            "ObservacionStock",
            "Promocion",
            "Publicacion",
            "Pedido",
            "Reembolso",
            "RecargoRuta",
            "FacturaProveedor",
            "PagoFactura",
            "CuentaContable",
            "EstimacionLiquidacion",
            "Recepcion",
            "CargoFleteRetorno",
            "Tarifario3PL",
            "DisputaCargo3PL",
            "PoliticaOperativa",
            "PoliticaComercial",
            "HipotesisExperimento",
            "CorreoOperativo",
            "TicketSoporte",
        }
        core_ids = {
            vid
            for vid in keep_ids
            if nodes_map[vid]["primary_type"] in always_keep_types
            or nodes_map[vid]["node_id"] in ("var-V-001", "var-V-005", "var-V-076", "prod-P-01", "prod-P-02", "PO-DEMO-20261116", "PO-00663")
            or vid in delta_new_ids
        }
        expanded = set(core_ids)
        for e in mapped_edges:
            a, b = e["vis_from"], e["vis_to"]
            if a in core_ids and b in keep_ids:
                if nodes_map[b]["primary_type"] != "OrdenCompra" or nodes_map[b]["node_id"] in ("PO-DEMO-20261116", "PO-00663"):
                    expanded.add(b)
            if b in core_ids and a in keep_ids:
                if nodes_map[a]["primary_type"] != "OrdenCompra" or nodes_map[a]["node_id"] in ("PO-DEMO-20261116", "PO-00663"):
                    expanded.add(a)
        rev_ids = {vid for vid in expanded if nodes_map[vid]["primary_type"] == "RevisionETA"}
        for e in mapped_edges:
            a, b = e["vis_from"], e["vis_to"]
            if a in rev_ids and b in keep_ids:
                expanded.add(b)
        keep_ids = expanded

    # Build final vis-network payload
    out_nodes: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}
    for vid in sorted(keep_ids):
        nd = nodes_map[vid]
        ptype = nd["primary_type"]
        st = TYPE_STYLE.get(ptype, {"color": "#64748b", "group": "Otros"})
        type_counts[ptype] = type_counts.get(ptype, 0) + 1
        out_nodes.append(
            {
                "id": vid,
                "node_id": nd["node_id"],
                "uri": nd["uri"],
                "label": _human_label(nd["node_id"], ptype, nd["properties"], closed=nd["is_scd2_closed"]),
                "type": ptype,
                "group": st["group"],
                "color": "#64748b" if nd["is_scd2_closed"] else st["color"],
                "is_delta_new": nd["is_delta_new"],
                "is_scd2_closed": nd["is_scd2_closed"],
                "scd2_status": nd["scd2_status"],
                "evidence_id": nd["node_id"] if ptype in ("Evidencia", "CorreoOperativo") else None,
                "properties": nd["properties"],
            }
        )

    out_edges: list[dict[str, Any]] = []
    seen_e: set[tuple[str, str, str, bool]] = set()
    for idx, e in enumerate(mapped_edges, start=1):
        a, b = e["vis_from"], e["vis_to"]
        pname = e["predicate"]
        e_closed = bool(e.get("scd2_closed_at_batch", False))
        if a not in keep_ids or b not in keep_ids:
            continue
        key = (a, b, pname, e_closed)
        if key in seen_e:
            continue
        seen_e.add(key)
        edge_is_new = (not e_closed) and (display_cut == latest_batch) and (str(e.get("valid_from") or "") == latest_batch)
        out_edges.append(
            {
                "id": f"e-{idx}",
                "from": a,
                "to": b,
                "label": pname,
                "predicate": e["edge_type"],
                "is_delta_new": edge_is_new,
                "is_scd2_closed": e_closed,
                "scd2_status": "closed" if e_closed else ("opened" if edge_is_new else "stable"),
                "dashes": e_closed or e["edge_type"] == "WAS_DERIVED_FROM",
            }
        )

    return {
        "view": "instances",
        "backend": "postgresql_apache_age",
        "graph_name": gname,
        "store_id": store_id,
        "as_of": effective_as_of,
        "cut_t": display_cut,
        "latest_cut_t": latest_batch,
        "mode_temporal": "current" if effective_as_of is None else "as_of",
        "role": role,
        "scope": scope,
        "graph_uri": tenant_graph_uri(store_id),
        "nodes": out_nodes,
        "edges": out_edges,
        "stats": {
            "node_count": len(out_nodes),
            "edge_count": len(out_edges),
            "total_triples": len(raw_nodes) + len(raw_edges),
            "delta_new_nodes": sum(1 for n in out_nodes if n["is_delta_new"]),
            "delta_closed_nodes": sum(1 for n in out_nodes if n["is_scd2_closed"]),
            "type_counts": type_counts,
        },
        "legend": [
            {"type": t, "color": TYPE_STYLE.get(t, {"color": "#64748b"})["color"], "count": c}
            for t, c in sorted(type_counts.items(), key=lambda x: (-x[1], x[0]))
        ],
    }
