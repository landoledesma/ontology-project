from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.graph_store import (
    GraphEdge,
    GraphNode,
    PostgresAgeGraphStore,
    age_graph_name_for_tenant,
)
from ecommerce_ontology_core.models import (
    CUT_AFTER,
    CUT_BEFORE,
    DEFAULT_STORE_ID,
    Role,
    cut_graph_uri,
    normalize_cut,
)
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_pipeline.gold import get_duckdb_path
from ecommerce_ontology_pipeline.graph_validator import (
    GraphValidationError,
    record_graph_validation,
    validate_age_graph_in_tx,
)

ONTOLOGY_DIR = Path(__file__).resolve().parents[1] / "ontology"
ONTOLOGY_TTL_PATH = ONTOLOGY_DIR / "ontologia.ttl"
SHAPES_TTL_PATH = ONTOLOGY_DIR / "restricciones.ttl"

# Default least-privilege role visibility per semantic class (matches graph_view.py RBAC)
LABEL_ALLOWED_ROLES: dict[str, list[Role]] = {
    "Producto": ["Finanzas", "Compras", "Marketing"],
    "Variante": ["Finanzas", "Compras", "Marketing"],
    "Publicacion": ["Finanzas", "Compras", "Marketing"],
    "Ruta": ["Finanzas", "Compras", "Marketing", "Soporte"],
    "GrupoStock": ["Finanzas", "Compras"],
    "ObservacionStock": ["Finanzas", "Compras"],
    "Promocion": ["Finanzas", "Compras", "Marketing"],
    "OrdenCompra": ["Finanzas", "Compras"],
    "RevisionETA": ["Finanzas", "Compras"],
    "Recepcion": ["Finanzas", "Compras"],
    "Pedido": ["Finanzas", "Soporte"],
    "Reembolso": ["Finanzas"],
    "RecargoRuta": ["Finanzas"],
    "FacturaProveedor": ["Finanzas", "Compras"],
    "PagoFactura": ["Finanzas"],
    "CuentaContable": ["Finanzas"],
    "EstimacionLiquidacion": ["Finanzas"],
    "CargoFleteRetorno": ["Finanzas"],
    "Tarifario3PL": ["Finanzas"],
    "DisputaCargo3PL": ["Finanzas"],
    "PoliticaOperativa": ["Finanzas", "Compras", "Marketing", "Soporte"],
    "PoliticaComercial": ["Finanzas", "Compras"],
    "HipotesisExperimento": ["Finanzas", "Marketing"],
    "Evidencia": ["Finanzas"],
    "CorreoOperativo": ["Finanzas"],
    "TicketSoporte": ["Finanzas", "Soporte"],
}


def default_roles_for_label(label: str) -> list[str]:
    return list(LABEL_ALLOWED_ROLES.get(label, ["Finanzas"]))


