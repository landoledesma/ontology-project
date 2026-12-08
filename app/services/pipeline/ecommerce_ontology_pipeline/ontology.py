from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyshacl
from rdflib import Dataset, Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF, XSD

from ecommerce_ontology_core.db import get_conn
from ecommerce_ontology_core.models import (
    CUT_AFTER,
    CUT_BEFORE,
    GRAPH_URI_PREFIX,
    ONTOLOGY_URI_PREFIX,
    cut_graph_uri,
    cut_slug,
    normalize_cut,
)
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_pipeline.gold import get_duckdb_path

ONTOLOGY_DIR = Path(__file__).resolve().parents[1] / "ontology"
ONTOLOGY_TTL_PATH = ONTOLOGY_DIR / "ontologia.ttl"
SHAPES_TTL_PATH = ONTOLOGY_DIR / "restricciones.ttl"

EO = Namespace(ONTOLOGY_URI_PREFIX)
BV = Namespace(GRAPH_URI_PREFIX)


class ShaclValidationError(RuntimeError):
    """Raised when a candidate RDF cut graph fails SHACL validation; blocks publication."""


@dataclass
class OntologyPublishResult:
    trig_uri: str
    ontology_ttl_uri: str
    shapes_ttl_uri: str
    cuts_published: dict[str, int]
    evidence_count: int


def validate_graph_shacl(
    data_graph: Graph,
    shapes_path: Path = SHAPES_TTL_PATH,
    ontology_path: Path = ONTOLOGY_TTL_PATH,
) -> tuple[bool, str]:
    """Run pySHACL validation on an RDF graph against restricciones.ttl."""
    shapes_graph = Graph()
    shapes_graph.parse(shapes_path, format="turtle")
    ont_graph = Graph()
    ont_graph.parse(ontology_path, format="turtle")
    conforms, _results_graph, results_text = pyshacl.validate(
        data_graph=data_graph,
        shacl_graph=shapes_graph,
        ont_graph=ont_graph,
        inference="rdfs",
        abort_on_first=False,
        allow_infos=False,
        allow_warnings=False,
    )
    return bool(conforms), str(results_text)


def _bind_prefixes(g: Graph | Dataset) -> None:
    g.bind("eo", EO)
    g.bind("bv", BV)
    g.bind("prov", PROV)
    g.bind("xsd", XSD)


