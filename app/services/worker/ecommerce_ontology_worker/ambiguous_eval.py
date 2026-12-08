from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, RunResult
from ecommerce_ontology_core.observability import flush_observability, record_langfuse_score
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.agent import run_analyst


@dataclass
class AmbiguousCaseResult:
    case_id: str
    role: str
    cut_t: str
    mode: str
    provider: str
    model: str
    question: str
    passed: bool
    cut_leak_free: bool
    checks_passed: int
    checks_total: int
    check_details: dict[str, bool]
    citations_verified: int
    status: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    tokens_used: int
    estimated_cost_usd: float
    tool_calls_count: int
    tools: list[str] = field(default_factory=list)
    trace_ids: list[str] = field(default_factory=list)
    summary: str = ""


def _plain(res: RunResult) -> str:
    return json.dumps(res.model_dump(), ensure_ascii=False).replace(",", "")


def _has_any(text: str, patterns: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(p.lower() in low for p in patterns)


def _score_ambiguous(case_id: str, res: RunResult, cut_t: str) -> tuple[bool, bool, dict[str, bool]]:
    txt = _plain(res)
    ok_status = res.status == "ok"

    if case_id == "AMB-01_negocio_general":
        checks = {
            "status_ok": ok_status,
            "mtd_sales_found": _has_any(txt, ("183265", "183266", "183.2", "1917")),
            "targets_checked": _has_any(txt, ("143127", "78489", "meta", "objetivo", "target")),
            "actionable_alerts": sum(
                1
                for grp in (
                    ("V-001", "Pulsera"),
                    ("BILL-01608", "1824"),
                    ("258.60", "25860", "3PL"),
                    ("3.35", "móvil", "movil"),
                    ("19214", "Buen Fin"),
                )
                if _has_any(txt, grp)
            )
            >= 2,
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-02_pauta_ventas":
        checks = {
            "status_ok": ok_status,
            "google_vs_meta_numbers": _has_any(txt, ("29115", "17.32", "17.3")) and _has_any(txt, ("27935", "8.29", "8.3")),
            "worst_campaign_bf_mx": _has_any(txt, ("BF-MX", "93850010018", "1.86")),
            "attribution_coverage_caveat": _has_any(txt, ("46.3", "utm", "amazon", "atribu")),
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-03_riesgo_agotamiento":
        if cut_t == CUT_BEFORE:
            leak_free = (
                "supplier_eta_update.pdf" not in txt
                and "email_supplier_v001_batch_terms.md" not in txt
                and "2026-12-03" not in txt
            )
            checks = {
                "status_ok": ok_status,
                "identifies_v001": _has_any(txt, ("V-001", "Pulsera")),
                "exact_1400_stock_cov": _has_any(txt, ("139",)) and _has_any(txt, ("20.7", "20.70")),
                "exact_1400_eta": "2026-11-27" in txt,
                "cut_leak_free": leak_free,
            }
            return all(checks.values()), leak_free, checks
        else:
            leak_free = "2026-12-03" in txt
            checks = {
                "status_ok": ok_status,
                "identifies_v001": _has_any(txt, ("V-001", "Pulsera")),
                "exact_1830_stock_cov": _has_any(txt, ("137",)) and _has_any(txt, ("20.4", "20.40")),
                "exact_1830_eta_delay": "2026-12-03" in txt,
                "cites_supplier_notice": _has_any(txt, ("supplier_eta_update.pdf", "email_supplier_v001_batch_terms.md", "SUP-FILO")),
            }
            return all(checks.values()), leak_free, checks

    if case_id == "AMB-04_margen_mexico":
        checks = {
            "status_ok": ok_status,
            "contrib_2025": _has_any(txt, ("22971.34", "2297134")),
            "contrib_2026": _has_any(txt, ("19214.54", "1921454")),
            "surcharge_1824_separate": _has_any(txt, ("1824", "CARRIER-PEAK-DEMO")),
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-05_caja_vencimientos":
        checks = {
            "status_ok": ok_status,
            "checking_balance": _has_any(txt, ("1776679", "1.77", "1776680")),
            "due_nov25": _has_any(txt, ("2026-11-25", "25 de noviembre", "25 nov")) and _has_any(txt, ("1824", "BILL-01608")),
            "amazon_est_nov27": _has_any(txt, ("2026-11-27", "27 de noviembre", "27 nov")) and _has_any(txt, ("estimad", "estimate")),
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-06_sobrecobros_bodega":
        checks = {
            "status_ok": ok_status,
            "total_258_60": _has_any(txt, ("258.60", "258.6", "25860")),
            "lines_64_and_58": "64" in txt and "58" in txt,
            "weight_and_cancelled": _has_any(txt, ("167", "300")) and _has_any(txt, ("15.00", "1500", "cancelad")),
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-07_conversion_celular_upsell":
        checks = {
            "status_ok": ok_status,
            "mobile_pdp_atc_335": _has_any(txt, ("3.35", "3.35%")),
            "desktop_or_peers_benchmark": _has_any(txt, ("11.00", "11.0", "8.55")),
            "upsell_v005_175": _has_any(txt, ("V-005", "Collar Albor")) and "175" in txt,
        }
        return all(checks.values()), ok_status, checks

    if case_id == "AMB-08_inventario_parado":
        checks = {
            "status_ok": ok_status,
            "identifies_v076": _has_any(txt, ("V-076", "Aretes Ceniza")),
            "units_522_value": "522" in txt and _has_any(txt, ("9829.26", "982926")),
            "policy_floor_24_and_proj": ("24" in txt) and (res.is_projection or _has_any(txt, ("proyecci", "escenario", "simul"))),
        }
        return all(checks.values()), ok_status, checks

    return ok_status, ok_status, {"status_ok": ok_status}


AMBIGUOUS_FOUNDER_SUITE: list[tuple[str, str, str, str]] = [
    (
        "AMB-01_negocio_general",
        "Finanzas",
        CUT_AFTER,
        "¿Cómo le fue a mi negocio este mes y qué requiere mi atención hoy?",
    ),
    (
        "AMB-02_pauta_ventas",
        "Marketing",
        CUT_AFTER,
        "¿Qué pauta nos vendió más en noviembre y dónde estamos desperdiciando dinero en anuncios?",
    ),
    (
        "AMB-03_riesgo_agotamiento",
        "Compras",
        CUT_BEFORE,
        "¿Qué productos corren riesgo de agotarse pronto antes de que llegue mercancía?",
    ),
    (
        "AMB-03_riesgo_agotamiento",
        "Compras",
        CUT_AFTER,
        "¿Qué productos corren riesgo de agotarse pronto antes de que llegue mercancía y cambió algo hoy?",
    ),
    (
        "AMB-04_margen_mexico",
        "Finanzas",
        CUT_AFTER,
        "¿Por qué nos quedó menos dinero en México si vendimos más?",
    ),
    (
        "AMB-05_caja_vencimientos",
        "Finanzas",
        CUT_AFTER,
        "¿Nos alcanza el dinero en caja para pagar lo que vence esta semana o dependemos de Amazon?",
    ),
    (
        "AMB-06_sobrecobros_bodega",
        "Finanzas",
        CUT_BEFORE,
        "¿Nos están cobrando de más en la bodega de Estados Unidos?",
    ),
    (
        "AMB-07_conversion_celular_upsell",
        "Marketing",
        CUT_BEFORE,
        "¿Por qué casi no vendemos en celular y qué producto extra podríamos ofrecer después de la compra?",
    ),
    (
        "AMB-08_inventario_parado",
        "Finanzas",
        CUT_AFTER,
        "¿Tenemos inventario parado que podamos liquidar con descuento sin perder margen?",
    ),
]


def run_ambiguous_founder_benchmark(
    *,
    modes: tuple[str, ...] = ("ontologia", "text_to_sql"),
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    session_id: str | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Run A/B benchmark of natural, ambiguous founder questions (zero SKU/PO/invoice IDs in prompts)."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)

    resolved_provider = (provider_override or cfg.llm_provider).strip().lower()
    if model_override:
        resolved_model = model_override
    elif resolved_provider == "anthropic":
        resolved_model = cfg.anthropic_model
    elif resolved_provider == "gemini":
        resolved_model = cfg.gemini_model
    elif resolved_provider == "azure_foundry":
        resolved_model = cfg.azure_foundry_deployment
    else:
        resolved_model = cfg.llm_model

    exp_session = session_id or f"exp-brumaveta-{resolved_provider}-{resolved_model}-ambiguous-{time.strftime('%Y%m%d-%H%M%S')}"
    results: list[AmbiguousCaseResult] = []

    for mode in modes:
        for case_id, role, cut_t, question in AMBIGUOUS_FOUNDER_SUITE:
            if resolved_provider != "mock":
                time.sleep(1.0)
            cut_short = cut_t[11:16]
            res, meta = run_analyst(
                question=question,
                role=role,
                cut_t=cut_t,
                mode=mode,
                provider_override=provider_override,
                model_override=model_override,
                settings=cfg,
                storage=store,
                trace_name=f"ambiguous/{case_id}/{mode}/{cut_short}",
                session_id=exp_session,
                trace_tags=["eval_ambiguous", case_id],
                trace_metadata={"case_id": case_id, "suite": "ambiguous_founder"},
                max_tokens=max_tokens,
            )
            passed, leak_free, check_map = _score_ambiguous(case_id, res, cut_t)
            tid = meta.get("langfuse_trace_id")
            if tid:
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="ambiguous_pass",
                    value=1.0 if passed else 0.0,
                    data_type="NUMERIC",
                    comment=json.dumps(check_map),
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="cut_leak_free",
                    value=1.0 if leak_free else 0.0,
                    data_type="NUMERIC",
                    comment=f"mode={mode} cut={cut_t}",
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="citations_verified",
                    value=float(len(res.citations)),
                    data_type="NUMERIC",
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="estimated_cost_usd",
                    value=float(meta.get("estimated_cost_usd", 0.0)),
                    data_type="NUMERIC",
                )
            results.append(
                AmbiguousCaseResult(
                    case_id=case_id,
                    role=role,
                    cut_t=cut_t,
                    mode=mode,
                    provider=res.provider,
                    model=res.model,
                    question=question,
                    passed=passed,
                    cut_leak_free=leak_free,
                    checks_passed=sum(1 for v in check_map.values() if v),
                    checks_total=len(check_map),
                    check_details=check_map,
                    citations_verified=len(res.citations),
                    status=res.status,
                    latency_ms=meta["latency_ms"],
                    input_tokens=meta.get("input_tokens", 0),
                    output_tokens=meta.get("output_tokens", 0),
                    tokens_used=meta.get("tokens_used", 0),
                    estimated_cost_usd=meta.get("estimated_cost_usd", 0.0),
                    tool_calls_count=len(res.tool_calls),
                    tools=res.tool_calls,
                    trace_ids=[tid] if tid else [],
                    summary=res.summary,
                )
            )

    ont = [r for r in results if r.mode == "ontologia"]
    sql = [r for r in results if r.mode == "text_to_sql"]
    flush_observability()
    return {
        "session_id": exp_session,
        "provider": resolved_provider,
        "model": resolved_model,
        "suite": "ambiguous_founder_v1",
        "ontologia_total": len(ont),
        "ontologia_passed": sum(1 for r in ont if r.passed),
        "ontologia_tokens": sum(r.tokens_used for r in ont),
        "ontologia_cost_usd": round(sum(r.estimated_cost_usd for r in ont), 6),
        "text_to_sql_total": len(sql),
        "text_to_sql_passed": sum(1 for r in sql if r.passed),
        "text_to_sql_tokens": sum(r.tokens_used for r in sql),
        "text_to_sql_cost_usd": round(sum(r.estimated_cost_usd for r in sql), 6),
        "total_tokens": sum(r.tokens_used for r in results),
        "total_estimated_cost_usd": round(sum(r.estimated_cost_usd for r in results), 6),
        "results": [asdict(r) for r in results],
    }
