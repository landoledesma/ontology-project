from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import psycopg

from ecommerce_ontology_core.graph_store import PostgresAgeGraphStore, is_version_active
from ecommerce_ontology_core.models import DEFAULT_STORE_ID, normalize_cut


class GraphValidationError(RuntimeError):
    """Raised when a candidate Apache AGE batch fails blocking SQL/openCypher validation."""


@dataclass
class GraphValidationResult:
    graph_name: str
    cut_t: str
    conforms: bool
    rules_checked: int
    violations: list[dict[str, Any]] = field(default_factory=list)
    report_text: str = ""


_EVIDENCE_REQUIRED_LABELS: frozenset[str] = frozenset(
    {
        "RevisionETA",
        "Reembolso",
        "RecargoRuta",
        "FacturaProveedor",
        "DisputaCargo3PL",
        "CargoFleteRetorno",
        "EstimacionLiquidacion",
        "HipotesisExperimento",
    }
)


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def validate_age_graph_in_tx(
    conn: psycopg.Connection,
    graph_name: str,
    cut_t: str,
    graph_store: PostgresAgeGraphStore | None = None,
    *,
    store_id: str = DEFAULT_STORE_ID,
) -> GraphValidationResult:
    """Execute blocking declarative SQL + openCypher integrity rules over the active SCD2 slice at cut_t
    inside the caller's open transaction.

    Rules enforced:
    0. SCD Type 2 uniqueness: at most 1 active version per node_id at cut_t, and no active node has known_at > cut_t.
    1. Every active OrdenCompra has exactly 1 active RevisionETA via REVISION_ACTUAL with a single llegadaPrevista,
       and links to 1 Variante (REPONE_VARIANTE) and 1 GrupoStock (DESTINO_GRUPO_STOCK).
    2. Every active RevisionETA, Reembolso, RecargoRuta, FacturaProveedor, DisputaCargo3PL, CargoFleteRetorno,
       EstimacionLiquidacion, and HipotesisExperimento has >= 1 active WAS_DERIVED_FROM edge to an Evidencia/CorreoOperativo.
    3. No active Evidencia/CorreoOperativo has fechaConocimiento > cut_t or fechaExtraccion > cut_t,
       and all declare non-empty rutaFuente and localizador.
    4. Referential integrity: every active Evidencia/CorreoOperativo node_id in AGE exists in ontology.evidence_index
       for the same store_id with known_at <= cut_t and extracted_at <= cut_t (deduplicated across batches).
    5. Domain invariants (SHACL parity): no prorated RecargoRuta->Pedido, EstimacionLiquidacion != DepositoBancario,
       CargoFleteRetorno != Reembolso, DisputaCargo3PL monto > 0 + Tarifario3PL, HipotesisExperimento requires human approval.
    """
    store = graph_store or PostgresAgeGraphStore()
    canonical_cut = normalize_cut(cut_t)
    cut_dt = _parse_iso_dt(canonical_cut)
    assert cut_dt is not None

    # Read live in-transaction AGE single-tenant graph via openCypher
    v_rows = store.run_cypher(conn, graph_name, "MATCH (n) RETURN n", ["n"])
    e_rows = store.run_cypher(
        conn,
        graph_name,
        "MATCH (a)-[r]->(b) RETURN a.version_id, a.node_id, type(r), b.version_id, b.node_id, r",
        ["src_vid", "src_nid", "etype", "dst_vid", "dst_nid", "r"],
    )

    violations: list[dict[str, Any]] = []
    rules_checked = 6

    nodes_by_id: dict[str, dict[str, Any]] = {}
    active_vids: set[str] = set()
    for vr in v_rows:
        v = vr.get("n")
        if not isinstance(v, dict):
            continue
        raw_props = dict(v.get("properties") or {})
        if raw_props.get("store_id") and raw_props.get("store_id") != store_id:
            continue
        if not is_version_active(raw_props, canonical_cut):
            continue
        nd = store._vertex_to_dict(v)
        nid = nd["node_id"]
        if nid in nodes_by_id:
            violations.append(
                {
                    "rule": "scd2_single_active_version",
                    "node_id": nid,
                    "message": f"Integridad SCD2 violada: node_id '{nid}' tiene mas de una version activa al {canonical_cut}.",
                }
            )
        nodes_by_id[nid] = nd
        active_vids.add(nd["version_id"])

        # Check node known_at <= batch_as_of
        kn_dt = _parse_iso_dt(nd.get("known_at"))
        if kn_dt is not None and kn_dt > cut_dt:
            violations.append(
                {
                    "rule": "node_no_future_leak",
                    "node_id": nid,
                    "message": f"Fuga temporal bloqueada: nodo '{nid}' tiene known_at={nd.get('known_at')} > {canonical_cut}.",
                }
            )

    outgoing: dict[str, list[tuple[str, str]]] = {}
    active_edges_count = 0
    for er in e_rows:
        r_obj = er.get("r")
        if not isinstance(r_obj, dict):
            continue
        eprops = dict(r_obj.get("properties") or {})
        src_vid = str(er.get("src_vid") or "")
        dst_vid = str(er.get("dst_vid") or "")
        if src_vid not in active_vids or dst_vid not in active_vids:
            continue
        if not is_version_active(eprops, canonical_cut):
            continue
        src = str(er.get("src_nid") or "")
        etype = str(er.get("etype") or "")
        dst = str(er.get("dst_nid") or "")
        outgoing.setdefault(src, []).append((etype, dst))
        active_edges_count += 1

    def _is_evidence_node(nd: dict[str, Any]) -> bool:
        return nd["label"] in ("Evidencia", "CorreoOperativo") or "Evidencia" in nd.get("extra_labels", [])

    # --- RULE 1: OrdenCompra cardinality & RevisionETA integrity ---
    for nid, nd in nodes_by_id.items():
        if nd["label"] == "OrdenCompra":
            outs = outgoing.get(nid, [])
            revs = [
                dst
                for et, dst in outs
                if et == "REVISION_ACTUAL" and dst in nodes_by_id and nodes_by_id[dst]["label"] == "RevisionETA"
            ]
            vars_linked = [dst for et, dst in outs if et == "REPONE_VARIANTE"]
            pools_linked = [dst for et, dst in outs if et == "DESTINO_GRUPO_STOCK"]
            if len(revs) != 1:
                violations.append(
                    {
                        "rule": "orden_compra_single_revision_eta",
                        "node_id": nid,
                        "message": f"OrdenCompra '{nid}' debe tener exactamente 1 RevisionETA vigente al {canonical_cut} (encontradas: {len(revs)}).",
                    }
                )
            if len(vars_linked) != 1:
                violations.append(
                    {
                        "rule": "orden_compra_single_variante",
                        "node_id": nid,
                        "message": f"OrdenCompra '{nid}' debe enlazar exactamente a 1 Variante (encontradas: {len(vars_linked)}).",
                    }
                )
            if len(pools_linked) != 1:
                violations.append(
                    {
                        "rule": "orden_compra_single_grupo_stock",
                        "node_id": nid,
                        "message": f"OrdenCompra '{nid}' debe enlazar exactamente a 1 GrupoStock (encontrados: {len(pools_linked)}).",
                    }
                )
        elif nd["label"] == "RevisionETA":
            eta = nd["properties"].get("llegadaPrevista")
            if not eta or isinstance(eta, list) or _parse_iso_dt(str(eta)) is None:
                violations.append(
                    {
                        "rule": "revision_eta_single_llegada_prevista",
                        "node_id": nid,
                        "message": f"RevisionETA '{nid}' debe tener exactamente una llegadaPrevista ISO-8601 valida (actual: {eta!r}).",
                    }
                )
            known = nd["properties"].get("fechaConocimiento")
            if not known or _parse_iso_dt(str(known)) is None:
                violations.append(
                    {
                        "rule": "revision_eta_fecha_conocimiento",
                        "node_id": nid,
                        "message": f"RevisionETA '{nid}' debe registrar fechaConocimiento valida.",
                    }
                )

    # --- RULE 2: Mandatory WAS_DERIVED_FROM -> Evidencia ---
    for nid, nd in nodes_by_id.items():
        if nd["label"] in _EVIDENCE_REQUIRED_LABELS:
            outs = outgoing.get(nid, [])
            ev_targets = [
                dst
                for et, dst in outs
                if et == "WAS_DERIVED_FROM" and dst in nodes_by_id and _is_evidence_node(nodes_by_id[dst])
            ]
            if len(ev_targets) < 1:
                violations.append(
                    {
                        "rule": "mandatory_prov_evidence",
                        "node_id": nid,
                        "label": nd["label"],
                        "message": f"{nd['label']} '{nid}' no puede publicarse sin al menos una arista WAS_DERIVED_FROM hacia un nodo Evidencia.",
                    }
                )

    # --- RULE 3: No future evidence leak & required locator fields ---
    evidence_node_ids: list[str] = []
    for nid, nd in nodes_by_id.items():
        if not _is_evidence_node(nd):
            continue
        evidence_node_ids.append(nid)
        props = nd["properties"]
        if not str(props.get("rutaFuente") or "").strip():
            violations.append(
                {
                    "rule": "evidence_required_fields",
                    "node_id": nid,
                    "message": f"Evidencia '{nid}' debe incluir rutaFuente.",
                }
            )
        if not str(props.get("localizador") or "").strip():
            violations.append(
                {
                    "rule": "evidence_required_fields",
                    "node_id": nid,
                    "message": f"Evidencia '{nid}' debe incluir localizador verificable.",
                }
            )
        kn_dt = _parse_iso_dt(props.get("fechaConocimiento"))
        ext_dt = _parse_iso_dt(props.get("fechaExtraccion")) if props.get("fechaExtraccion") else None
        if kn_dt is None:
            violations.append(
                {
                    "rule": "evidence_no_future_leak",
                    "node_id": nid,
                    "message": f"Evidencia '{nid}' debe declarar fechaConocimiento ISO-8601 valida.",
                }
            )
        elif kn_dt > cut_dt:
            violations.append(
                {
                    "rule": "evidence_no_future_leak",
                    "node_id": nid,
                    "message": f"Fuga temporal bloqueada: Evidencia '{nid}' tiene known_at={props.get('fechaConocimiento')} > cut_t={canonical_cut}.",
                }
            )
        if ext_dt is not None and ext_dt > cut_dt:
            violations.append(
                {
                    "rule": "evidence_no_future_leak",
                    "node_id": nid,
                    "message": f"Fuga temporal bloqueada: Evidencia '{nid}' tiene extracted_at={props.get('fechaExtraccion')} > cut_t={canonical_cut}.",
                }
            )

    # --- RULE 4: Referential integrity against deduplicated PostgreSQL ontology.evidence_index ---
    if evidence_node_ids:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT evidence_id, store_id, known_at, extracted_at
                FROM ontology.evidence_index
                WHERE evidence_id = ANY(%s)
                  AND store_id = %s
                """,
                (evidence_node_ids, store_id),
            )
            idx_rows = {r["evidence_id"]: r for r in cur.fetchall()}

        for ev_id in evidence_node_ids:
            row = idx_rows.get(ev_id)
            if row is None:
                violations.append(
                    {
                        "rule": "evidence_referential_integrity",
                        "node_id": ev_id,
                        "message": f"Integridad referencial rota: Evidencia '{ev_id}' en AGE no existe en ontology.evidence_index para store_id={store_id}.",
                    }
                )
            elif row["known_at"] > cut_dt or row["extracted_at"] > cut_dt:
                violations.append(
                    {
                        "rule": "evidence_no_future_leak_index",
                        "node_id": ev_id,
                        "message": f"Evidencia '{ev_id}' en evidence_index excede batch_as_of={canonical_cut}.",
                    }
                )

    # --- RULE 5: Domain invariants (SHACL parity for Cases 3A & 3B) ---
    for nid, nd in nodes_by_id.items():
        lbl = nd["label"]
        props = nd["properties"]
        extras = set(nd.get("extra_labels") or [])
        outs = outgoing.get(nid, [])

        if lbl == "RecargoRuta":
            if any(et == "REFIERE_PEDIDO" for et, _ in outs):
                violations.append(
                    {
                        "rule": "no_prorated_surcharge",
                        "node_id": nid,
                        "message": f"RecargoRuta '{nid}' no puede prorratearse ni enlazarse a un Pedido (REFIERE_PEDIDO prohibido).",
                    }
                )
        elif lbl == "EstimacionLiquidacion":
            if "DepositoBancario" in extras or props.get("esEstimacion") is False:
                violations.append(
                    {
                        "rule": "estimate_not_bank_deposit",
                        "node_id": nid,
                        "message": f"EstimacionLiquidacion '{nid}' nunca puede clasificarse como DepositoBancario ni tener esEstimacion=false.",
                    }
                )
        elif lbl == "CargoFleteRetorno":
            if "Reembolso" in extras:
                violations.append(
                    {
                        "rule": "return_freight_not_refund",
                        "node_id": nid,
                        "message": f"CargoFleteRetorno '{nid}' es disjunto de Reembolso.",
                    }
                )
        elif lbl == "DisputaCargo3PL":
            amt = props.get("montoDisputableUsdCents")
            if not isinstance(amt, (int, float)) or amt <= 0:
                violations.append(
                    {
                        "rule": "dispute_positive_amount",
                        "node_id": nid,
                        "message": f"DisputaCargo3PL '{nid}' debe tener montoDisputableUsdCents > 0 (actual: {amt!r}).",
                    }
                )
            if not any(et == "RESPALDADA_EN_TARIFARIO" for et, _ in outs):
                violations.append(
                    {
                        "rule": "dispute_requires_rate_card",
                        "node_id": nid,
                        "message": f"DisputaCargo3PL '{nid}' debe enlazarse a Tarifario3PL via RESPALDADA_EN_TARIFARIO.",
                    }
                )
        elif lbl == "HipotesisExperimento":
            if props.get("requiereAprobacionHumana") is not True:
                violations.append(
                    {
                        "rule": "hypothesis_requires_human_approval",
                        "node_id": nid,
                        "message": f"HipotesisExperimento '{nid}' debe declarar requiereAprobacionHumana=true.",
                    }
                )

    conforms = len(violations) == 0
    if conforms:
        report_text = (
            f"Validation Report (PostgreSQL + Apache AGE · Single-Tenant SCD2)\n"
            f"Graph: {graph_name} | Store: {store_id} | Batch As-Of: {canonical_cut}\n"
            f"Conforms: True | Rules Checked: {rules_checked} | Active Nodes: {len(nodes_by_id)} | Active Edges: {active_edges_count}"
        )
    else:
        lines = [
            "Validation Report (PostgreSQL + Apache AGE · Single-Tenant SCD2)",
            f"Graph: {graph_name} | Store: {store_id} | Batch As-Of: {canonical_cut}",
            f"Conforms: False | Violations: {len(violations)}",
        ]
        for v in violations:
            lines.append(f"- [{v['rule']}] ({v.get('node_id', '')}): {v['message']}")
        report_text = "\n".join(lines)

    return GraphValidationResult(
        graph_name=graph_name,
        cut_t=canonical_cut,
        conforms=conforms,
        rules_checked=rules_checked,
        violations=violations,
        report_text=report_text,
    )


def record_graph_validation(
    conn: psycopg.Connection,
    result: GraphValidationResult,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ontology.graph_validations (
                graph_name, cut_t, conforms, rules_checked, violations_json, report_text
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            """,
            (
                result.graph_name,
                result.cut_t,
                result.conforms,
                result.rules_checked,
                json.dumps(result.violations, ensure_ascii=False),
                result.report_text,
            ),
        )
