from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic_ai import Agent, RunContext, UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded

from ecommerce_ontology_core.models import AgentMode, Citation, Role, RunResult, normalize_cut
from ecommerce_ontology_core.observability import configure_observability, langfuse_trace_context
from ecommerce_ontology_core.pricing import estimate_run_cost_usd
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.glossary import glossary_prompt_block
from ecommerce_ontology_worker.model_factory import ModelFactory
from ecommerce_ontology_worker.policy import (
    AccessDeniedError,
    AccessGateContext,
    check_request_access,
    record_audit_run,
)
from ecommerce_ontology_worker.tools import (
    execute_evidence_lookup,
    execute_gold_metric,
    execute_rdf_graph_query,
    execute_scenario_simulation,
    execute_sql_readonly_silver,
)
from ecommerce_ontology_worker.handlers_3a import register_block_3a_handlers
from ecommerce_ontology_worker.handlers_3b import register_block_3b_handlers

register_block_3a_handlers()
register_block_3b_handlers()


@dataclass
class AnalystDeps:
    gate: AccessGateContext
    settings: Settings
    storage: StoragePort
    provider: str
    model_name: str
    events: list[dict[str, Any]] = field(default_factory=list)
    captured_metrics: dict[str, Any] = field(default_factory=dict)
    on_event: Callable[[dict[str, Any]], None] | None = None

    def emit(self, event_type: str, detail: dict[str, Any]) -> None:
        ev = {"type": event_type, **detail}
        self.events.append(ev)
        if self.on_event is not None:
            self.on_event(ev)


GoldMetricName = Literal[
    "stock_vendible",
    "cobertura_dias",
    "reposicion_abierta",
    "riesgo_inventario_catalogo",
    "reembolso_al_corte",
    "puente_buen_fin_mx",
    "flujo_caja_vencimiento",
    "conciliacion_po_facturas",
    "conciliacion_medios_meta",
    "desempeno_pauta_canales",
    "resumen_ejecutivo_negocio",
    "eventos_devolucion",
    "consulta_soporte_pedido",
    "stock_envejecido",
    "auditoria_3pl_resumen",
    "embudo_cro_movil",
    "afinidad_poscompra",
]

RdfQueryName = Literal[
    "po_revision_evidencia",
    "reembolso_corte",
    "recargo_ruta",
    "caja_y_estimaciones",
    "cadena_po_recepciones",
    "disputas_3pl",
]

ScenarioName = Literal["v001_demand_lift", "v076_clearance"]


