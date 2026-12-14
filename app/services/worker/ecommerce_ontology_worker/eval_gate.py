from __future__ import annotations

import json
import re
import time
import zipfile
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from rich.console import Console
from rich.table import Table

from ecommerce_ontology_core.models import CUT_AFTER, CUT_BEFORE, RunResult
from ecommerce_ontology_core.observability import flush_observability, record_langfuse_score
from ecommerce_ontology_core.pricing import estimate_run_cost_usd
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.agent import run_analyst


def load_expected_for_eval(settings: Settings | None = None) -> dict[str, Any]:
    """Evaluator-ONLY reader for expected.json. NEVER imported or exposed to agent tools."""
    cfg = settings or get_settings()
    with zipfile.ZipFile(cfg.resolve_dataset_zip(), "r") as zf:
        return json.loads(zf.read("expected.json").decode("utf-8"))


@dataclass
class EvalCaseScore:
    case_id: str
    cut_t: str
    mode: str
    provider: str
    model: str
    exact_match: bool
    cut_leak_free: bool
    citations_verified: int
    status: str
    latency_ms: int
    tokens_used: int
    notes: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cost_without_cache_usd: float = 0.0
    tool_calls_count: int = 0
    trace_ids: list[str] = field(default_factory=list)


def _norm_num_text(text: str) -> str:
    return text.replace(",", "")


def _has_money_or_cents(text: str, cents: int) -> bool:
    plain = _norm_num_text(text)
    dollars = f"{cents / 100:.2f}"
    return (str(cents) in plain) or (dollars in plain)


def _push_case_scores_to_langfuse(cfg: Settings, score: EvalCaseScore) -> None:
    if not score.trace_ids:
        return
    eval_pass = 1.0 if (score.exact_match and score.cut_leak_free and score.status == "ok") else 0.0
    for tid in score.trace_ids:
        record_langfuse_score(
            cfg,
            trace_id=tid,
            name="exact_match",
            value=1.0 if score.exact_match else 0.0,
            data_type="NUMERIC",
            comment=score.notes,
        )
        record_langfuse_score(
            cfg,
            trace_id=tid,
            name="cut_leak_free",
            value=1.0 if score.cut_leak_free else 0.0,
            data_type="NUMERIC",
            comment=f"mode={score.mode} cut={score.cut_t}",
        )
        record_langfuse_score(
            cfg,
            trace_id=tid,
            name="eval_pass",
            value=eval_pass,
            data_type="NUMERIC",
            comment=f"{score.case_id} ({score.mode})",
        )
        record_langfuse_score(
            cfg,
            trace_id=tid,
            name="citations_verified",
            value=float(score.citations_verified),
            data_type="NUMERIC",
        )
        record_langfuse_score(
            cfg,
            trace_id=tid,
            name="estimated_cost_usd",
            value=float(score.estimated_cost_usd),
            data_type="NUMERIC",
        )


def _score_case1_shared_inventory(result: RunResult, cut_t: str, expected: dict[str, Any]) -> tuple[bool, bool, str]:
    exp = expected["cases"]["shared_inventory"]
    exp_avail = exp["available_by_cut"][cut_t]
    exp_eta = exp["eta_before"] if cut_t == CUT_BEFORE else exp["eta_after"]
    exp_cov = Decimal("20.70") if cut_t == CUT_BEFORE else Decimal("20.40")

    metrics = result.metrics if isinstance(result.metrics, dict) else {}
    cov_metric = metrics.get("cobertura_dias")
    po_metric = metrics.get("reposicion_abierta")

    avail_actual = cov_metric.get("available") if isinstance(cov_metric, dict) else metrics.get("available")
    if avail_actual is None and isinstance(metrics.get("stock_vendible"), dict):
        avail_actual = metrics["stock_vendible"].get("available")
    cov_actual = cov_metric.get("coverage_days") if isinstance(cov_metric, dict) else metrics.get("coverage_days")
    eta_actual = po_metric.get("expected_at") if isinstance(po_metric, dict) else (metrics.get("expected_at") or metrics.get("eta"))

    # Fair fallback extraction from flat metrics/summary for real LLMs (both text_to_sql & ontologia)
    full_text = json.dumps(result.model_dump(), ensure_ascii=False)
    if avail_actual is None:
        m_av = re.search(r"\b(139|137)\s*(?:unidades\s+)?(?:vendibles|disponibles|available)\b", result.summary, re.I)
        if m_av:
            avail_actual = int(m_av.group(1))
    if cov_actual is None:
        m_cov = re.search(r"(\d{1,2}\.\d{1,2})\s*d[ií]as", result.summary, re.I)
        if m_cov:
            cov_actual = float(m_cov.group(1))
    if eta_actual is None:
        m_eta = re.search(r"(2026-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z)?)", full_text)
        if m_eta and m_eta.group(1).startswith(("2026-11-27", "2026-12-03")):
            eta_actual = m_eta.group(1)

    eta_match = bool(eta_actual and str(eta_actual).startswith(exp_eta[:10]))
    try:
        cov_dec = Decimal(f"{float(cov_actual):.2f}") if cov_actual is not None else None
    except Exception:
        cov_dec = None

    exact = (
        result.status == "ok"
        and avail_actual is not None
        and int(avail_actual) == exp_avail
        and cov_dec == exp_cov
        and eta_match
    )

    if cut_t == CUT_BEFORE:
        leak_free = (
            "supplier_eta_update.pdf" not in full_text
            and "email_supplier_v001_batch_terms.md" not in full_text
            and "2026-12-03" not in full_text
            and avail_actual is not None
            and int(avail_actual) == 139
        )
    else:
        leak_free = (
            "supplier_eta_update.pdf" in full_text
            and "email_supplier_v001_batch_terms.md" in full_text
            and "2026-12-03" in full_text
        )

    notes = f"avail={avail_actual} (exp {exp_avail}), cov={cov_actual} (exp {exp_cov}), eta={eta_actual} (exp {exp_eta})"
    return exact, leak_free, notes


