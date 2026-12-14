from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic_ai import Agent, RunContext, UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded

from ecommerce_ontology_core.db import get_latest_published_cut
from ecommerce_ontology_core.models import (
    VALID_MODES,
    AgentMode,
    Role,
    RunResult,
    normalize_agent_mode,
    normalize_cut,
)
from ecommerce_ontology_core.observability import configure_observability, langfuse_trace_context
from ecommerce_ontology_core.pricing import estimate_run_cost_usd
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.glossary import glossary_prompt_block, gold_metadata_prompt_block
from ecommerce_ontology_worker.model_factory import ModelFactory
from ecommerce_ontology_worker.policy import (
    AccessDeniedError,
    AccessGateContext,
    check_request_access,
    record_audit_run,
)
from ecommerce_ontology_worker.tools import (
    execute_evidence_lookup,
    execute_evidence_search,
    execute_gold_sql,
    execute_graph_search,
    execute_graph_traverse,
    execute_inspect_catalog,
    execute_scenario_simulation,
    execute_sql_readonly_gold_baseline,
    execute_sql_readonly_silver,
)

ScenarioName = Literal["demand_lift_coverage", "clearance_margin_check"]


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


def _build_agent(
    mode: AgentMode,
    role: Role,
    cut_t: str,
    store_id: str,
    provider: str,
    model_name: str,
    model: Any,
) -> Agent[AnalystDeps, RunResult]:
    canonical_mode = normalize_agent_mode(mode)
    context_header = (
        f"Contexto obligatorio: store_id={store_id} | role={role} | cut_t={cut_t} | corte={cut_t} | "
        f"mode={mode} | canonical_mode={canonical_mode} | provider={provider} | model={model_name} |"
    )
    has_sim_access = role in ("Finanzas", "Compras")

    shared_rules = (
        "Reglas estrictas (identicas para todos los modos):\n"
        f"- Respeta estrictamente el corte temporal cut_t={cut_t}: responde unicamente con informacion vigente y conocida hasta ese instante; "
        "nunca menciones, uses ni inferas registros, revisiones ni eventos posteriores al corte.\n"
        "- Si una entidad, documento, politica, canal, mercado, moneda o metrica no existe o no es accesible en tus fuentes disponibles, "
        "indicalo explicitamente como 'no observable / sin datos' y JAMAS inventes cifras, politicas ni tasas de cambio.\n"
        "- Entrega un RunResult completo con cifras exactas en metrics y summary, unidad/moneda, corte, supuestos y referencias o citas verificables a las fuentes realmente consultadas."
    )

    if canonical_mode == "ontologia":
        sim_hint = ", simulate_scenario" if has_sim_access else ""
        system_prompt = (
            f"Eres el Data Analyst Agent para Taller Brumaveta.\n"
            f"{context_header}\n"
            f"{glossary_prompt_block(role)}\n"
            "Capa de datos conectada: Ontologia (primitivas semanticas genericas y componibles):\n"
            f"1. inspect_semantic_catalog(domain_filter) -> explora definiciones de negocio, columnas Gold y esquema del grafo Apache AGE.\n"
            f"2. query_gold_sql(sql) -> ejecuta SELECT/WITH en DuckDB sobre tablas Gold autorizadas (pre-filtradas al corte cut_t={cut_t}).\n"
            f"3. search_graph(query, label, limit) y traverse_graph(node_id, edge_types, max_hops) -> navegan relaciones multi-salto en PostgreSQL + Apache AGE (1..3 saltos, filtrado por corte y rol).\n"
            f"4. search_evidence(query, limit) y lookup_evidence(evidence_id) -> buscan y leen pasajes exactos en evidencia/ PROV-O (PDFs, correos, politicas, filas) validando corte y rol.\n"
            + (f"5. simulate_scenario(...) -> calculadora aritmetica explicita (is_projection=True) para proyecciones.\n" if has_sim_access else "")
            + f"Uso de herramientas: usa unicamente las herramientas disponibles (inspect_semantic_catalog, query_gold_sql, search_graph, traverse_graph, search_evidence, lookup_evidence{sim_hint}). "
            "Cuando la pregunta involucre documentos, politicas, correos, ordenes de compra, disputas o trazabilidad, navega el grafo o usa search_evidence y llama a lookup_evidence(evidence_id) para incluir citas verificadas en RunResult.citations.\n"
            f"{shared_rules}"
        )
    elif canonical_mode == "text_to_sql_gold":
        system_prompt = (
            f"Eres el Data Analyst Agent para Taller Brumaveta.\n"
            f"{context_header}\n"
            f"{gold_metadata_prompt_block(role)}\n"
            "Capa de datos conectada: SQL sobre tablas Gold + Silver tabulares autorizadas con metadatos de esquema (sin grafo ni documentos externos).\n"
            "Uso de herramientas:\n"
            "- Usa unicamente sql_readonly_query(sql) sobre las tablas Gold y Silver disponibles en DuckDB.\n"
            "- Puedes listar todas las tablas con: SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name.\n"
            f"{shared_rules}"
        )
    else:
        system_prompt = (
            f"Eres el Data Analyst Agent para Taller Brumaveta.\n"
            f"{context_header}\n"
            "Capa de datos conectada: SQL sobre tablas Silver tabulares autorizadas (sin glosario, sin tablas Gold, sin grafo ni documentos externos).\n"
            "Uso de herramientas:\n"
            "- Usa unicamente sql_readonly_query(sql) sobre las tablas Silver disponibles en DuckDB.\n"
            "- Puedes descubrir tablas con: SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY table_name "
            "y columnas con: SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '<tabla>'.\n"
            f"{shared_rules}"
        )

    agent: Agent[AnalystDeps, RunResult] = Agent(
        model=model,
        deps_type=AnalystDeps,
        output_type=RunResult,
        system_prompt=system_prompt,
        retries=3,
    )

    if canonical_mode == "ontologia":
        @agent.tool
        def inspect_semantic_catalog(
            ctx: RunContext[AnalystDeps],
            domain_filter: str | None = None,
        ) -> dict[str, Any]:
            """Inspecciona el catalogo semantico filtrado por rol: glosario de negocio, tablas/columnas Gold y esquema del grafo Apache AGE."""
            ctx.deps.emit("tool_call", {"tool": "inspect_semantic_catalog", "domain_filter": domain_filter})
            res = execute_inspect_catalog(ctx.deps.gate, ctx.deps.settings, domain_filter=domain_filter)
            ctx.deps.emit(
                "tool_result",
                {
                    "tool": "inspect_semantic_catalog",
                    "tables": len(res.get("gold_tables", {})),
                    "terms": len(res.get("terms", {})),
                },
            )
            return res

        @agent.tool
        def query_gold_sql(
            ctx: RunContext[AnalystDeps],
            sql: str,
        ) -> dict[str, Any]:
            """Ejecuta una consulta SELECT/WITH de solo lectura en DuckDB sobre vistas Gold autorizadas por rol y pre-filtradas estrictamente al corte T."""
            ctx.deps.emit("tool_call", {"tool": "query_gold_sql", "sql": sql[:160]})
            res = execute_gold_sql(ctx.deps.gate, ctx.deps.settings, ctx.deps.storage, sql=sql)
            ctx.deps.emit(
                "tool_result",
                {
                    "tool": "query_gold_sql",
                    "status": res.get("status"),
                    "rows": res.get("row_count", 0),
                },
            )
            return res

        @agent.tool
        def search_graph(
            ctx: RunContext[AnalystDeps],
            query: str = "",
            label: str | None = None,
            limit: int = 20,
        ) -> dict[str, Any]:
            """Busca nodos en el grafo de conocimiento PostgreSQL + Apache AGE del corte T filtrado por rol (por texto en node_id/propiedades y/o etiqueta)."""
            ctx.deps.emit("tool_call", {"tool": "search_graph", "query": query[:80], "label": label})
            res = execute_graph_search(ctx.deps.gate, ctx.deps.settings, query=query, label=label, limit=limit)
            ctx.deps.emit("tool_result", {"tool": "search_graph", "count": res.get("count", 0)})
            return res

        @agent.tool
        def traverse_graph(
            ctx: RunContext[AnalystDeps],
            node_id: str,
            edge_types: list[str] | None = None,
            max_hops: int = 2,
        ) -> dict[str, Any]:
            """Navega relaciones multi-salto (1 <= max_hops <= 3) en Apache AGE partiendo de node_id, filtrando por corte T y rol. Devuelve nodos, aristas y evidence_ids."""
            ctx.deps.emit(
                "tool_call",
                {"tool": "traverse_graph", "node_id": node_id, "max_hops": max_hops, "edge_types": edge_types},
            )
            res = execute_graph_traverse(
                ctx.deps.gate,
                ctx.deps.settings,
                node_id=node_id,
                edge_types=edge_types,
                max_hops=max_hops,
            )
            ctx.deps.emit(
                "tool_result",
                {
                    "tool": "traverse_graph",
                    "nodes": len(res.get("nodes", [])),
                    "edges": len(res.get("edges", [])),
                    "evidences": len(res.get("evidence_ids", [])),
                },
            )
            return res

        @agent.tool
        def search_evidence(
            ctx: RunContext[AnalystDeps],
            query: str,
            limit: int = 10,
        ) -> dict[str, Any]:
            """Busca evidencias documentales PROV-O en ontology.evidence_index (PDFs, correos, politicas, filas) visibles al corte T y autorizadas para tu rol."""
            ctx.deps.emit("tool_call", {"tool": "search_evidence", "query": query[:100]})
            res = execute_evidence_search(ctx.deps.gate, ctx.deps.settings, query=query, limit=limit)
            ctx.deps.emit("tool_result", {"tool": "search_evidence", "count": res.get("count", 0)})
            return res

        @agent.tool
        def lookup_evidence(
            ctx: RunContext[AnalystDeps],
            evidence_id: str,
        ) -> dict[str, Any]:
            """Lee un pasaje/pagina/fila exacta de evidencia saneada PROV-O en evidencia/ revalidando rol y corte T."""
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
                variant_id: str,
                pool_id: str = "FBA-US",
                purchase_order_id: str | None = None,
                route_id: str = "SHOP-US",
                demand_multiplier: float = 1.5,
                discount_pct: float = 15.0,
                shipping_subsidy_usd: float = 0.0,
                target_units: int = 100,
                list_price_usd: float | None = None,
                min_margin_pct: float | None = None,
            ) -> dict[str, Any]:
                """Simulador aritmetico generico (is_projection=True) para cualquier variante: demand_lift_coverage (cobertura vs ETA ante aceleracion de demanda) o clearance_margin_check (contribucion unitaria de liquidacion contrastada contra min_margin_pct de la politica comercial vigente; list_price_usd es opcional: si se omite, el simulador usa el precio unitario observado en Gold/ventas historicas)."""
                ctx.deps.emit("tool_call", {"tool": "simulate_scenario", "scenario_type": scenario_type, "variant_id": variant_id})
                res = execute_scenario_simulation(
                    ctx.deps.gate,
                    ctx.deps.settings,
                    ctx.deps.storage,
                    scenario_type=scenario_type,
                    variant_id=variant_id,
                    pool_id=pool_id,
                    purchase_order_id=purchase_order_id,
                    route_id=route_id,
                    demand_multiplier=demand_multiplier,
                    discount_pct=discount_pct,
                    shipping_subsidy_usd=shipping_subsidy_usd,
                    target_units=target_units,
                    list_price_usd=list_price_usd,
                    min_margin_pct=min_margin_pct,
                )
                ctx.deps.emit("tool_result", {"tool": "simulate_scenario", "scenario_type": scenario_type, "is_projection": True})
                return res

    elif canonical_mode == "text_to_sql_gold":
        @agent.tool
        def sql_readonly_query(
            ctx: RunContext[AnalystDeps],
            sql: str,
        ) -> dict[str, Any]:
            """Consulta SQL libre de solo lectura sobre tablas Gold + Silver autorizadas (sin filtro automatico de corte, sin grafo ni evidencia/)."""
            ctx.deps.emit("tool_call", {"tool": "sql_readonly_query", "sql": sql[:160]})
            res = execute_sql_readonly_gold_baseline(ctx.deps.gate, ctx.deps.settings, ctx.deps.storage, sql=sql)
            ctx.deps.emit("tool_result", {"tool": "sql_readonly_query", "rows": res.get("row_count", 0)})
            return res
    else:
        @agent.tool
        def sql_readonly_query(
            ctx: RunContext[AnalystDeps],
            sql: str,
        ) -> dict[str, Any]:
            """Consulta SQL libre de solo lectura sobre Silver (modo baseline text_to_sql_silver sin Gold, glosario ni grafo)."""
            ctx.deps.emit("tool_call", {"tool": "sql_readonly_query", "sql": sql[:160]})
            res = execute_sql_readonly_silver(ctx.deps.gate, ctx.deps.settings, ctx.deps.storage, sql=sql)
            ctx.deps.emit("tool_result", {"tool": "sql_readonly_query", "rows": res.get("row_count", 0)})
            return res

    return agent


