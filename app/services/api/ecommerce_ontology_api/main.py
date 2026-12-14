from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from ecommerce_ontology_api.graph_view import build_instances_graph, build_schema_graph
from ecommerce_ontology_core.auth import AuthError, get_auth_provider
from ecommerce_ontology_core.db import get_conn, get_latest_published_cut, run_migrations
from ecommerce_ontology_core.graph_store import age_graph_name_for_tenant
from ecommerce_ontology_core.models import (
    AgentMode,
    SessionContext,
    normalize_cut,
)
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import get_storage
from ecommerce_ontology_worker.policy import AccessDeniedError, AccessGateContext, record_access_denial
from ecommerce_ontology_worker.tools import execute_evidence_lookup

WEB_DIR = Path(__file__).resolve().parents[1] / "web"

app = FastAPI(
    title="Ecommerce Ontology · Company Brain API · Taller Brumaveta",
    version="3.0.0",
    description="API FastAPI desacoplada sobre cola PostgreSQL, Gold Parquet en Azurite/Blob y grafo unico por tenant en PostgreSQL + Apache AGE (SCD Tipo 2) + PROV-O.",
)


@app.on_event("startup")
def _startup() -> None:
    cfg = get_settings()
    run_migrations(cfg)
    get_storage(cfg).ensure_containers()


def get_session(request: Request) -> SessionContext:
    cfg = get_settings()
    auth = get_auth_provider(cfg)
    try:
        return auth.authenticate(request.headers)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class CreateQueryRequest(BaseModel):
    question: str = Field(..., min_length=2)
    cut_t: str | None = Field(default=None)
    as_of: str | None = Field(default=None)
    mode: AgentMode = Field(default="ontologia")
    provider: str | None = Field(default=None)
    model: str | None = Field(default=None)
    idempotency_key: str | None = Field(default=None)


class CreateProposalRequest(BaseModel):
    cut_t: str | None = Field(default=None)
    as_of: str | None = Field(default=None)
    title: str = Field(..., min_length=3)
    description: str = Field(..., min_length=3)
    evidence_ids: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class ProposalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


@app.get("/", response_class=HTMLResponse)
def demo_ui() -> HTMLResponse:
    index_path = WEB_DIR / "index.html"
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.get("/graph", response_class=HTMLResponse)
def graph_ui() -> HTMLResponse:
    graph_path = WEB_DIR / "graph.html"
    return HTMLResponse(content=graph_path.read_text(encoding="utf-8"))


@app.get("/report", response_class=HTMLResponse)
def report_ui() -> HTMLResponse:
    report_path = WEB_DIR / "report.html"
    if not report_path.exists():
        return HTMLResponse(
            content="<html><body style='font-family:sans-serif;background:#070b16;color:#e8effa;padding:32px'><h1>Reporte v2 en preparación</h1><p>Las corridas previas de v1 fueron eliminadas. Ejecuta <code>run-experiment</code> v2 para publicar el reporte justo.</p></body></html>",
            status_code=200,
        )
    return HTMLResponse(content=report_path.read_text(encoding="utf-8"))


@app.get("/api/ontology/graph")
def get_ontology_graph(
    request: Request,
    view: Literal["instances", "schema"] = Query(default="instances"),
    scope: Literal["focus", "full", "delta", "schema"] = Query(default="focus"),
    cut_t: str | None = Query(default=None),
    as_of: str | None = Query(default=None),
    role: str | None = Query(default=None),
    store_id: str | None = Query(default=None),
) -> dict[str, Any]:
    headers = dict(request.headers)
    if role and "x-ontology-role" not in {k.lower() for k in headers}:
        headers["X-Ontology-Role"] = role
    if store_id and "x-ontology-store" not in {k.lower() for k in headers}:
        headers["X-Ontology-Store"] = store_id
    cfg = get_settings()
    try:
        session = get_auth_provider(cfg).authenticate(headers)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if view == "schema":
        return build_schema_graph()

    store = get_storage(cfg)
    inst_scope: Literal["focus", "full", "delta"] = scope if scope in ("focus", "full", "delta") else "focus"
    return build_instances_graph(
        cfg,
        store,
        cut_t=cut_t,
        as_of=as_of,
        role=session.role,
        scope=inst_scope,
        store_id=session.store_id,
    )