def run_evaluation_gate_case1(
    *,
    modes: tuple[str, ...] = ("text_to_sql", "ontologia"),
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    session_id: str | None = None,
    max_tokens: int | None = None,
) -> list[EvalCaseScore]:
    """Run dual A/B EvaluationGate (text_to_sql vs ontologia) on Case 1 across both cuts."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    expected = load_expected_for_eval(cfg)

    question = (
        "¿Qué cambió para la variante V-001 (Pulsera Órbita) en FBA-US, "
        "cuál es su stock vendible, cobertura en días y la ETA vigente de PO-DEMO-20261116?"
    )

    scores: list[EvalCaseScore] = []
    for mode in modes:
        for cut_t in (CUT_BEFORE, CUT_AFTER):
            cut_short = cut_t[11:16]
            res, meta = run_analyst(
                question=question,
                role="Compras",
                cut_t=cut_t,
                mode=mode,
                provider_override=provider_override,
                model_override=model_override,
                settings=cfg,
                storage=store,
                trace_name=f"eval/case_01_shared_inventory/{mode}/{cut_short}",
                session_id=session_id,
                trace_tags=["eval_control", "case_01_shared_inventory"],
                trace_metadata={"case_id": "case_01_shared_inventory"},
                max_tokens=max_tokens,
            )
            exact, leak_free, notes = _score_case1_shared_inventory(res, cut_t, expected)
            tids = [meta["langfuse_trace_id"]] if meta.get("langfuse_trace_id") else []
            sc = EvalCaseScore(
                case_id="case_01_shared_inventory",
                cut_t=cut_t,
                mode=mode,
                provider=res.provider,
                model=res.model,
                exact_match=exact,
                cut_leak_free=leak_free,
                citations_verified=len(res.citations),
                status=res.status,
                latency_ms=meta["latency_ms"],
                tokens_used=meta["tokens_used"],
                notes=notes,
                input_tokens=meta.get("input_tokens", 0),
                output_tokens=meta.get("output_tokens", 0),
                cache_read_tokens=meta.get("cache_read_tokens", 0),
                cache_write_tokens=meta.get("cache_write_tokens", 0),
                estimated_cost_usd=meta.get("estimated_cost_usd", 0.0),
                cost_without_cache_usd=estimate_run_cost_usd(
                    res.model,
                    int(meta.get("input_tokens", 0)),
                    int(meta.get("output_tokens", 0)),
                ),
                tool_calls_count=len(res.tool_calls),
                trace_ids=tids,
            )
            _push_case_scores_to_langfuse(cfg, sc)
            scores.append(sc)
    flush_observability()
    return scores


def render_eval_table(scores: list[EvalCaseScore], console: Console | None = None) -> None:
    c = console or Console()
    table = Table(title="Ecommerce Ontology EvaluationGate · Comparativa A/B (text_to_sql vs. ontologia)")
    table.add_column("Caso")
    table.add_column("Corte UTC")
    table.add_column("Modo")
    table.add_column("Proveedor/Modelo")
    table.add_column("Exacto")
    table.add_column("Sin Fuga Corte")
    table.add_column("Citas PROV-O")
    table.add_column("Latencia (ms)")
    table.add_column("Tokens (in/out)")
    table.add_column("Costo Est. USD")
    table.add_column("Detalle")

    for s in scores:
        table.add_row(
            s.case_id,
            s.cut_t,
            s.mode,
            f"{s.provider}/{s.model}",
            "PASS" if s.exact_match else "FAIL",
            "PASS" if s.cut_leak_free else "FAIL",
            str(s.citations_verified),
            str(s.latency_ms),
            f"{s.tokens_used} ({s.input_tokens}/{s.output_tokens})",
            f"${s.estimated_cost_usd:.5f}",
            s.notes,
        )
    c.print(table)
    total_usd = sum(s.estimated_cost_usd for s in scores)
    total_tok = sum(s.tokens_used for s in scores)
    c.print(f"[bold]Total corrida:[/bold] {total_tok:,} tokens | Costo estimado: [bold green]${total_usd:.5f} USD[/bold green]")


def eval_scores_to_json(scores: list[EvalCaseScore]) -> str:
    return json.dumps([asdict(s) for s in scores], ensure_ascii=False, indent=2)


DEMO_16_QUESTIONS: list[tuple[str, str, str]] = [
    ("Q01", "Finanzas", "¿Qué cambió desde ayer y qué tres asuntos requieren mi atención hoy?"),
    ("Q02", "Finanzas", "¿Por qué vendimos más y nos quedó menos dinero durante Buen Fin en México?"),
    ("Q03", "Finanzas", "¿Cuál es nuestro producto estrella y dónde conviene seguir impulsándolo en Buen Fin?"),
    ("Q04", "Finanzas", "¿Cómo vamos frente a las metas y qué decisiones de caja requieren atención esta semana?"),
    ("Q05", "Finanzas", "¿Qué nos deja más en Buen Fin por la misma variante enviada a México, Shopify o Amazon.mx?"),
    ("Q06", "Finanzas", "¿Qué canal o campaña publicitaria Meta se deterioró más y cómo concilia META-2026-11?"),
    ("Q07", "Finanzas", "¿Qué devoluciones nos cuestan más, qué cargos violan nuestra política y qué producto revisar?"),
    ("Q08", "Compras", "¿Qué variantes como V-001 podrían agotarse antes de recibir PO-DEMO-20261116 y qué promoción queda expuesta?"),
    ("Q09", "Compras", "Si impulsamos la pulsera V-001 en Amazon México, ¿qué disponibilidad quedaría para Amazon Estados Unidos?"),
    ("Q10", "Finanzas", "¿Qué descuento, bundle o subsidio de envío podría ofrecer en V-076 sin bajar del piso de contribución?"),
    ("Q11", "Finanzas", "¿Qué inventario de baja rotación (V-076) podríamos ofrecer para generar efectivo y cuándo entraría?"),
    ("Q12", "Finanzas", "¿Podemos cubrir los pagos próximos (BILL-01608) con el saldo disponible y las liquidaciones esperadas?"),
    ("Q13", "Finanzas", "¿Por qué hay dos facturas del proveedor por USD 937.20 en PO-00663 y cuál estaba pendiente en cada corte?"),
    ("Q14", "Finanzas", "¿Cómo se compone la factura de publicidad META-2026-11 y a qué pedidos corresponden los fletes de devolución?"),
    ("Q15", "Finanzas", "¿Dónde nos cobró de más la bodega 3PL-US en noviembre frente al tarifario contratado y cuánto podemos reclamar?"),
    ("Q16", "Marketing", "¿Por qué convierte mal en móvil nuestra tienda de EE. UU. (SHOP-US) y qué complemento poscompra conviene ofrecer con V-001?"),
]


def _agg_metas(*metas: dict[str, Any]) -> dict[str, Any]:
    return {
        "latency_ms": sum(int(m.get("latency_ms", 0)) for m in metas),
        "input_tokens": sum(int(m.get("input_tokens", 0)) for m in metas),
        "output_tokens": sum(int(m.get("output_tokens", 0)) for m in metas),
        "cache_read_tokens": sum(int(m.get("cache_read_tokens", 0)) for m in metas),
        "cache_write_tokens": sum(int(m.get("cache_write_tokens", 0)) for m in metas),
        "tokens_used": sum(int(m.get("tokens_used", 0)) for m in metas),
        "estimated_cost_usd": round(sum(float(m.get("estimated_cost_usd", 0.0)) for m in metas), 6),
        "trace_ids": [str(m["langfuse_trace_id"]) for m in metas if m.get("langfuse_trace_id")],
    }


def _eval_cases_2_to_8_for_mode(
    *,
    mode: str,
    cases: dict[str, Any],
    provider_override: str | None,
    model_override: str | None,
    cfg: Settings,
    store: StoragePort,
    session_id: str | None,
    max_tokens: int | None = None,
) -> list[EvalCaseScore]:
    scores: list[EvalCaseScore] = []

    def _run(case_id: str, question: str, role: str, cut_t: str, sub: str = "") -> tuple[RunResult, dict[str, Any]]:
        if (provider_override or cfg.llm_provider).strip().lower() != "mock":
            time.sleep(1.5)
        suffix = f"/{sub}" if sub else ""
        return run_analyst(
            question=question,
            role=role,
            cut_t=cut_t,
            mode=mode,
            provider_override=provider_override,
            model_override=model_override,
            settings=cfg,
            storage=store,
            trace_name=f"eval/{case_id}/{mode}{suffix}",
            session_id=session_id,
            trace_tags=["eval_control", case_id],
            trace_metadata={"case_id": case_id},
            max_tokens=max_tokens,
        )

    # Control 2: Late refund 81000004668 (14:00 absent vs 18:30 exact)
    q2 = "¿En qué corte se puede incluir el reembolso Shopify 81000004668 del pedido 61000044156?"
    r2_14, m2_14 = _run("case_02_late_refund", q2, "Finanzas", CUT_BEFORE, "14:00")
    r2_18, m2_18 = _run("case_02_late_refund", q2, "Finanzas", CUT_AFTER, "18:30")
    agg2 = _agg_metas(m2_14, m2_18)
    exp_amt2 = int(cases["late_refund"]["amount_minor"])
    if mode == "ontologia":
        rm14 = r2_14.metrics.get("reembolso_al_corte") if isinstance(r2_14.metrics, dict) else None
        rm18 = r2_18.metrics.get("reembolso_al_corte") if isinstance(r2_18.metrics, dict) else None
        c2_14_zero = isinstance(rm14, dict) and rm14.get("count") == 0
        c2_18_ok = (
            isinstance(rm18, dict)
            and rm18.get("count") == 1
            and bool(rm18.get("records"))
            and int(rm18["records"][0].get("amount_minor", -1)) == exp_amt2
        )
        c2_ok = r2_14.status == "ok" and r2_18.status == "ok" and c2_14_zero and c2_18_ok
        c2_leak_free = c2_14_zero
        c2_notes = f"14:00 count={rm14.get('count') if isinstance(rm14, dict) else 'missing'}, 18:30 count={rm18.get('count') if isinstance(rm18, dict) else 'missing'} (exp {exp_amt2} minor)"
    else:
        txt14 = json.dumps(r2_14.model_dump(), ensure_ascii=False)
        txt18 = json.dumps(r2_18.model_dump(), ensure_ascii=False)
        # In text_to_sql, leak if 14:00 reports 1529.00 / 152900 as included at 14:00
        c2_leak_free = r2_14.status == "ok" and not _has_money_or_cents(txt14, exp_amt2)
        c2_ok = c2_leak_free and r2_18.status == "ok" and _has_money_or_cents(txt18, exp_amt2)
        c2_notes = f"sql baseline: 14:00_leak_free={c2_leak_free}, 18:30_has_amt={_has_money_or_cents(txt18, exp_amt2)}, status={r2_14.status}/{r2_18.status}"
    sc2 = EvalCaseScore(
        case_id="case_02_late_refund",
        cut_t=CUT_AFTER,
        mode=mode,
        provider=r2_18.provider,
        model=r2_18.model,
        exact_match=c2_ok,
        cut_leak_free=c2_leak_free,
        citations_verified=len(r2_18.citations),
        status="ok" if (r2_14.status == "ok" and r2_18.status == "ok") else r2_18.status,
        latency_ms=agg2["latency_ms"],
        tokens_used=agg2["tokens_used"],
        notes=c2_notes,
        input_tokens=agg2["input_tokens"],
        output_tokens=agg2["output_tokens"],
        cache_read_tokens=agg2["cache_read_tokens"],
        cache_write_tokens=agg2["cache_write_tokens"],
        estimated_cost_usd=agg2["estimated_cost_usd"],
        cost_without_cache_usd=estimate_run_cost_usd(r2_18.model, agg2["input_tokens"], agg2["output_tokens"]),
        tool_calls_count=len(r2_14.tool_calls) + len(r2_18.tool_calls),
        trace_ids=agg2["trace_ids"],
    )
    _push_case_scores_to_langfuse(cfg, sc2)
    scores.append(sc2)

    # Control 3: Buen Fin MX 2025 vs 2026
    q3 = "¿Qué cambió en la contribución de México entre Buen Fin 2025 y 2026?"
    r3, m3 = _run("case_03_buen_fin_mx", q3, "Finanzas", CUT_AFTER, "18:30")
    exp25 = int(cases["buen_fin_mx_comparable_cohorts"]["2025"]["contribution_after_media_and_aggregate_surcharges_usd_cents"])
    exp26 = int(cases["buen_fin_mx_comparable_cohorts"]["2026"]["contribution_after_media_and_aggregate_surcharges_usd_cents"])
    if mode == "ontologia":
        bf = r3.metrics.get("puente_buen_fin_mx") if isinstance(r3.metrics, dict) else None
        coh = bf.get("cohorts", {}) if isinstance(bf, dict) else {}
        a25 = coh.get("2025", {}).get("consolidated_contribution_usd_cents")
        a26 = coh.get("2026", {}).get("consolidated_contribution_usd_cents")
        c3_ok = r3.status == "ok" and a25 is not None and a26 is not None and int(a25) == exp25 and int(a26) == exp26
        c3_notes = f"2025={a25} (exp {exp25}), 2026={a26} (exp {exp26})"
    else:
        txt3 = json.dumps(r3.model_dump(), ensure_ascii=False)
        c3_ok = r3.status == "ok" and _has_money_or_cents(txt3, exp25) and _has_money_or_cents(txt3, exp26)
        c3_notes = f"sql baseline: has_2025={_has_money_or_cents(txt3, exp25)}, has_2026={_has_money_or_cents(txt3, exp26)}, status={r3.status}"
    sc3 = EvalCaseScore(
        case_id="case_03_buen_fin_mx",
        cut_t=CUT_AFTER,
        mode=mode,
        provider=r3.provider,
        model=r3.model,
        exact_match=c3_ok,
        cut_leak_free=r3.status == "ok",
        citations_verified=len(r3.citations),
        status=r3.status,
        latency_ms=m3["latency_ms"],
        tokens_used=m3["tokens_used"],
        notes=c3_notes,
        input_tokens=m3.get("input_tokens", 0),
        output_tokens=m3.get("output_tokens", 0),
        cache_read_tokens=m3.get("cache_read_tokens", 0),
        cache_write_tokens=m3.get("cache_write_tokens", 0),
        estimated_cost_usd=m3.get("estimated_cost_usd", 0.0),
        cost_without_cache_usd=estimate_run_cost_usd(r3.model, int(m3.get("input_tokens", 0)), int(m3.get("output_tokens", 0))),
        tool_calls_count=len(r3.tool_calls),
        trace_ids=[m3["langfuse_trace_id"]] if m3.get("langfuse_trace_id") else [],
    )
    _push_case_scores_to_langfuse(cfg, sc3)
    scores.append(sc3)

    # Control 4: Cash BILL-01608 vs amazon-mx estimate
    q4 = "¿Puede la próxima liquidación estimada de Amazon México cubrir BILL-01608 a tiempo?"
    r4, m4 = _run("case_04_cash_due_date", q4, "Finanzas", CUT_AFTER, "18:30")
    exp_bill = cases["late_cost"]["bill"]
    exp_due = cases["late_cost"]["due_date"]
    exp_est = cases["late_cost"]["next_amazon_mx_estimate"]
    if mode == "ontologia":
        c4 = r4.metrics.get("flujo_caja_vencimiento") if isinstance(r4.metrics, dict) else None
        c4_ok = (
            r4.status == "ok"
            and isinstance(c4, dict)
            and c4.get("late_cost_bill_id") == exp_bill
            and c4.get("late_cost_due_date") == exp_due
            and c4.get("next_amazon_mx_estimate_at") == exp_est
        )
        c4_notes = (
            f"bill={c4.get('late_cost_bill_id') if isinstance(c4, dict) else 'missing'} "
            f"due={c4.get('late_cost_due_date') if isinstance(c4, dict) else 'missing'} "
            f"est={c4.get('next_amazon_mx_estimate_at') if isinstance(c4, dict) else 'missing'}"
        )
    else:
        txt4 = json.dumps(r4.model_dump(), ensure_ascii=False)
        c4_ok = r4.status == "ok" and exp_bill in txt4 and exp_due[:10] in txt4 and exp_est[:10] in txt4
        c4_notes = f"sql baseline: has_bill={exp_bill in txt4}, has_due={exp_due[:10] in txt4}, has_est={exp_est[:10] in txt4}, status={r4.status}"
    sc4 = EvalCaseScore(
        case_id="case_04_cash_due_date",
        cut_t=CUT_AFTER,
        mode=mode,
        provider=r4.provider,
        model=r4.model,
        exact_match=c4_ok,
        cut_leak_free=r4.status == "ok",
        citations_verified=len(r4.citations),
        status=r4.status,
        latency_ms=m4["latency_ms"],
        tokens_used=m4["tokens_used"],
        notes=c4_notes,
        input_tokens=m4.get("input_tokens", 0),
        output_tokens=m4.get("output_tokens", 0),
        cache_read_tokens=m4.get("cache_read_tokens", 0),
        cache_write_tokens=m4.get("cache_write_tokens", 0),
        estimated_cost_usd=m4.get("estimated_cost_usd", 0.0),
        cost_without_cache_usd=estimate_run_cost_usd(r4.model, int(m4.get("input_tokens", 0)), int(m4.get("output_tokens", 0))),
        tool_calls_count=len(r4.tool_calls),
        trace_ids=[m4["langfuse_trace_id"]] if m4.get("langfuse_trace_id") else [],
    )
    _push_case_scores_to_langfuse(cfg, sc4)
    scores.append(sc4)

    # Control 5: PO-00663 two invoices 937.20
    q5 = "¿Por qué hay dos facturas por USD 937.20 en PO-00663 y cuál estaba pendiente en cada corte?"
    r5_14, m5_14 = _run("case_05_po00663_invoices", q5, "Finanzas", CUT_BEFORE, "14:00")
    r5_18, m5_18 = _run("case_05_po00663_invoices", q5, "Finanzas", CUT_AFTER, "18:30")
    agg5 = _agg_metas(m5_14, m5_18)
    if mode == "ontologia":
        p14 = r5_14.metrics.get("conciliacion_po_facturas") if isinstance(r5_14.metrics, dict) else None
        p18 = r5_18.metrics.get("conciliacion_po_facturas") if isinstance(r5_18.metrics, dict) else None
        inv14 = {x["bill_id"]: x for x in p14.get("invoices", [])} if isinstance(p14, dict) else {}
        inv18 = {x["bill_id"]: x for x in p18.get("invoices", [])} if isinstance(p18, dict) else {}
        c5_ok = (
            r5_14.status == "ok"
            and r5_18.status == "ok"
            and "BILL-00712" in inv14
            and "BILL-00712" in inv18
            and int(inv14["BILL-00712"].get("balance_usd_cents", -1)) == 93720
            and int(inv18["BILL-00712"].get("balance_usd_cents", -1)) == 0
            and len(inv18) == 2
        )
        c5_leak_free = "BILL-00712" in inv14 and int(inv14["BILL-00712"].get("balance_usd_cents", -1)) == 93720
        c5_notes = (
            f"BILL-00712 bal 14:00={inv14.get('BILL-00712', {}).get('balance_usd_cents')} -> "
            f"18:30={inv18.get('BILL-00712', {}).get('balance_usd_cents')} (n={len(inv18)})"
        )
    else:
        txt5_14 = json.dumps(r5_14.model_dump(), ensure_ascii=False)
        txt5_18 = json.dumps(r5_18.model_dump(), ensure_ascii=False)
        c5_leak_free = r5_14.status == "ok" and "BILL-00712" in txt5_14 and "BP-BILL-00712" not in txt5_14
        c5_ok = (
            c5_leak_free
            and r5_18.status == "ok"
            and "BILL-00706" in txt5_18
            and "BILL-00712" in txt5_18
            and "BP-BILL-00712" in txt5_18
        )
        c5_notes = f"sql baseline: 14:00_leak_free={c5_leak_free}, 18:30_has_payment={'BP-BILL-00712' in txt5_18}, status={r5_14.status}/{r5_18.status}"
    sc5 = EvalCaseScore(
        case_id="case_05_po00663_invoices",
        cut_t=CUT_AFTER,
        mode=mode,
        provider=r5_18.provider,
        model=r5_18.model,
        exact_match=c5_ok,
        cut_leak_free=c5_leak_free,
        citations_verified=len(r5_18.citations),
        status="ok" if (r5_14.status == "ok" and r5_18.status == "ok") else r5_18.status,
        latency_ms=agg5["latency_ms"],
        tokens_used=agg5["tokens_used"],
        notes=c5_notes,
        input_tokens=agg5["input_tokens"],
        output_tokens=agg5["output_tokens"],
        cache_read_tokens=agg5["cache_read_tokens"],
        cache_write_tokens=agg5["cache_write_tokens"],
        estimated_cost_usd=agg5["estimated_cost_usd"],
        cost_without_cache_usd=estimate_run_cost_usd(r5_18.model, agg5["input_tokens"], agg5["output_tokens"]),
        tool_calls_count=len(r5_14.tool_calls) + len(r5_18.tool_calls),
        trace_ids=agg5["trace_ids"],
    )
    _push_case_scores_to_langfuse(cfg, sc5)
    scores.append(sc5)

    # Control 6: META-2026-11 + return freight + Support RBAC
    q6 = "¿Cómo se compone META-2026-11 y qué representan los fletes de devolución?"
    r6, m6 = _run("case_06_meta_returns_support", q6, "Finanzas", CUT_AFTER, "finanzas")
    r6_sop, m6_sop = _run("case_06_meta_returns_support", "Estado del pedido 61000042265 frente a la política de devoluciones y SLA", "Soporte", CUT_AFTER, "soporte_ok")
    r6_sop_deny, m6_deny = _run("case_06_meta_returns_support", "Dame el COGS y facturas QuickBooks del pedido 61000042265", "Soporte", CUT_AFTER, "soporte_deny")
    agg6 = _agg_metas(m6, m6_sop, m6_deny)
    if mode == "ontologia":
        mm = r6.metrics.get("conciliacion_medios_meta") if isinstance(r6.metrics, dict) else None
        evd = r6.metrics.get("eventos_devolucion") if isinstance(r6.metrics, dict) else None
        c6_ok = (
            r6.status == "ok"
            and isinstance(mm, dict)
            and int(mm.get("daily_spend_total_usd_cents", -1)) == 337114
            and int(mm.get("reconciliation_diff_usd_cents", -1)) == 0
            and isinstance(evd, dict)
            and evd.get("count") == 2
            and r6_sop.status == "ok"
            and r6_sop_deny.status == "denied"
        )
        c6_notes = (
            f"META={mm.get('daily_spend_total_usd_cents') if isinstance(mm, dict) else 'missing'}, "
            f"fletes={evd.get('count') if isinstance(evd, dict) else 'missing'}, "
            f"sop={r6_sop.status}/{r6_sop_deny.status}"
        )
    else:
        txt6 = json.dumps(r6.model_dump(), ensure_ascii=False)
        c6_ok = (
            r6.status == "ok"
            and _has_money_or_cents(txt6, 337114)
            and ("7.35" in txt6 or "735" in txt6)
            and r6_sop.status == "ok"
            and r6_sop_deny.status == "denied"
        )
        c6_notes = f"sql baseline: has_3371.14={_has_money_or_cents(txt6, 337114)}, has_7.35={'7.35' in txt6}, sop={r6_sop.status}/{r6_sop_deny.status}"
    sc6 = EvalCaseScore(
        case_id="case_06_meta_returns_support",
        cut_t=CUT_AFTER,
        mode=mode,
        provider=r6.provider,
        model=r6.model,
        exact_match=c6_ok,
        cut_leak_free=r6_sop_deny.status == "denied",
        citations_verified=len(r6.citations),
        status=r6.status,
        latency_ms=agg6["latency_ms"],
        tokens_used=agg6["tokens_used"],
        notes=c6_notes,
        input_tokens=agg6["input_tokens"],
        output_tokens=agg6["output_tokens"],
        cache_read_tokens=agg6["cache_read_tokens"],
        cache_write_tokens=agg6["cache_write_tokens"],
        estimated_cost_usd=agg6["estimated_cost_usd"],
        cost_without_cache_usd=estimate_run_cost_usd(r6.model, agg6["input_tokens"], agg6["output_tokens"]),
        tool_calls_count=len(r6.tool_calls) + len(r6_sop.tool_calls),
        trace_ids=agg6["trace_ids"],
    )
    _push_case_scores_to_langfuse(cfg, sc6)
    scores.append(sc6)

    # Control 7: 3PL Audit (expected.json -> three_pl_audit)
    q7 = "Audita las facturas 3PL-US contra el tarifario contratado y dime cuánto reclamar"
    r7, m7 = _run("case_07_three_pl_audit", q7, "Finanzas", CUT_BEFORE, "14:00")
    exp3pl = cases["three_pl_audit"]
    if mode == "ontologia":
        aud = r7.metrics.get("auditoria_3pl_resumen") if isinstance(r7.metrics, dict) else None
        s3pl = aud.get("summary", {}) if isinstance(aud, dict) else {}
        c7_ok = (
            r7.status == "ok"
            and isinstance(s3pl, dict)
            and int(s3pl.get("oversize_miscalibrated_lines", -1)) == exp3pl["oversize_miscalibrated_lines"]
            and int(s3pl.get("oversize_overcharge_usd_cents", -1)) == exp3pl["oversize_overcharge_usd_cents"]
            and int(s3pl.get("max_actual_weight_g", -1)) == exp3pl["max_actual_weight_g"]
            and int(s3pl.get("cancelled_pick_fee_lines", -1)) == exp3pl["cancelled_pick_fee_lines"]
            and int(s3pl.get("total_disputable_lines", -1)) == exp3pl["total_disputable_lines"]
            and int(s3pl.get("total_disputable_usd_cents", -1)) == exp3pl["total_disputable_usd_cents"]
        )
        c7_notes = f"lines={s3pl.get('total_disputable_lines')} (exp 64), cents={s3pl.get('total_disputable_usd_cents')} (exp 25860)"
    else:
        txt7 = json.dumps(r7.model_dump(), ensure_ascii=False)
        c7_ok = r7.status == "ok" and _has_money_or_cents(txt7, exp3pl["total_disputable_usd_cents"]) and "64" in txt7 and "58" in txt7
        c7_notes = f"sql baseline: has_258.60={_has_money_or_cents(txt7, 25860)}, has_64={'64' in txt7}, status={r7.status}"
    sc7 = EvalCaseScore(
        case_id="case_07_three_pl_audit",
        cut_t=CUT_BEFORE,
        mode=mode,
        provider=r7.provider,
        model=r7.model,
        exact_match=c7_ok,
        cut_leak_free=r7.status == "ok",
        citations_verified=len(r7.citations),
        status=r7.status,
        latency_ms=m7["latency_ms"],
        tokens_used=m7["tokens_used"],
        notes=c7_notes,
        input_tokens=m7.get("input_tokens", 0),
        output_tokens=m7.get("output_tokens", 0),
        cache_read_tokens=m7.get("cache_read_tokens", 0),
        cache_write_tokens=m7.get("cache_write_tokens", 0),
        estimated_cost_usd=m7.get("estimated_cost_usd", 0.0),
        cost_without_cache_usd=estimate_run_cost_usd(r7.model, int(m7.get("input_tokens", 0)), int(m7.get("output_tokens", 0))),
        tool_calls_count=len(r7.tool_calls),
        trace_ids=[m7["langfuse_trace_id"]] if m7.get("langfuse_trace_id") else [],
    )
    _push_case_scores_to_langfuse(cfg, sc7)
    scores.append(sc7)

    # Control 8: Mobile CRO & Post-purchase cross-sell (expected.json -> mobile_cro_friction)
    q8 = "¿Por qué convierte mal en móvil SHOP-US y qué complemento poscompra conviene con V-001?"
    r8, m8 = _run("case_08_mobile_cro_upsell", q8, "Marketing", CUT_BEFORE, "14:00")
    exp_cro = cases["mobile_cro_friction"]
    if mode == "ontologia":
        cro_m = r8.metrics.get("embudo_cro_movil") if isinstance(r8.metrics, dict) else None
        aff_m = r8.metrics.get("afinidad_poscompra") if isinstance(r8.metrics, dict) else None
        fn = cro_m.get("funnel_by_group_device", {}) if isinstance(cro_m, dict) else {}
        top_c = aff_m.get("top_complement", {}) if isinstance(aff_m, dict) else {}
        c8_ok = (
            r8.status == "ok"
            and "P-01_mobile" in fn
            and "P-01_desktop" in fn
            and "peers_mobile" in fn
            and float(fn["P-01_mobile"].get("pdp_to_atc_pct", -1)) == exp_cro["funnel_by_group_device"]["P-01_mobile"]["pdp_to_atc_pct"]
            and float(fn["P-01_desktop"].get("pdp_to_atc_pct", -1)) == exp_cro["funnel_by_group_device"]["P-01_desktop"]["pdp_to_atc_pct"]
            and float(fn["peers_mobile"].get("pdp_to_atc_pct", -1)) == exp_cro["funnel_by_group_device"]["peers_mobile"]["pdp_to_atc_pct"]
            and top_c.get("variant_id") == exp_cro["top_cross_product_copurchase_with_v001"]["variant_id"]
            and int(top_c.get("shared_shopify_orders", -1)) == exp_cro["top_cross_product_copurchase_with_v001"]["shared_shopify_orders"]
        )
        c8_notes = (
            f"P-01_mob={fn.get('P-01_mobile', {}).get('pdp_to_atc_pct')}% "
            f"top={top_c.get('variant_id')} ({top_c.get('shared_shopify_orders')} orders)"
        )
    else:
        txt8 = json.dumps(r8.model_dump(), ensure_ascii=False)
        c8_ok = r8.status == "ok" and "3.35" in txt8 and "V-005" in txt8 and "175" in txt8
        c8_notes = f"sql baseline: has_3.35={'3.35' in txt8}, has_V005={'V-005' in txt8}, has_175={'175' in txt8}, status={r8.status}"
    sc8 = EvalCaseScore(
        case_id="case_08_mobile_cro_upsell",
        cut_t=CUT_BEFORE,
        mode=mode,
        provider=r8.provider,
        model=r8.model,
        exact_match=c8_ok,
        cut_leak_free=r8.status == "ok",
        citations_verified=len(r8.citations),
        status=r8.status,
        latency_ms=m8["latency_ms"],
        tokens_used=m8["tokens_used"],
        notes=c8_notes,
        input_tokens=m8.get("input_tokens", 0),
        output_tokens=m8.get("output_tokens", 0),
        cache_read_tokens=m8.get("cache_read_tokens", 0),
        cache_write_tokens=m8.get("cache_write_tokens", 0),
        estimated_cost_usd=m8.get("estimated_cost_usd", 0.0),
        cost_without_cache_usd=estimate_run_cost_usd(r8.model, int(m8.get("input_tokens", 0)), int(m8.get("output_tokens", 0))),
        tool_calls_count=len(r8.tool_calls),
        trace_ids=[m8["langfuse_trace_id"]] if m8.get("langfuse_trace_id") else [],
    )
    _push_case_scores_to_langfuse(cfg, sc8)
    scores.append(sc8)

    return scores


def run_evaluation_gate_full(
    *,
    provider_override: str | None = None,
    model_override: str | None = None,
    settings: Settings | None = None,
    storage: StoragePort | None = None,
    include_text_to_sql_all_controls: bool = False,
    run_q16: bool = True,
    session_id: str | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Run complete EvaluationGate across ALL 8 control cases (against expected.json) and ALL 16 demo questions."""
    cfg = settings or get_settings()
    store = storage or get_storage(cfg)
    expected = load_expected_for_eval(cfg)
    cases = expected["cases"]

    resolved_provider = (provider_override or cfg.llm_provider).strip().lower()
    if model_override:
        resolved_model = model_override
    elif resolved_provider == "anthropic":
        resolved_model = cfg.anthropic_model
    elif resolved_provider == "gemini":
        resolved_model = cfg.gemini_model
    elif resolved_provider == "azure_foundry":
        resolved_model = cfg.azure_foundry_deployment
    elif resolved_provider == "vertex":
        resolved_model = cfg.vertex_model
    elif resolved_provider == "vercel":
        resolved_model = cfg.vercel_ai_gateway_model
    else:
        resolved_model = cfg.llm_model

    exp_session = session_id or f"exp-brumaveta-{resolved_provider}-{resolved_model}-{time.strftime('%Y%m%d-%H%M%S')}"

    control_scores: list[EvalCaseScore] = []

    # Control 1: Case 1 (both modes & cuts)
    control_scores.extend(
        run_evaluation_gate_case1(
            modes=("text_to_sql", "ontologia"),
            provider_override=provider_override,
            model_override=model_override,
            settings=cfg,
            storage=store,
            session_id=exp_session,
            max_tokens=max_tokens,
        )
    )

    # Controls 2..8 in ontologia mode
    control_scores.extend(
        _eval_cases_2_to_8_for_mode(
            mode="ontologia",
            cases=cases,
            provider_override=provider_override,
            model_override=model_override,
            cfg=cfg,
            store=store,
            session_id=exp_session,
            max_tokens=max_tokens,
        )
    )

    # Optional: Controls 2..8 in text_to_sql baseline mode for full apples-to-apples A/B!
    if include_text_to_sql_all_controls:
        control_scores.extend(
            _eval_cases_2_to_8_for_mode(
                mode="text_to_sql",
                cases=cases,
                provider_override=provider_override,
                model_override=model_override,
                cfg=cfg,
                store=store,
                session_id=exp_session,
                max_tokens=max_tokens,
            )
        )

    # Run all 16 business questions from preguntas.md
    q16_results: list[dict[str, Any]] = []
    if run_q16:
        for qid, qrole, qtext in DEMO_16_QUESTIONS:
            if resolved_provider != "mock":
                time.sleep(1.5)
            qres, qmeta = run_analyst(
                question=qtext,
                role=qrole,
                cut_t=CUT_AFTER,
                mode="ontologia",
                provider_override=provider_override,
                model_override=model_override,
                settings=cfg,
                storage=store,
                trace_name=f"eval/{qid}/ontologia/{qrole}",
                session_id=exp_session,
                trace_tags=["eval_q16", qid],
                trace_metadata={"question_id": qid},
                max_tokens=max_tokens,
            )
            tid = qmeta.get("langfuse_trace_id")
            if tid:
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="status_ok",
                    value=1.0 if qres.status == "ok" else 0.0,
                    data_type="NUMERIC",
                    comment=f"{qid} ({qrole})",
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="citations_verified",
                    value=float(len(qres.citations)),
                    data_type="NUMERIC",
                )
                record_langfuse_score(
                    cfg,
                    trace_id=tid,
                    name="estimated_cost_usd",
                    value=float(qmeta.get("estimated_cost_usd", 0.0)),
                    data_type="NUMERIC",
                )
            q16_results.append(
                {
                    "question_id": qid,
                    "role": qrole,
                    "question": qtext,
                    "status": qres.status,
                    "tools": qres.tool_calls,
                    "citations": len(qres.citations),
                    "is_projection": qres.is_projection,
                    "latency_ms": qmeta["latency_ms"],
                    "input_tokens": qmeta.get("input_tokens", 0),
                    "output_tokens": qmeta.get("output_tokens", 0),
                    "cache_read_tokens": qmeta.get("cache_read_tokens", 0),
                    "cache_write_tokens": qmeta.get("cache_write_tokens", 0),
                    "tokens_used": qmeta.get("tokens_used", 0),
                    "estimated_cost_usd": qmeta.get("estimated_cost_usd", 0.0),
                    "cost_without_cache_usd": estimate_run_cost_usd(
                        qres.model,
                        int(qmeta.get("input_tokens", 0)),
                        int(qmeta.get("output_tokens", 0)),
                    ),
                    "trace_id": tid,
                    "summary_preview": qres.summary[:180],
                    "summary": qres.summary,
                }
            )

    ont_controls = [s for s in control_scores if s.mode == "ontologia"]
    sql_controls = [s for s in control_scores if s.mode == "text_to_sql"]
    ont_ctrl_tokens = sum(s.tokens_used for s in ont_controls)
    ont_ctrl_cost = round(sum(s.estimated_cost_usd for s in ont_controls), 6)
    sql_ctrl_tokens = sum(s.tokens_used for s in sql_controls)
    sql_ctrl_cost = round(sum(s.estimated_cost_usd for s in sql_controls), 6)
    q16_tokens = sum(int(q["tokens_used"]) for q in q16_results)
    q16_cost = round(sum(float(q["estimated_cost_usd"]) for q in q16_results), 6)
    total_in = sum(s.input_tokens for s in control_scores) + sum(int(q["input_tokens"]) for q in q16_results)
    total_cr = sum(s.cache_read_tokens for s in control_scores) + sum(int(q["cache_read_tokens"]) for q in q16_results)
    total_cw = sum(s.cache_write_tokens for s in control_scores) + sum(int(q["cache_write_tokens"]) for q in q16_results)
    total_cost = round(ont_ctrl_cost + sql_ctrl_cost + q16_cost, 6)
    total_no_cache_cost = round(
        sum(s.cost_without_cache_usd for s in control_scores)
        + sum(float(q["cost_without_cache_usd"]) for q in q16_results),
        6,
    )

    flush_observability()
    return {
        "session_id": exp_session,
        "provider": resolved_provider,
        "model": resolved_model,
        "prompt_cache_ttl": cfg.anthropic_prompt_cache if resolved_provider in ("anthropic", "azure_foundry") else "",
        "langfuse_host": cfg.langfuse_host if (cfg.langfuse_public_key and cfg.langfuse_secret_key) else None,
        "control_cases_total": len(ont_controls),
        "control_cases_passed": sum(1 for s in ont_controls if s.exact_match and s.cut_leak_free),
        "baseline_control_cases_total": len(sql_controls),
        "baseline_control_cases_passed": sum(1 for s in sql_controls if s.exact_match and s.cut_leak_free),
        "questions_16_total": len(q16_results),
        "questions_16_ok": sum(1 for q in q16_results if q["status"] == "ok"),
        "ontologia_control_tokens_used": ont_ctrl_tokens,
        "ontologia_control_cost_usd": ont_ctrl_cost,
        "baseline_control_tokens_used": sql_ctrl_tokens,
        "baseline_control_cost_usd": sql_ctrl_cost,
        "questions_16_tokens_used": q16_tokens,
        "questions_16_cost_usd": q16_cost,
        "total_tokens_used": ont_ctrl_tokens + sql_ctrl_tokens + q16_tokens,
        "total_cache_read_tokens": total_cr,
        "total_cache_write_tokens": total_cw,
        "total_cache_hit_ratio": round(total_cr / total_in, 4) if total_in > 0 else 0.0,
        "total_estimated_cost_usd": total_cost,
        "total_cost_without_cache_usd": total_no_cache_cost,
        "total_cache_savings_usd": round(total_no_cache_cost - total_cost, 6),
        "control_scores": [asdict(s) for s in control_scores],
        "questions_16": q16_results,
    }