def _is_transient_llm_error(exc: Exception) -> bool:
    cls_name = type(exc).__name__.lower()
    msg = str(exc).lower()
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
    cut_t: str | None = None,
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
    is_current_mode = cut_t is None or not str(cut_t).strip() or str(cut_t).strip().lower() in ("latest", "current", "now", "hoy")
    canonical_cut = get_latest_published_cut(cfg, store_id) if is_current_mode else normalize_cut(str(cut_t))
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
                cut_t=None if is_current_mode else canonical_cut,
                mode=mode,
                question=question,
                settings=cfg,
                max_tokens=max_tokens,
            )
        except AccessDeniedError as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            denied_role: Role = role if role in ("Finanzas", "Compras", "Marketing", "Soporte") else "Soporte"  # type: ignore[assignment]
            denied_mode: AgentMode = mode if mode in VALID_MODES else "ontologia"  # type: ignore[assignment]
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
                output.store_id = gate_ctx.store_id
                output.role = gate_ctx.role
                output.cut_t = gate_ctx.cut_t
                output.mode = gate_ctx.mode
                output.provider = resolved.provider
                output.model = resolved.model_name
                actual_tools = [ev["tool"] for ev in deps.events if ev.get("type") == "tool_call" and ev.get("tool")]
                if actual_tools and not output.tool_calls:
                    output.tool_calls = actual_tools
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
