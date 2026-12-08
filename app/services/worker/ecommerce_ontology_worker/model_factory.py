from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from anthropic import AsyncAnthropicFoundry
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.google import GoogleModel, GoogleModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.azure import AzureProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.google_cloud import GoogleCloudProvider
from pydantic_ai.providers.vercel import VercelProvider

from ecommerce_ontology_core.settings import Settings, get_settings


@dataclass
class ResolvedModel:
    provider: str
    model_name: str
    model: Model


def _extract_user_prompt(messages: list[ModelMessage]) -> str:
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if getattr(part, "part_kind", "") == "user-prompt":
                    return str(part.content)
    return ""


def _extract_tool_returns(messages: list[ModelMessage]) -> list[tuple[str, Any]]:
    returns: list[tuple[str, Any]] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, ToolReturnPart):
                    content = part.content
                    if isinstance(content, str):
                        try:
                            content = json.loads(content)
                        except Exception:
                            pass
                    returns.append((part.tool_name, content))
    return returns


def _output_tool_name(info: AgentInfo) -> str:
    if info.output_tools:
        return info.output_tools[0].name
    return "final_result"


def _detect_cut_from_context(messages: list[ModelMessage]) -> str:
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                txt = str(getattr(part, "content", ""))
                m = re.search(r"corte=([0-9T:\-]+Z)", txt)
                if m:
                    return m.group(1)
    return "2026-11-23T14:00:00Z"


def _detect_meta_from_context(messages: list[ModelMessage]) -> dict[str, str]:
    meta = {
        "store_id": "taller-brumaveta",
        "role": "Compras",
        "cut_t": "2026-11-23T14:00:00Z",
        "mode": "ontologia",
        "provider": "mock",
        "model": "mock-analyst-v1",
    }
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                txt = str(getattr(part, "content", ""))
                for key in meta:
                    m = re.search(rf"{key}=([^\s|;]+)", txt)
                    if m:
                        meta[key] = m.group(1)
    return meta


