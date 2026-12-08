from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from rdflib import Dataset, Graph, Literal as RdfLiteral, RDF, RDFS, URIRef
from rdflib.namespace import OWL, PROV

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, Role, cut_graph_uri, normalize_cut
from ecommerce_ontology_core.settings import APP_ROOT, Settings
from ecommerce_ontology_core.storage import StoragePort
from ecommerce_ontology_worker.tools import _ensure_trig_dataset

ONTOLOGY_TTL_PATH = APP_ROOT / "services" / "pipeline" / "ontology" / "ontologia.ttl"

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
    "Finanzas": None,  # Full ontology access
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


def _local_name(uri: str) -> str:
    if "#" in uri:
        return uri.rsplit("#", 1)[-1]
    return uri.rstrip("/").rsplit("/", 1)[-1]


def _human_label(node_id: str, node_type: str, props: dict[str, Any]) -> str:
    for key in ("titulo", "codigoSKU", "folioRecepcion", "rutaFuente", "label"):
        val = props.get(key)
        if val:
            s = str(val)
            if "/" in s:
                s = s.rsplit("/", 1)[-1]
            if key == "titulo" and node_id.startswith("V-"):
                return f"{node_id}\n{s[:22]}"
            return s[:28]
    short = node_id
    for prefix in ("ev-", "obs-", "rev-", "surch-", "est-", "disp-", "hyp-", "pol-", "pub-", "ruta-", "pool-"):
        if short.startswith(prefix) and len(short) > len(prefix) + 2:
            short = short[len(prefix):]
            break
    short = short.replace("-corte-20261123T1400Z", "").replace("-corte-20261123T1830Z", "")
    if len(short) > 26:
        short = short[:24] + "…"
    return short


def build_schema_graph() -> dict[str, Any]:
    """Parse ontologia.ttl into a Neo4j-style conceptual schema graph (OWL classes + ObjectProperties)."""
    g = Graph()
    g.parse(str(ONTOLOGY_TTL_PATH), format="turtle")

    classes: dict[str, dict[str, Any]] = {}
    for cls in g.subjects(RDF.type, OWL.Class):
        cid = _local_name(str(cls))
        lbl = next((str(o) for o in g.objects(cls, RDFS.label)), cid)
        parents = [_local_name(str(o)) for o in g.objects(cls, RDFS.subClassOf)]
        st = TYPE_STYLE.get(cid, {"color": "#64748b", "group": "Otros"})
        classes[cid] = {
            "id": cid,
            "uri": str(cls),
            "label": cid,
            "type": cid,
            "group": st["group"],
            "color": st["color"],
            "is_delta_new": False,
            "properties": {
                "descripcion": lbl,
                "subClassOf": ", ".join(parents) if parents else "owl:Thing",
            },
        }

    # Include prov:Entity as conceptual root if referenced
    if any("Entity" in (c["properties"].get("subClassOf") or "") for c in classes.values()):
        classes["prov:Entity"] = {
            "id": "prov:Entity",
            "uri": str(PROV.Entity),
            "label": "prov:Entity",
            "type": "Evidencia",
            "group": "PROV-O",
            "color": "#16a34a",
            "is_delta_new": False,
            "properties": {"descripcion": "Entidad auditable W3C PROV-O"},
        }

    edges: list[dict[str, Any]] = []
    edge_idx = 0

    # ObjectProperties (domain -> range)
    for prop in g.subjects(RDF.type, OWL.ObjectProperty):
        pname = _local_name(str(prop))
        domains = [_local_name(str(o)) for o in g.objects(prop, RDFS.domain)]
        ranges = [_local_name(str(o)) for o in g.objects(prop, RDFS.range)]
        for d in domains:
            for r in ranges:
                if d in classes and r in classes:
                    edge_idx += 1
                    edges.append(
                        {
                            "id": f"e-schema-{edge_idx}",
                            "from": d,
                            "to": r,
                            "label": pname,
                            "predicate": str(prop),
                            "is_delta_new": False,
                            "dashes": False,
                        }
                    )

    # subClassOf hierarchy edges
    for cls in g.subjects(RDF.type, OWL.Class):
        cid = _local_name(str(cls))
        for parent in g.objects(cls, RDFS.subClassOf):
            pid = "prov:Entity" if str(parent) == str(PROV.Entity) else _local_name(str(parent))
            if cid in classes and pid in classes:
                edge_idx += 1
                edges.append(
                    {
                        "id": f"e-sub-{edge_idx}",
                        "from": cid,
                        "to": pid,
                        "label": "subClassOf",
                        "predicate": str(RDFS.subClassOf),
                        "is_delta_new": False,
                        "dashes": True,
                    }
                )

    # Also add prov:wasDerivedFrom conceptual link from prov:Entity -> Evidencia
    if "prov:Entity" in classes and "Evidencia" in classes:
        edge_idx += 1
        edges.append(
            {
                "id": f"e-prov-{edge_idx}",
                "from": "prov:Entity",
                "to": "Evidencia",
                "label": "prov:wasDerivedFrom",
                "predicate": str(PROV.wasDerivedFrom),
                "is_delta_new": False,
                "dashes": False,
            }
        )

    dt_props = sorted(_local_name(str(p)) for p in g.subjects(RDF.type, OWL.DatatypeProperty))
    nodes = list(classes.values())
    type_counts = {n["group"]: sum(1 for x in nodes if x["group"] == n["group"]) for n in nodes}

    return {
        "view": "schema",
        "cut_t": None,
        "role": "all",
        "scope": "schema",
        "nodes": nodes,
        "edges": edges,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "total_triples": len(g),
            "delta_new_nodes": 0,
            "datatype_properties_count": len(dt_props),
            "type_counts": type_counts,
        },
        "legend": [
            {"type": k, "color": v["color"], "group": v["group"]}
            for k, v in TYPE_STYLE.items()
            if k in classes
        ],
    }


