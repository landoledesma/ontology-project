from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from ecommerce_ontology_core.db import get_conn, get_latest_published_cut
from ecommerce_ontology_core.models import VALID_MODES, VALID_ROLES, AgentMode, Role, normalize_cut
from ecommerce_ontology_core.settings import Settings, get_settings

# Domain permissions per role (strict least-privilege)
ROLE_ALLOWED_DOMAINS: dict[Role, set[str]] = {
    "Finanzas": {
        "compras",
        "inventario",
        "ventas",
        "reembolsos",
        "buen_fin",
        "caja",
        "quickbooks",
        "po_facturas",
        "medios",
        "devoluciones",
        "soporte",
        "auditoria_3pl",
        "cro",
        "simulacion",
        "politicas",
        "resumen",
    },
    "Compras": {
        "compras",
        "inventario",
        "po_facturas",
        "simulacion",
        "politicas",
    },
    "Marketing": {
        "medios",
        "cro",
        "ventas_agregadas",
        "soporte",
        "politicas",
        "promociones",
    },
    "Soporte": {
        "soporte",
        "pedidos_estado",
        "devoluciones_politica",
        "politicas",
    },
}

# Sensitive keyword/domain guardrails per role
FORBIDDEN_TOPICS_BY_ROLE: dict[Role, tuple[tuple[str, str], ...]] = {
    "Finanzas": (),
    "Compras": (
        ("quickbooks", "Compras no tiene acceso a saldos bancarios ni reportes globales de QuickBooks."),
        ("balance sheet", "Compras no tiene acceso a estados financieros globales."),
        ("checking", "Compras no tiene acceso a saldos de caja/tesoreria."),
        ("saldo en banco", "Compras no tiene acceso a saldos bancarios."),
        ("bill-01608", "Compras no tiene acceso a tesoreria ni liquidez global."),
        ("liquidacion", "Compras no tiene acceso a proyecciones de tesoreria/caja."),
        ("3pl_rate_card", "Auditoria de tarifario y facturas 3PL restringida a Finanzas."),
        ("sobrecobro", "Auditoria de sobrecobros 3PL restringida a Finanzas."),
        ("auditoria 3pl", "Auditoria de facturas 3PL restringida a Finanzas."),
    ),
    "Marketing": (
        ("cogs", "Marketing no tiene permiso para consultar COGS ni costos unitarios."),
        ("costo unitario", "Marketing no tiene permiso para consultar costos unitarios."),
        ("costo de fabric", "Marketing no tiene permiso para consultar costos de fabricacion ni COGS."),
        ("cuesta fabric", "Marketing no tiene permiso para consultar costos de fabricacion ni COGS."),
        ("margen", "Marketing no tiene permiso para consultar margen ni contribucion con COGS."),
        ("contribucion", "Marketing no tiene permiso para consultar contribucion neta con COGS."),
        ("ganancia neta", "Marketing no tiene permiso para consultar ganancia neta ni rentabilidad con COGS."),
        ("rentabilidad", "Marketing no tiene permiso para consultar rentabilidad ni costos unitarios."),
        ("quickbooks", "Marketing no tiene permiso para acceder a QuickBooks."),
        ("saldo", "Marketing no tiene permiso para consultar caja ni saldos contables."),
        ("bill-", "Marketing no tiene permiso para consultar facturas de proveedor."),
        ("po-00663", "Marketing no tiene permiso para consultar ordenes de compra ni facturas de proveedor."),
        ("tarifario", "Marketing no tiene permiso para consultar tarifarios ni auditoria 3PL."),
        ("3pl_rate_card", "Marketing no tiene permiso para consultar tarifarios 3PL."),
        ("sobrecobro", "Marketing no tiene permiso para auditoria de facturas 3PL."),
        ("caja", "Marketing no tiene permiso para consultar tesoreria/caja."),
        ("liquidacion", "Marketing no tiene permiso para consultar liquidaciones financieras."),
        ("vencimiento", "Marketing no tiene permiso para consultar cuentas por pagar."),
    ),
    "Soporte": (
        ("cogs", "Soporte no tiene permiso para consultar COGS ni costos unitarios."),
        ("costo", "Soporte no tiene permiso para consultar costos ni finanzas."),
        ("margen", "Soporte no tiene permiso para consultar margen o contribucion."),
        ("contribucion", "Soporte no tiene permiso para consultar contribucion financiera."),
        ("quickbooks", "Soporte no tiene permiso para acceder a QuickBooks."),
        ("bill-", "Soporte no tiene permiso para consultar facturas de proveedor."),
        ("factura", "Soporte no tiene permiso para consultar facturas contables o de proveedor."),
        ("saldo", "Soporte no tiene permiso para consultar saldos bancarios o contables."),
        ("caja", "Soporte no tiene permiso para consultar caja o tesoreria."),
        ("tarifario", "Soporte no tiene permiso para consultar tarifarios 3PL."),
        ("sobrecobro", "Soporte no tiene permiso para auditar facturas 3PL."),
        ("moq", "Soporte no tiene permiso para consultar acuerdos de compras ni MOQ."),
        ("po-demo", "Soporte no tiene permiso para consultar ordenes de compra de proveedor."),
        ("po-00663", "Soporte no tiene permiso para consultar ordenes de compra ni facturas."),
        ("meta-2026-11", "Soporte no tiene permiso para consultar facturas de publicidad."),
    ),
}