@app.get("/health")
def health() -> dict[str, Any]:
    cfg = get_settings()
    db_ok = False
    storage_ok = False
    try:
        with get_conn(cfg) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                db_ok = cur.fetchone()["ok"] == 1
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Postgres unhealthy: {exc}") from exc

    try:
        store = get_storage(cfg)
        store.ensure_containers()
        storage_ok = True
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Storage unhealthy: {exc}") from exc

    return {
        "status": "ok",
        "postgres": db_ok,
        "storage": storage_ok,
        "storage_backend": cfg.storage_backend,
        "llm_provider": cfg.llm_provider,
        "auth_mode": cfg.auth_mode,
    }


@app.get("/api/cuts")
def list_cuts(session: SessionContext = Depends(get_session)) -> dict[str, Any]:
    cfg = get_settings()
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT graph_uri, cut_t, ontology_version, triple_count, shacl_conforms, published_at
                FROM ontology.graph_versions
                ORDER BY cut_t ASC
                """
            )
            graphs = [
                {
                    **dict(r),
                    "published_at": r["published_at"].isoformat() if r["published_at"] else None,
                }
                for r in cur.fetchall()
            ]
            cur.execute(
                """
                SELECT layer, dataset_name, version, row_count, published_at
                FROM catalog.published_datasets
                WHERE layer = 'gold'
                ORDER BY dataset_name ASC
                """
            )
            gold_datasets = [
                {
                    **dict(r),
                    "published_at": r["published_at"].isoformat() if r["published_at"] else None,
                }
                for r in cur.fetchall()
            ]
    latest_cut = get_latest_published_cut(cfg, session.store_id)
    return {
        "store_id": session.store_id,
        "tenant_graph": age_graph_name_for_tenant(session.store_id),
        "latest_cut_t": latest_cut,
        "role": session.role,
        "graphs": graphs,
        "gold_datasets": gold_datasets,
    }


@app.post("/api/queries")
def create_query_job(
    body: CreateQueryRequest,
    session: SessionContext = Depends(get_session),
) -> dict[str, Any]:
    cfg = get_settings()
    raw_as_of = body.as_of if body.as_of is not None else body.cut_t
    is_current = raw_as_of is None or not str(raw_as_of).strip() or str(raw_as_of).strip().lower() in ("latest", "current", "now", "hoy")
    stored_cut = "latest" if is_current else normalize_cut(str(raw_as_of))
    provider = (body.provider or cfg.llm_provider).strip().lower()
    if body.model:
        model = body.model
    elif provider == "anthropic":
        model = cfg.anthropic_model
    elif provider == "gemini":
        model = cfg.gemini_model
    elif provider == "azure_foundry":
        model = cfg.azure_foundry_deployment
    elif provider == "vertex":
        model = cfg.vertex_model
    elif provider == "vercel":
        model = cfg.vercel_ai_gateway_model
    else:
        model = cfg.llm_model

    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            if body.idempotency_key:
                cur.execute(
                    "SELECT job_id, status FROM harness.jobs WHERE idempotency_key = %s AND store_id = %s",
                    (body.idempotency_key, session.store_id),
                )
                existing = cur.fetchone()
                if existing:
                    return {
                        "job_id": existing["job_id"],
                        "status": existing["status"],
                        "idempotent_replay": True,
                    }

            job_id = f"job-{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO harness.jobs (
                    job_id, idempotency_key, store_id, user_id, role, cut_t,
                    mode, provider, model, question, status, events_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued', '[{"type":"queued"}]'::jsonb)
                """,
                (
                    job_id,
                    body.idempotency_key,
                    session.store_id,
                    session.user_id,
                    session.role,
                    stored_cut,
                    body.mode,
                    provider,
                    model,
                    body.question,
                ),
            )
            cur.execute(
                """
                INSERT INTO harness.credit_ledger (store_id, job_id, delta, reason)
                VALUES (%s, %s, -1, 'reserve_query_job')
                """,
                (session.store_id, job_id),
            )

    return {"job_id": job_id, "status": "queued", "idempotent_replay": False}