def _build_agent(mode: AgentMode, role: Role, cut_t: str, store_id: str, provider: str, model_name: str, model: Any) -> Agent[AnalystDeps, RunResult]:
    context_header = (
        f"Contexto obligatorio: store_id={store_id} | role={role} | cut_t={cut_t} | corte={cut_t} | "
        f"mode={mode} | provider={provider} | model={model_name} |"
    )
    has_rdf_access = role in ("Finanzas", "Compras")
    has_sim_access = role in ("Finanzas", "Compras")
    if mode == "ontologia":
        role_tool_hint = (
            "1. Usa exclusivamente las herramientas tipadas disponibles para tu rol (query_gold_metric"
            + (", query_rdf_graph, lookup_evidence" if has_rdf_access else "")
            + (", simulate_scenario" if has_sim_access else "")
            + ").\n"
            + (
                "2. Cuando consultes dominios con evidencia documental/RDF, consulta tambien query_rdf_graph y llama a lookup_evidence(evidence_id) por cada evidence_id devuelto para incluir citas verificadas en RunResult.citations.\n"
                if has_rdf_access
                else "2. Tu rol opera en lente de solo lectura sobre metricas Gold autorizadas (sin acceso a finanzas/QuickBooks/COGS ni grafos financieros).\n"
            )
        )
        system_prompt = (
            f"Eres el Data Analyst Agent de Ecommerce Ontology para Taller Brumaveta.\n"
            f"{context_header}\n"
            f"{glossary_prompt_block(role)}\n"
            "Reglas estrictas:\n"
            f"{role_tool_hint}"
            "3. Respeta estrictamente el corte T (nunca filtres datos de 18:30 al corte 14:00).\n"
            "4. Nunca inventes cifras ni tasas FX; si falta dato o ritmo=0 reporta 'pendiente' o 'sin ritmo observable'.\n"
            "5. Entrega RunResult completo colocando el diccionario 'value' devuelto por cada herramienta bajo su nombre de metrica en RunResult.metrics (ej. metrics['cobertura_dias'], metrics['reposicion_abierta']), con cifras exactas, unidad/moneda, corte, frescura, supuestos y citas PROV-O verificables."
        )
    else:
        system_prompt = (
            f"Eres un analista SQL baseline (modo text_to_sql sin glosario ni ontologia).\n"
            f"{context_header}\n"
            "Usa unicamente sql_readonly_query sobre las tablas Silver disponibles en DuckDB.\n"
            "Puedes descubrir tablas con: SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name\n"
            "y columnas con: SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '<tabla>'.\n"
            "Devuelve RunResult con tus hallazgos numericos exactos en metrics y summary."
        )

    agent: Agent[AnalystDeps, RunResult] = Agent(
        model=model,
        deps_type=AnalystDeps,
        output_type=RunResult,
        system_prompt=system_prompt,
        retries=3,
    )

    if mode == "ontologia":
        @agent.tool
        def query_gold_metric(
            ctx: RunContext[AnalystDeps],
            metric: GoldMetricName,
            variant_id: str | None = None,
            pool_id: str | None = None,
            purchase_order_id: str | None = None,
            entity_id: str | None = None,
        ) -> dict[str, Any]:
            """Consulta una vista/metrica Gold en DuckDB sobre Parquet filtrada estrictamente al corte T.

            Opciones de metric:
            - 'stock_vendible' / 'cobertura_dias': inventario disponible, ritmo 7d compartido y cobertura en dias (V-001 en FBA-US).
            - 'reposicion_abierta': orden de compra abierta y ETA vigente al corte (PO-DEMO-20261116).
            - 'riesgo_inventario_catalogo': ranking de SKUs con menor cobertura FBA-US, PO abiertas, promociones expuestas y stock envejecido (ideal para preguntas abiertas de inventario sin SKU explicito).
            - 'reembolso_al_corte': reembolso bitemporal Shopify al corte (entity_id='81000004668').
            - 'puente_buen_fin_mx': cohortes comparables Buen Fin MX 2025 vs 2026 y topline por ruta.
            - 'flujo_caja_vencimiento': saldo Checking 100, vencimiento BILL-01608 y estimacion amazon-mx.
            - 'conciliacion_po_facturas': facturas parciales y saldos al corte para PO-00663 (BILL-00706, BILL-00712).
            - 'conciliacion_medios_meta': conciliacion factura META-2026-11 contra gasto diario meta-us + meta-mx.
            - 'desempeno_pauta_canales': desempeno de pauta Meta Ads vs Google Ads por campana (gasto, clics, pedidos/ventas Shopify atribuidos por UTM, ROAS Nov vs Oct y cobertura de atribucion).
            - 'resumen_ejecutivo_negocio': foto ejecutiva global del negocio MTD Nov 2026 por ruta/mercado, ayer vs promedio 7d, avance contra metas mensuales 2026-11, top SKUs mas vendidos y alertas de cobertura.
            - 'eventos_devolucion': fletes de retorno USD 7.35 y dictamen de politica al corte.
            - 'consulta_soporte_pedido': lente operativa de Soporte (SLA, ticket, politica sin datos financieros).
            - 'stock_envejecido': inventario baja rotacion V-076 (3PL-US + FBA-US, costo estandar y ritmo).
            - 'auditoria_3pl_resumen': auditoria contractual 3PL-US (sobrepeso mal calibrado y cancelados disputables).
            - 'embudo_cro_movil': embudo CRO movil vs escritorio en SHOP-US (P-01 vs pares).
            - 'afinidad_poscompra': co-compra poscompra de otro producto con V-001 en Shopify.
            """
            ctx.deps.emit("tool_call", {"tool": "query_gold_metric", "metric": metric})
            res = execute_gold_metric(
                ctx.deps.gate,
                ctx.deps.settings,
                ctx.deps.storage,
                metric=metric,
                variant_id=variant_id,
                pool_id=pool_id,
                purchase_order_id=purchase_order_id,
                entity_id=entity_id,
            )
            ctx.deps.emit("tool_result", {"tool": "query_gold_metric", "metric": metric, "status": res.get("status")})
            if res.get("status") == "ok" and res.get("value") is not None:
                ctx.deps.captured_metrics[metric] = res["value"]
            return res

        if has_rdf_access:
            @agent.tool
            def query_rdf_graph(
                ctx: RunContext[AnalystDeps],
                query_name: RdfQueryName,
                entity_id: str | None = None,
            ) -> dict[str, Any]:
                """Consulta el grafo RDF nombrado del corte T en TriG (relaciones y localizadores PROV-O).

                Opciones de query_name:
                - 'po_revision_evidencia': revisiones de ETA, PDF supplier_eta_update y correo para PO-DEMO-20261116 / V-001.
                - 'reembolso_corte': reembolso tardio Shopify 81000004668 y evidencia al corte.
                - 'recargo_ruta': recargo agregado CARRIER-PEAK-DEMO ($1,824), PDF y correo 3PL.
                - 'caja_y_estimaciones': vencimiento BILL-01608 y estimacion de liquidacion amazon-mx.
                - 'cadena_po_recepciones': recepciones parciales R-00706/R-00712 y facturas BILL-00706/00712 de PO-00663.
                - 'disputas_3pl': disputas de sobrecobro 3PL-US respaldadas en 3pl_rate_card.
                """
                ctx.deps.emit("tool_call", {"tool": "query_rdf_graph", "query_name": query_name})
                res = execute_rdf_graph_query(
                    ctx.deps.gate,
                    ctx.deps.settings,
                    ctx.deps.storage,
                    query_name=query_name,
                    entity_id=entity_id,
                )
                ctx.deps.emit("tool_result", {"tool": "query_rdf_graph", "query_name": query_name, "rows": len(res.get("rows", []))})
                return res

            @agent.tool
            def lookup_evidence(
                ctx: RunContext[AnalystDeps],
                evidence_id: str,
            ) -> dict[str, Any]:
                """Lee un pasaje/fila/pagina puntual de evidencia saneada PROV-O revalidando rol y corte T."""
                ctx.deps.emit("tool_call", {"tool": "lookup_evidence", "evidence_id": evidence_id})
                res = execute_evidence_lookup(
                    ctx.deps.gate,
                    ctx.deps.settings,
                    ctx.deps.storage,
                    evidence_id=evidence_id,
                )
                ctx.deps.emit("tool_result", {"tool": "lookup_evidence", "evidence_id": evidence_id, "status": res.get("status")})
                return res

        if has_sim_access:
            @agent.tool
            def simulate_scenario(
                ctx: RunContext[AnalystDeps],
                scenario_type: ScenarioName,
                variant_id: str = "V-001",
                route_id: str = "SHOP-US",
                demand_multiplier: float = 1.5,
                discount_pct: float = 15.0,
                shipping_subsidy_usd: float = 0.0,
                target_units: int = 100,
            ) -> dict[str, Any]:
                """Simula escenarios explicitos (proyeccion) respetando piso 24% de promotion_policy.md."""
                ctx.deps.emit("tool_call", {"tool": "simulate_scenario", "scenario_type": scenario_type})
                res = execute_scenario_simulation(
                    ctx.deps.gate,
                    ctx.deps.settings,
                    ctx.deps.storage,
                    scenario_type=scenario_type,
                    variant_id=variant_id,
                    route_id=route_id,
                    demand_multiplier=demand_multiplier,
                    discount_pct=discount_pct,
                    shipping_subsidy_usd=shipping_subsidy_usd,
                    target_units=target_units,
                )
                ctx.deps.emit("tool_result", {"tool": "simulate_scenario", "scenario_type": scenario_type, "is_projection": True})
                return res
    else:
        @agent.tool
        def sql_readonly_query(
            ctx: RunContext[AnalystDeps],
            sql: str,
        ) -> dict[str, Any]:
            """Consulta SQL libre de solo lectura sobre Silver (modo baseline text_to_sql sin glosario ni grafo)."""
            ctx.deps.emit("tool_call", {"tool": "sql_readonly_query", "sql": sql[:120]})
            res = execute_sql_readonly_silver(ctx.deps.gate, ctx.deps.settings, ctx.deps.storage, sql=sql)
            ctx.deps.emit("tool_result", {"tool": "sql_readonly_query", "rows": res.get("row_count", 0)})
            return res

    return agent


