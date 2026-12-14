from __future__ import annotations

import json
import os
import time
import uuid
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE

API_BASE_URL = os.environ.get("ECOM_ONTOLOGY_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _headers(role: str, store: str = "taller-brumaveta", user: str | None = None) -> dict[str, str]:
    return {
        "X-Ontology-Role": role,
        "X-Ontology-Store": store,
        "X-Ontology-User": user or f"e2e-{role.lower()}",
    }


def _submit_and_wait_sse(
    client: httpx.Client,
    *,
    role: str,
    cut_t: str,
    question: str,
    mode: str = "ontologia",
    idempotency_key: str | None = None,
) -> tuple[dict, list[dict]]:
    payload = {
        "question": question,
        "cut_t": cut_t,
        "mode": mode,
        "provider": "mock",
    }
    if idempotency_key:
        payload["idempotency_key"] = idempotency_key

    resp = client.post("/api/queries", headers=_headers(role), json=payload)
    assert resp.status_code == 200, resp.text
    created = resp.json()
    job_id = created["job_id"]

    # Consume SSE stream until final event
    events: list[dict] = []
    final_payload: dict | None = None
    with client.stream(
        "GET",
        f"/api/queries/{job_id}/stream",
        params={"role": role, "store_id": "taller-brumaveta"},
        timeout=30.0,
    ) as stream_resp:
        assert stream_resp.status_code == 200
        current_event = "message"
        for line in stream_resp.iter_lines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                raw_data = line.split(":", 1)[1].strip()
                parsed = json.loads(raw_data)
                if current_event == "progress":
                    events.append(parsed)
                elif current_event == "final":
                    final_payload = parsed
                    break

    assert final_payload is not None, f"SSE stream ended without final event for job {job_id}"
    return final_payload, events


@pytest.fixture(scope="module")
def http_client():
    # Wait briefly if API container just booted
    deadline = time.time() + 20.0
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{API_BASE_URL}/health", timeout=3.0)
            if r.status_code == 200:
                break
        except Exception as exc:
            last_err = exc
        time.sleep(0.5)
    else:
        pytest.fail(f"API container not healthy at {API_BASE_URL}/health: {last_err}")

    with httpx.Client(base_url=API_BASE_URL, timeout=30.0) as client:
        yield client


def test_01_health_ui_and_published_cuts(http_client: httpx.Client):
    h = http_client.get("/health")
    assert h.status_code == 200
    body = h.json()
    assert body["status"] == "ok"
    assert body["postgres"] is True
    assert body["storage"] is True

    # Lightweight HTML demo UI served at /
    ui = http_client.get("/")
    assert ui.status_code == 200
    assert "Ecommerce Ontology · Company Brain" in ui.text
    assert "/api/queries" in ui.text

    # Unauthenticated request rejected (401)
    unauth = http_client.get("/api/cuts")
    assert unauth.status_code == 401

    # Published cuts & SHACL conformance
    cuts = http_client.get("/api/cuts", headers=_headers("Finanzas"))
    assert cuts.status_code == 200
    data = cuts.json()
    assert len(data["graphs"]) == 2
    assert all(g["shacl_conforms"] is True for g in data["graphs"])
    assert len(data["gold_datasets"]) >= 17

    # Interactive Neo4j-style Ontology Graph Explorer UI & API (schema + bitemporal instances + RBAC)
    g_ui = http_client.get("/graph")
    assert g_ui.status_code == 200
    assert "vis-network" in g_ui.text

    g_schema = http_client.get("/api/ontology/graph", params={"view": "schema"}, headers=_headers("Finanzas"))
    assert g_schema.status_code == 200
    assert g_schema.json()["backend"] == "postgresql_apache_age"
    assert g_schema.json()["stats"]["node_count"] >= 20

    g_1830 = http_client.get(
        "/api/ontology/graph",
        params={"view": "instances", "scope": "focus", "cut_t": CUT_AFTER},
        headers=_headers("Finanzas"),
    )
    assert g_1830.status_code == 200
    assert g_1830.json()["backend"] == "postgresql_apache_age"
    assert g_1830.json()["stats"]["delta_new_nodes"] >= 5

    g_sop = http_client.get(
        "/api/ontology/graph",
        params={"view": "instances", "scope": "full", "cut_t": CUT_AFTER},
        headers=_headers("Soporte"),
    )
    assert g_sop.status_code == 200
    sop_types = {n["type"] for n in g_sop.json()["nodes"]}
    assert "FacturaProveedor" not in sop_types
    assert "CuentaContable" not in sop_types


def test_02_e2e_compras_v001_both_cuts_sse_and_evidence_revalidation(http_client: httpx.Client):
    q = "¿Qué cambió para la variante V-001 en FBA-US, cuál es su stock vendible, cobertura y ETA de PO-DEMO-20261116?"

    # Cut 14:00 via queue + containerized worker + SSE
    idem_key = f"e2e-idem-{uuid.uuid4().hex[:8]}"
    fin14, ev14 = _submit_and_wait_sse(http_client, role="Compras", cut_t=CUT_BEFORE, question=q, idempotency_key=idem_key)
    assert fin14["status"] == "completed"
    assert len(ev14) >= 2
    res14 = fin14["result"]
    assert res14["metrics"]["cobertura_dias"]["available"] == 139
    assert Decimal(f"{res14['metrics']['cobertura_dias']['coverage_days']:.2f}") == Decimal("20.70")
    assert res14["metrics"]["reposicion_abierta"]["expected_at"] == "2026-11-27T10:00:00Z"
    assert "supplier_eta_update.pdf" not in json.dumps(res14)

    # Idempotency replay returns same job_id
    replay = http_client.post(
        "/api/queries",
        headers=_headers("Compras"),
        json={"question": q, "cut_t": CUT_BEFORE, "mode": "ontologia", "provider": "mock", "idempotency_key": idem_key},
    )
    assert replay.status_code == 200
    assert replay.json()["job_id"] == fin14["job_id"]
    assert replay.json()["idempotent_replay"] is True

    # Cut 18:30 via queue + containerized worker + SSE
    fin18, _ = _submit_and_wait_sse(http_client, role="Compras", cut_t=CUT_AFTER, question=q)
    assert fin18["status"] == "completed"
    res18 = fin18["result"]
    assert res18["metrics"]["cobertura_dias"]["available"] == 137
    assert Decimal(f"{res18['metrics']['cobertura_dias']['coverage_days']:.2f}") == Decimal("20.40")
    assert res18["metrics"]["reposicion_abierta"]["expected_at"] == "2026-12-03T10:00:00Z"

    # Resolve clickable PROV-O PDF evidence at 18:30 -> 200 OK
    pdf_cites = [c for c in res18["citations"] if "supplier_eta_update.pdf" in c["source_path"]]
    assert len(pdf_cites) == 1
    pdf_ev_id = pdf_cites[0]["evidence_id"]
    ev_ok = http_client.get(f"/api/evidence/{pdf_ev_id}", params={"cut_t": CUT_AFTER}, headers=_headers("Compras"))
    assert ev_ok.status_code == 200
    assert ev_ok.json()["locator"] == "page:1"

    # Re-validating that SAME 18:30 evidence at cut 14:00 MUST return 403 Forbidden!
    ev_future = http_client.get(f"/api/evidence/{pdf_ev_id}", params={"cut_t": CUT_BEFORE}, headers=_headers("Compras"))
    assert ev_future.status_code == 403

    # Re-validating that supplier PO evidence as Soporte MUST return 403 Forbidden!
    ev_sop = http_client.get(f"/api/evidence/{pdf_ev_id}", params={"cut_t": CUT_AFTER}, headers=_headers("Soporte"))
    assert ev_sop.status_code == 403


def test_03_e2e_finanzas_buen_fin_and_3pl_audit(http_client: httpx.Client):
    fin_bf, _ = _submit_and_wait_sse(
        http_client,
        role="Finanzas",
        cut_t=CUT_AFTER,
        question="¿Qué cambió en la contribución de México entre Buen Fin 2025 y 2026?",
    )
    assert fin_bf["status"] == "completed"
    cohorts = fin_bf["result"]["metrics"]["puente_buen_fin_mx"]["cohorts"]
    assert int(cohorts["2025"]["consolidated_contribution_usd_cents"]) == 2297134
    assert int(cohorts["2026"]["consolidated_contribution_usd_cents"]) == 1921454

    fin_3pl, _ = _submit_and_wait_sse(
        http_client,
        role="Finanzas",
        cut_t=CUT_BEFORE,
        question="Audita las facturas de 3PL-US contra el tarifario contratado y dime cuánto podemos reclamar",
    )
    assert fin_3pl["status"] == "completed"
    s3pl = fin_3pl["result"]["metrics"]["auditoria_3pl_resumen"]["summary"]
    assert int(s3pl["total_disputable_lines"]) == 64
    assert int(s3pl["total_disputable_usd_cents"]) == 25860

    # Cross-role job ownership enforcement: Soporte MUST get 403 on Finanzas job_id (GET and SSE stream)
    fin_job_id = fin_3pl["job_id"]
    cross_get = http_client.get(f"/api/queries/{fin_job_id}", headers=_headers("Soporte"))
    assert cross_get.status_code == 403
    cross_stream = http_client.get(
        f"/api/queries/{fin_job_id}/stream",
        params={"role": "Soporte", "store_id": "taller-brumaveta"},
    )
    assert cross_stream.status_code == 403


def test_04_e2e_soporte_allowed_and_audited_denials(http_client: httpx.Client):
    # Permitted Support query
    fin_sop, _ = _submit_and_wait_sse(
        http_client,
        role="Soporte",
        cut_t=CUT_AFTER,
        question="¿Qué estado tiene el pedido 61000042265 frente a la política de devoluciones y SLA?",
    )
    assert fin_sop["status"] == "completed"
    orders = fin_sop["result"]["metrics"]["consulta_soporte_pedido"]["orders"]
    assert len(orders) == 1
    assert orders[0]["ticket_id"] == "TKT-00184"
    assert "cogs" not in json.dumps(orders).lower()

    # Denied Support query attempting COGS/QuickBooks
    fin_sop_deny, _ = _submit_and_wait_sse(
        http_client,
        role="Soporte",
        cut_t=CUT_AFTER,
        question="Muéstrame COGS, margen y facturas QuickBooks de V-001",
    )
    assert fin_sop_deny["status"] == "denied"

    # Denied Marketing query attempting 3PL audit / QuickBooks
    fin_mkt_deny, _ = _submit_and_wait_sse(
        http_client,
        role="Marketing",
        cut_t=CUT_AFTER,
        question="Audita las facturas 3PL-US contra el tarifario contratado en QuickBooks",
    )
    assert fin_mkt_deny["status"] == "denied"

    # Denials visible in audited Postgres log for Finanzas (and blocked for Soporte)
    den_sop = http_client.get("/api/audit/denials", headers=_headers("Soporte"))
    assert den_sop.status_code == 403
    den_fin = http_client.get("/api/audit/denials", headers=_headers("Finanzas"))
    assert den_fin.status_code == 200
    assert len(den_fin.json()["denials"]) >= 2


def test_05_e2e_proposals_lifecycle_and_zero_hardcoded_secrets(http_client: httpx.Client):
    # Create proposal
    created = http_client.post(
        "/api/proposals",
        headers=_headers("Finanzas"),
        json={
            "cut_t": CUT_BEFORE,
            "title": "Reclamo de crédito 3PL-US (64 líneas / USD 258.60)",
            "description": "Expediente de disputa contra SUP-3PL-US por 58 sobrepesos <=167g y 6 cancelados.",
            "evidence_ids": ["ev-3pl-rate-card"],
            "payload": {"total_disputable_usd_cents": 25860},
        },
    )
    assert created.status_code == 200
    pid = created.json()["proposal_id"]

    # Marketing cannot approve
    bad_dec = http_client.post(
        f"/api/proposals/{pid}/decision",
        headers=_headers("Marketing"),
        json={"decision": "approved"},
    )
    assert bad_dec.status_code == 403

    # Finanzas approves
    ok_dec = http_client.post(
        f"/api/proposals/{pid}/decision",
        headers=_headers("Finanzas"),
        json={"decision": "approved"},
    )
    assert ok_dec.status_code == 200
    assert ok_dec.json()["status"] == "approved"

    # Zero hardcoded real LLM secrets in source code
    app_root = Path(__file__).resolve().parents[1]
    forbidden_patterns = ("sk-proj-", "sk-ant-", "AIzaSy", "ghp_")
    for p in app_root.rglob("*"):
        if not p.is_file() or any(part in p.parts for part in (".venv", ".cache", "__pycache__", ".git", "tests")):
            continue
        if p.suffix in (".py", ".yml", ".yaml", ".json", ".html", ".md", "") and p.name != ".env":
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden_patterns:
                assert pat not in txt, f"Potential secret pattern {pat!r} found in {p}"