def _mock_analyst_function(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Deterministic Pydantic AI FunctionModel exercising real tool calls in both ontologia and text_to_sql modes."""
    prompt = _extract_user_prompt(messages)
    q_low = prompt.lower()
    meta = _detect_meta_from_context(messages)
    tool_returns = _extract_tool_returns(messages)
    available_tools = {t.name for t in info.function_tools}
    out_tool = _output_tool_name(info)

    # ==================== BASELINE text_to_sql MODE ====================
    if meta["mode"] == "text_to_sql" and "sql_readonly_query" in available_tools:
        if not tool_returns:
            # Naive Text-to-SQL baseline: queries Silver directly without glossary/RDF/PROV-O
            # Intentionally demonstrates classic traps (e.g. querying raw movements without cut filter or missing PDF/email evidence)
            if "v-001" in q_low or "pulsera" in q_low or "po-demo" in q_low or "stock" in q_low:
                sql = (
                    "SELECT variant_id, pool_id, SUM(on_hand_delta) AS on_hand, "
                    "SUM(committed_delta) AS committed, SUM(on_hand_delta) - SUM(committed_delta) AS available "
                    "FROM silver_inventory_movements WHERE variant_id = 'V-001' AND pool_id = 'FBA-US' "
                    "GROUP BY variant_id, pool_id"
                )
            elif "81000004668" in q_low or "61000044156" in q_low or "reembolso" in q_low:
                sql = "SELECT COUNT(*) AS cnt FROM silver_shopify_refunds WHERE refund_id LIKE '%81000004668%'"
            elif "buen fin" in q_low:
                sql = "SELECT COUNT(*) AS cnt FROM silver_variant_mapping"
            else:
                sql = "SELECT variant_id, sku, title FROM silver_variant_mapping LIMIT 5"
            return ModelResponse(
                parts=[ToolCallPart(tool_name="sql_readonly_query", args={"sql": sql})]
            )

        # Turn 2: synthesize baseline output (no PROV-O citations, naive total without cut isolation)
        rows = tool_returns[0][1] if tool_returns else {}
        avail = None
        if isinstance(rows, dict) and rows.get("rows"):
            first = rows["rows"][0]
            avail = first.get("available")
        result_payload = {
            "question": prompt,
            "store_id": meta["store_id"],
            "role": meta["role"],
            "cut_t": meta["cut_t"],
            "mode": "text_to_sql",
            "provider": meta["provider"],
            "model": meta["model"],
            "status": "ok",
            "summary": (
                f"[Baseline text_to_sql sin glosario ni grafo] Resultado SQL directo sobre Silver: "
                f"available={avail}. Sin citas PROV-O ni verificacion bitemporal de documentos."
            ),
            "metrics": {"available": avail, "raw_sql_rows": rows.get("rows", []) if isinstance(rows, dict) else []},
            "unit_currency": "unidades",
            "freshness": meta["cut_t"],
            "assumptions": ["Consulta SQL libre sin glosario EvoOntology ni filtro de corte bitemporal"],
            "citations": [],
            "pending_decision": None,
            "is_projection": False,
            "tool_calls": [t[0] for t in tool_returns],
            "denial_reason": None,
        }
        return ModelResponse(parts=[ToolCallPart(tool_name=out_tool, args=result_payload)])

    # ==================== ONTOLOGIA MODE ====================
    # Dispatch by case/topic to real Gold SQL + SPARQL + PROV-O tools!
    if not tool_returns:
        calls: list[ToolCallPart] = []

        # Case 4: Cash / BILL-01608 / settlement_estimates (check before Case 1 because prompt mentions Amazon Mexico!)
        if any(k in q_low for k in ("bill-01608", "liquidación", "liquidacion", "cubrir los pagos", "caja", "tesorer", "metas")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "flujo_caja_vencimiento"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "caja_y_estimaciones", "entity_id": "BILL-01608"},
                )
            )
        # Case 1: V-001 shared inventory / PO-DEMO-20261116 / Amazon MX vs US
        elif any(k in q_low for k in ("v-001", "pulsera", "po-demo", "disponibilidad", "agotarse", "amazon méxico", "amazon mexico", "cobertura")) and "cro" not in q_low and "móvil" not in q_low and "movil" not in q_low and "poscompra" not in q_low:
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "cobertura_dias", "variant_id": "V-001", "pool_id": "FBA-US"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "reposicion_abierta", "variant_id": "V-001", "purchase_order_id": "PO-DEMO-20261116"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "po_revision_evidencia", "entity_id": "PO-DEMO-20261116"},
                )
            )
            if any(k in q_low for k in ("simula", "acelera", "impulsamos", "si ", "escenario")):
                calls.append(
                    ToolCallPart(
                        tool_name="simulate_scenario",
                        args={"scenario_type": "v001_demand_lift", "variant_id": "V-001", "demand_multiplier": 1.5},
                    )
                )
        # Case 2: Late Shopify refund 81000004668 / order 61000044156
        elif any(k in q_low for k in ("81000004668", "reembolso tardío", "reembolso tardio")) or ("61000044156" in q_low and meta["role"] != "Soporte" and "flete" not in q_low):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "reembolso_al_corte", "entity_id": "gid://shopify/Refund/81000004668"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "reembolso_corte", "entity_id": "81000004668"},
                )
            )
        # Case 3: Buen Fin MX 2025 vs 2026
        elif any(k in q_low for k in ("buen fin", "2025 y 2026", "2025 vs 2026", "qué nos deja más", "que nos deja mas", "producto estrella")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "puente_buen_fin_mx"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "recargo_ruta", "entity_id": "CARRIER-PEAK-DEMO"},
                )
            )
        # Case 4: Cash / BILL-01608 / settlement_estimates
        elif any(k in q_low for k in ("bill-01608", "liquidación", "liquidacion", "cubrir los pagos", "caja", "tesorer", "metas")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "flujo_caja_vencimiento"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "caja_y_estimaciones", "entity_id": "BILL-01608"},
                )
            )
        # Case 5: PO-00663 / 937.20 / BILL-00712 / R-00706
        elif any(k in q_low for k in ("po-00663", "937.20", "bill-00712", "r-00706", "dos facturas")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "conciliacion_po_facturas", "purchase_order_id": "PO-00663"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "cadena_po_recepciones", "entity_id": "PO-00663"},
                )
            )
        # Case 6: Meta invoice / return freight / Support order check
        elif any(k in q_low for k in ("meta-2026-11", "meta", "fletes de devolución", "fletes de devolucion", "devoluciones", "61000042265", "61000044156", "soporte", "sla", "política", "politica", "campaña")):
            if meta["role"] == "Soporte":
                oid = "61000042265" if "61000042265" in q_low else "61000044156"
                calls.append(
                    ToolCallPart(
                        tool_name="query_gold_metric",
                        args={"metric": "consulta_soporte_pedido", "entity_id": oid},
                    )
                )
            else:
                if any(k in q_low for k in ("meta", "publicidad", "campaña")):
                    calls.append(
                        ToolCallPart(
                            tool_name="query_gold_metric",
                            args={"metric": "conciliacion_medios_meta"},
                        )
                    )
                calls.append(
                    ToolCallPart(
                        tool_name="query_gold_metric",
                        args={"metric": "eventos_devolucion"},
                    )
                )
        # Case 7: V-076 aged stock & simulator
        elif any(k in q_low for k in ("v-076", "envejecido", "baja rotación", "baja rotacion", "piso de contribución", "piso de contribucion", "descuento, bundle")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "stock_envejecido", "variant_id": "V-076"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="simulate_scenario",
                    args={
                        "scenario_type": "v076_clearance",
                        "variant_id": "V-076",
                        "route_id": "SHOP-US",
                        "discount_pct": 15.0,
                        "shipping_subsidy_usd": 0.0,
                        "target_units": 100,
                    },
                )
            )
        # Case 8: 3PL Overcharge Audit
        elif any(k in q_low for k in ("3pl", "tarifario", "sobrepeso", "sobrecobro", "disputable", "reclamar", "cancelado")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "auditoria_3pl_resumen"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_rdf_graph",
                    args={"query_name": "disputas_3pl"},
                )
            )
        # Case 9: Mobile CRO friction & post-purchase cross-sell
        elif any(k in q_low for k in ("móvil", "movil", "cro", "embudo", "convierte mal", "poscompra", "complemento", "size_fit")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "embudo_cro_movil"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "afinidad_poscompra", "variant_id": "V-001"},
                )
            )
        else:
            # Executive daily summary (Q1)
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "cobertura_dias", "variant_id": "V-001", "pool_id": "FBA-US"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_metric",
                    args={"metric": "reposicion_abierta", "variant_id": "V-001", "purchase_order_id": "PO-DEMO-20261116"},
                )
            )

        return ModelResponse(parts=calls)

    # Check if we received evidence IDs from SPARQL/metrics and haven't called lookup_evidence yet
    called_names = [t[0] for t in tool_returns]
    if "lookup_evidence" in available_tools and "lookup_evidence" not in called_names:
        ev_ids: list[str] = []
        for tname, payload in tool_returns:
            if isinstance(payload, dict):
                for row in payload.get("rows", []):
                    if isinstance(row, dict) and row.get("evidence_id"):
                        eid = str(row["evidence_id"])
                        if eid not in ev_ids:
                            ev_ids.append(eid)
                for eid in payload.get("evidence_ids", []):
                    if str(eid) not in ev_ids:
                        ev_ids.append(str(eid))
        if ev_ids:
            return ModelResponse(
                parts=[
                    ToolCallPart(tool_name="lookup_evidence", args={"evidence_id": eid})
                    for eid in ev_ids[:4]
                ]
            )

    # Synthesize final structured RunResult directly from verified deterministic tool outputs
    metrics_out: dict[str, Any] = {}
    citations_out: list[dict[str, Any]] = []
    assumptions_out: list[str] = []
    summary_parts: list[str] = []
    is_projection = False
    pending_decision: str | None = None
    unit_currency = "unidades / USD"

    for tname, payload in tool_returns:
        if not isinstance(payload, dict):
            continue
        if tname == "query_gold_metric":
            mkey = payload.get("metric", "metric")
            metrics_out[mkey] = payload.get("value")
            if payload.get("unit"):
                unit_currency = str(payload["unit"])
            for a in payload.get("assumptions", []):
                if a not in assumptions_out:
                    assumptions_out.append(a)
            if payload.get("notes"):
                summary_parts.append(str(payload["notes"]))
        elif tname == "query_rdf_graph":
            metrics_out[f"rdf_{payload.get('query_name', 'graph')}"] = payload.get("rows", [])
        elif tname == "lookup_evidence":
            if payload.get("status") == "ok":
                citations_out.append(
                    {
                        "evidence_id": payload["evidence_id"],
                        "source_path": payload["source_path"],
                        "locator": payload["locator"],
                        "known_at": payload["known_at"],
                        "excerpt": payload.get("excerpt", "")[:300],
                    }
                )
        elif tname == "simulate_scenario":
            is_projection = True
            metrics_out["simulacion"] = payload
            assumptions_out.append("PROYECCION sujeta a supuestos explicitos (no es dato historico realizado).")
            if payload.get("summary"):
                summary_parts.append(str(payload["summary"]))

    if "cobertura_dias" in metrics_out and isinstance(metrics_out["cobertura_dias"], dict):
        cov = metrics_out["cobertura_dias"]
        po = metrics_out.get("reposicion_abierta") or {}
        summary_parts.insert(
            0,
            f"Corte {meta['cut_t']} — V-001 (Pulsera Orbita) en FBA-US: "
            f"{cov.get('on_hand')} fisicas - {cov.get('committed')} reservadas = {cov.get('available')} vendibles; "
            f"ritmo 7d compartido = {cov.get('shipments_7d_total')}/7 ({cov.get('shipments_7d_amz_us')} AMZ-US + {cov.get('shipments_7d_amz_mx')} AMZ-MX-REMOTE); "
            f"cobertura = {cov.get('coverage_days')} dias. "
            f"PO-DEMO-20261116 ({po.get('quantity')} uds, excluidas del vendible actual): ETA = {po.get('expected_at')} (estado={po.get('status')}).",
        )
        pending_decision = (
            "Compras debe estimar cuanto aceleraria la demanda diaria la promocion BF-2026-AMAZON "
            "para decidir si requiere ajuste promocional o reasignacion antes de la llegada de PO-DEMO-20261116."
        )

    final_summary = " ".join(summary_parts) if summary_parts else f"Consulta completada al corte {meta['cut_t']}."

    result_payload = {
        "question": prompt,
        "store_id": meta["store_id"],
        "role": meta["role"],
        "cut_t": meta["cut_t"],
        "mode": meta["mode"],
        "provider": meta["provider"],
        "model": meta["model"],
        "status": "ok",
        "summary": final_summary,
        "metrics": metrics_out,
        "unit_currency": unit_currency,
        "freshness": meta["cut_t"],
        "assumptions": assumptions_out,
        "citations": citations_out,
        "pending_decision": pending_decision,
        "is_projection": is_projection,
        "tool_calls": called_names,
        "denial_reason": None,
    }
    return ModelResponse(parts=[ToolCallPart(tool_name=out_tool, args=result_payload)])


class ModelFactory:
    """Multi-provider Pydantic AI ModelFactory configured strictly via Settings/.env."""

    @staticmethod
    def build(
        settings: Settings | None = None,
        provider_override: str | None = None,
        model_override: str | None = None,
    ) -> ResolvedModel:
        cfg = settings or get_settings()
        provider = (provider_override or cfg.llm_provider).strip().lower()

        if provider == "mock":
            model_name = model_override or cfg.llm_model or "mock-analyst-v1"
            return ResolvedModel(
                provider="mock",
                model_name=model_name,
                model=FunctionModel(_mock_analyst_function, model_name=model_name),
            )

        if provider == "anthropic":
            api_key = cfg.anthropic_api_key.strip()
            model_name = (model_override or cfg.anthropic_model).strip()
            if not api_key:
                raise ValueError(
                    "Falta credencial de Anthropic en .env: ANTHROPIC_API_KEY."
                )
            # Prevent Anthropic SDK from emitting duplicate child GENERATION spans under pydantic-ai.
            os.environ["ANTHROPIC_OPEN_TELEMETRY"] = "false"
            anth_provider = AnthropicProvider(api_key=api_key)
            anth_settings: AnthropicModelSettings | None = None
            if cfg.anthropic_prompt_cache in ("5m", "1h"):
                ttl = cfg.anthropic_prompt_cache
                anth_settings = AnthropicModelSettings(
                    anthropic_cache_instructions=ttl,
                    anthropic_cache_tool_definitions=ttl,
                    anthropic_cache_messages=ttl,
                )
            return ResolvedModel(
                provider="anthropic",
                model_name=model_name,
                model=AnthropicModel(model_name, provider=anth_provider, settings=anth_settings),
            )

        if provider == "gemini":
            api_key = cfg.gemini_api_key.strip()
            model_name = (model_override or cfg.gemini_model).strip()
            if not api_key:
                raise ValueError(
                    "Falta credencial de Google AI Studio en .env: GEMINI_API_KEY."
                )
            g_provider = GoogleProvider(api_key=api_key)
            g_settings: GoogleModelSettings | None = None
            if cfg.gemini_thinking_level and (
                model_name.startswith("gemini-4") or model_name.startswith("gemini-3")
            ):
                g_settings = GoogleModelSettings(
                    google_thinking_config={"thinking_level": cfg.gemini_thinking_level}
                )
            return ResolvedModel(
                provider="gemini",
                model_name=model_name,
                model=GoogleModel(model_name, provider=g_provider, settings=g_settings),
            )

        if provider == "azure_foundry":
            endpoint = cfg.azure_foundry_endpoint.strip()
            api_key = cfg.azure_foundry_api_key.strip()
            deployment = (model_override or cfg.azure_foundry_deployment).strip()
            if not endpoint or not api_key:
                raise ValueError(
                    "Faltan credenciales de Azure AI Foundry en .env: "
                    "AZURE_FOUNDRY_ENDPOINT y AZURE_FOUNDRY_API_KEY."
                )
            api_fmt = cfg.azure_foundry_api_format.strip().lower()
            use_anthropic = api_fmt == "anthropic" or (
                api_fmt == "auto" and "claude" in deployment.lower()
            )
            if use_anthropic:
                # Microsoft Foundry Anthropic endpoint (e.g. Claude Haiku 5.5)
                foundry_client = AsyncAnthropicFoundry(
                    base_url=endpoint,
                    api_key=api_key,
                    open_telemetry=False,
                )
                anth_provider = AnthropicProvider(anthropic_client=foundry_client)
                anth_settings_az: AnthropicModelSettings | None = None
                if cfg.anthropic_prompt_cache in ("5m", "1h"):
                    ttl = cfg.anthropic_prompt_cache
                    anth_settings_az = AnthropicModelSettings(
                        anthropic_cache_instructions=ttl,
                        anthropic_cache_tool_definitions=ttl,
                        anthropic_cache_messages=ttl,
                    )
                return ResolvedModel(
                    provider="azure_foundry",
                    model_name=deployment,
                    model=AnthropicModel(deployment, provider=anth_provider, settings=anth_settings_az),
                )

            # Microsoft Foundry OpenAI / OpenAI-compatible endpoint (e.g. GPT-6 Luna / Terra)
            is_v1_or_serverless = endpoint.rstrip("/").endswith("/v1") or ".models.ai.azure.com" in endpoint
            api_ver = None if (is_v1_or_serverless or not cfg.azure_foundry_api_version.strip()) else cfg.azure_foundry_api_version.strip()
            az_provider = AzureProvider(
                azure_endpoint=endpoint,
                api_version=api_ver,
                api_key=api_key,
            )
            return ResolvedModel(
                provider="azure_foundry",
                model_name=deployment,
                model=OpenAIChatModel(deployment, provider=az_provider),
            )

        if provider == "vertex":
            model_name = (model_override or cfg.vertex_model).strip()
            project_id = cfg.vertex_project_id.strip()
            location = cfg.vertex_location.strip() or "us-central1"
            if not project_id:
                raise ValueError(
                    "Falta configuracion de Google Vertex AI en .env: VERTEX_PROJECT_ID."
                )
            gc_provider = GoogleCloudProvider(project=project_id, location=location)
            return ResolvedModel(
                provider="vertex",
                model_name=model_name,
                model=GoogleModel(model_name, provider=gc_provider),
            )

        if provider == "vercel":
            api_key = cfg.vercel_ai_gateway_api_key.strip()
            model_name = (model_override or cfg.vercel_ai_gateway_model).strip()
            if not api_key:
                raise ValueError(
                    "Falta credencial de Vercel AI Gateway en .env: VERCEL_AI_GATEWAY_API_KEY."
                )
            v_provider = VercelProvider(
                api_key=api_key,
                base_url=cfg.vercel_ai_gateway_base_url or None,
            )
            return ResolvedModel(
                provider="vercel",
                model_name=model_name,
                model=OpenAIChatModel(model_name, provider=v_provider),
            )

        raise ValueError(
            f"Proveedor LLM desconocido: {provider!r}. Soportados: mock, anthropic, gemini, azure_foundry, vertex, vercel."
        )