@dataclass
class CutGraphBuilder:
    """Backend-neutral builder accumulating (nodes, edges, evidences) for a single bitemporal cut."""

    cut_t: str
    nodes: dict[str, GraphNode] = field(default_factory=dict)
    _edges_map: dict[tuple[str, str, str], GraphEdge] = field(default_factory=dict)
    evidences: list[dict[str, Any]] = field(default_factory=list)

    def add_node(
        self,
        node_id: str,
        label: str,
        properties: dict[str, Any] | None = None,
        allowed_roles: list[str] | None = None,
        extra_labels: list[str] | None = None,
    ) -> GraphNode:
        clean_props = {k: v for k, v in (properties or {}).items() if v is not None}
        roles = list(allowed_roles) if allowed_roles is not None else default_roles_for_label(label)
        extras = list(extra_labels or [])
        if node_id in self.nodes:
            existing = self.nodes[node_id]
            existing.properties.update(clean_props)
            if allowed_roles is not None:
                existing.allowed_roles = sorted(set(existing.allowed_roles) | set(roles))
            if extras:
                existing.extra_labels = sorted(set(existing.extra_labels) | set(extras))
            return existing
        node = GraphNode(
            node_id=node_id,
            label=label,
            properties=clean_props,
            allowed_roles=sorted(set(roles)),
            extra_labels=sorted(set(extras)),
        )
        self.nodes[node_id] = node
        return node

    def add_edge(
        self,
        src_id: str,
        dst_id: str,
        edge_type: str,
        predicate: str = "",
        properties: dict[str, Any] | None = None,
        allowed_roles: list[str] | None = None,
    ) -> GraphEdge:
        key = (src_id, dst_id, edge_type)
        if allowed_roles is not None:
            roles = sorted(set(allowed_roles))
        else:
            src_roles = set(self.nodes[src_id].allowed_roles) if src_id in self.nodes else {"Finanzas"}
            dst_roles = set(self.nodes[dst_id].allowed_roles) if dst_id in self.nodes else {"Finanzas"}
            inter = sorted(src_roles & dst_roles)
            roles = inter if inter else ["Finanzas"]
        edge = GraphEdge(
            src_id=src_id,
            dst_id=dst_id,
            edge_type=edge_type,
            predicate=predicate or edge_type,
            properties={k: v for k, v in (properties or {}).items() if v is not None},
            allowed_roles=roles,
        )
        self._edges_map[key] = edge
        return edge

    def has_outgoing(self, src_id: str, edge_type: str) -> list[str]:
        return [dst for (s, dst, et) in self._edges_map if s == src_id and et == edge_type]

    @property
    def edges(self) -> list[GraphEdge]:
        return list(self._edges_map.values())

    def node_list(self) -> list[GraphNode]:
        return list(self.nodes.values())


@dataclass
class OntologyPublishResult:
    graph_backend: str
    graph_name: str
    graph_names: dict[str, str]
    ontology_ttl_uri: str
    shapes_ttl_uri: str
    cuts_published: dict[str, int]
    node_counts: dict[str, int]
    edge_counts: dict[str, int]
    scd2_batches: dict[str, dict[str, Any]]
    evidence_count: int