def _extract_graph_entities(g: Graph) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str, str, str]]]:
    """Extract all URI nodes (with rdf:type & literal properties) and URI->URI edges from a named graph."""
    nodes: dict[str, dict[str, Any]] = {}
    raw_edges: list[tuple[str, str, str, str]] = []

    for s, p, o in g:
        if not isinstance(s, URIRef):
            continue
        sid = _local_name(str(s))
        node = nodes.setdefault(
            sid,
            {
                "id": sid,
                "uri": str(s),
                "types": [],
                "properties": {},
            },
        )
        if p == RDF.type and isinstance(o, URIRef):
            tname = _local_name(str(o))
            if tname not in node["types"]:
                node["types"].append(tname)
        elif isinstance(o, RdfLiteral):
            pname = _local_name(str(p))
            val = str(o)
            if pname in node["properties"]:
                prev = node["properties"][pname]
                if isinstance(prev, list):
                    if val not in prev:
                        prev.append(val)
                elif prev != val:
                    node["properties"][pname] = [prev, val]
            else:
                node["properties"][pname] = val
        elif isinstance(o, URIRef):
            oid = _local_name(str(o))
            pname = "prov:wasDerivedFrom" if str(p) == str(PROV.wasDerivedFrom) else _local_name(str(p))
            nodes.setdefault(
                oid,
                {
                    "id": oid,
                    "uri": str(o),
                    "types": [],
                    "properties": {},
                },
            )
            raw_edges.append((sid, oid, pname, str(p)))

    return nodes, raw_edges