@app.get("/api/queries/{job_id}")
def get_query_job(
    job_id: str,
    session: SessionContext = Depends(get_session),
) -> dict[str, Any]:
    cfg = get_settings()
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM harness.jobs WHERE job_id = %s AND store_id = %s",
                (job_id, session.store_id),
            )
            row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado para esta tienda.")
    if row["role"] != session.role:
        reason = f"Rol '{session.role}' no autorizado para leer el trabajo '{job_id}' perteneciente al rol '{row['role']}'."
        record_access_denial(cfg, session.store_id, session.user_id, session.role, row["cut_t"], f"job:{job_id}", reason)
        raise HTTPException(status_code=403, detail=reason)
    return {
        "job_id": row["job_id"],
        "store_id": row["store_id"],
        "role": row["role"],
        "cut_t": row["cut_t"],
        "mode": row["mode"],
        "provider": row["provider"],
        "model": row["model"],
        "question": row["question"],
        "status": row["status"],
        "events": row["events_json"],
        "result": row["result_json"],
        "error_message": row["error_message"],
        "tokens_used": row["tokens_used"],
        "latency_ms": row["latency_ms"],
    }


@app.get("/api/queries/{job_id}/stream")
async def stream_query_job(
    job_id: str,
    request: Request,
    role: str | None = Query(default=None),
    store_id: str | None = Query(default=None),
) -> EventSourceResponse:
    # Support EventSource (which cannot set custom headers in browsers) via query params OR standard headers
    headers = dict(request.headers)
    if role and "x-ontology-role" not in {k.lower() for k in headers}:
        headers["X-Ontology-Role"] = role
    if store_id and "x-ontology-store" not in {k.lower() for k in headers}:
        headers["X-Ontology-Store"] = store_id
    cfg = get_settings()
    try:
        session = get_auth_provider(cfg).authenticate(headers)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    # Re-validate job existence and role ownership BEFORE opening SSE stream
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT role, cut_t FROM harness.jobs WHERE job_id = %s AND store_id = %s",
                (job_id, session.store_id),
            )
            meta_row = cur.fetchone()
    if not meta_row:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado para esta tienda.")
    if meta_row["role"] != session.role:
        reason = f"Rol '{session.role}' no autorizado para escuchar el stream del trabajo '{job_id}' perteneciente al rol '{meta_row['role']}'."
        record_access_denial(cfg, session.store_id, session.user_id, session.role, meta_row["cut_t"], f"job_stream:{job_id}", reason)
        raise HTTPException(status_code=403, detail=reason)

    async def _gen():
        sent_count = 0
        for _ in range(120):
            if await request.is_disconnected():
                break
            with get_conn(cfg) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT status, events_json, result_json, error_message, tokens_used, latency_ms FROM harness.jobs WHERE job_id = %s AND store_id = %s",
                        (job_id, session.store_id),
                    )
                    row = cur.fetchone()
            if not row:
                yield {"event": "error", "data": json.dumps({"detail": "job_not_found"})}
                break

            events = list(row["events_json"] or [])
            while sent_count < len(events):
                yield {"event": "progress", "data": json.dumps(events[sent_count], ensure_ascii=False)}
                sent_count += 1

            if row["status"] in ("completed", "denied", "failed"):
                yield {
                    "event": "final",
                    "data": json.dumps(
                        {
                            "job_id": job_id,
                            "status": row["status"],
                            "result": row["result_json"],
                            "error_message": row["error_message"],
                            "tokens_used": row["tokens_used"],
                            "latency_ms": row["latency_ms"],
                        },
                        ensure_ascii=False,
                    ),
                }
                break
            await asyncio.sleep(0.2)

    return EventSourceResponse(_gen())