def _build_cut_graph_block1(
    con: duckdb.DuckDBPyConnection,
    cut_t: str,
    silver_dir: Path,
) -> CutGraphBuilder:
    """Build the neutral property graph slice for batch timestamp cut_t (Block 1: V-001 shared inventory & PO-DEMO-20261116)."""
    canonical_cut = normalize_cut(cut_t)
    builder = CutGraphBuilder(cut_t=canonical_cut)

    # Routes & Stock pools
    routes = con.execute(
        "SELECT route_id, channel, destination_country, pool_id, service FROM stg_routes"
    ).fetchall()
    for route_id, channel, dest, pool_id, service in routes:
        r_id = f"ruta-{route_id}"
        p_id = f"grupo-{pool_id}"
        builder.add_node(
            r_id,
            "Ruta",
            {
                "route_id": route_id,
                "channel": channel,
                "destination_country": dest,
                "service": service,
                "titulo": f"{route_id} ({channel}->{dest}, {service})",
            },
        )
        builder.add_node(p_id, "GrupoStock", {"pool_id": pool_id, "titulo": pool_id})
        builder.add_edge(r_id, p_id, "USA_GRUPO_STOCK", predicate="usaGrupoStock")

    # Products, Variants & Publications
    v_rows = con.execute(
        """
        SELECT variant_id, product_id, sku, title, shopify_variant_id, asin, fnsku, amazon_mx_eligible
        FROM stg_variant_mapping
        """
    ).fetchall()
    for vid, pid, sku, title, sh_vid, asin, fnsku, mx_elig in v_rows:
        prod_id = f"prod-{pid}"
        var_id = f"var-{vid}"
        builder.add_node(prod_id, "Producto", {"product_id": pid, "titulo": title})
        builder.add_node(
            var_id,
            "Variante",
            {
                "variant_id": vid,
                "product_id": pid,
                "codigoSKU": sku,
                "titulo": title,
                "amazon_mx_eligible": bool(mx_elig),
            },
        )
        builder.add_edge(var_id, prod_id, "PERTENECE_A_PRODUCTO", predicate="perteneceAProducto")

        if vid == "V-001":
            pub_us = f"pub-{vid}-AMZ-US"
            builder.add_node(
                pub_us,
                "Publicacion",
                {"identificadorExterno": asin, "route_id": "AMZ-US", "variant_id": vid},
            )
            builder.add_edge(pub_us, var_id, "PUBLICA_VARIANTE", predicate="publicaVariante")
            builder.add_edge(pub_us, "ruta-AMZ-US", "OPERA_EN_RUTA", predicate="operaEnRuta")
            if mx_elig:
                pub_mx = f"pub-{vid}-AMZ-MX-REMOTE"
                builder.add_node(
                    pub_mx,
                    "Publicacion",
                    {"identificadorExterno": fnsku, "route_id": "AMZ-MX-REMOTE", "variant_id": vid},
                )
                builder.add_edge(pub_mx, var_id, "PUBLICA_VARIANTE", predicate="publicaVariante")
                builder.add_edge(pub_mx, "ruta-AMZ-MX-REMOTE", "OPERA_EN_RUTA", predicate="operaEnRuta")

    # Stock & Coverage observations for focus variants at cut_t
    cov_rows = con.execute(
        """
        SELECT variant_id, pool_id, on_hand, committed, available,
               shipments_7d_total, coverage_days, coverage_status, freshness_at
        FROM gold_cobertura_dias_cuts
        WHERE cut_t = ? AND variant_id IN ('V-001', 'V-005', 'V-076')
        """,
        [canonical_cut],
    ).fetchall()
    for vid, pool_id, on_hand, committed, available, sh7, cov_days, cov_status, fresh in cov_rows:
        obs_id = f"obs-stock-{vid}-{pool_id}"
        props: dict[str, Any] = {
            "variant_id": vid,
            "pool_id": pool_id,
            "stockFisico": int(on_hand),
            "stockReservado": int(committed),
            "stockVendible": int(available),
            "despachos7d": int(sh7),
            "estadoCobertura": str(cov_status),
            "fechaExtraccion": str(fresh),
        }
        if cov_days is not None:
            props["coberturaDias"] = float(Decimal(f"{cov_days:.2f}"))
        builder.add_node(obs_id, "ObservacionStock", props)
        builder.add_edge(obs_id, f"var-{vid}", "OBSERVA_VARIANTE", predicate="observaVariante")
        builder.add_edge(obs_id, f"grupo-{pool_id}", "OBSERVA_GRUPO_STOCK", predicate="observaGrupoStock")

    # Promotions at cut_t for V-001
    promo_rows = con.execute(
        """
        SELECT promotion_id, name, variant_id, start_at, end_at, known_at
        FROM gold_promociones_expuestas_cuts
        WHERE cut_t = ? AND variant_id = 'V-001' AND promotion_id LIKE 'BF-2026-%'
        """,
        [canonical_cut],
    ).fetchall()
    for promo_id, name, vid, start_at, end_at, known_at in promo_rows:
        p_id = f"promo-{promo_id}"
        builder.add_node(
            p_id,
            "Promocion",
            {
                "promotion_id": promo_id,
                "titulo": name,
                "fechaInicio": start_at,
                "fechaFin": end_at,
                "fechaConocimiento": known_at,
            },
        )
        builder.add_edge(p_id, f"var-{vid}", "EXPONE_VARIANTE", predicate="exponeVariante")

    # Purchase Orders at cut_t (PO-DEMO-20261116 and open POs for V-001)
    po_rows = con.execute(
        """
        SELECT purchase_order_id, pool_id, variant_id, supplier_id, quantity,
               expected_at, status, known_at, extracted_at, source_path, source_row
        FROM gold_reposicion_abierta_cuts
        WHERE cut_t = ? AND (purchase_order_id = 'PO-DEMO-20261116' OR variant_id = 'V-001')
        """,
        [canonical_cut],
    ).fetchall()

    # Documents strictly available at cut_t (known_at <= cut_t AND extracted_at <= cut_t)
    docs_parquet = (silver_dir / "operations_documents.parquet").as_posix()
    docs_at_cut = con.execute(
        f"""
        SELECT document_name, batch_label, format, known_at, extracted_at,
               sha256, evidencia_path, source_path, allowed_roles, excerpt
        FROM read_parquet('{docs_parquet}')
        WHERE CAST(known_at AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)
          AND CAST(extracted_at AS TIMESTAMPTZ) <= CAST(? AS TIMESTAMPTZ)
        """,
        [canonical_cut, canonical_cut],
    ).fetchall()
    docs_by_name = {row[0]: row for row in docs_at_cut}

    for (
        po_id,
        pool_id,
        vid,
        supplier_id,
        qty,
        expected_at,
        status,
        known_at,
        extracted_at,
        source_path,
        source_row,
    ) in po_rows:
        rev_slug = known_at.replace("-", "").replace(":", "")[:13] + "Z"
        rev_id = f"rev-{po_id}-{rev_slug}"

        builder.add_node(
            po_id,
            "OrdenCompra",
            {
                "purchase_order_id": po_id,
                "supplier_id": supplier_id,
                "cantidadOrdenada": int(qty),
                "variant_id": vid,
                "pool_id": pool_id,
            },
        )
        builder.add_edge(po_id, f"var-{vid}", "REPONE_VARIANTE", predicate="reponeVariante")
        builder.add_edge(po_id, f"grupo-{pool_id}", "DESTINO_GRUPO_STOCK", predicate="destinoGrupoStock")

        builder.add_node(
            rev_id,
            "RevisionETA",
            {
                "purchase_order_id": po_id,
                "llegadaPrevista": expected_at,
                "estadoOrden": status,
                "fechaConocimiento": known_at,
                "fechaExtraccion": extracted_at,
            },
        )
        builder.add_edge(po_id, rev_id, "REVISION_ACTUAL", predicate="revisionActual")

        csv_ev_id = f"ev-{po_id}-csv-{rev_slug}"
        csv_roles = ["Finanzas", "Compras"]
        builder.add_node(
            csv_ev_id,
            "Evidencia",
            {
                "rutaFuente": source_path,
                "localizador": f"row:{source_row}",
                "fechaConocimiento": known_at,
                "fechaExtraccion": extracted_at,
            },
            allowed_roles=csv_roles,
        )
        builder.add_edge(rev_id, csv_ev_id, "WAS_DERIVED_FROM", predicate="prov:wasDerivedFrom", allowed_roles=csv_roles)

        builder.evidences.append(
            {
                "evidence_id": csv_ev_id,
                "cut_t": canonical_cut,
                "container": "evidencia",
                "path": f"rows/{csv_ev_id}.json",
                "source_path": source_path,
                "locator_type": "csv_row",
                "row_number": int(source_row),
                "page_number": None,
                "section": None,
                "sha256": None,
                "known_at": known_at,
                "extracted_at": extracted_at,
                "allowed_roles": csv_roles,
                "summary": f"{po_id} status={status} expected_at={expected_at} qty={qty} supplier={supplier_id}",
            }
        )

        # Attach supplier_eta_update.pdf (page 1) and email_supplier_v001_batch_terms.md ONLY if visible at cut_t!
        if po_id == "PO-DEMO-20261116" and status == "eta_updated":
            if "supplier_eta_update.pdf" in docs_by_name:
                d = docs_by_name["supplier_eta_update.pdf"]
                pdf_ev_id = "ev-supplier-eta-update-p1"
                pdf_roles = [r.strip() for r in d[8].split(",") if r.strip()]
                builder.add_node(
                    pdf_ev_id,
                    "Evidencia",
                    {
                        "rutaFuente": d[7],
                        "localizador": "page:1",
                        "fechaConocimiento": d[3],
                        "fechaExtraccion": d[4],
                    },
                    allowed_roles=pdf_roles,
                )
                builder.add_edge(
                    rev_id,
                    pdf_ev_id,
                    "WAS_DERIVED_FROM",
                    predicate="prov:wasDerivedFrom",
                    allowed_roles=pdf_roles,
                )
                builder.evidences.append(
                    {
                        "evidence_id": pdf_ev_id,
                        "cut_t": canonical_cut,
                        "container": "evidencia",
                        "path": d[6],
                        "source_path": d[7],
                        "locator_type": "pdf_page",
                        "row_number": None,
                        "page_number": 1,
                        "section": None,
                        "sha256": d[5],
                        "known_at": d[3],
                        "extracted_at": d[4],
                        "allowed_roles": pdf_roles,
                        "summary": "Aviso PDF del proveedor SUP-FILO (pag. 1): nueva ETA 2026-12-03T10:00:00Z para PO-DEMO-20261116.",
                    }
                )
            if "email_supplier_v001_batch_terms.md" in docs_by_name:
                d = docs_by_name["email_supplier_v001_batch_terms.md"]
                mail_ev_id = "ev-email-supplier-v001"
                mail_roles = [r.strip() for r in d[8].split(",") if r.strip()]
                builder.add_node(
                    mail_ev_id,
                    "CorreoOperativo",
                    {
                        "rutaFuente": d[7],
                        "localizador": "section:body",
                        "fechaConocimiento": d[3],
                        "fechaExtraccion": d[4],
                        "notaOperativa": "MOQ 150 uds y +4% costo unitario para lote diciembre V-001",
                    },
                    allowed_roles=mail_roles,
                    extra_labels=["Evidencia"],
                )
                builder.add_edge(
                    rev_id,
                    mail_ev_id,
                    "WAS_DERIVED_FROM",
                    predicate="prov:wasDerivedFrom",
                    allowed_roles=mail_roles,
                )
                builder.evidences.append(
                    {
                        "evidence_id": mail_ev_id,
                        "cut_t": canonical_cut,
                        "container": "evidencia",
                        "path": d[6],
                        "source_path": d[7],
                        "locator_type": "markdown_section",
                        "row_number": None,
                        "page_number": None,
                        "section": "body",
                        "sha256": d[5],
                        "known_at": d[3],
                        "extracted_at": d[4],
                        "allowed_roles": mail_roles,
                        "summary": "Correo operativo SUP-FILO: confirma ETA 2026-12-03 y advierte MOQ 150 uds y +4% costo en diciembre.",
                    }
                )

    return builder


