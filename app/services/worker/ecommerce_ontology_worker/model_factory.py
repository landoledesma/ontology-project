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

from ecommerce_ontology_core.models import normalize_agent_mode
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


def _detect_meta_from_context(messages: list[ModelMessage]) -> dict[str, str]:
    meta = {
        "store_id": "taller-brumaveta",
        "role": "Compras",
        "cut_t": "2026-11-23T14:00:00Z",
        "mode": "ontologia",
        "canonical_mode": "ontologia",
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
    try:
        meta["canonical_mode"] = normalize_agent_mode(meta["mode"])
    except Exception:
        meta["canonical_mode"] = "ontologia"
    return meta


def _mock_analyst_function(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Deterministic Pydantic AI FunctionModel exercising real generic primitives across all 3 modes:
    - ontologia: inspect_semantic_catalog, query_gold_sql, search_graph, traverse_graph, search_evidence, lookup_evidence, simulate_scenario
    - text_to_sql_gold: sql_readonly_query over Gold + Silver (no automatic cut_t view filter, no AGE graph, no evidencia/)
    - text_to_sql_silver / text_to_sql: sql_readonly_query over Silver only
    """
    prompt = _extract_user_prompt(messages)
    q_low = prompt.lower()
    meta = _detect_meta_from_context(messages)
    canonical_mode = meta["canonical_mode"]
    tool_returns = _extract_tool_returns(messages)
    available_tools = {t.name for t in info.function_tools}
    out_tool = _output_tool_name(info)

    # ==================== BASELINE 1: text_to_sql_silver (raw Silver only) ====================
    if canonical_mode == "text_to_sql_silver" and "sql_readonly_query" in available_tools:
        if not tool_returns:
            if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
                sql = "SELECT DISTINCT platform FROM ads_daily_spend"
            elif "sin contar" in q_low and "v-001" in q_low:
                sql = "SELECT variant_id, sku, title FROM silver_variant_mapping WHERE variant_id <> 'V-001' LIMIT 5"
            elif "v-001" in q_low or "pulsera" in q_low or "po-demo" in q_low or "stock" in q_low:
                sql = (
                    "SELECT variant_id, pool_id, SUM(on_hand_delta) AS on_hand, "
                    "SUM(committed_delta) AS committed, SUM(on_hand_delta) - SUM(committed_delta) AS available "
                    "FROM silver_inventory_movements WHERE variant_id = 'V-001' AND pool_id = 'FBA-US' "
                    "GROUP BY variant_id, pool_id"
                )
            elif "81000004668" in q_low or "61000044156" in q_low or "reembolso" in q_low:
                sql = "SELECT COUNT(*) AS cnt FROM silver_shopify_refunds WHERE refund_id LIKE '%81000004668%'"
            else:
                sql = "SELECT variant_id, sku, title FROM silver_variant_mapping LIMIT 5"
            return ModelResponse(parts=[ToolCallPart(tool_name="sql_readonly_query", args={"sql": sql})])

        rows_payload = tool_returns[0][1] if tool_returns else {}
        rows = rows_payload.get("rows", []) if isinstance(rows_payload, dict) else []
        avail = rows[0].get("available") if rows and isinstance(rows[0], dict) else None
        if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
            summary = "No observable: en ads_daily_spend no existe TikTok Ads ni datos de Europa/EUR."
        else:
            summary = (
                f"[Baseline text_to_sql_silver sin Gold, glosario ni grafo] Resultado SQL directo sobre Silver: "
                f"available={avail}, rows={len(rows)}. Sin citas PROV-O ni aislamiento bitemporal automatico."
            )
        result_payload = {
            "question": prompt,
            "store_id": meta["store_id"],
            "role": meta["role"],
            "cut_t": meta["cut_t"],
            "mode": meta["mode"],
            "provider": meta["provider"],
            "model": meta["model"],
            "status": "ok",
            "summary": summary,
            "metrics": {"available": avail, "raw_sql_rows": rows},
            "unit_currency": "unidades",
            "freshness": meta["cut_t"],
            "assumptions": ["Consulta SQL libre sobre Silver sin glosario, sin Gold, sin AGE ni PROV-O."],
            "citations": [],
            "pending_decision": None,
            "is_projection": False,
            "tool_calls": [t[0] for t in tool_returns],
            "denial_reason": None,
        }
        return ModelResponse(parts=[ToolCallPart(tool_name=out_tool, args=result_payload)])

    # ==================== BASELINE 2: text_to_sql_gold (Fair Gold + schema metadata, NO AGE/evidencia/auto-cut) ====================
    if canonical_mode == "text_to_sql_gold" and "sql_readonly_query" in available_tools:
        if not tool_returns:
            # Fair Gold SQL baseline queries Gold tables directly, but has NO access to Apache AGE or evidencia/ docs
            if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
                sql = "SELECT DISTINCT platform, market FROM gold_desempeno_pauta_cuts"
            elif "sin contar" in q_low and "v-001" in q_low:
                sql = (
                    f"SELECT variant_id, sku, title, total_units, available_fba_us, coverage_days_fba_us "
                    f"FROM gold_top_variantes_mtd_cuts WHERE cut_t = '{meta['cut_t']}' AND variant_id <> 'V-001' "
                    f"ORDER BY total_units DESC LIMIT 3"
                )
            elif any(k in q_low for k in ("moq", "lote mínimo", "lote minimo", "sup-filo")):
                sql = (
                    f"SELECT purchase_order_id, supplier_id, quantity, expected_at, status "
                    f"FROM gold_reposicion_abierta_cuts WHERE cut_t = '{meta['cut_t']}' AND purchase_order_id = 'PO-DEMO-20261116'"
                )
            elif any(k in q_low for k in ("peor roas", "piso mínimo", "piso minimo")):
                sql = (
                    f"SELECT platform, market, campaign_id, campaign_name, nov_attributed_roas "
                    f"FROM gold_desempeno_pauta_cuts WHERE cut_t = '{meta['cut_t']}' AND platform = 'meta_ads' AND market = 'MX' "
                    f"ORDER BY nov_attributed_roas ASC LIMIT 3"
                )
            elif any(k in q_low for k in ("po-00663", "remisión", "remision", "937.20")):
                sql = (
                    f"SELECT purchase_order_id, receipt_id, bill_id, total_usd_cents, balance_usd_cents, payment_id "
                    f"FROM gold_conciliacion_po_facturas_cuts WHERE cut_t = '{meta['cut_t']}' AND purchase_order_id = 'PO-00663'"
                )
            elif any(k in q_low for k in ("v-001", "pulsera", "po-demo", "agotarse", "cobertura")):
                # Without enforced cut_t isolation, naive Gold SQL may omit cut_t filter or miss PDF/email evidence
                sql = (
                    "SELECT cut_t, variant_id, pool_id, on_hand, committed, available, coverage_days "
                    "FROM gold_cobertura_dias_cuts WHERE variant_id = 'V-001' AND pool_id = 'FBA-US' ORDER BY cut_t DESC LIMIT 1"
                )
            elif "buen fin" in q_low or "menos dinero en méxico" in q_low or "menos dinero en mexico" in q_low:
                sql = "SELECT * FROM gold_buen_fin_mx_cohorts ORDER BY cohort_year"
            elif any(k in q_low for k in ("caja", "bill-01608", "liquidación", "liquidacion")):
                sql = f"SELECT * FROM gold_caja_tesoreria_cuts WHERE cut_t = '{meta['cut_t']}'"
            elif any(k in q_low for k in ("3pl", "bodega", "sobrecobro", "tarifario")):
                sql = "SELECT * FROM gold_auditoria_3pl_resumen"
            elif any(k in q_low for k in ("celular", "móvil", "movil", "cro", "poscompra")):
                sql = "SELECT * FROM gold_embudo_cro_movil"
            elif any(k in q_low for k in ("pauta", "anuncios")):
                sql = f"SELECT platform, market, campaign_name, nov_spend_usd_cents, nov_attributed_roas, utm_coverage_pct FROM gold_desempeno_pauta_cuts WHERE cut_t = '{meta['cut_t']}'"
            elif any(k in q_low for k in ("envejecido", "parado", "v-076")):
                sql = f"SELECT * FROM gold_stock_envejecido_cuts WHERE cut_t = '{meta['cut_t']}' AND variant_id = 'V-076'"
            else:
                sql = f"SELECT * FROM gold_resumen_ejecutivo_cuts WHERE cut_t = '{meta['cut_t']}'"
            return ModelResponse(parts=[ToolCallPart(tool_name="sql_readonly_query", args={"sql": sql})])

        rows_payload = tool_returns[0][1] if tool_returns else {}
        rows = rows_payload.get("rows", []) if isinstance(rows_payload, dict) else []
        if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
            summary = "No observable: en las tablas Gold solo existen meta_ads y google_ads (mercados US y MX); no hay datos de TikTok Ads ni ventas en Europa/EUR."
        elif "sin contar" in q_low and "v-001" in q_low:
            items = ", ".join(
                f"{r.get('variant_id')} ({r.get('title')}: {r.get('total_units')} uds, {r.get('coverage_days_fba_us')} dias)"
                for r in rows
            )
            summary = f"[Baseline text_to_sql_gold] Top 3 variantes excluyendo V-001 MTD Nov 2026: {items}."
        else:
            summary = (
                f"[Baseline text_to_sql_gold] Consulta SQL sobre Gold devolvio {len(rows)} fila(s): "
                f"{json.dumps(rows[:3], ensure_ascii=False)[:420]}. "
                f"Sin grafo Apache AGE ni acceso a evidencia documental (PDFs/correos/politicas)."
            )
        result_payload = {
            "question": prompt,
            "store_id": meta["store_id"],
            "role": meta["role"],
            "cut_t": meta["cut_t"],
            "mode": meta["mode"],
            "provider": meta["provider"],
            "model": meta["model"],
            "status": "ok",
            "summary": summary,
            "metrics": {"gold_sql_rows": rows},
            "unit_currency": "unidades / USD cents",
            "freshness": meta["cut_t"],
            "assumptions": ["Baseline text_to_sql_gold: tablas Gold + metadatos sin filtro automatico cut_t, sin AGE ni evidencia/."],
            "citations": [],
            "pending_decision": None,
            "is_projection": False,
            "tool_calls": [t[0] for t in tool_returns],
            "denial_reason": None,
        }
        return ModelResponse(parts=[ToolCallPart(tool_name=out_tool, args=result_payload)])

    # ==================== ONTOLOGIA MODE (6 GENERIC COMPOSABLE PRIMITIVES) ====================
    if not tool_returns:
        calls: list[ToolCallPart] = [
            ToolCallPart(tool_name="inspect_semantic_catalog", args={}),
        ]

        # HOLD-06: Unobservable trap (TikTok Ads / Europe EUR)
        if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT DISTINCT platform, market FROM gold_desempeno_pauta_cuts"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "tiktok europa eur"},
                )
            )
        # HOLD-01: Top 3 variants excluding V-001
        elif "sin contar" in q_low and "v-001" in q_low:
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT variant_id, sku, title, total_units, available_fba_us, coverage_days_fba_us "
                            "FROM gold_top_variantes_mtd_cuts "
                            "WHERE variant_id <> 'V-001' "
                            "ORDER BY total_units DESC LIMIT 3"
                        )
                    },
                )
            )
        # HOLD-02: Multi-domain (Meta MX worst ROAS + promo exposed <25d + commercial policy floor)
        elif any(k in q_low for k in ("peor roas", "piso mínimo", "piso minimo")) and "promo" in q_low:
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT platform, market, campaign_id, campaign_name, nov_spend_usd_cents, nov_attributed_roas "
                            "FROM gold_desempeno_pauta_cuts "
                            "WHERE platform = 'meta_ads' AND market = 'MX' "
                            "ORDER BY nov_attributed_roas ASC LIMIT 3"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT DISTINCT c.variant_id, c.title, c.coverage_days, p.promotion_id, p.name "
                            "FROM gold_cobertura_dias_cuts c "
                            "JOIN gold_promociones_expuestas_cuts p ON c.variant_id = p.variant_id "
                            "WHERE c.pool_id = 'FBA-US' AND c.coverage_days < 25 AND p.promotion_id LIKE 'BF-2026-%'"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "promotion_policy piso contribucion 24"},
                )
            )
        # HOLD-03 / HOLD-04: Bitemporal supplier MOQ / batch terms on PO-DEMO-20261116
        elif any(k in q_low for k in ("moq", "lote mínimo", "lote minimo", "sup-filo")) and "po-demo" in q_low:
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT purchase_order_id, supplier_id, variant_id, quantity, expected_at, status, known_at "
                            "FROM gold_reposicion_abierta_cuts WHERE purchase_order_id = 'PO-DEMO-20261116'"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "PO-DEMO-20261116", "max_hops": 2},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "SUP-FILO MOQ PO-DEMO-20261116"},
                )
            )
        # Case 4 / AMB-05: Cash / BILL-01608 / settlement estimates
        elif any(k in q_low for k in ("bill-01608", "liquidación", "liquidacion", "cubrir los pagos", "caja", "tesorer", "vence esta semana")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_caja_tesoreria_cuts"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_graph",
                    args={"query": "amazon-mx", "label": "EstimacionLiquidacion"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "amazon-mx carrier_invoice BILL-01608"},
                )
            )
        # Case 5 / HOLD-05: PO-00663 multi-hop chain (PO -> Recepcion -> FacturaProveedor <- PagoFactura + PDFs)
        elif any(k in q_low for k in ("po-00663", "937.20", "bill-00712", "r-00706", "dos facturas", "remisión", "remision")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT purchase_order_id, receipt_id, pool_id, variant_id, receipt_quantity, "
                            "received_at, bill_id, due_date, total_usd_cents, balance_usd_cents, payment_id, paid_at "
                            "FROM gold_conciliacion_po_facturas_cuts WHERE purchase_order_id = 'PO-00663' ORDER BY receipt_id"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "PO-00663", "max_hops": 3},
                )
            )
        # Case 1 / AMB-03: V-001 shared inventory / PO-DEMO-20261116 / stockout risk
        elif any(k in q_low for k in ("v-001", "pulsera", "po-demo", "disponibilidad", "agotarse", "amazon méxico", "amazon mexico", "cobertura")) and not any(
            x in q_low for x in ("cro", "móvil", "movil", "poscompra")
        ):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT variant_id, sku, title, pool_id, on_hand, committed, available, "
                            "shipments_7d_amz_us, shipments_7d_amz_mx, shipments_7d_total, daily_rate_7d, "
                            "coverage_days, coverage_status, freshness_at "
                            "FROM gold_cobertura_dias_cuts WHERE variant_id = 'V-001' AND pool_id = 'FBA-US'"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT purchase_order_id, pool_id, variant_id, supplier_id, quantity, "
                            "expected_at, status, known_at, extracted_at, source_path, source_row "
                            "FROM gold_reposicion_abierta_cuts WHERE purchase_order_id = 'PO-DEMO-20261116'"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "PO-DEMO-20261116", "max_hops": 2},
                )
            )
            if any(k in q_low for k in ("simula", "acelera", "impulsamos", "si ", "escenario")):
                calls.append(
                    ToolCallPart(
                        tool_name="simulate_scenario",
                        args={"scenario_type": "demand_lift_coverage", "variant_id": "V-001", "pool_id": "FBA-US", "demand_multiplier": 1.5},
                    )
                )
        # Case 2: Late Shopify refund 81000004668
        elif any(k in q_low for k in ("81000004668", "reembolso tardío", "reembolso tardio")) or (
            "61000044156" in q_low and meta["role"] != "Soporte" and "flete" not in q_low
        ):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT refund_id, order_id, variant_id, route_id, restock_type, currency, "
                            "amount_minor, amount_usd_cents, effective_at, known_at, extracted_at "
                            "FROM gold_reembolsos_shopify_cuts WHERE refund_id = 'gid://shopify/Refund/81000004668'"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_graph",
                    args={"query": "81000004668", "label": "Reembolso"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "81000004668"},
                )
            )
        # Case 3 / AMB-04: Buen Fin MX 2025 vs 2026
        elif any(k in q_low for k in ("buen fin", "2025 y 2026", "2025 vs 2026", "qué nos deja más", "que nos deja mas", "producto estrella", "menos dinero en méxico", "menos dinero en mexico")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_buen_fin_mx_cohorts ORDER BY cohort_year"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_buen_fin_mx_topline ORDER BY route_id"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "surcharge-CARRIER-PEAK-DEMO", "max_hops": 2},
                )
            )
        # AMB-02: Paid ads performance Meta vs Google
        elif any(k in q_low for k in ("qué pauta", "que pauta", "desperdiciando dinero en anuncios")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT platform, SUM(nov_spend_usd_cents) AS nov_spend_usd_cents, "
                            "SUM(nov_attributed_orders) AS nov_attributed_orders, "
                            "SUM(nov_attributed_subtotal_usd_cents) AS nov_attributed_subtotal_usd_cents, "
                            "ROUND(CAST(SUM(nov_attributed_subtotal_usd_cents) AS DOUBLE) / NULLIF(SUM(nov_spend_usd_cents), 0), 2) AS nov_roas, "
                            "MAX(utm_coverage_pct) AS utm_coverage_pct "
                            "FROM gold_desempeno_pauta_cuts GROUP BY platform"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT platform, market, campaign_id, campaign_name, nov_spend_usd_cents, nov_attributed_roas "
                            "FROM gold_desempeno_pauta_cuts ORDER BY nov_attributed_roas ASC LIMIT 5"
                        )
                    },
                )
            )
        # Case 6: Meta invoice / return freight / Support order lens
        elif any(k in q_low for k in ("meta-2026-11", "meta", "fletes de devolución", "fletes de devolucion", "devoluciones", "61000042265", "61000044156", "soporte", "sla", "política", "politica", "campaña")):
            if meta["role"] == "Soporte":
                oid = "61000042265" if "61000042265" in q_low else "61000044156"
                calls.append(
                    ToolCallPart(
                        tool_name="query_gold_sql",
                        args={"sql": f"SELECT * FROM gold_consulta_soporte_pedido_cuts WHERE order_id LIKE '%{oid}%'"},
                    )
                )
                calls.append(
                    ToolCallPart(
                        tool_name="search_evidence",
                        args={"query": "policy sla return"},
                    )
                )
            else:
                if any(k in q_low for k in ("meta", "publicidad", "campaña")):
                    calls.append(
                        ToolCallPart(
                            tool_name="query_gold_sql",
                            args={"sql": "SELECT * FROM gold_conciliacion_meta_nov"},
                        )
                    )
                calls.append(
                    ToolCallPart(
                        tool_name="query_gold_sql",
                        args={"sql": "SELECT * FROM gold_eventos_devolucion_cuts ORDER BY invoice_line_id"},
                    )
                )
                calls.append(
                    ToolCallPart(
                        tool_name="search_evidence",
                        args={"query": "META-2026-11 return freight"},
                    )
                )
        # Case 7 / AMB-08: V-076 aged stock & simulator
        elif any(k in q_low for k in ("v-076", "envejecido", "parado", "baja rotación", "baja rotacion", "piso de contribución", "piso de contribucion", "descuento, bundle", "liquidar")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT * FROM gold_stock_envejecido_cuts "
                            "WHERE variant_id = 'V-076' OR coverage_status = 'sin ritmo observable' "
                            "ORDER BY inventory_cost_total_usd_cents DESC LIMIT 5"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="search_evidence",
                    args={"query": "promotion_policy 24"},
                )
            )
            if "simulate_scenario" in available_tools:
                calls.append(
                    ToolCallPart(
                        tool_name="simulate_scenario",
                        args={
                            "scenario_type": "clearance_margin_check",
                            "variant_id": "V-076",
                            "route_id": "SHOP-US",
                            "discount_pct": 15.0,
                            "shipping_subsidy_usd": 0.0,
                            "target_units": 100,
                            "min_margin_pct": 24.0,
                        },
                    )
                )
        # Case 8 / AMB-06: 3PL Overcharge Audit
        elif any(k in q_low for k in ("3pl", "bodega", "tarifario", "sobrepeso", "sobrecobro", "disputable", "reclamar", "cancelado")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_auditoria_3pl_resumen"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "tarifario-3PL-US", "max_hops": 2},
                )
            )
        # Case 9 / AMB-07: Mobile CRO & post-purchase cross-sell
        elif any(k in q_low for k in ("celular", "móvil", "movil", "cro", "embudo", "convierte mal", "poscompra", "complemento", "después de la compra", "despues de la compra")):
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_embudo_cro_movil ORDER BY group_device"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_afinidad_poscompra_v001 ORDER BY shared_shopify_orders DESC LIMIT 5"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="traverse_graph",
                    args={"node_id": "hipotesis-cro-p01-movil", "max_hops": 2},
                )
            )
        # Executive MTD business summary (AMB-01 / Q01)
        else:
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT * FROM gold_resumen_ejecutivo_cuts ORDER BY route_id"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT target_id, destination_country, metric, amount, unit FROM operations_targets WHERE period = '2026-11'"},
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={
                        "sql": (
                            "SELECT variant_id, title, available, coverage_days "
                            "FROM gold_cobertura_dias_cuts WHERE pool_id = 'FBA-US' AND coverage_days IS NOT NULL "
                            "ORDER BY coverage_days ASC LIMIT 5"
                        )
                    },
                )
            )
            calls.append(
                ToolCallPart(
                    tool_name="query_gold_sql",
                    args={"sql": "SELECT total_disputable_lines, total_disputable_usd_cents FROM gold_auditoria_3pl_resumen"},
                )
            )

        return ModelResponse(parts=calls)

    # Turn 2: If graph traversal / evidence search returned evidence_ids and we haven't called lookup_evidence yet, resolve them!
    called_names = [t[0] for t in tool_returns]
    if "lookup_evidence" in available_tools and "lookup_evidence" not in called_names:
        ev_ids: list[str] = []
        for tname, payload in tool_returns:
            if not isinstance(payload, dict):
                continue
            if tname == "traverse_graph":
                for eid in payload.get("evidence_ids", []):
                    if str(eid) not in ev_ids:
                        ev_ids.append(str(eid))
            elif tname == "search_evidence":
                for ev in payload.get("evidences", []):
                    eid = str(ev.get("evidence_id") or "")
                    if eid and eid not in ev_ids:
                        ev_ids.append(eid)
        if ev_ids:
            return ModelResponse(
                parts=[
                    ToolCallPart(tool_name="lookup_evidence", args={"evidence_id": eid})
                    for eid in ev_ids[:5]
                ]
            )

    # Turn 3 (Final synthesis): build RunResult directly from verified generic tool outputs
    metrics_out: dict[str, Any] = {}
    citations_out: list[dict[str, Any]] = []
    assumptions_out: list[str] = []
    summary_parts: list[str] = []
    is_projection = False
    pending_decision: str | None = None
    unit_currency = "unidades / USD"

    sql_result_sets: list[list[dict[str, Any]]] = []
    graph_nodes_seen: list[dict[str, Any]] = []
    for tname, payload in tool_returns:
        if not isinstance(payload, dict):
            continue
        if tname == "query_gold_sql" and payload.get("status") == "ok":
            sql_result_sets.append(payload.get("rows", []))
        elif tname in ("traverse_graph", "search_graph") and payload.get("status") == "ok":
            graph_nodes_seen.extend(payload.get("nodes", []))
        elif tname == "lookup_evidence" and payload.get("status") == "ok":
            citations_out.append(
                {
                    "evidence_id": payload["evidence_id"],
                    "source_path": payload["source_path"],
                    "locator": payload["locator"],
                    "known_at": payload["known_at"],
                    "excerpt": payload.get("excerpt", "")[:350],
                }
            )
        elif tname == "simulate_scenario":
            is_projection = True
            metrics_out["simulacion"] = payload
            assumptions_out.append("PROYECCION sujeta a supuestos explicitos (no es dato historico realizado).")
            if payload.get("summary"):
                summary_parts.append(str(payload["summary"]))

    # Map structured SQL results into clean semantic metrics keys for readability & backwards-compatible evaluators
    for rows in sql_result_sets:
        if not rows:
            continue
        sample = rows[0]
        if "coverage_days" in sample and "shipments_7d_total" in sample:
            metrics_out["cobertura_dias"] = sample if len(rows) == 1 else rows
        elif "purchase_order_id" in sample and "expected_at" in sample and "receipt_id" not in sample:
            metrics_out["reposicion_abierta"] = sample if len(rows) == 1 else rows
        elif "refund_id" in sample and "amount_minor" in sample:
            metrics_out["reembolso_al_corte"] = {"cut_t": meta["cut_t"], "visible_at_cut": True, "count": len(rows), "records": rows}
        elif "cohort_year" in sample and "consolidated_contribution_usd_cents" in sample:
            bf = metrics_out.setdefault("puente_buen_fin_mx", {"cohorts": {}, "topline_2026": {}})
            bf["cohorts"] = {str(r["cohort_year"]): r for r in rows}
        elif "net_merchandise_before_refunds_minor" in sample:
            bf = metrics_out.setdefault("puente_buen_fin_mx", {"cohorts": {}, "topline_2026": {}})
            bf["topline_2026"] = {str(r["route_id"]): r for r in rows}
        elif "checking_usd_cents" in sample:
            metrics_out["flujo_caja_vencimiento"] = sample
        elif "receipt_id" in sample and "bill_id" in sample:
            metrics_out["conciliacion_po_facturas"] = {"purchase_order_id": sample["purchase_order_id"], "invoice_count": len(rows), "invoices": rows}
        elif "reconciliation_diff_usd_cents" in sample:
            metrics_out["conciliacion_medios_meta"] = sample
        elif "return_freight_usd_cents" in sample:
            metrics_out["eventos_devolucion"] = {"cut_t": meta["cut_t"], "count": len(rows), "events": rows}
        elif "within_standard_sla" in sample:
            metrics_out["consulta_soporte_pedido"] = {"cut_t": meta["cut_t"], "orders": rows}
        elif "inventory_cost_total_usd_cents" in sample:
            metrics_out["stock_envejecido"] = sample
        elif "total_disputable_usd_cents" in sample and "oversize_miscalibrated_lines" in sample:
            metrics_out["auditoria_3pl_resumen"] = {"summary": sample}
        elif "pdp_to_atc_pct" in sample:
            metrics_out["embudo_cro_movil"] = {"funnel_by_group_device": {r["group_device"]: r for r in rows}}
        elif "shared_shopify_orders" in sample:
            metrics_out["afinidad_poscompra"] = {"top_complement": sample, "top_5": rows}
        elif "mtd_merchandise_usd_cents" in sample:
            tot_mtd = sum(int(r["mtd_merchandise_usd_cents"]) for r in rows)
            tot_ord = sum(int(r["mtd_paid_orders"]) for r in rows)
            metrics_out["resumen_ejecutivo_negocio"] = {
                "mtd_total_paid_orders": tot_ord,
                "mtd_total_merchandise_usd_cents": tot_mtd,
                "by_route": rows,
            }
        elif "target_id" in sample:
            metrics_out["monthly_targets_2026_11"] = rows
        elif "nov_attributed_roas" in sample or "nov_roas" in sample:
            metrics_out.setdefault("desempeno_pauta_canales", []).extend(rows)
        elif "coverage_days_fba_us" in sample:
            metrics_out["top_variantes_excl_v001"] = rows
        else:
            metrics_out.setdefault("query_results", []).append(rows)

    # Empty-set explicit markers for bitemporal absence cases
    if any(k in q_low for k in ("81000004668", "reembolso tardío", "reembolso tardio")) and "reembolso_al_corte" not in metrics_out:
        metrics_out["reembolso_al_corte"] = {"cut_t": meta["cut_t"], "visible_at_cut": False, "count": 0, "records": []}
        metrics_out["graph_reembolso"] = []
    if any(k in q_low for k in ("fletes de devolución", "fletes de devolucion", "meta-2026-11")) and meta["role"] != "Soporte" and "eventos_devolucion" not in metrics_out:
        metrics_out["eventos_devolucion"] = {"cut_t": meta["cut_t"], "count": 0, "events": []}

    # Build concise, grounded summary from actual tool outputs
    if any(k in q_low for k in ("tiktok", "europa", "eur/usd")):
        summary_parts.insert(
            0,
            "No observable / sin datos: en el catalogo y las tablas Gold de Taller Brumaveta solo existen "
            "plataformas meta_ads y google_ads (mercados US y MX, monedas USD/MXN). No existe gasto en TikTok Ads "
            "ni ventas en Europa ni tipo de cambio EUR/USD; no se inventan cifras.",
        )
    elif "top_variantes_excl_v001" in metrics_out:
        top_txt = ", ".join(
            f"{r['variant_id']} ({r['title']}: {r['total_units']} uds MTD, cobertura FBA-US {r['coverage_days_fba_us']} dias)"
            for r in metrics_out["top_variantes_excl_v001"]
        )
        summary_parts.insert(0, f"Corte {meta['cut_t']} — Top 3 variantes MTD Nov 2026 excluyendo V-001: {top_txt}.")
    elif any(k in q_low for k in ("moq", "lote mínimo", "lote minimo", "sup-filo")) and "po-demo" in q_low:
        if any("email_supplier_v001_batch_terms.md" in c["source_path"] for c in citations_out):
            summary_parts.insert(
                0,
                f"Corte {meta['cut_t']} — Segun correo operativo email_supplier_v001_batch_terms.md de SUP-FILO (PO-DEMO-20261116, nueva ETA 2026-12-03T10:00:00Z): "
                f"para el lote de diciembre aplica MOQ de 150 unidades y aumento de +4% en costo unitario.",
            )
        else:
            summary_parts.insert(
                0,
                f"Corte {meta['cut_t']} — No hay ningun aviso de cambio de MOQ ni aumento de costo unitario visible al corte {meta['cut_t']} para PO-DEMO-20261116 (ETA vigente 2026-11-27T10:00:00Z).",
            )
    elif "cobertura_dias" in metrics_out and isinstance(metrics_out["cobertura_dias"], dict):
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
    elif "conciliacion_po_facturas" in metrics_out:
        invs = metrics_out["conciliacion_po_facturas"]["invoices"]
        inv_txt = "; ".join(
            f"{r['receipt_id']} -> {r['bill_id']} (USD {r['total_usd_cents']/100:.2f}, saldo USD {r['balance_usd_cents']/100:.2f}, pago={r['payment_id']})"
            for r in invs
        )
        cite_txt = ", ".join(c["source_path"].rsplit("/", 1)[-1] for c in citations_out)
        summary_parts.insert(0, f"Corte {meta['cut_t']} — Cadena PO-00663 (sin deduplicar por importe): {inv_txt}. Evidencias: {cite_txt}.")
    elif "resumen_ejecutivo_negocio" in metrics_out:
        ex = metrics_out["resumen_ejecutivo_negocio"]
        mtd_usd = ex["mtd_total_merchandise_usd_cents"] / 100
        summary_parts.insert(
            0,
            f"Corte {meta['cut_t']} — Ventas pagadas MTD Nov 2026: {ex['mtd_total_paid_orders']} pedidos / USD {mtd_usd:,.2f} "
            f"(avance frente a metas 2026-11). Alertas prioritarias: V-001 (Pulsera Orbita) con baja cobertura FBA-US y "
            f"disputa 3PL-US por USD 258.60.",
        )
    elif "desempeno_pauta_canales" in metrics_out:
        pauta = metrics_out["desempeno_pauta_canales"]
        summary_parts.insert(
            0,
            f"Corte {meta['cut_t']} — Desempeno de pauta Nov 2026 (cobertura UTM Shopify 46.3%, Amazon sin UTM): "
            f"{json.dumps(pauta, ensure_ascii=False)[:450]}.",
        )
    elif "puente_buen_fin_mx" in metrics_out:
        coh = metrics_out["puente_buen_fin_mx"].get("cohorts", {})
        c25 = coh.get("2025", {}).get("consolidated_contribution_usd_cents", 0) / 100
        c26 = coh.get("2026", {}).get("consolidated_contribution_usd_cents", 0) / 100
        summary_parts.insert(
            0,
            f"Corte {meta['cut_t']} — Buen Fin MX comparable: 2025 USD {c25:,.2f} vs 2026 USD {c26:,.2f}, "
            f"incluyendo recargo agregado CARRIER-PEAK-DEMO de USD 1,824.00 separado sin prorratear.",
        )
    elif "flujo_caja_vencimiento" in metrics_out:
        c = metrics_out["flujo_caja_vencimiento"]
        chk = (c.get("checking_usd_cents") or 0) / 100
        summary_parts.insert(
            0,
            f"Corte {meta['cut_t']} — Checking(100)=USD {chk:,.2f}; factura {c.get('late_cost_bill_id')} "
            f"(USD {(c.get('late_cost_amount_usd_cents') or 0)/100:,.2f}, vence {c.get('late_cost_due_date')}); "
            f"proxima liquidacion estimada amazon-mx={c.get('next_amazon_mx_estimate_at')} (is_estimate=true, no es deposito confirmado).",
        )
    elif "auditoria_3pl_resumen" in metrics_out:
        s = metrics_out["auditoria_3pl_resumen"]["summary"]
        summary_parts.insert(
            0,
            f"Auditoria 3PL-US (1-12 nov): {s['total_disputable_lines']} lineas disputables / USD {s['total_disputable_usd_cents']/100:.2f} "
            f"({s['oversize_miscalibrated_lines']} sobrepeso <= {s['max_actual_weight_g']}g vs limite 300g + "
            f"{s['cancelled_pick_fee_lines']} cancelados = USD {s['cancelled_overcharge_usd_cents']/100:.2f}).",
        )
    elif "embudo_cro_movil" in metrics_out:
        fn = metrics_out["embudo_cro_movil"]["funnel_by_group_device"]
        top = metrics_out.get("afinidad_poscompra", {}).get("top_complement", {})
        summary_parts.insert(
            0,
            f"SHOP-US P-01 movil pdp_to_atc={fn.get('P-01_mobile', {}).get('pdp_to_atc_pct')}% "
            f"(vs escritorio {fn.get('P-01_desktop', {}).get('pdp_to_atc_pct')}% y pares movil {fn.get('peers_mobile', {}).get('pdp_to_atc_pct')}%). "
            f"Complemento poscompra V-001 -> {top.get('variant_id')} ({top.get('title')}) en {top.get('shared_shopify_orders')} pedidos.",
        )
    elif "stock_envejecido" in metrics_out:
        st = metrics_out["stock_envejecido"]
        summary_parts.insert(
            0,
            f"{st.get('variant_id')} ({st.get('title')}): {st.get('available_total')} uds "
            f"(USD {(st.get('inventory_cost_total_usd_cents') or 0)/100:,.2f}), ritmo={st.get('coverage_status')}. "
            f"Piso comercial = 24% segun promotion_policy.md.",
        )

    if any("promotion_policy.md" in c["source_path"] for c in citations_out) and "24%" not in " ".join(summary_parts):
        summary_parts.append("Politica comercial promotion_policy.md: piso minimo de contribucion unitaria = 24%.")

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
                raise ValueError("Falta credencial de Anthropic en .env: ANTHROPIC_API_KEY.")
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
                raise ValueError("Falta credencial de Google AI Studio en .env: GEMINI_API_KEY.")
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

            is_v1_or_serverless = endpoint.rstrip("/").endswith("/v1") or ".models.ai.azure.com" in endpoint
            api_ver = (
                None
                if (is_v1_or_serverless or not cfg.azure_foundry_api_version.strip())
                else cfg.azure_foundry_api_version.strip()
            )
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
                raise ValueError("Falta configuracion de Google Vertex AI en .env: VERTEX_PROJECT_ID.")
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
                raise ValueError("Falta credencial de Vercel AI Gateway en .env: VERCEL_AI_GATEWAY_API_KEY.")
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