@app.get("/api/evidence/{evidence_id}")
def get_evidence(
    evidence_id: str,
    cut_t: str | None = Query(default=None),
    as_of: str | None = Query(default=None),
    session: SessionContext = Depends(get_session),
) -> dict[str, Any]:
    cfg = get_settings()
    store = get_storage(cfg)
    raw_as_of = as_of if as_of is not None else cut_t
    is_current = raw_as_of is None or not str(raw_as_of).strip() or str(raw_as_of).strip().lower() in ("latest", "current", "now", "hoy")
    effective_cut = get_latest_published_cut(cfg, session.store_id) if is_current else normalize_cut(str(raw_as_of))
    gate = AccessGateContext(
        store_id=session.store_id,
        user_id=session.user_id,
        role=session.role,
        cut_t=effective_cut,
        mode="ontologia",
        use_current_state=is_current,
    )
    try:
        res = execute_evidence_lookup(gate, cfg, store, evidence_id)
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if res.get("status") != "ok":
        raise HTTPException(status_code=404, detail=res.get("reason", "Evidencia no encontrada"))
    return res


@app.post("/api/proposals")
def create_proposal(
    body: CreateProposalRequest,
    session: SessionContext = Depends(get_session),
) -> dict[str, Any]:
    cfg = get_settings()
    proposal_id = f"prop-{uuid.uuid4().hex[:10]}"
    raw_as_of = body.as_of if body.as_of is not None else body.cut_t
    canonical_cut = (
        get_latest_published_cut(cfg, session.store_id)
        if (raw_as_of is None or not str(raw_as_of).strip() or str(raw_as_of).strip().lower() in ("latest", "current", "now", "hoy"))
        else normalize_cut(str(raw_as_of))
    )
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO harness.action_proposals (
                    proposal_id, store_id, role, cut_t, title, description,
                    status, evidence_ids, payload
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'proposed', %s::jsonb, %s::jsonb)
                """,
                (
                    proposal_id,
                    session.store_id,
                    session.role,
                    canonical_cut,
                    body.title,
                    body.description,
                    json.dumps(body.evidence_ids, ensure_ascii=False),
                    json.dumps(body.payload, ensure_ascii=False),
                ),
            )
    return {"proposal_id": proposal_id, "status": "proposed", "store_id": session.store_id}


@app.get("/api/proposals")
def list_proposals(session: SessionContext = Depends(get_session)) -> dict[str, Any]:
    cfg = get_settings()
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT proposal_id, store_id, role, cut_t, title, description, status, evidence_ids, decided_by, created_at
                FROM harness.action_proposals
                WHERE store_id = %s
                ORDER BY created_at DESC
                LIMIT 50
                """,
                (session.store_id,),
            )
            rows = [
                {**dict(r), "created_at": r["created_at"].isoformat()}
                for r in cur.fetchall()
            ]
    return {"proposals": rows}


@app.post("/api/proposals/{proposal_id}/decision")
def decide_proposal(
    proposal_id: str,
    body: ProposalDecisionRequest,
    session: SessionContext = Depends(get_session),
) -> dict[str, Any]:
    cfg = get_settings()
    if session.role not in ("Finanzas", "Compras"):
        raise HTTPException(status_code=403, detail="Solo Finanzas o Compras pueden aprobar o rechazar propuestas.")
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE harness.action_proposals
                SET status = %s, decided_by = %s, updated_at = NOW()
                WHERE proposal_id = %s AND store_id = %s
                RETURNING proposal_id, status, decided_by
                """,
                (body.decision, session.user_id, proposal_id, session.store_id),
            )
            updated = cur.fetchone()
    if not updated:
        raise HTTPException(status_code=404, detail="Propuesta no encontrada.")
    return dict(updated)


@app.get("/api/audit/denials")
def list_denials(session: SessionContext = Depends(get_session)) -> dict[str, Any]:
    if session.role != "Finanzas":
        raise HTTPException(status_code=403, detail="Bitacora de denegaciones restringida a Finanzas.")
    cfg = get_settings()
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, store_id, user_id, role, cut_t, attempted_resource, reason, created_at
                FROM harness.access_denials
                WHERE store_id = %s
                ORDER BY created_at DESC
                LIMIT 30
                """,
                (session.store_id,),
            )
            rows = [
                {**dict(r), "created_at": r["created_at"].isoformat()}
                for r in cur.fetchall()
            ]
    return {"denials": rows}