def build_and_publish_ontology(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    cuts: tuple[str, ...] = (CUT_BEFORE, CUT_AFTER),
    extra_cut_builder: Any = None,
    store_id: str = DEFAULT_STORE_ID,
) -> OntologyPublishResult:
    """Apply bitemporal SCD Type 2 batches onto the single tenant Apache AGE graph inside atomic transactions,
    enforcing blocking SQL/openCypher validation (ROLLBACK on failure, COMMIT on pass)."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    graph_store = PostgresAgeGraphStore(cfg)
    duckdb_path = get_duckdb_path(cfg)
    silver_dir = cfg.resolve_cache_dir() / "silver"
    g_name = age_graph_name_for_tenant(store_id)

    if not duckdb_path.exists():
        raise RuntimeError(f"DuckDB Gold database not found at {duckdb_path}. Run build_gold_dbt first.")

    # Upload W3C reference documentation TTL files (read-only archival reference; zero runtime RDFLib/pySHACL)
    ont_uri = store.write_bytes("gold", "ontology/ontologia.ttl", ONTOLOGY_TTL_PATH.read_bytes()) if ONTOLOGY_TTL_PATH.exists() else ""
    shapes_uri = store.write_bytes("gold", "ontology/restricciones.ttl", SHAPES_TTL_PATH.read_bytes()) if SHAPES_TTL_PATH.exists() else ""

    graph_names: dict[str, str] = {}
    cut_counts: dict[str, int] = {}
    node_counts: dict[str, int] = {}
    edge_counts: dict[str, int] = {}
    scd2_batches: dict[str, dict[str, Any]] = {}
    unique_evidence_ids: set[str] = set()

    con = duckdb.connect(str(duckdb_path))
    try:
        for batch_idx, cut_t in enumerate(cuts):
            canonical = normalize_cut(cut_t)
            builder = _build_cut_graph_block1(con, canonical, silver_dir)
            try:
                from ecommerce_ontology_pipeline.ontology_cases_3a import extend_cut_graph_cases_3a

                extend_cut_graph_cases_3a(con, canonical, builder, silver_dir)
            except ImportError:
                pass
            try:
                from ecommerce_ontology_pipeline.ontology_cases_3b import extend_cut_graph_cases_3b

                extend_cut_graph_cases_3b(con, canonical, builder, silver_dir)
            except ImportError:
                pass
            if extra_cut_builder is not None:
                extra_ev = extra_cut_builder(con, canonical, builder, silver_dir)
                if extra_ev:
                    builder.evidences.extend(extra_ev)

            # Deduplicate evidence records within the batch by evidence_id
            dedup_evidences: dict[str, dict[str, Any]] = {}
            for ev in builder.evidences:
                dedup_evidences[ev["evidence_id"]] = ev
            batch_evidences = list(dedup_evidences.values())

            # Write sanitized CSV/row evidence JSON payloads to evidencia container
            for ev in batch_evidences:
                if ev["path"].startswith("rows/"):
                    payload = json.dumps(
                        {
                            "evidence_id": ev["evidence_id"],
                            "store_id": store_id,
                            "source_path": ev["source_path"],
                            "row_number": ev["row_number"],
                            "known_at": ev["known_at"],
                            "extracted_at": ev["extracted_at"],
                            "summary": ev["summary"],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ).encode("utf-8")
                    store.write_bytes("evidencia", ev["path"], payload)
                    ev["sha256"] = hashlib.sha256(payload).hexdigest()

            g_uri = cut_graph_uri(canonical)
            nodes_list = builder.node_list()
            edges_list = builder.edges

            # Atomic transaction: BEGIN -> upsert deduplicated evidence_index -> SCD2 batch on single tenant graph -> validate -> ROLLBACK or COMMIT!
            failed_validation = None
            scd2_stats: dict[str, Any] = {}
            with get_conn(cfg) as pg:
                if batch_idx == 0 and extra_cut_builder is None:
                    # Clean up any legacy per-cut graphs (brumaveta_corte_*) and legacy cut-suffixed evidence rows
                    graph_store.drop_legacy_cut_graphs(pg)
                    with pg.cursor() as cur:
                        cur.execute(
                            "DELETE FROM ontology.evidence_index WHERE store_id = %s AND evidence_id LIKE '%%-corte-%%'",
                            (store_id,),
                        )

                with pg.cursor() as cur:
                    for ev in batch_evidences:
                        cur.execute(
                            """
                            INSERT INTO ontology.evidence_index (
                                evidence_id, store_id, cut_t, container, path, source_path,
                                locator_type, row_number, page_number, section, sha256,
                                known_at, extracted_at, valid_from, valid_to, is_current,
                                allowed_roles, summary
                            )
                            VALUES (
                                %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s,
                                %s, %s, %s, NULL, TRUE,
                                %s, %s
                            )
                            ON CONFLICT (evidence_id) DO UPDATE SET
                                store_id = EXCLUDED.store_id,
                                path = EXCLUDED.path,
                                source_path = EXCLUDED.source_path,
                                sha256 = EXCLUDED.sha256,
                                known_at = LEAST(ontology.evidence_index.known_at, EXCLUDED.known_at),
                                extracted_at = LEAST(ontology.evidence_index.extracted_at, EXCLUDED.extracted_at),
                                valid_from = LEAST(
                                    COALESCE(ontology.evidence_index.valid_from, EXCLUDED.valid_from),
                                    EXCLUDED.valid_from
                                ),
                                valid_to = NULL,
                                is_current = TRUE,
                                allowed_roles = EXCLUDED.allowed_roles,
                                summary = EXCLUDED.summary
                            """,
                            (
                                ev["evidence_id"],
                                store_id,
                                ev["cut_t"],
                                ev["container"],
                                ev["path"],
                                ev["source_path"],
                                ev["locator_type"],
                                ev["row_number"],
                                ev["page_number"],
                                ev["section"],
                                ev["sha256"],
                                ev["known_at"],
                                ev["extracted_at"],
                                ev["known_at"],
                                ev["allowed_roles"],
                                ev["summary"],
                            ),
                        )

                scd2_stats = graph_store.apply_batch_scd2_in_tx(
                    pg,
                    store_id=store_id,
                    batch_as_of=canonical,
                    nodes=nodes_list,
                    edges=edges_list,
                    graph_name=g_name,
                    full_snapshot=True,
                )
                validation = validate_age_graph_in_tx(pg, g_name, canonical, graph_store, store_id=store_id)

                if not validation.conforms:
                    pg.rollback()
                    failed_validation = validation
                else:
                    record_graph_validation(pg, validation)
                    with pg.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO ontology.graph_versions (
                                graph_uri, store_id, graph_name, cut_t, ontology_version, trig_storage_uri,
                                ontology_ttl_uri, shapes_ttl_uri, triple_count,
                                node_count, edge_count, shacl_conforms, validation_conforms
                            )
                            VALUES (%s, %s, %s, %s, '3.0.0', %s, %s, %s, %s, %s, %s, TRUE, TRUE)
                            ON CONFLICT (graph_uri) DO UPDATE SET
                                store_id = EXCLUDED.store_id,
                                graph_name = EXCLUDED.graph_name,
                                ontology_version = EXCLUDED.ontology_version,
                                trig_storage_uri = EXCLUDED.trig_storage_uri,
                                ontology_ttl_uri = EXCLUDED.ontology_ttl_uri,
                                shapes_ttl_uri = EXCLUDED.shapes_ttl_uri,
                                triple_count = EXCLUDED.triple_count,
                                node_count = EXCLUDED.node_count,
                                edge_count = EXCLUDED.edge_count,
                                shacl_conforms = TRUE,
                                validation_conforms = TRUE,
                                published_at = NOW()
                            """,
                            (
                                g_uri,
                                store_id,
                                g_name,
                                canonical,
                                f"age://{g_name}",
                                ont_uri,
                                shapes_uri,
                                len(nodes_list) + len(edges_list),
                                len(nodes_list),
                                len(edges_list),
                            ),
                        )

            if failed_validation is not None:
                # Record the blocked validation in a separate committed audit transaction
                with get_conn(cfg) as audit_pg:
                    record_graph_validation(audit_pg, failed_validation)
                raise GraphValidationError(
                    f"Apache AGE blocking validation failed for {g_name} ({canonical}):\n{failed_validation.report_text}"
                )

            graph_names[g_uri] = g_name
            node_counts[g_uri] = len(nodes_list)
            edge_counts[g_uri] = len(edges_list)
            cut_counts[g_uri] = len(nodes_list) + len(edges_list)
            scd2_batches[canonical] = scd2_stats
            unique_evidence_ids.update(ev["evidence_id"] for ev in batch_evidences)
    finally:
        con.close()

    return OntologyPublishResult(
        graph_backend="postgresql_apache_age_scd2",
        graph_name=g_name,
        graph_names=graph_names,
        ontology_ttl_uri=ont_uri,
        shapes_ttl_uri=shapes_uri,
        cuts_published=cut_counts,
        node_counts=node_counts,
        edge_counts=edge_counts,
        scd2_batches=scd2_batches,
        evidence_count=len(unique_evidence_ids),
    )