def _build_cut_graph_block1(
    con: duckdb.DuckDBPyConnection,
    cut_t: str,
    silver_dir: Path,
) -> tuple[Graph, list[dict[str, Any]]]:
    """Build the RDF graph for a specific cut T (Block 1: V-001 shared inventory & PO-DEMO-20261116)."""
    canonical_cut = normalize_cut(cut_t)
    g = Graph()
    _bind_prefixes(g)
    evidences: list[dict[str, Any]] = []

    # Routes & Stock pools
    routes = con.execute(
        "SELECT route_id, channel, destination_country, pool_id, service FROM stg_routes"
    ).fetchall()
    for route_id, channel, dest, pool_id, service in routes:
        r_uri = BV[f"ruta-{route_id}"]
        p_uri = BV[f"grupo-{pool_id}"]
        g.add((r_uri, RDF.type, EO.Ruta))
        g.add((p_uri, RDF.type, EO.GrupoStock))
        g.add((r_uri, EO.usaGrupoStock, p_uri))
        g.add((r_uri, EO.titulo, Literal(f"{route_id} ({channel}->{dest}, {service})", datatype=XSD.string)))

    # Focus variants (all variants for stock, detailed publications/promos/POs)
    v_rows = con.execute(
        """
        SELECT variant_id, product_id, sku, title, shopify_variant_id, asin, fnsku, amazon_mx_eligible
        FROM stg_variant_mapping
        """
    ).fetchall()
    for vid, pid, sku, title, sh_vid, asin, fnsku, mx_elig in v_rows:
        prod_uri = BV[f"prod-{pid}"]
        var_uri = BV[f"var-{vid}"]
        g.add((prod_uri, RDF.type, EO.Producto))
        g.add((var_uri, RDF.type, EO.Variante))
        g.add((var_uri, EO.perteneceAProducto, prod_uri))
        g.add((var_uri, EO.codigoSKU, Literal(sku, datatype=XSD.string)))
        g.add((var_uri, EO.titulo, Literal(title, datatype=XSD.string)))
        if vid == "V-001":
            pub_us = BV[f"pub-{vid}-AMZ-US"]
            g.add((pub_us, RDF.type, EO.Publicacion))
            g.add((pub_us, EO.publicaVariante, var_uri))
            g.add((pub_us, EO.operaEnRuta, BV["ruta-AMZ-US"]))
            g.add((pub_us, EO.identificadorExterno, Literal(asin, datatype=XSD.string)))
            if mx_elig:
                pub_mx = BV[f"pub-{vid}-AMZ-MX-REMOTE"]
                g.add((pub_mx, RDF.type, EO.Publicacion))
                g.add((pub_mx, EO.publicaVariante, var_uri))
                g.add((pub_mx, EO.operaEnRuta, BV["ruta-AMZ-MX-REMOTE"]))
                g.add((pub_mx, EO.identificadorExterno, Literal(fnsku, datatype=XSD.string)))

    # Stock & Coverage observations for V-001 (and FBA-US / 3PL-US) at cut_t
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
        obs_uri = BV[f"obs-stock-{vid}-{pool_id}-{cut_slug(canonical_cut)}"]
        g.add((obs_uri, RDF.type, EO.ObservacionStock))
        g.add((obs_uri, EO.observaVariante, BV[f"var-{vid}"]))
        g.add((obs_uri, EO.observaGrupoStock, BV[f"grupo-{pool_id}"]))
        g.add((obs_uri, EO.stockFisico, Literal(int(on_hand), datatype=XSD.integer)))
        g.add((obs_uri, EO.stockReservado, Literal(int(committed), datatype=XSD.integer)))
        g.add((obs_uri, EO.stockVendible, Literal(int(available), datatype=XSD.integer)))
        g.add((obs_uri, EO.despachos7d, Literal(int(sh7), datatype=XSD.integer)))
        if cov_days is not None:
            g.add((obs_uri, EO.coberturaDias, Literal(Decimal(f"{cov_days:.2f}"), datatype=XSD.decimal)))
        g.add((obs_uri, EO.estadoCobertura, Literal(str(cov_status), datatype=XSD.string)))
        g.add((obs_uri, EO.fechaCorte, Literal(canonical_cut, datatype=XSD.dateTime)))
        g.add((obs_uri, EO.fechaExtraccion, Literal(str(fresh), datatype=XSD.dateTime)))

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
        p_uri = BV[f"promo-{promo_id}"]
        g.add((p_uri, RDF.type, EO.Promocion))
        g.add((p_uri, EO.titulo, Literal(name, datatype=XSD.string)))
        g.add((p_uri, EO.exponeVariante, BV[f"var-{vid}"]))
        g.add((p_uri, EO.fechaInicio, Literal(start_at, datatype=XSD.dateTime)))
        g.add((p_uri, EO.fechaFin, Literal(end_at, datatype=XSD.dateTime)))
        g.add((p_uri, EO.fechaConocimiento, Literal(known_at, datatype=XSD.dateTime)))

    # Purchase Orders at cut_t (focus on PO-DEMO-20261116 and open POs for V-001)
    po_rows = con.execute(
        """
        SELECT purchase_order_id, pool_id, variant_id, supplier_id, quantity,
               expected_at, status, known_at, extracted_at, source_path, source_row
        FROM gold_reposicion_abierta_cuts
        WHERE cut_t = ? AND (purchase_order_id = 'PO-DEMO-20261116' OR variant_id = 'V-001')
        """,
        [canonical_cut],
    ).fetchall()

    # Load documents available strictly at cut_t (known_at <= cut_t AND extracted_at <= cut_t)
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
        po_uri = BV[po_id]
        rev_slug = known_at.replace("-", "").replace(":", "")[:13] + "Z"
        rev_uri = BV[f"rev-{po_id}-{rev_slug}"]

        g.add((po_uri, RDF.type, EO.OrdenCompra))
        g.add((po_uri, EO.reponeVariante, BV[f"var-{vid}"]))
        g.add((po_uri, EO.destinoGrupoStock, BV[f"grupo-{pool_id}"]))
        g.add((po_uri, EO.cantidadOrdenada, Literal(int(qty), datatype=XSD.integer)))
        g.add((po_uri, EO.revisionActual, rev_uri))

        g.add((rev_uri, RDF.type, EO.RevisionETA))
        g.add((rev_uri, EO.llegadaPrevista, Literal(expected_at, datatype=XSD.dateTime)))
        g.add((rev_uri, EO.estadoOrden, Literal(status, datatype=XSD.string)))
        g.add((rev_uri, EO.fechaConocimiento, Literal(known_at, datatype=XSD.dateTime)))
        g.add((rev_uri, EO.fechaExtraccion, Literal(extracted_at, datatype=XSD.dateTime)))

        # Primary CSV row evidence (sanitized locator)
        csv_ev_id = f"ev-{po_id}-csv-{cut_slug(canonical_cut)}"
        csv_ev_uri = BV[csv_ev_id]
        g.add((csv_ev_uri, RDF.type, EO.Evidencia))
        g.add((csv_ev_uri, EO.rutaFuente, Literal(source_path, datatype=XSD.string)))
        g.add((csv_ev_uri, EO.localizador, Literal(f"row:{source_row}", datatype=XSD.string)))
        g.add((csv_ev_uri, EO.fechaConocimiento, Literal(known_at, datatype=XSD.dateTime)))
        g.add((csv_ev_uri, EO.fechaExtraccion, Literal(extracted_at, datatype=XSD.dateTime)))
        g.add((rev_uri, PROV.wasDerivedFrom, csv_ev_uri))

        evidences.append(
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
                "allowed_roles": ["Finanzas", "Compras"],
                "summary": f"{po_id} status={status} expected_at={expected_at} qty={qty} supplier={supplier_id}",
            }
        )

        # Attach supplier_eta_update.pdf (page 1) and email_supplier_v001_batch_terms.md ONLY if visible at cut_t!
        if po_id == "PO-DEMO-20261116" and status == "eta_updated":
            if "supplier_eta_update.pdf" in docs_by_name:
                d = docs_by_name["supplier_eta_update.pdf"]
                pdf_ev_id = f"ev-supplier-eta-update-p1-{cut_slug(canonical_cut)}"
                pdf_ev_uri = BV[pdf_ev_id]
                g.add((pdf_ev_uri, RDF.type, EO.Evidencia))
                g.add((pdf_ev_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
                g.add((pdf_ev_uri, EO.localizador, Literal("page:1", datatype=XSD.string)))
                g.add((pdf_ev_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
                g.add((pdf_ev_uri, EO.fechaExtraccion, Literal(d[4], datatype=XSD.dateTime)))
                g.add((rev_uri, PROV.wasDerivedFrom, pdf_ev_uri))
                evidences.append(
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
                        "allowed_roles": d[8].split(","),
                        "summary": "Aviso PDF del proveedor SUP-FILO (pag. 1): nueva ETA 2026-12-03T10:00:00Z para PO-DEMO-20261116.",
                    }
                )
            if "email_supplier_v001_batch_terms.md" in docs_by_name:
                d = docs_by_name["email_supplier_v001_batch_terms.md"]
                mail_ev_id = f"ev-email-supplier-v001-{cut_slug(canonical_cut)}"
                mail_ev_uri = BV[mail_ev_id]
                g.add((mail_ev_uri, RDF.type, EO.CorreoOperativo))
                g.add((mail_ev_uri, RDF.type, EO.Evidencia))
                g.add((mail_ev_uri, EO.rutaFuente, Literal(d[7], datatype=XSD.string)))
                g.add((mail_ev_uri, EO.localizador, Literal("section:body", datatype=XSD.string)))
                g.add((mail_ev_uri, EO.fechaConocimiento, Literal(d[3], datatype=XSD.dateTime)))
                g.add((mail_ev_uri, EO.fechaExtraccion, Literal(d[4], datatype=XSD.dateTime)))
                g.add(
                    (
                        mail_ev_uri,
                        EO.notaOperativa,
                        Literal("MOQ 150 uds y +4% costo unitario para lote diciembre V-001", datatype=XSD.string),
                    )
                )
                g.add((rev_uri, PROV.wasDerivedFrom, mail_ev_uri))
                evidences.append(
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
                        "allowed_roles": d[8].split(","),
                        "summary": "Correo operativo SUP-FILO: confirma ETA 2026-12-03 y advierte MOQ 150 uds y +4% costo en diciembre.",
                    }
                )

    return g, evidences


def build_and_publish_ontology(
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    cuts: tuple[str, ...] = (CUT_BEFORE, CUT_AFTER),
    extra_cut_builder: Any = None,
) -> OntologyPublishResult:
    """Build named graphs per cut in TriG, enforce blocking pySHACL validation, and publish to StoragePort + Postgres."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    duckdb_path = get_duckdb_path(cfg)
    silver_dir = cfg.resolve_cache_dir() / "silver"

    if not duckdb_path.exists():
        raise RuntimeError(f"DuckDB Gold database not found at {duckdb_path}. Run build_gold_dbt first.")

    ds = Dataset()
    _bind_prefixes(ds)

    ont_bytes = ONTOLOGY_TTL_PATH.read_bytes()
    shapes_bytes = SHAPES_TTL_PATH.read_bytes()

    all_evidences: list[dict[str, Any]] = []
    cut_counts: dict[str, int] = {}

    con = duckdb.connect(str(duckdb_path))
    try:
        for cut_t in cuts:
            canonical = normalize_cut(cut_t)
            cut_graph, evidences = _build_cut_graph_block1(con, canonical, silver_dir)
            try:
                from ecommerce_ontology_pipeline.ontology_cases_3a import extend_cut_graph_cases_3a
                evidences.extend(extend_cut_graph_cases_3a(con, canonical, cut_graph, silver_dir))
            except ImportError:
                pass
            try:
                from ecommerce_ontology_pipeline.ontology_cases_3b import extend_cut_graph_cases_3b
                evidences.extend(extend_cut_graph_cases_3b(con, canonical, cut_graph, silver_dir))
            except ImportError:
                pass
            if extra_cut_builder is not None:
                extra_evidences = extra_cut_builder(con, canonical, cut_graph, silver_dir)
                if extra_evidences:
                    evidences.extend(extra_evidences)

            # Blocking SHACL gate BEFORE adding to TriG or publishing!
            graph_uri = cut_graph_uri(canonical)
            conforms, report_text = validate_graph_shacl(cut_graph)
            with get_conn(cfg) as pg:
                with pg.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO ontology.shacl_validations (graph_uri, conforms, report_text)
                        VALUES (%s, %s, %s)
                        """,
                        (graph_uri, conforms, report_text),
                    )
            if not conforms:
                raise ShaclValidationError(
                    f"pySHACL blocked publication for {graph_uri}:\n{report_text}"
                )

            named = ds.graph(URIRef(graph_uri))
            for s, p, o in cut_graph:
                named.add((s, p, o))

            cut_counts[graph_uri] = len(cut_graph)
            all_evidences.extend(evidences)
    finally:
        con.close()

    # Write sanitized CSV/row evidence JSON payloads to evidencia container
    import json as _json

    for ev in all_evidences:
        if ev["path"].startswith("rows/"):
            payload = _json.dumps(
                {
                    "evidence_id": ev["evidence_id"],
                    "cut_t": ev["cut_t"],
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

    trig_bytes = ds.serialize(format="trig").encode("utf-8")
    trig_uri = store.write_bytes("gold", "ontology/brumaveta.trig", trig_bytes)
    ont_uri = store.write_bytes("gold", "ontology/ontologia.ttl", ont_bytes)
    shapes_uri = store.write_bytes("gold", "ontology/restricciones.ttl", shapes_bytes)

    # Also cache trig locally for fast RDFLib reads
    local_trig = cfg.resolve_cache_dir() / "gold" / "ontology" / "brumaveta.trig"
    local_trig.parent.mkdir(parents=True, exist_ok=True)
    local_trig.write_bytes(trig_bytes)

    with get_conn(cfg) as pg:
        with pg.cursor() as cur:
            for cut_t in cuts:
                canonical = normalize_cut(cut_t)
                g_uri = cut_graph_uri(canonical)
                cur.execute(
                    """
                    INSERT INTO ontology.graph_versions (
                        graph_uri, cut_t, ontology_version, trig_storage_uri,
                        ontology_ttl_uri, shapes_ttl_uri, triple_count, shacl_conforms
                    )
                    VALUES (%s, %s, '1.0.0', %s, %s, %s, %s, TRUE)
                    ON CONFLICT (graph_uri) DO UPDATE SET
                        trig_storage_uri = EXCLUDED.trig_storage_uri,
                        ontology_ttl_uri = EXCLUDED.ontology_ttl_uri,
                        shapes_ttl_uri = EXCLUDED.shapes_ttl_uri,
                        triple_count = EXCLUDED.triple_count,
                        shacl_conforms = TRUE,
                        published_at = NOW()
                    """,
                    (g_uri, canonical, trig_uri, ont_uri, shapes_uri, cut_counts[g_uri]),
                )
            for ev in all_evidences:
                cur.execute(
                    """
                    INSERT INTO ontology.evidence_index (
                        evidence_id, cut_t, container, path, source_path,
                        locator_type, row_number, page_number, section, sha256,
                        known_at, extracted_at, allowed_roles, summary
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (evidence_id) DO UPDATE SET
                        path = EXCLUDED.path,
                        sha256 = EXCLUDED.sha256,
                        allowed_roles = EXCLUDED.allowed_roles,
                        summary = EXCLUDED.summary
                    """,
                    (
                        ev["evidence_id"],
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
                        ev["allowed_roles"],
                        ev["summary"],
                    ),
                )

    return OntologyPublishResult(
        trig_uri=trig_uri,
        ontology_ttl_uri=ont_uri,
        shapes_ttl_uri=shapes_uri,
        cuts_published=cut_counts,
        evidence_count=len(all_evidences),
    )
