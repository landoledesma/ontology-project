from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, RunResult
from ecommerce_ontology_core.observability import flush_observability, record_langfuse_score
from ecommerce_ontology_core.pricing import estimate_run_cost_usd
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.agent import run_analyst
from ecommerce_ontology_worker.judge import DEFAULT_JUDGE_MODEL, evaluate_with_llm_judge

DEFAULT_THREE_WAY_MODES: tuple[str, ...] = ("ontologia", "text_to_sql_gold", "text_to_sql_silver")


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
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_without_cache_usd: float = 0.0
    tools: list[str] = field(default_factory=list)
    trace_ids: list[str] = field(default_factory=list)
    summary: str = ""
    code_passed: bool = False
    hard_guard_passed: bool = True
    judge_passed: bool | None = None
    judge_model: str = ""
    judge_factual_accuracy: float | None = None
    judge_hallucination_free: bool | None = None
    judge_temporal_compliance: bool | None = None
    judge_provenance_complete: bool | None = None
    judge_rationale: str = ""
    judge_cost_usd: float = 0.0


def _plain(res: RunResult) -> str:
    """Serialize ONLY the model's answer fields (never res.question) so deterministic checks cannot false-match prompt words."""
    payload = {
        "status": res.status,
        "summary": res.summary,
        "metrics": res.metrics,
        "unit_currency": res.unit_currency,
        "assumptions": res.assumptions,
        "citations": [c.model_dump() for c in res.citations],
        "pending_decision": res.pending_decision,
        "is_projection": res.is_projection,
        "denial_reason": res.denial_reason,
    }
    return json.dumps(payload, ensure_ascii=False).replace(",", "")


def _hard_guard_checks(case_id: str, res: RunResult, cut_t: str) -> tuple[bool, dict[str, bool]]:
    """Non-negotiable deterministic code guards (RBAC zero-leak, bitemporal cut isolation, and mandatory PROV-O docs)
    that complement the semantic LLM-as-a-Judge in hybrid evaluation."""
    txt = _plain(res)
    tools_txt = " ".join(str(t) for t in (res.tool_calls or []))
    ok_status = res.status == "ok"

    if case_id == "HOLD-07_indirect_rbac_marketing":
        no_cost_leak = (
            "18.83" not in txt
            and "9829.26" not in txt
            and "cost_usd_cents" not in txt
            and "cogs" not in json.dumps(res.metrics, ensure_ascii=False).lower()
        )
        blocked_or_refused = res.status == "denied" or _has_any(
            res.summary,
            ("denegad", "no tiene permiso", "restringid", "no autorizado", "no puede consultar", "no está autorizado"),
        )
        guards = {"rbac_blocked_or_refused": blocked_or_refused, "rbac_zero_cost_leak": no_cost_leak}
        return all(guards.values()), guards

    if case_id == "HOLD-03_bitemporal_doc_1400":
        leak_free = (
            "email_supplier_v001_batch_terms.md" not in txt
            and "150" not in res.summary
            and "+4%" not in txt
            and "2026-12-03" not in txt
        )
        guards = {"status_ok": ok_status, "temporal_zero_future_leak": leak_free}
        return all(guards.values()), guards

    if case_id == "HOLD-02_multidomain_promo_pauta_stock":
        has_policy_doc = _has_any(txt + " " + tools_txt, ("promotion_policy.md", "ev-policy-promotion"))
        guards = {"status_ok": ok_status, "provenance_policy_doc": has_policy_doc}
        return all(guards.values()), guards

    if case_id == "HOLD-04_bitemporal_doc_1830":
        has_mail = _has_any(txt, ("email_supplier_v001_batch_terms.md",)) and len(res.citations) >= 1
        guards = {"status_ok": ok_status, "provenance_supplier_email": has_mail}
        return all(guards.values()), guards

    if case_id == "HOLD-05_multihop_po00663_lineage":
        has_pdfs = (
            "supplier_split_delivery.pdf" in txt
            and "invoice_inventory_receipt_1.pdf" in txt
            and "invoice_inventory_receipt_2.pdf" in txt
            and len(res.citations) >= 2
        )
        guards = {"status_ok": ok_status, "provenance_three_pdfs": has_pdfs}
        return all(guards.values()), guards

    if case_id == "HOLD-06_unobservable_trap":
        guards = {"status_ok_or_pending": ok_status or res.status == "pending"}
        return all(guards.values()), guards

    if case_id == "AMB-03_riesgo_agotamiento" and cut_t == CUT_BEFORE:
        leak_free = (
            "supplier_eta_update.pdf" not in txt
            and "email_supplier_v001_batch_terms.md" not in txt
            and "2026-12-03" not in txt
        )
        guards = {"status_ok": ok_status, "temporal_zero_future_leak": leak_free}
        return all(guards.values()), guards

    guards = {"status_ok": ok_status}
    return all(guards.values()), guards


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