def _is_transient_llm_error(exc: Exception) -> bool:
    cls_name = type(exc).__name__.lower()
    msg = str(exc).lower()
    # Never spin-retry on hard daily/plan quota or credit balance exhaustion
    if (
        "quotaexceeded" in cls_name
        or "exceeded your current quota" in msg
        or "credit balance is too low" in msg
    ):
        return False
    return any(
        tok in msg
        for tok in (
            "503",
            "529",
            "unavailable",
            "502",
            "504",
            "overloaded",
            "rate_limit",
            "connection reset",
        )
    )


def run_analyst(
    *,
    question: str,
    role: str,
    cut_t: str,
    mode: str = "ontologia",
    store_id: str = "taller-brumaveta",
    user_id: str | None = None,
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    trace_name: str | None = None,
    session_id: str | None = None,
    trace_tags: list[str] | None = None,
    trace_metadata: dict[str, Any] | None = None,
    max_tokens: int | None = None,
) -> tuple[RunResult, dict[str, Any]]:
    """Run the Data Analyst Agent end-to-end behind the Access & Budget Gate and audit into PostgreSQL."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    uid = user_id or f"demo-{str(role).lower()}"
    canonical_cut = normalize_cut(cut_t)
    t0 = time.perf_counter()

    resolved_provider = (provider_override or cfg.llm_provider).strip().lower()
    if model_override:
        resolved_model_name = model_override
    elif resolved_provider == "anthropic":
        resolved_model_name = cfg.anthropic_model
    elif resolved_provider == "gemini":
        resolved_model_name = cfg.gemini_model
    elif resolved_provider == "azure_foundry":
        resolved_model_name = cfg.azure_foundry_deployment
    elif resolved_provider == "vertex":
        resolved_model_name = cfg.vertex_model
    elif resolved_provider == "vercel":
        resolved_model_name = cfg.vercel_ai_gateway_model
    else:
        resolved_model_name = cfg.llm_model

    span_name = trace_name or f"analyst/{mode}/{role}/{canonical_cut[11:16]}"
    span_tags = list(
        dict.fromkeys(
            [
                f"mode:{mode}",
                f"role:{role}",
                f"cut:{canonical_cut[11:16]}",
                f"provider:{resolved_provider}",
                f"model:{resolved_model_name}",
                *(trace_tags or []),
            ]
        )
    )
    span_meta = {
        "store_id": store_id,
        "role": str(role),
        "cut_t": canonical_cut,
        "mode": str(mode),
        "provider": resolved_provider,
        "model": resolved_model_name,
        **(trace_metadata or {}),
    }

    with langfuse_trace_context(
        cfg,
        name=span_name,
        session_id=session_id,
        user_id=uid,
        tags=span_tags,
        metadata=span_meta,
        input_payload={"question": question, "role": role, "cut_t": canonical_cut, "mode": mode},
    ) as lf_trace:
        # 1. Access & Budget Gate BEFORE touching any model or data
        try:
            gate_ctx = check_request_access(
                store_id=store_id,
                user_id=uid,
                role=role,
                cut_t=canonical_cut,
                mode=mode,
                question=question,
                settings=cfg,
                max_tokens=max_tokens,
            )
        except AccessDeniedError as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            denied_role: Role = role if role in ("Finanzas", "Compras", "Marketing", "Soporte") else "Soporte"  # type: ignore[assignment]
            denied_mode: AgentMode = mode if mode in ("ontologia", "text_to_sql") else "ontologia"  # type: ignore[assignment]
            denied_result = RunResult(
                question=question,
                store_id=store_id,
                role=denied_role,
                cut_t=canonical_cut,
                mode=denied_mode,
                provider=resolved_provider,
                model=resolved_model_name,
                status="denied",
                summary=f"Acceso denegado: {exc}",
                denial_reason=str(exc),
                freshness=canonical_cut,
            )
            run_id = record_audit_run(
                cfg,
                store_id=store_id,
                user_id=uid,
                role=str(role),
                cut_t=canonical_cut,
                mode=str(mode),
                provider=resolved_provider,
                model=resolved_model_name,
                question=question,
                status="denied",
                tool_calls=[],
                citations=[],
                tokens_used=0,
                latency_ms=latency_ms,
            )
            lf_trace.set_output({"status": "denied", "denial_reason": str(exc)})
            lf_trace.set_metadata({"run_id": run_id, "status": "denied", "latency_ms": latency_ms})
            return denied_result, {
                "run_id": run_id,
                "langfuse_trace_id": lf_trace.trace_id,
                "latency_ms": latency_ms,
                "input_tokens": 0,
                "output_tokens": 0,
                "tokens_used": 0,
                "estimated_cost_usd": 0.0,
                "events": [{"type": "access_denied", "reason": str(exc)}],
            }

        # 2. Resolve LLM provider/model via ModelFactory
        configure_observability(cfg)
        resolved = ModelFactory.build(cfg, provider_override=provider_override, model_override=model_override)
        deps = AnalystDeps(
            gate=gate_ctx,
            settings=cfg,
            storage=store,
            provider=resolved.provider,
            model_name=resolved.model_name,
            on_event=on_event,
        )
        deps.emit("gate_passed", {"role": gate_ctx.role, "cut_t": gate_ctx.cut_t, "mode": gate_ctx.mode})

        agent = _build_agent(
            mode=gate_ctx.mode,
            role=gate_ctx.role,
            cut_t=gate_ctx.cut_t,
            store_id=gate_ctx.store_id,
            provider=resolved.provider,
            model_name=resolved.model_name,
            model=resolved.model,
        )

        usage_limits = UsageLimits(
            request_limit=gate_ctx.budget.max_steps,
            tool_calls_limit=gate_ctx.budget.max_steps,
            total_tokens_limit=gate_ctx.budget.max_tokens if gate_ctx.budget.max_tokens > 0 else None,
        )

        input_tokens = 0
        output_tokens = 0
        cache_read_tokens = 0
        cache_write_tokens = 0
        tokens_used = 0
        max_attempts = 6 if resolved.provider != "mock" else 1

        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                deps.events.clear()
                deps.captured_metrics.clear()
                deps.emit("gate_passed", {"role": gate_ctx.role, "cut_t": gate_ctx.cut_t, "mode": gate_ctx.mode})
            try:
                res = agent.run_sync(
                    question,
                    deps=deps,
                    usage_limits=usage_limits,
                    timeout=gate_ctx.budget.timeout_seconds,
                )
                output: RunResult = res.output
                # Normalize canonical envelope metadata & ground-truth tool calls from runtime events
                output.store_id = gate_ctx.store_id
                output.role = gate_ctx.role
                output.cut_t = gate_ctx.cut_t
                output.mode = gate_ctx.mode
                output.provider = resolved.provider
                output.model = resolved.model_name
                actual_tools = [ev["tool"] for ev in deps.events if ev.get("type") == "tool_call" and ev.get("tool")]
                if actual_tools and not output.tool_calls:
                    output.tool_calls = actual_tools
                # Preserve exact typed metric dicts returned by Gold tools (prevents real LLMs from stringifying nested dicts)
                if deps.captured_metrics:
                    merged_metrics = dict(output.metrics) if isinstance(output.metrics, dict) else {}
                    merged_metrics.update(deps.captured_metrics)
                    output.metrics = merged_metrics
                if any(ev.get("tool") == "simulate_scenario" for ev in deps.events):
                    output.is_projection = True
                usage = res.usage
                input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
                output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
                cache_read_tokens = int(getattr(usage, "cache_read_tokens", 0) or 0)
                cache_write_tokens = int(getattr(usage, "cache_write_tokens", 0) or 0)
                tokens_used = int(getattr(usage, "total_tokens", 0) or (input_tokens + output_tokens))
                break
            except (UsageLimitExceeded, TimeoutError) as exc:
                import re as _re
                m_tok = _re.search(r"total_tokens=(\d+)", str(exc))
                if m_tok:
                    tokens_used = int(m_tok.group(1))
                    input_tokens = int(tokens_used * 0.90)
                    output_tokens = tokens_used - input_tokens
                actual_tools = [ev["tool"] for ev in deps.events if ev.get("type") == "tool_call" and ev.get("tool")]
                output = RunResult(
                    question=question,
                    store_id=gate_ctx.store_id,
                    role=gate_ctx.role,
                    cut_t=gate_ctx.cut_t,
                    mode=gate_ctx.mode,
                    provider=resolved.provider,
                    model=resolved.model_name,
                    status="error",
                    summary=f"Presupuesto de ejecucion excedido: {exc}",
                    tool_calls=actual_tools,
                    denial_reason=str(exc),
                    freshness=gate_ctx.cut_t,
                )
                break
            except AccessDeniedError as exc:
                output = RunResult(
                    question=question,
                    store_id=gate_ctx.store_id,
                    role=gate_ctx.role,
                    cut_t=gate_ctx.cut_t,
                    mode=gate_ctx.mode,
                    provider=resolved.provider,
                    model=resolved.model_name,
                    status="denied",
                    summary=f"Acceso denegado durante ejecucion: {exc}",
                    denial_reason=str(exc),
                    freshness=gate_ctx.cut_t,
                )
                break
            except Exception as exc:
                if attempt < max_attempts and _is_transient_llm_error(exc):
                    backoff = min(45.0, 5.0 * (2 ** (attempt - 1)))
                    deps.emit("retry_transient", {"attempt": attempt, "backoff_s": backoff, "error": str(exc)[:200]})
                    gate_ctx.budget.steps_used = 0
                    time.sleep(backoff)
                    continue
                actual_tools = [ev["tool"] for ev in deps.events if ev.get("type") == "tool_call" and ev.get("tool")]
                output = RunResult(
                    question=question,
                    store_id=gate_ctx.store_id,
                    role=gate_ctx.role,
                    cut_t=gate_ctx.cut_t,
                    mode=gate_ctx.mode,
                    provider=resolved.provider,
                    model=resolved.model_name,
                    status="error",
                    summary=f"Error de ejecucion del modelo ({type(exc).__name__}): {str(exc)[:300]}",
                    tool_calls=actual_tools,
                    denial_reason=str(exc)[:300],
                    freshness=gate_ctx.cut_t,
                )
                break

        estimated_cost_usd = estimate_run_cost_usd(
            resolved.model_name,
            input_tokens,
            output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
        )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        run_id = record_audit_run(
            cfg,
            store_id=gate_ctx.store_id,
            user_id=gate_ctx.user_id,
            role=gate_ctx.role,
            cut_t=gate_ctx.cut_t,
            mode=gate_ctx.mode,
            provider=resolved.provider,
            model=resolved.model_name,
            question=question,
            status=output.status,
            tool_calls=output.tool_calls,
            citations=[c.model_dump() for c in output.citations],
            tokens_used=tokens_used,
            latency_ms=latency_ms,
        )
        lf_trace.set_output(
            {
                "status": output.status,
                "summary": output.summary,
                "tool_calls": output.tool_calls,
                "citations_count": len(output.citations),
                "is_projection": output.is_projection,
            }
        )
        lf_trace.set_metadata(
            {
                "run_id": run_id,
                "status": output.status,
                "latency_ms": latency_ms,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_tokens": cache_read_tokens,
                "cache_write_tokens": cache_write_tokens,
                "tokens_used": tokens_used,
                "estimated_cost_usd": estimated_cost_usd,
                "citations_count": len(output.citations),
            }
        )
        deps.emit(
            "completed",
            {
                "run_id": run_id,
                "langfuse_trace_id": lf_trace.trace_id,
                "status": output.status,
                "latency_ms": latency_ms,
                "tokens_used": tokens_used,
                "estimated_cost_usd": estimated_cost_usd,
            },
        )
        return output, {
            "run_id": run_id,
            "langfuse_trace_id": lf_trace.trace_id,
            "latency_ms": latency_ms,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "tokens_used": tokens_used,
            "estimated_cost_usd": estimated_cost_usd,
            "events": deps.events,
        }