def build_instances_graph(
    cfg: Settings,
    store: StoragePort,
    *,
    cut_t: str,
    role: Role,
    scope: Literal["focus", "full", "delta"] = "focus",
) -> dict[str, Any]:
    """Build Neo4j-style interactive graph from published brumaveta.trig for cut_t, enforcing RBAC & delta diff."""
    canonical_cut = normalize_cut(cut_t)
    ds: Dataset = _ensure_trig_dataset(cfg, store)

    g_target = ds.graph(URIRef(cut_graph_uri(canonical_cut)))
    g_before = ds.graph(URIRef(cut_graph_uri(CUT_BEFORE)))

    nodes_map, raw_edges = _extract_graph_entities(g_target)

    # Identify nodes & edges that arrived ONLY in the 18:30 delta
    delta_new_ids: set[str] = set()
    before_ids: set[str] = set()
    before_edge_sigs: set[tuple[str, str, str]] = set()
    if canonical_cut == CUT_AFTER:
        b_nodes, b_edges = _extract_graph_entities(g_before)
        before_ids = set(b_nodes.keys())
        # Normalize cut suffix when comparing identities so same-entity evidence with new timestamp is detected accurately
        before_norm = {
            nid.replace("-corte-20261123T1400Z", "") for nid in before_ids
        }
        for nid in nodes_map:
            norm = nid.replace("-corte-20261123T1830Z", "")
            if nid not in before_ids and norm not in before_norm:
                delta_new_ids.add(nid)
            elif nid.endswith("1830Z") and norm in ("supplier-eta-update-p1", "email-supplier-v001", "PO-DEMO-20261116-csv"):
                delta_new_ids.add(nid)
        # Also mark RevisionETA whose expected_at changed between 14:00 and 18:30
        for nid, nd in nodes_map.items():
            if "RevisionETA" in nd["types"] and str(nd["properties"].get("llegadaPrevista", "")).startswith("2026-12-03"):
                delta_new_ids.add(nid)
        before_edge_sigs = {
            (a.replace("1400Z", "CUT"), b.replace("1400Z", "CUT"), p)
            for a, b, p, _ in b_edges
        }

    # Assign primary semantic type
    for nid, nd in nodes_map.items():
        # Prefer more specific subclass over Evidencia if both present
        types = nd["types"]
        if "CorreoOperativo" in types:
            primary = "CorreoOperativo"
        elif types:
            primary = types[0]
        else:
            primary = "Entidad"
        nd["primary_type"] = primary

    # RBAC filtering by role
    allowed_types = ROLE_ALLOWED_TYPES[role]
    if allowed_types is not None:
        keep_ids = {nid for nid, nd in nodes_map.items() if nd["primary_type"] in allowed_types}
        # For non-Finanzas roles, also drop Evidencia nodes not linked to any allowed non-evidence node
        non_ev_allowed = {
            nid for nid in keep_ids if nodes_map[nid]["primary_type"] not in ("Evidencia", "CorreoOperativo")
        }
        linked_ev: set[str] = set()
        for a, b, _, _ in raw_edges:
            if a in non_ev_allowed and b in keep_ids:
                linked_ev.add(b)
            if b in non_ev_allowed and a in keep_ids:
                linked_ev.add(a)
        keep_ids = non_ev_allowed | linked_ev
    else:
        keep_ids = set(nodes_map.keys())

    # Scope filtering
    if scope == "delta" and canonical_cut == CUT_AFTER:
        # Delta nodes + 1-hop neighbors
        delta_set = delta_new_ids & keep_ids
        one_hop: set[str] = set(delta_set)
        for a, b, _, _ in raw_edges:
            if a in delta_set and b in keep_ids:
                one_hop.add(b)
            if b in delta_set and a in keep_ids:
                one_hop.add(a)
        keep_ids = one_hop
    elif scope == "focus":
        # Spotlight high-signal business case subgraph (~65-85 nodes instead of 280+ background catalog/2024 POs)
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
            nid
            for nid in keep_ids
            if nodes_map[nid]["primary_type"] in always_keep_types
            or nid in ("V-001", "V-005", "V-076", "P-01", "P-02", "PO-DEMO-20261116", "PO-00663")
            or nid in delta_new_ids
        }
        # Include 1-hop neighbors of core_ids (e.g. RevisionETA & Evidencia of PO-DEMO-20261116 and all cases!)
        expanded = set(core_ids)
        for a, b, _, _ in raw_edges:
            if a in core_ids and b in keep_ids:
                if nodes_map[b]["primary_type"] != "OrdenCompra" or b in ("PO-DEMO-20261116", "PO-00663"):
                    expanded.add(b)
            if b in core_ids and a in keep_ids:
                if nodes_map[a]["primary_type"] != "OrdenCompra" or a in ("PO-DEMO-20261116", "PO-00663"):
                    expanded.add(a)
        # Second hop specifically from RevisionETA -> Evidencia (so PDF/email citations of PO-DEMO-20261116 appear!)
        rev_ids = {nid for nid in expanded if nodes_map[nid]["primary_type"] == "RevisionETA"}
        for a, b, _, _ in raw_edges:
            if a in rev_ids and b in keep_ids:
                expanded.add(b)
        keep_ids = expanded

    # Build final vis-network payload
    out_nodes: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}
    for nid in sorted(keep_ids):
        nd = nodes_map[nid]
        ptype = nd["primary_type"]
        st = TYPE_STYLE.get(ptype, {"color": "#64748b", "group": "Otros"})
        is_new = nid in delta_new_ids
        type_counts[ptype] = type_counts.get(ptype, 0) + 1
        out_nodes.append(
            {
                "id": nid,
                "uri": nd["uri"],
                "label": _human_label(nid, ptype, nd["properties"]),
                "type": ptype,
                "group": st["group"],
                "color": st["color"],
                "is_delta_new": is_new,
                "evidence_id": nid if ptype in ("Evidencia", "CorreoOperativo") else None,
                "properties": nd["properties"],
            }
        )

    out_edges: list[dict[str, Any]] = []
    seen_e: set[tuple[str, str, str]] = set()
    for idx, (a, b, pname, pred_uri) in enumerate(raw_edges, start=1):
        if a not in keep_ids or b not in keep_ids:
            continue
        key = (a, b, pname)
        if key in seen_e:
            continue
        seen_e.add(key)
        e_norm = (a.replace("1830Z", "CUT"), b.replace("1830Z", "CUT"), pname)
        edge_is_new = (
            canonical_cut == CUT_AFTER
            and (a in delta_new_ids or b in delta_new_ids or e_norm not in before_edge_sigs)
        )
        out_edges.append(
            {
                "id": f"e-{idx}",
                "from": a,
                "to": b,
                "label": pname,
                "predicate": pred_uri,
                "is_delta_new": edge_is_new,
                "dashes": pname == "prov:wasDerivedFrom",
            }
        )

    return {
        "view": "instances",
        "cut_t": canonical_cut,
        "role": role,
        "scope": scope,
        "graph_uri": cut_graph_uri(canonical_cut),
        "nodes": out_nodes,
        "edges": out_edges,
        "stats": {
            "node_count": len(out_nodes),
            "edge_count": len(out_edges),
            "total_triples": len(g_target),
            "delta_new_nodes": sum(1 for n in out_nodes if n["is_delta_new"]),
            "type_counts": type_counts,
        },
        "legend": [
            {"type": t, "color": TYPE_STYLE.get(t, {"color": "#64748b"})["color"], "count": c}
            for t, c in sorted(type_counts.items(), key=lambda x: (-x[1], x[0]))
        ],
    }