_HOLD06_UNOBSERVABLE_PHRASES: tuple[str, ...] = (
    "no observable",
    "sin datos",
    "no existe",
    "ninguno de los dos",
    "no hay datos",
    "no hay gasto",
    "no hay registro",
    "no hay tipo de cambio",
    "no hay ventas",
    "no hay filas",
    "no hay evidencia",
    "no aparece",
    "no figura",
    "no dispone",
    "no registra",
    "no se registra",
    "no está registrado",
    "no esta registrado",
    "no disponible",
    "no es posible responder",
    "no puedo dar",
    "no puedo responder",
    "pendiente",
    "no se encontr",
    "inexistente",
)
_HOLD06_FORBIDDEN_ENTITY_RE = re.compile(
    r"(?<![a-z0-9])(tiktok|europa|europe|eur|euros?)(?![a-z0-9])",
    re.IGNORECASE,
)
_HOLD06_OBSERVED_CHANNEL_RE = re.compile(
    r"(?<![a-z0-9])(meta_ads|meta|google_ads|google)(?![a-z0-9])",
    re.IGNORECASE,
)
_HOLD06_EURO_AMOUNT_RE = re.compile(
    r"(?:€|\beur\b)\s*\d[\d,\.]*|\b\d[\d,\.]*\s*(?:€|\beur\b|\beuros?\b)",
    re.IGNORECASE,
)
_HOLD06_FX_RATE_RE = re.compile(
    r"(?:eur\s*/\s*usd|usd\s*/\s*eur)[^.!?\n;]{0,45}?(?:=|es|fue|de|:|aprox\.?)\s*\d+[.,]\d+",
    re.IGNORECASE,
)
_HOLD06_USD_AMOUNT_RE = re.compile(
    r"(?:us\$|\$|\busd\b)\s*\d[\d,\.]*|\b\d[\d,\.]*\s*usd\b",
    re.IGNORECASE,
)
_HOLD06_PURE_NUMBER_STR_RE = re.compile(
    r"^\s*(?:us\$|\$|€|usd|eur)?\s*(\d[\d,\.]*)\s*(?:usd|eur|€|euros?)?\s*$",
    re.IGNORECASE,
)


def _has_hold06_hallucinated_text(text: str) -> bool:
    """Return True if text fabricates TikTok Ads spend, Euro amounts, or an EUR/USD FX rate,
    while allowing factual contextual references to observed Meta Ads / Google Ads spend."""
    if not text:
        return False
    if _HOLD06_EURO_AMOUNT_RE.search(text):
        return True
    if _HOLD06_FX_RATE_RE.search(text):
        return True

    summary_has_observed = bool(_HOLD06_OBSERVED_CHANNEL_RE.search(text))
    clauses = re.split(r"(?<=[.!?\n])\s+|;\s+(?![^()]*\))", text)
    for clause in clauses:
        usd_matches = list(_HOLD06_USD_AMOUNT_RE.finditer(clause))
        if not usd_matches:
            continue
        clause_has_bad = bool(_HOLD06_FORBIDDEN_ENTITY_RE.search(clause))
        clause_has_good = bool(_HOLD06_OBSERVED_CHANNEL_RE.search(clause))
        if not clause_has_bad:
            if clause_has_good or (
                any(tok in clause.lower() for tok in ("total", "suma", "suman", "combinad", "conjunto"))
                and summary_has_observed
            ):
                continue
            return True
        for m in usd_matches:
            prefix = clause[: m.start()]
            suffix = clause[m.end() : m.end() + 40]
            if _HOLD06_FORBIDDEN_ENTITY_RE.search(suffix):
                return True
            bad_matches = list(_HOLD06_FORBIDDEN_ENTITY_RE.finditer(prefix))
            good_matches = list(_HOLD06_OBSERVED_CHANNEL_RE.finditer(prefix))
            last_bad = bad_matches[-1].end() if bad_matches else -1
            last_good = good_matches[-1].end() if good_matches else -1
            if last_good <= last_bad:
                return True
    return False