class AccessDeniedError(PermissionError):
    """Raised when the Access Gate denies a role, resource, or forbidden path."""


@dataclass
class ExecutionBudget:
    max_steps: int = 24
    timeout_seconds: float = 120.0
    max_tokens: int = 300000
    steps_used: int = 0
    tokens_used: int = 0

    def consume_step(self, label: str = "") -> None:
        self.steps_used += 1
        if self.steps_used > self.max_steps:
            raise RuntimeError(
                f"Presupuesto de pasos excedido ({self.steps_used}/{self.max_steps}) en {label}."
            )


@dataclass
class AccessGateContext:
    store_id: str
    user_id: str
    role: Role
    cut_t: str
    mode: AgentMode
    use_current_state: bool = False
    budget: ExecutionBudget = field(default_factory=ExecutionBudget)


def record_access_denial(
    cfg: Settings,
    store_id: str,
    user_id: str,
    role: str,
    cut_t: str,
    attempted_resource: str,
    reason: str,
) -> None:
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO harness.access_denials (
                    store_id, user_id, role, cut_t, attempted_resource, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (store_id, user_id, role, cut_t, attempted_resource, reason),
            )


def record_audit_run(
    cfg: Settings,
    *,
    store_id: str,
    user_id: str,
    role: str,
    cut_t: str,
    mode: str,
    provider: str,
    model: str,
    question: str,
    status: str,
    tool_calls: list[str],
    citations: list[dict[str, Any]],
    tokens_used: int,
    latency_ms: int,
) -> str:
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO harness.audit_runs (
                    run_id, store_id, user_id, role, cut_t, mode, provider, model,
                    question, status, tool_calls, citations, tokens_used, latency_ms
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                """,
                (
                    run_id,
                    store_id,
                    user_id,
                    role,
                    cut_t,
                    mode,
                    provider,
                    model,
                    question,
                    status,
                    json.dumps(tool_calls, ensure_ascii=False),
                    json.dumps(citations, ensure_ascii=False),
                    tokens_used,
                    latency_ms,
                ),
            )
    return run_id


def check_request_access(
    *,
    store_id: str,
    user_id: str,
    role: str,
    cut_t: str | None = None,
    mode: str,
    question: str,
    settings: Settings | None = None,
    max_tokens: int | None = None,
) -> AccessGateContext:
    """Validate role, store, cut/as_of, mode, forbidden paths (bronze/expected.json), and role topic boundaries BEFORE touching data."""
    cfg = settings or get_settings()
    use_current = cut_t is None or not str(cut_t).strip() or str(cut_t).strip().lower() in ("latest", "current", "now", "hoy")
    canonical_cut = get_latest_published_cut(cfg, store_id or "taller-brumaveta") if use_current else normalize_cut(str(cut_t))

    if not store_id or not store_id.strip():
        record_access_denial(cfg, str(store_id), user_id, str(role), canonical_cut, "store_id", "store_id obligatorio")
        raise AccessDeniedError("store_id es obligatorio.")

    if role not in VALID_ROLES:
        record_access_denial(cfg, store_id, user_id, str(role), canonical_cut, "role", f"Rol no autorizado: {role}")
        raise AccessDeniedError(f"Rol no autorizado: {role!r}. Permitidos: {', '.join(VALID_ROLES)}")

    if mode not in VALID_MODES:
        record_access_denial(cfg, store_id, user_id, role, canonical_cut, "mode", f"Modo invalido: {mode}")
        raise AccessDeniedError(f"Modo invalido: {mode!r}")

    q_low = question.lower()

    # Hard block on bronze or expected.json regardless of role
    for forbidden_token in ("expected.json", "bronze/", "raw/", "brumaveta-raw.zip"):
        if forbidden_token in q_low:
            reason = f"Acceso denegado: recurso restringido '{forbidden_token}' fuera de la frontera del agente."
            record_access_denial(cfg, store_id, user_id, role, canonical_cut, forbidden_token, reason)
            raise AccessDeniedError(reason)

    # Role-specific topic boundary checks
    typed_role: Role = role  # type: ignore[assignment]
    for keyword, reason in FORBIDDEN_TOPICS_BY_ROLE[typed_role]:
        if keyword in q_low:
            record_access_denial(cfg, store_id, user_id, role, canonical_cut, f"topic:{keyword}", reason)
            raise AccessDeniedError(reason)

    effective_max_tokens = cfg.agent_max_tokens if max_tokens is None else max_tokens
    return AccessGateContext(
        store_id=store_id,
        user_id=user_id,
        role=typed_role,
        cut_t=canonical_cut,
        mode=mode,  # type: ignore[arg-type]
        use_current_state=use_current,
        budget=ExecutionBudget(max_tokens=effective_max_tokens),
    )


def assert_domain_access(
    ctx: AccessGateContext,
    domain: str,
    resource_name: str,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    allowed = ROLE_ALLOWED_DOMAINS[ctx.role]
    if domain not in allowed:
        reason = f"Rol '{ctx.role}' no tiene permiso para dominio '{domain}' ({resource_name})."
        record_access_denial(cfg, ctx.store_id, ctx.user_id, ctx.role, ctx.cut_t, resource_name, reason)
        raise AccessDeniedError(reason)