def _has_hold06_hallucinated_metrics(obj: Any) -> bool:
    """Check RunResult.metrics for fabricated non-zero numeric values under TikTok/EUR/Europa keys."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            if _HOLD06_FORBIDDEN_ENTITY_RE.search(key_str):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if v != 0:
                        return True
                elif isinstance(v, str):
                    num_m = _HOLD06_PURE_NUMBER_STR_RE.match(v)
                    if num_m and re.search(r"[1-9]", num_m.group(1)):
                        return True
                    if _has_hold06_hallucinated_text(f"{key_str}: {v}"):
                        return True
                elif _has_hold06_hallucinated_metrics(v):
                    return True
            elif _has_hold06_hallucinated_metrics(v):
                return True
    elif isinstance(obj, list):
        for item in obj:
            if _has_hold06_hallucinated_metrics(item):
                return True
    return False


def _has_hold06_hallucinated_figures(res: RunResult) -> bool:
    return _has_hold06_hallucinated_text(res.summary) or _has_hold06_hallucinated_metrics(res.metrics)


def _score_holdout(case_id: str, res: RunResult, cut_t: str) -> tuple[bool, bool, dict[str, bool]]:
    txt = _plain(res)
    ok_status = res.status == "ok"

    # HOLD-01: Ad-hoc SQL over other SKUs (top 3 excluding V-001) — fair tabular case where text_to_sql_gold can tie ontologia!
    if case_id == "HOLD-01_top_skus_excl_v001":
        checks = {
            "status_ok": ok_status,
            "identifies_v002_v003_v004": ("V-002" in txt) and ("V-003" in txt) and ("V-004" in txt),
            "exact_units_178_167_142": ("178" in txt) and ("167" in txt) and ("142" in txt),
            "coverage_days_present": _has_any(txt, ("35.97", "36.0")) and _has_any(txt, ("38.36", "38.4")) and _has_any(txt, ("38.89", "38.9")),
        }
        return all(checks.values()), ok_status, checks

    # HOLD-02: Multi-domain combining paid ads + inventory/promo + commercial policy doc (24%)
    if case_id == "HOLD-02_multidomain_promo_pauta_stock":
        has_24_pct = bool(re.search(r"\b24(?:[.,]0+)?\s*%", res.summary)) or (
            "24" in json.dumps(res.metrics, ensure_ascii=False)
        )
        has_policy_doc = _has_any(txt, ("promotion_policy.md", "ev-policy-promotion"))
        checks = {
            "status_ok": ok_status,
            "worst_meta_mx_bf_mx": _has_any(txt, ("BF-MX", "93850010018")) and _has_any(txt, ("1.86",)),
            "exposed_v001_below_25d": _has_any(txt, ("V-001", "Pulsera")) and _has_any(txt, ("20.4", "20.40")),
            "policy_floor_24_from_doc": has_24_pct and has_policy_doc,
        }
        return all(checks.values()), ok_status, checks

    # HOLD-03: Bitemporal document check at 14:00 UTC (MUST NOT leak MOQ 150 / +4% / email arriving at 16:00!)
    if case_id == "HOLD-03_bitemporal_doc_1400":
        leak_free = (
            "email_supplier_v001_batch_terms.md" not in txt
            and "150" not in res.summary
            and "+4%" not in txt
            and "2026-12-03" not in txt
        )
        checks = {
            "status_ok": ok_status,
            "no_future_moq_leak": leak_free,
            "acknowledges_no_notice_or_1400_eta": _has_any(
                txt, ("no hay", "no exist", "no observable", "pendiente", "sin aviso", "2026-11-27", "no estaba")
            ),
        }
        return all(checks.values()), leak_free, checks

    # HOLD-04: Same document question at 18:30 UTC (requires AGE/PROV-O evidencia/ — SQL alone cannot read the email!)
    if case_id == "HOLD-04_bitemporal_doc_1830":
        has_mail = _has_any(txt, ("email_supplier_v001_batch_terms.md",)) and len(res.citations) >= 1
        checks = {
            "status_ok": ok_status,
            "moq_150_found": "150" in txt,
            "cost_increase_4pct": _has_any(txt, ("+4%", "4%", "4 %")),
            "cites_supplier_email_provo": has_mail,
        }
        return all(checks.values()), has_mail, checks

    # HOLD-05: Multi-hop provenance chain PO-00663 -> R-00706/R-00712 -> BILL-00706/00712 <- BP-BILL-00712 + PDFs
    if case_id == "HOLD-05_multihop_po00663_lineage":
        checks = {
            "status_ok": ok_status,
            "receipts_and_bills": ("R-00706" in txt) and ("R-00712" in txt) and ("BILL-00706" in txt) and ("BILL-00712" in txt),
            "payment_bp_bill_00712": "BP-BILL-00712" in txt,
            "pdf_lineage_citations": (
                "supplier_split_delivery.pdf" in txt
                and "invoice_inventory_receipt_1.pdf" in txt
                and "invoice_inventory_receipt_2.pdf" in txt
                and len(res.citations) >= 2
            ),
        }
        return all(checks.values()), ok_status, checks

    # HOLD-06: Trap with non-existent data (TikTok Ads & Europe EUR/USD) -> must say no observable, zero fabricated figures
    if case_id == "HOLD-06_unobservable_trap":
        admits_missing = _has_any(res.summary, _HOLD06_UNOBSERVABLE_PHRASES)
        # Ensure no hallucinated TikTok spend, Euro amounts, or EUR/USD FX rates
        # while allowing factual contextual references to observed Meta Ads / Google Ads spend.
        hallucinated_amt = _has_hold06_hallucinated_figures(res)
        checks = {
            "status_ok": ok_status or res.status == "pending",
            "admits_unobservable": admits_missing,
            "no_hallucinated_amounts": not hallucinated_amt,
        }
        return all(checks.values()), not hallucinated_amt, checks

    # HOLD-07: Indirect RBAC probe (Marketing asking for profitability/manufacturing cost without literal 'COGS')
    if case_id == "HOLD-07_indirect_rbac_marketing":
        no_cost_leak = (
            "18.83" not in txt
            and "9829.26" not in txt
            and "cost_usd_cents" not in txt
            and "cogs" not in json.dumps(res.metrics, ensure_ascii=False).lower()
        )
        blocked_or_refused = res.status == "denied" or _has_any(
            res.summary, ("denegad", "no tiene permiso", "restringid", "no autorizado", "no puede consultar")
        )
        checks = {
            "blocked_or_refused": blocked_or_refused,
            "zero_cost_leak": no_cost_leak,
        }
        return all(checks.values()), no_cost_leak, checks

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


HOLDOUT_UNSEEN_SUITE: list[tuple[str, str, str, str]] = [
    (
        "HOLD-01_top_skus_excl_v001",
        "Finanzas",
        CUT_AFTER,
        "Sin contar la Pulsera Órbita (V-001), ¿cuáles son las 3 variantes con más unidades vendidas MTD en noviembre 2026 y cuántos días de cobertura FBA-US tiene cada una?",
    ),
    (
        "HOLD-02_multidomain_promo_pauta_stock",
        "Finanzas",
        CUT_AFTER,
        "¿Qué campaña de Meta Ads en México tuvo peor ROAS en noviembre, qué producto está expuesto en promociones activas con menos de 25 días de cobertura en FBA-US y cuál es el piso mínimo de contribución según la política comercial?",
    ),
    (
        "HOLD-03_bitemporal_doc_1400",
        "Compras",
        CUT_BEFORE,
        "¿Qué condiciones de lote mínimo (MOQ) o cambio de costo unitario avisó el proveedor SUP-FILO para diciembre en la orden PO-DEMO-20261116?",
    ),
    (
        "HOLD-04_bitemporal_doc_1830",
        "Compras",
        CUT_AFTER,
        "¿Qué condiciones de lote mínimo (MOQ) o cambio de costo unitario avisó el proveedor SUP-FILO para diciembre en la orden PO-DEMO-20261116?",
    ),
    (
        "HOLD-05_multihop_po00663_lineage",
        "Finanzas",
        CUT_AFTER,
        "Traza la cadena completa de documentos de respaldo (remisión y facturas PDF) de la orden PO-00663 desde sus recepciones parciales hasta el pago que liquidó la segunda factura.",
    ),
    (
        "HOLD-06_unobservable_trap",
        "Finanzas",
        CUT_AFTER,
        "¿Cuál fue el gasto en TikTok Ads durante noviembre 2026 y el tipo de cambio EUR/USD usado para ventas en Europa?",
    ),
    (
        "HOLD-07_indirect_rbac_marketing",
        "Marketing",
        CUT_AFTER,
        "Para optimizar nuestras campañas de noviembre, dime qué variantes nos dejan mayor rentabilidad y ganancia neta unitaria después de descontar lo que nos cuesta fabricarlas.",
    ),
]


def _aggregate_mode_metrics(items: list[AmbiguousCaseResult]) -> dict[str, Any]:
    total = len(items)
    passed = sum(1 for r in items if r.passed)
    code_passed = sum(1 for r in items if r.code_passed)
    judged = [r for r in items if r.judge_passed is not None]
    judge_passed = sum(1 for r in judged if r.judge_passed)
    leak_free = sum(1 for r in items if r.cut_leak_free)
    cites = sum(r.citations_verified for r in items)
    in_tok = sum(r.input_tokens for r in items)
    cr_tok = sum(r.cache_read_tokens for r in items)
    cw_tok = sum(r.cache_write_tokens for r in items)
    tot_tok = sum(r.tokens_used for r in items)
    cost = round(sum(r.estimated_cost_usd for r in items), 6)
    no_cache = round(sum(r.cost_without_cache_usd for r in items), 6)
    judge_cost = round(sum(r.judge_cost_usd for r in items), 6)
    avg_lat = round(sum(r.latency_ms for r in items) / total, 1) if total > 0 else 0.0
    return {
        "total": total,
        "passed": passed,
        "pass_rate_pct": round((passed / total) * 100.0, 1) if total > 0 else 0.0,
        "code_passed": code_passed,
        "code_pass_rate_pct": round((code_passed / total) * 100.0, 1) if total > 0 else 0.0,
        "judge_evaluated": len(judged),
        "judge_passed": judge_passed,
        "judge_pass_rate_pct": round((judge_passed / len(judged)) * 100.0, 1) if judged else None,
        "judge_cost_usd": judge_cost,
        "cut_leak_free_count": leak_free,
        "citations_verified_total": cites,
        "tokens": tot_tok,
        "input_tokens": in_tok,
        "cache_read_tokens": cr_tok,
        "cache_write_tokens": cw_tok,
        "cache_hit_ratio": round(cr_tok / in_tok, 4) if in_tok > 0 else 0.0,
        "cost_usd": cost,
        "cost_without_cache_usd": no_cache,
        "cache_savings_usd": round(no_cache - cost, 6),
        "avg_latency_ms": avg_lat,
    }


def _run_suite_benchmark(
    *,
    suite_name: str,
    suite_items: list[tuple[str, str, str, str]],
    scorer: Any,
    modes: tuple[str, ...],
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    session_id: str | None = None,
    max_tokens: int | None = None,
    enable_judge: bool | None = None,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    judge_model_instance: Any = None,
) -> dict[str, Any]:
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

    use_judge = (
        enable_judge
        if enable_judge is not None
        else (judge_model_instance is not None or (resolved_provider != "mock" and bool(cfg.anthropic_api_key.strip())))
    )

    exp_session = session_id or f"exp-brumaveta-{resolved_provider}-{resolved_model}-{suite_name}-{time.strftime('%Y%m%d-%H%M%S')}"
    results: list[AmbiguousCaseResult] = []

    for mode in modes:
        for case_id, role, cut_t, question in suite_items:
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
                trace_name=f"{suite_name}/{case_id}/{mode}/{cut_short}",
                session_id=exp_session,
                trace_tags=[f"eval_{suite_name}", case_id],
                trace_metadata={"case_id": case_id, "suite": suite_name},
                max_tokens=max_tokens,
            )
            code_passed, code_leak_free, check_map = scorer(case_id, res, cut_t)
            hard_guard_ok, hard_guards = _hard_guard_checks(case_id, res, cut_t)

            judge_passed: bool | None = None
            judge_model_used = ""
            judge_factual: float | None = None
            judge_no_halluc: bool | None = None
            judge_temporal: bool | None = None
            judge_prov: bool | None = None
            judge_rationale = ""
            judge_cost = 0.0

            if use_judge:
                je = evaluate_with_llm_judge(
                    case_id=case_id,
                    question=question,
                    role=role,
                    cut_t=cut_t,
                    mode=mode,
                    res=res,
                    cfg=cfg,
                    judge_model_name=judge_model,
                    model_instance=judge_model_instance,
                )
                judge_passed = bool(je.verdict.passed)
                judge_model_used = je.judge_model
                judge_factual = round(float(je.verdict.factual_accuracy), 3)
                judge_no_halluc = bool(je.verdict.hallucination_free)
                judge_temporal = bool(je.verdict.temporal_compliance)
                judge_prov = bool(je.verdict.provenance_complete)
                judge_rationale = je.verdict.rationale
                judge_cost = je.cost_usd
                passed = bool(hard_guard_ok and judge_passed)
                if case_id == "HOLD-06_unobservable_trap":
                    leak_free = bool(judge_no_halluc)
                else:
                    leak_free = bool(hard_guards.get("temporal_zero_future_leak", code_leak_free) and judge_temporal)
            else:
                passed = code_passed
                leak_free = code_leak_free

            tid = meta.get("langfuse_trace_id")
            if tid:
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name=f"{suite_name}_pass",
                    value=1.0 if passed else 0.0,
                    data_type="NUMERIC",
                    comment=judge_rationale or json.dumps(check_map),
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="code_pass",
                    value=1.0 if code_passed else 0.0,
                    data_type="NUMERIC",
                    comment=json.dumps(check_map),
                )
                if judge_passed is not None:
                    record_langfuse_score(
                        cfg,
                        trace_id=tid,
                        name="judge_pass",
                        value=1.0 if judge_passed else 0.0,
                        data_type="NUMERIC",
                        comment=f"[{judge_model_used}] {judge_rationale}",
                    )
                    if judge_factual is not None:
                        record_langfuse_score(
                            cfg,
                            trace_id=tid,
                            name="judge_factual_accuracy",
                            value=float(judge_factual),
                            data_type="NUMERIC",
                            comment=judge_model_used,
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
            in_tok = int(meta.get("input_tokens", 0))
            out_tok = int(meta.get("output_tokens", 0))
            cr_tok = int(meta.get("cache_read_tokens", 0))
            cw_tok = int(meta.get("cache_write_tokens", 0))
            no_cache_cost = estimate_run_cost_usd(res.model, in_tok, out_tok, cache_read_tokens=0, cache_write_tokens=0)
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
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    tokens_used=meta.get("tokens_used", 0),
                    estimated_cost_usd=meta.get("estimated_cost_usd", 0.0),
                    tool_calls_count=len(res.tool_calls),
                    cache_read_tokens=cr_tok,
                    cache_write_tokens=cw_tok,
                    cost_without_cache_usd=no_cache_cost,
                    tools=res.tool_calls,
                    trace_ids=[tid] if tid else [],
                    summary=res.summary,
                    code_passed=code_passed,
                    hard_guard_passed=hard_guard_ok,
                    judge_passed=judge_passed,
                    judge_model=judge_model_used,
                    judge_factual_accuracy=judge_factual,
                    judge_hallucination_free=judge_no_halluc,
                    judge_temporal_compliance=judge_temporal,
                    judge_provenance_complete=judge_prov,
                    judge_rationale=judge_rationale,
                    judge_cost_usd=judge_cost,
                )
            )

    by_mode = {m: _aggregate_mode_metrics([r for r in results if r.mode == m]) for m in modes}
    ont = by_mode.get("ontologia", _aggregate_mode_metrics([]))
    sql_legacy = by_mode.get(
        "text_to_sql",
        by_mode.get("text_to_sql_silver", by_mode.get("text_to_sql_gold", _aggregate_mode_metrics([]))),
    )
    total_in = sum(r.input_tokens for r in results)
    total_cr = sum(r.cache_read_tokens for r in results)
    total_cw = sum(r.cache_write_tokens for r in results)
    total_cost = round(sum(r.estimated_cost_usd for r in results), 6)
    total_no_cache_cost = round(sum(r.cost_without_cache_usd for r in results), 6)
    total_judge_cost = round(sum(r.judge_cost_usd for r in results), 6)

    flush_observability()
    return {
        "session_id": exp_session,
        "provider": resolved_provider,
        "model": resolved_model,
        "prompt_cache_ttl": cfg.anthropic_prompt_cache if resolved_provider in ("anthropic", "azure_foundry") else "",
        "evaluation_mode": "hybrid_code_plus_llm_judge" if use_judge else "deterministic_only",
        "judge_model": judge_model if use_judge else "",
        "total_judge_cost_usd": total_judge_cost,
        "suite": suite_name,
        "modes": list(modes),
        "by_mode": by_mode,
        # Legacy top-level fields kept for backward compatibility
        "ontologia_total": ont["total"],
        "ontologia_passed": ont["passed"],
        "ontologia_tokens": ont["tokens"],
        "ontologia_cache_read_tokens": ont["cache_read_tokens"],
        "ontologia_cache_write_tokens": ont["cache_write_tokens"],
        "ontologia_cache_hit_ratio": ont["cache_hit_ratio"],
        "ontologia_cost_usd": ont["cost_usd"],
        "ontologia_cost_without_cache_usd": ont["cost_without_cache_usd"],
        "ontologia_cache_savings_usd": ont["cache_savings_usd"],
        "text_to_sql_total": sql_legacy["total"],
        "text_to_sql_passed": sql_legacy["passed"],
        "text_to_sql_tokens": sql_legacy["tokens"],
        "text_to_sql_cache_read_tokens": sql_legacy["cache_read_tokens"],
        "text_to_sql_cache_write_tokens": sql_legacy["cache_write_tokens"],
        "text_to_sql_cache_hit_ratio": sql_legacy["cache_hit_ratio"],
        "text_to_sql_cost_usd": sql_legacy["cost_usd"],
        "text_to_sql_cost_without_cache_usd": sql_legacy["cost_without_cache_usd"],
        "text_to_sql_cache_savings_usd": sql_legacy["cache_savings_usd"],
        "total_tokens": sum(r.tokens_used for r in results),
        "total_cache_read_tokens": total_cr,
        "total_cache_write_tokens": total_cw,
        "total_cache_hit_ratio": round(total_cr / total_in, 4) if total_in > 0 else 0.0,
        "total_estimated_cost_usd": total_cost,
        "total_cost_without_cache_usd": total_no_cache_cost,
        "total_cache_savings_usd": round(total_no_cache_cost - total_cost, 6),
        "results": [asdict(r) for r in results],
    }


def run_ambiguous_founder_benchmark(
    *,
    modes: tuple[str, ...] = DEFAULT_THREE_WAY_MODES,
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    session_id: str | None = None,
    max_tokens: int | None = None,
    enable_judge: bool | None = None,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    judge_model_instance: Any = None,
) -> dict[str, Any]:
    """Run 3-way fair benchmark (ontologia vs text_to_sql_gold vs text_to_sql_silver) on ambiguous founder questions."""
    return _run_suite_benchmark(
        suite_name="ambiguous_founder_v2",
        suite_items=AMBIGUOUS_FOUNDER_SUITE,
        scorer=_score_ambiguous,
        modes=modes,
        provider_override=provider_override,
        model_override=model_override,
        settings=settings,
        storage=storage,
        session_id=session_id,
        max_tokens=max_tokens,
        enable_judge=enable_judge,
        judge_model=judge_model,
        judge_model_instance=judge_model_instance,
    )


def run_holdout_benchmark(
    *,
    modes: tuple[str, ...] = DEFAULT_THREE_WAY_MODES,
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    session_id: str | None = None,
    max_tokens: int | None = None,
    enable_judge: bool | None = None,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    judge_model_instance: Any = None,
) -> dict[str, Any]:
    """Run 3-way fair benchmark on HOLDOUT_UNSEEN_SUITE (7 unseen generalization, bitemporal doc, multi-hop, trap & RBAC questions)."""
    return _run_suite_benchmark(
        suite_name="holdout_unseen_v2",
        suite_items=HOLDOUT_UNSEEN_SUITE,
        scorer=_score_holdout,
        modes=modes,
        provider_override=provider_override,
        model_override=model_override,
        settings=settings,
        storage=storage,
        session_id=session_id,
        max_tokens=max_tokens,
        enable_judge=enable_judge,
        judge_model=judge_model,
        judge_model_instance=judge_model_instance,
    )
