from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
EJEMPLOS_DIR = REPO_ROOT / "implementation" / "ejemplos-experimentos"
DEFAULT_OUT_HTML = REPO_ROOT / "implementation" / "dashboard-comparativo-modelos-ontologia.html"
WEB_CHARTS_HTML = REPO_ROOT / "app" / "services" / "api" / "ecommerce_ontology_api" / "web" / "charts.html"

MODEL_ORDER = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
MODE_ORDER = ["ontologia", "text_to_sql_gold", "text_to_sql_silver"]

MODEL_META: dict[str, dict[str, Any]] = {
    "claude-haiku-5-5": {
        "label": "Claude Haiku 5.5",
        "short": "Haiku 5.5",
        "color": "#22d3ee",
        "colorSoft": "rgba(34,211,238,0.18)",
        "pricing": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
    },
    "claude-sonnet-5-5": {
        "label": "Claude Sonnet 5.5",
        "short": "Sonnet 5.5",
        "color": "#f59e0b",
        "colorSoft": "rgba(245,158,11,0.18)",
        "pricing": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    },
    "claude-opus-5-5": {
        "label": "Claude Opus 5.5",
        "short": "Opus 5.5",
        "color": "#f43f5e",
        "colorSoft": "rgba(244,63,94,0.18)",
        "pricing": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
    },
}

MODE_META: dict[str, dict[str, str]] = {
    "ontologia": {
        "label": "Con Ontología v3 (AGE + SCD2 + PROV-O)",
        "short": "Ontología",
        "accent": "#22c55e",
    },
    "text_to_sql_gold": {
        "label": "Sin Ontología · Gold SQL",
        "short": "Gold SQL",
        "accent": "#38bdf8",
    },
    "text_to_sql_silver": {
        "label": "Sin Ontología · Silver SQL",
        "short": "Silver SQL",
        "accent": "#a855f7",
    },
}


def load_v3_experiments(base_dir: Path = EJEMPLOS_DIR) -> dict[str, Any]:
    """Load all v3 single-graph SCD2 experiment JSON files across models and suites."""
    records: list[dict[str, Any]] = []
    sessions: list[dict[str, Any]] = []

    if not base_dir.exists():
        return {"records": [], "sessions": [], "models_present": [], "suites_present": []}

    json_files = sorted(base_dir.glob("*v3*/*.json"))
    seen_keys: set[tuple[str, str, str, str]] = set()

    for jf in json_files:
        try:
            payload = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        model = str(payload.get("model") or "unknown")
        provider = str(payload.get("provider") or "anthropic")
        session_id = str(payload.get("session_id") or "")
        generated_at = str(payload.get("generated_at_utc") or "")
        langfuse_host = str(payload.get("langfuse_host") or "http://127.0.0.1:3000")

        for suite_key in ("holdout", "ambiguous"):
            block = payload.get(suite_key)
            if not isinstance(block, dict):
                continue
            results = block.get("results") or []
            if not results:
                continue
            sessions.append(
                {
                    "model": model,
                    "provider": provider,
                    "suite": suite_key,
                    "modes": list(block.get("modes") or payload.get("modes") or []),
                    "session_id": block.get("session_id") or session_id,
                    "generated_at_utc": generated_at,
                    "total_tokens": int(block.get("total_tokens") or 0),
                    "total_cost_usd": float(block.get("total_estimated_cost_usd") or 0.0),
                    "total_cost_without_cache_usd": float(block.get("total_cost_without_cache_usd") or 0.0),
                    "total_cache_savings_usd": float(block.get("total_cache_savings_usd") or 0.0),
                    "runs_count": len(results),
                    "source_file": str(jf.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "langfuse_host": langfuse_host,
                }
            )
            for r in results:
                case_id = str(r.get("case_id") or "")
                cut_t = str(r.get("cut_t") or "")
                mode = str(r.get("mode") or "")
                unique_key = (model, suite_key, f"{case_id}@{cut_t}", mode)
                if unique_key in seen_keys:
                    # Prefer latest file if duplicate exists
                    records = [
                        rec
                        for rec in records
                        if (rec["model"], rec["suite"], rec["case_key"], rec["mode"]) != unique_key
                    ]
                seen_keys.add(unique_key)
                in_tok = int(r.get("input_tokens") or 0)
                cr_tok = int(r.get("cache_read_tokens") or 0)
                cw_tok = int(r.get("cache_write_tokens") or 0)
                out_tok = int(r.get("output_tokens") or 0)
                non_cached_in = max(0, in_tok - cr_tok - cw_tok)
                records.append(
                    {
                        "model": model,
                        "provider": provider,
                        "suite": suite_key,
                        "case_id": case_id,
                        "cut_t": cut_t,
                        "cut_short": cut_t[11:16] if len(cut_t) >= 16 else cut_t,
                        "case_key": f"{case_id}@{cut_t}",
                        "case_label": f"{case_id} ({cut_t[11:16]})" if case_id == "AMB-03_riesgo_agotamiento" else case_id,
                        "role": str(r.get("role") or ""),
                        "mode": mode,
                        "passed": bool(r.get("passed")),
                        "cut_leak_free": bool(r.get("cut_leak_free")),
                        "checks_passed": int(r.get("checks_passed") or 0),
                        "checks_total": int(r.get("checks_total") or 1),
                        "citations_verified": int(r.get("citations_verified") or 0),
                        "status": str(r.get("status") or ""),
                        "latency_ms": int(r.get("latency_ms") or 0),
                        "input_tokens": in_tok,
                        "non_cached_input_tokens": non_cached_in,
                        "cache_read_tokens": cr_tok,
                        "cache_write_tokens": cw_tok,
                        "output_tokens": out_tok,
                        "tokens_used": int(r.get("tokens_used") or (in_tok + out_tok)),
                        "cost_usd": float(r.get("estimated_cost_usd") or 0.0),
                        "cost_without_cache_usd": float(r.get("cost_without_cache_usd") or r.get("estimated_cost_usd") or 0.0),
                        "tool_calls_count": int(r.get("tool_calls_count") or 0),
                        "tools": list(r.get("tools") or []),
                        "trace_ids": list(r.get("trace_ids") or []),
                        "session_id": block.get("session_id") or session_id,
                        "failed_checks": [k for k, v in (r.get("check_details") or {}).items() if not v],
                        "code_passed": bool(r.get("code_passed", r.get("passed"))),
                        "hard_guard_passed": bool(r.get("hard_guard_passed", True)),
                        "judge_passed": r.get("judge_passed"),
                        "judge_model": str(r.get("judge_model") or ""),
                        "judge_factual_accuracy": r.get("judge_factual_accuracy"),
                        "judge_rationale": str(r.get("judge_rationale") or ""),
                        "judge_cost_usd": float(r.get("judge_cost_usd") or 0.0),
                    }
                )

    models_present = [m for m in MODEL_ORDER if any(r["model"] == m for r in records)]
    for r in records:
        if r["model"] not in models_present:
            models_present.append(r["model"])
    suites_present = [s for s in ("holdout", "ambiguous") if any(r["suite"] == s for r in records)]

    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "models_present": models_present,
        "suites_present": suites_present,
        "model_meta": MODEL_META,
        "mode_meta": MODE_META,
        "mode_order": MODE_ORDER,
        "sessions": sessions,
        "records": records,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Ecommerce Ontology · Dashboard Gráfico Comparativo: Costos, Tokens y Eficiencia (Claude 5.5)</title>
  <style>
    :root {
      --bg: #060a14;
      --bg2: #0b1224;
      --card: rgba(15, 24, 46, 0.92);
      --card-solid: #0f182e;
      --border: #203154;
      --border-bright: #334e82;
      --text: #edf3ff;
      --muted: #8fa5cb;
      --accent: #38bdf8;
      --ok: #22c55e;
      --warn: #f59e0b;
      --bad: #f43f5e;
      --violet: #a855f7;
      --cyan: #22d3ee;
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: Inter, system-ui, -apple-system, 'Segoe UI', sans-serif; }
    body {
      background:
        radial-gradient(900px 500px at 10% -5%, rgba(34,211,238,0.12), transparent 60%),
        radial-gradient(800px 500px at 90% 0%, rgba(244,63,94,0.10), transparent 60%),
        radial-gradient(700px 500px at 50% 100%, rgba(34,197,94,0.07), transparent 60%),
        var(--bg);
      min-height: 100vh;
    }
    .topbar {
      position: sticky; top: 0; z-index: 60;
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 14px;
      padding: 12px 24px;
      background: rgba(6, 10, 20, 0.90);
      backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--border);
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 0.95rem; letter-spacing: -0.01em; }
    .brand-dot { width: 10px; height: 10px; border-radius: 999px; background: linear-gradient(135deg, var(--cyan), var(--ok)); box-shadow: 0 0 12px var(--cyan); }
    .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .pill-group { display: inline-flex; background: rgba(15, 24, 46, 0.9); border: 1px solid var(--border); border-radius: 999px; padding: 3px; gap: 3px; }
    .pill {
      border: 0; background: transparent; color: var(--muted); cursor: pointer;
      padding: 6px 12px; border-radius: 999px; font-size: 0.78rem; font-weight: 700; transition: all 0.15s ease;
    }
    .pill:hover { color: var(--text); }
    .pill.active { background: linear-gradient(135deg, rgba(56,189,248,0.25), rgba(34,197,94,0.22)); color: #fff; box-shadow: 0 0 0 1px rgba(56,189,248,0.45) inset; }
    .toggle-btn {
      border: 1px solid var(--border); background: rgba(15,24,46,0.9); color: var(--text); cursor: pointer;
      padding: 6px 11px; border-radius: 999px; font-size: 0.76rem; font-weight: 700; display: inline-flex; align-items: center; gap: 6px;
      transition: all 0.15s ease;
    }
    .toggle-btn.off { opacity: 0.42; border-style: dashed; }
    .swatch { width: 9px; height: 9px; border-radius: 999px; display: inline-block; }

    .container { max-width: 1380px; margin: 0 auto; padding: 22px 22px 64px; }

    .hero {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 16px;
      background: linear-gradient(135deg, rgba(16, 27, 52, 0.94), rgba(11, 19, 38, 0.92));
      border: 1px solid var(--border); border-radius: 18px; padding: 22px 24px; margin-bottom: 18px;
    }
    .eyebrow {
      display: inline-flex; align-items: center; gap: 8px;
      font-size: 0.72rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em;
      color: var(--cyan); background: rgba(34,211,238,0.10); border: 1px solid rgba(34,211,238,0.30);
      padding: 4px 10px; border-radius: 999px; margin-bottom: 10px;
    }
    h1 { margin: 0; font-size: clamp(1.35rem, 2.5vw, 1.95rem); letter-spacing: -0.02em; }
    .hero-sub { margin: 6px 0 0; color: var(--muted); font-size: 0.88rem; max-width: 820px; }
    .hero-stats { display: flex; flex-wrap: wrap; gap: 10px; }
    .mini-stat { background: rgba(6,10,20,0.55); border: 1px solid var(--border); border-radius: 12px; padding: 10px 14px; min-width: 130px; }
    .mini-stat .k { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); font-weight: 700; }
    .mini-stat .v { font-size: 1.15rem; font-weight: 800; margin-top: 2px; }

    .hyp-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; margin-bottom: 18px; }
    .hyp-card {
      background: var(--card); border: 1px solid var(--border); border-radius: 15px; padding: 16px 18px;
      position: relative; overflow: hidden;
    }
    .hyp-card.highlight { border-color: rgba(34,197,94,0.55); box-shadow: 0 0 0 1px rgba(34,197,94,0.18) inset; }
    .hyp-card.pending { border-color: rgba(245,158,11,0.40); border-style: dashed; }
    .hyp-title { font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 800; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .hyp-big { font-size: 1.55rem; font-weight: 900; letter-spacing: -0.02em; line-height: 1.15; }
    .hyp-sub { font-size: 0.81rem; color: var(--muted); margin-top: 6px; line-height: 1.4; }
    .badge { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px; font-size: 0.7rem; font-weight: 800; }
    .badge.ok { background: rgba(34,197,94,0.16); color: #86efac; border: 1px solid rgba(34,197,94,0.4); }
    .badge.warn { background: rgba(245,158,11,0.16); color: #fcd34d; border: 1px solid rgba(245,158,11,0.4); }
    .badge.info { background: rgba(56,189,248,0.16); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.4); }
    .badge.bad { background: rgba(244,63,94,0.16); color: #fda4af; border: 1px solid rgba(244,63,94,0.4); }

    .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
    .grid-1 { display: grid; grid-template-columns: 1fr; gap: 16px; margin-bottom: 16px; }
    @media (max-width: 1020px) { .grid-2 { grid-template-columns: 1fr; } }

    .chart-card {
      background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px;
      display: flex; flex-direction: column;
    }
    .chart-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }
    .chart-head h2 { margin: 0; font-size: 1.02rem; font-weight: 800; letter-spacing: -0.01em; }
    .chart-head .desc { margin: 3px 0 0; font-size: 0.79rem; color: var(--muted); }
    .chart-legend { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; font-size: 0.75rem; color: var(--muted); }
    .leg-item { display: inline-flex; align-items: center; gap: 5px; font-weight: 600; }
    .chart-body { width: 100%; position: relative; }
    svg.viz { width: 100%; height: auto; display: block; overflow: visible; }
    .axis-label { fill: #8fa5cb; font-size: 11px; font-weight: 600; }
    .grid-line { stroke: rgba(143,165,203,0.14); stroke-dasharray: 3 3; }
    .val-label { fill: #edf3ff; font-size: 11px; font-weight: 800; }
    .sub-label { fill: #8fa5cb; font-size: 10px; font-weight: 600; }
    .hoverable { cursor: pointer; transition: opacity 0.14s ease, filter 0.14s ease; }
    .hoverable:hover { filter: brightness(1.18); }

    .heatmap-wrap { overflow-x: auto; }
    table.hm { width: 100%; border-collapse: separate; border-spacing: 5px; font-size: 0.78rem; }
    table.hm th { color: var(--muted); font-size: 0.71rem; text-transform: uppercase; letter-spacing: 0.04em; padding: 6px 8px; text-align: center; font-weight: 800; }
    table.hm th.left { text-align: left; }
    table.hm td.case-col { font-family: ui-monospace, Consolas, monospace; font-size: 0.76rem; color: #cbd5e1; white-space: nowrap; padding: 6px 8px; background: rgba(6,10,20,0.45); border-radius: 8px; border: 1px solid rgba(32,49,84,0.65); }
    table.hm td.cell {
      text-align: center; padding: 8px 6px; border-radius: 9px; font-weight: 800; cursor: pointer;
      border: 1px solid rgba(255,255,255,0.08); transition: transform 0.12s ease, box-shadow 0.12s ease; min-width: 92px;
    }
    table.hm td.cell:hover { transform: translateY(-1px); box-shadow: 0 0 0 1.5px rgba(255,255,255,0.45); }
    table.hm td.cell .sub { display: block; font-size: 0.67rem; font-weight: 600; opacity: 0.85; margin-top: 2px; }
    table.hm td.empty { text-align: center; color: #475569; background: rgba(15,24,46,0.35); border-radius: 9px; font-size: 0.72rem; }

    .footer-card {
      background: rgba(11, 18, 36, 0.85); border: 1px solid var(--border); border-radius: 14px; padding: 16px 20px;
      display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; font-size: 0.79rem; color: var(--muted);
    }
    .footer-card h3 { margin: 0 0 8px; font-size: 0.84rem; color: var(--text); }
    .footer-card code { font-family: ui-monospace, Consolas, monospace; font-size: 0.75rem; background: rgba(56,189,248,0.10); color: #bae6fd; padding: 1px 5px; border-radius: 4px; }
    .footer-card a { color: var(--cyan); text-decoration: none; font-weight: 600; }
    .footer-card a:hover { text-decoration: underline; }
    .price-row { display: flex; justify-content: space-between; padding: 4px 0; border-bottom: 1px dashed rgba(32,49,84,0.7); }

    .audit-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 12px; }
    .audit-item { background: rgba(6,10,20,0.55); border: 1px solid var(--border); border-radius: 12px; padding: 13px 15px; }
    .audit-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; font-weight: 800; font-size: 0.84rem; }
    .audit-body { font-size: 0.78rem; color: var(--muted); line-height: 1.48; }
    .audit-body strong { color: var(--text); }
    .audit-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .badge.violet { background: rgba(168,85,247,0.16); color: #d8b4fe; border: 1px solid rgba(168,85,247,0.45); }

    #tooltip {
      position: fixed; z-index: 999; pointer-events: none; opacity: 0; transition: opacity 0.1s ease;
      background: rgba(6, 10, 20, 0.96); border: 1px solid var(--border-bright); border-radius: 12px;
      padding: 10px 13px; max-width: 340px; font-size: 0.78rem; color: var(--text);
      box-shadow: 0 12px 30px rgba(0,0,0,0.55);
    }
    #tooltip .tt-title { font-weight: 800; font-size: 0.83rem; margin-bottom: 5px; color: #fff; }
    #tooltip .tt-row { display: flex; justify-content: space-between; gap: 16px; padding: 2px 0; color: var(--muted); }
    #tooltip .tt-row strong { color: var(--text); }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span class="brand-dot"></span>
      <span>Ecommerce Ontology · Benchmark Visual: Ontología vs. Sin Ontología (Claude 5.5)</span>
    </div>
    <div class="controls">
      <div class="pill-group" id="suite-tabs"></div>
      <div id="model-toggles" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
      <div id="mode-toggles" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
    </div>
  </header>

  <main class="container">
    <section class="hero">
      <div>
        <div class="eyebrow">Arquitectura v3 · 1 Grafo Apache AGE por Tenant (SCD Tipo 2) · Cero Spoilers · Langfuse v4</div>
        <h1>Comparativa Gráfica de Costos, Tokens y Eficiencia</h1>
        <p class="hero-sub" id="hero-subtitle">
          Evaluación empírica de <strong>Claude Haiku 5.5</strong>, <strong>Sonnet 5.5</strong> y <strong>Opus 5.5</strong> con ontología vs. baselines SQL (Gold / Silver), midiendo precisión estricta, aislamiento bitemporal, tokens con Prompt Caching y costo real en USD.
        </p>
      </div>
      <div class="hero-stats" id="hero-stats"></div>
    </section>

    <section class="hyp-grid" id="hypothesis-cards"></section>

    <section class="grid-1">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>0. Curva por Capa Arquitectónica (% Precisión): Sin Capa Semántica → Capa Semántica (Gold) → Ontología v3</h2>
            <p class="desc">Muestra cómo evoluciona cada modelo (<strong>Haiku 5.5</strong>, <strong>Sonnet 5.5</strong>, <strong>Opus 5.5</strong>) al subir de capa con <strong>prompt 100% simétrico</strong> (cero horas hardcodeadas, sin <code>operations_documents</code> en SQL). Alterna entre <em>Evaluación híbrida (Juez Sonnet 5.5 ligero + guardrails)</em> y <em>Solo código determinista</em>.</p>
          </div>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
            <div class="pill-group" id="layer-score-toggle">
              <button class="pill active" data-lmode="strict">Híbrido (Juez Sonnet 5.5)</button>
              <button class="pill" data-lmode="audited">Solo código determinista</button>
            </div>
            <div class="chart-legend" id="layer-legend"></div>
          </div>
        </div>
        <div class="chart-body" id="chart-layer-lines"></div>
      </article>
    </section>

    <section class="grid-1">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>1. Frontera de Eficiencia (Pareto): Costo por Consulta vs. Precisión (% PASS)</h2>
            <p class="desc">Eje X en escala logarítmica (izquierda = más barato). Las flechas conectan <em>Sin Ontología (Gold SQL) → Con Ontología</em> dentro del mismo modelo. Zona óptima: esquina superior izquierda.</p>
          </div>
          <div class="chart-legend" id="pareto-legend"></div>
        </div>
        <div class="chart-body" id="chart-pareto"></div>
      </article>
    </section>

    <section class="grid-2">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>2. Precisión (% PASS) y Aislamiento Bitemporal (% Sin Fuga)</h2>
            <p class="desc">Barra sólida = % preguntas PASS estrictas · Diamante blanco = % checks individuales aprobados.</p>
          </div>
        </div>
        <div class="chart-body" id="chart-accuracy"></div>
      </article>

      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>3. Costo Total por Configuración (USD) y Multiplicador vs. Haiku Ontología</h2>
            <p class="desc">Escala seleccionable para comparar Haiku ($0.02–$0.07) frente a Sonnet y Opus en la misma gráfica.</p>
          </div>
          <div class="pill-group" id="cost-scale-toggle">
            <button class="pill active" data-scale="linear">Lineal</button>
            <button class="pill" data-scale="log">Log</button>
          </div>
        </div>
        <div class="chart-body" id="chart-cost"></div>
      </article>
    </section>

    <section class="grid-2">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>4. Costo por Respuesta Correcta (USD / PASS)</h2>
            <p class="desc">Economía unitaria real: penaliza configuraciones caras o con baja precisión.</p>
          </div>
        </div>
        <div class="chart-body" id="chart-cost-per-pass"></div>
      </article>

      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>5. Impacto del Prompt Caching (5m): Costo Real vs. Sin Caché</h2>
            <p class="desc">Barra contorneada = costo sin caché · Barra sólida = costo real facturado (ahorro en %).</p>
          </div>
        </div>
        <div class="chart-body" id="chart-cache-savings"></div>
      </article>
    </section>

    <section class="grid-2">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>6. Anatomía de Tokens Consumidos por Configuración</h2>
            <p class="desc">Desglose apilado: Input sin caché · Cache Write · Cache Read (90–95% dto.) · Output.</p>
          </div>
          <div class="chart-legend">
            <span class="leg-item"><span class="swatch" style="background:#38bdf8"></span>Input nuevo</span>
            <span class="leg-item"><span class="swatch" style="background:#f59e0b"></span>Cache Write</span>
            <span class="leg-item"><span class="swatch" style="background:#22c55e"></span>Cache Read</span>
            <span class="leg-item"><span class="swatch" style="background:#f43f5e"></span>Output</span>
          </div>
        </div>
        <div class="chart-body" id="chart-tokens"></div>
      </article>

      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>7. Latencia Media (s) y Llamadas a Herramientas por Consulta</h2>
            <p class="desc">Barras horizontales = latencia media por pregunta · Etiqueta derecha = segundos y promedio de tool calls.</p>
          </div>
        </div>
        <div class="chart-body" id="chart-latency"></div>
      </article>
    </section>

    <section class="grid-1">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>8. Mapa de Calor Pregunta × (Modelo · Modo)</h2>
            <p class="desc">Haz hover en cualquier celda para inspeccionar checks, tokens, costo y latencia exactos.</p>
          </div>
          <div class="pill-group" id="heatmap-metric-toggle">
            <button class="pill active" data-metric="result">PASS / FAIL</button>
            <button class="pill" data-metric="cost">Costo USD</button>
            <button class="pill" data-metric="tokens">Tokens</button>
            <button class="pill" data-metric="latency">Latencia (s)</button>
          </div>
        </div>
        <div class="heatmap-wrap" id="chart-heatmap"></div>
      </article>
    </section>

    <section class="grid-1">
      <article class="chart-card">
        <div class="chart-head">
          <div>
            <h2>9. Auditoría Forense (Prompt Simétrico + Juez Sonnet 5.5 Ligero)</h2>
            <p class="desc">Hallazgos pregunta por pregunta en Holdout con <strong>un solo prompt base idéntico</strong> para los 3 modos, sandbox SQL hermético y evaluación híbrida (guardrails deterministas + <strong>Sonnet 5.5 ligero</strong>).</p>
          </div>
        </div>
        <div class="audit-grid" id="forensic-audit"></div>
      </article>
    </section>

    <section class="footer-card" id="footer-audit"></section>
  </main>

  <div id="tooltip"></div>

  <script>
    const DATA = __PAYLOAD_JSON__;

    const state = {
      suite: DATA.suites_present.includes("holdout") ? "holdout" : (DATA.suites_present[0] || "all"),
      models: new Set(DATA.models_present),
      modes: new Set(DATA.mode_order),
      costScale: "linear",
      heatmapMetric: "result",
      layerScoreMode: "strict",
    };

    const tooltip = document.getElementById("tooltip");
    function showTip(evt, html) {
      tooltip.innerHTML = html;
      tooltip.style.opacity = "1";
      moveTip(evt);
    }
    function moveTip(evt) {
      const pad = 14;
      const w = tooltip.offsetWidth || 260;
      const h = tooltip.offsetHeight || 120;
      let x = evt.clientX + pad;
      let y = evt.clientY + pad;
      if (x + w > window.innerWidth - 10) x = evt.clientX - w - pad;
      if (y + h > window.innerHeight - 10) y = evt.clientY - h - pad;
      tooltip.style.left = Math.max(8, x) + "px";
      tooltip.style.top = Math.max(8, y) + "px";
    }
    function hideTip() { tooltip.style.opacity = "0"; }

    const fmtUsd = (v, d = 4) => "$" + Number(v || 0).toFixed(d);
    const fmtInt = (v) => Math.round(Number(v || 0)).toLocaleString("en-US");
    const fmtPct = (v) => Number(v || 0).toFixed(1) + "%";
    const mMeta = (m) => DATA.model_meta[m] || { label: m, short: m, color: "#94a3b8", colorSoft: "rgba(148,163,184,0.2)", pricing: {} };
    const modeMeta = (m) => DATA.mode_meta[m] || { label: m, short: m, accent: "#94a3b8" };

    function filteredRecords() {
      return DATA.records.filter(r =>
        (state.suite === "all" || r.suite === state.suite) &&
        state.models.has(r.model) &&
        state.modes.has(r.mode)
      );
    }

    function aggregateGroups(records) {
      const map = new Map();
      for (const r of records) {
        const key = `${r.model}|${r.mode}`;
        if (!map.has(key)) {
          map.set(key, {
            key, model: r.model, mode: r.mode,
            n: 0, passed: 0, codePassed: 0, leakFree: 0, checksPassed: 0, checksTotal: 0,
            citations: 0, latencySum: 0, toolSum: 0,
            inTok: 0, nonCachedIn: 0, crTok: 0, cwTok: 0, outTok: 0, totTok: 0,
            cost: 0, costNoCache: 0,
          });
        }
        const g = map.get(key);
        g.n += 1;
        g.passed += r.passed ? 1 : 0;
        g.codePassed += r.code_passed ? 1 : 0;
        g.leakFree += r.cut_leak_free ? 1 : 0;
        g.checksPassed += r.checks_passed;
        g.checksTotal += r.checks_total;
        g.citations += r.citations_verified;
        g.latencySum += r.latency_ms;
        g.toolSum += r.tool_calls_count;
        g.inTok += r.input_tokens;
        g.nonCachedIn += r.non_cached_input_tokens;
        g.crTok += r.cache_read_tokens;
        g.cwTok += r.cache_write_tokens;
        g.outTok += r.output_tokens;
        g.totTok += r.tokens_used;
        g.cost += r.cost_usd;
        g.costNoCache += r.cost_without_cache_usd;
      }
      const list = Array.from(map.values()).map(g => ({
        ...g,
        passPct: g.n ? (g.passed / g.n) * 100 : 0,
        codePassPct: g.n ? (g.codePassed / g.n) * 100 : 0,
        checksPct: g.checksTotal ? (g.checksPassed / g.checksTotal) * 100 : 0,
        leakFreePct: g.n ? (g.leakFree / g.n) * 100 : 0,
        cacheHitPct: g.inTok ? (g.crTok / g.inTok) * 100 : 0,
        avgLatencyS: g.n ? (g.latencySum / g.n) / 1000 : 0,
        avgTools: g.n ? g.toolSum / g.n : 0,
        costPerQuery: g.n ? g.cost / g.n : 0,
        costPerPass: g.passed > 0 ? g.cost / g.passed : null,
        cacheSavings: Math.max(0, g.costNoCache - g.cost),
        cacheSavingsPct: g.costNoCache > 0 ? ((g.costNoCache - g.cost) / g.costNoCache) * 100 : 0,
        label: `${mMeta(g.model).short} · ${modeMeta(g.mode).short}`,
      }));
      list.sort((a, b) => {
        const mi = DATA.models_present.indexOf(a.model) - DATA.models_present.indexOf(b.model);
        if (mi !== 0) return mi;
        return DATA.mode_order.indexOf(a.mode) - DATA.mode_order.indexOf(b.mode);
      });
      return list;
    }

    function renderControls() {
      const suiteTabs = document.getElementById("suite-tabs");
      const suites = [
        { id: "holdout", label: "Holdout (7 · Comparativa 1:1)" },
        { id: "ambiguous", label: "Ambiguas (9)" },
        { id: "all", label: "Consolidado (Todas)" },
      ];
      suiteTabs.innerHTML = suites.map(s =>
        `<button class="pill ${state.suite === s.id ? "active" : ""}" data-suite="${s.id}">${s.label}</button>`
      ).join("");
      suiteTabs.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => { state.suite = btn.dataset.suite; renderAll(); };
      });

      const modelToggles = document.getElementById("model-toggles");
      modelToggles.innerHTML = DATA.models_present.map(m => {
        const meta = mMeta(m);
        const on = state.models.has(m);
        return `<button class="toggle-btn ${on ? "" : "off"}" data-model="${m}"><span class="swatch" style="background:${meta.color}"></span>${meta.short}</button>`;
      }).join("");
      modelToggles.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          const m = btn.dataset.model;
          if (state.models.has(m) && state.models.size > 1) state.models.delete(m);
          else state.models.add(m);
          renderAll();
        };
      });

      const modeToggles = document.getElementById("mode-toggles");
      modeToggles.innerHTML = DATA.mode_order.map(md => {
        const meta = modeMeta(md);
        const on = state.modes.has(md);
        return `<button class="toggle-btn ${on ? "" : "off"}" data-mode="${md}"><span class="swatch" style="background:${meta.accent}"></span>${meta.short}</button>`;
      }).join("");
      modeToggles.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => {
          const md = btn.dataset.mode;
          if (state.modes.has(md) && state.modes.size > 1) state.modes.delete(md);
          else state.modes.add(md);
          renderAll();
        };
      });
    }

    function renderHeroAndHypotheses(records, groups) {
      const totRuns = records.length;
      const totTok = records.reduce((s, r) => s + r.tokens_used, 0);
      const totCost = records.reduce((s, r) => s + r.cost_usd, 0);
      const totNoCache = records.reduce((s, r) => s + r.cost_without_cache_usd, 0);
      const totSav = Math.max(0, totNoCache - totCost);

      document.getElementById("hero-stats").innerHTML = `
        <div class="mini-stat"><div class="k">Corridas visibles</div><div class="v">${totRuns}</div></div>
        <div class="mini-stat"><div class="k">Tokens totales</div><div class="v">${(totTok / 1e6).toFixed(2)}M</div></div>
        <div class="mini-stat"><div class="k">Gasto real (USD)</div><div class="v" style="color:var(--ok)">${fmtUsd(totCost, 4)}</div></div>
        <div class="mini-stat"><div class="k">Ahorro Caché</div><div class="v" style="color:var(--cyan)">${fmtUsd(totSav, 4)} (${totNoCache > 0 ? ((totSav / totNoCache) * 100).toFixed(0) : 0}%)</div></div>
      `;

      // Evaluate hypothesis cards on the active suite (or holdout if available for apples-to-apples)
      const findG = (m, md) => groups.find(g => g.model === m && g.mode === md);
      const hOnto = findG("claude-haiku-5-5", "ontologia");
      const hGold = findG("claude-haiku-5-5", "text_to_sql_gold");
      const sOnto = findG("claude-sonnet-5-5", "ontologia");
      const sGold = findG("claude-sonnet-5-5", "text_to_sql_gold");
      const oOnto = findG("claude-opus-5-5", "ontologia");
      const oGold = findG("claude-opus-5-5", "text_to_sql_gold");

      const cards = [];
      // Card 1: Haiku+Onto vs Opus+Onto
      if (hOnto && oOnto) {
        const costRatio = hOnto.costPerQuery > 0 ? (oOnto.costPerQuery / hOnto.costPerQuery) : 0;
        const deltaAcc = hOnto.passPct - oOnto.passPct;
        const ok = deltaAcc >= -10 && costRatio >= 10;
        cards.push(`
          <div class="hyp-card highlight">
            <div class="hyp-title"><span>Hipótesis 1 · Haiku+Onto vs. Opus+Onto</span><span class="badge ${ok ? "ok" : "info"}">${ok ? "VALIDADA" : "MEDIDA"}</span></div>
            <div class="hyp-big" style="color:var(--ok)">${fmtPct(hOnto.passPct)} vs ${fmtPct(oOnto.passPct)} · ${costRatio.toFixed(1)}× más barato</div>
            <div class="hyp-sub">Haiku 5.5 + Ontología (${hOnto.passed}/${hOnto.n}, ${fmtUsd(hOnto.costPerQuery, 4)}/q) vs. Opus 5.5 + Ontología (${oOnto.passed}/${oOnto.n}, ${fmtUsd(oOnto.costPerQuery, 4)}/q). Diferencia en precisión: <strong>${deltaAcc >= 0 ? "+" : ""}${deltaAcc.toFixed(1)} pp</strong>.</div>
          </div>
        `);
      } else {
        cards.push(`
          <div class="hyp-card pending">
            <div class="hyp-title"><span>Hipótesis 1 · Haiku+Onto vs. Opus+Onto</span><span class="badge warn">PENDIENTE OPUS</span></div>
            <div class="hyp-big" style="color:var(--cyan)">${hOnto ? fmtPct(hOnto.passPct) : "—"} (Haiku+Onto)</div>
            <div class="hyp-sub">Línea base Haiku 5.5 + Ontología lista (${hOnto ? `${hOnto.passed}/${hOnto.n}, ${fmtUsd(hOnto.costPerQuery, 4)}/q` : "sin datos"}). Falta correr Opus 5.5 para medir el multiplicador real (~20–40×).</div>
          </div>
        `);
      }

      // Card 2: Haiku+Onto vs Opus sin Ontología (Gold SQL)
      if (hOnto && oGold) {
        const costRatio = hOnto.costPerQuery > 0 ? (oGold.costPerQuery / hOnto.costPerQuery) : 0;
        const deltaAcc = hOnto.passPct - oGold.passPct;
        cards.push(`
          <div class="hyp-card ${deltaAcc >= 0 ? "highlight" : ""}">
            <div class="hyp-title"><span>Hipótesis 2 · Haiku+Onto vs. Opus sin Ontología</span><span class="badge ${deltaAcc >= 0 ? "ok" : "warn"}">${deltaAcc > 0 ? "ONTOLOGÍA GANA" : deltaAcc === 0 ? "EMPATE" : "OPUS GANA"}</span></div>
            <div class="hyp-big" style="color:${deltaAcc >= 0 ? "var(--ok)" : "var(--warn)"}">${deltaAcc >= 0 ? "+" : ""}${deltaAcc.toFixed(1)} pp · ${costRatio.toFixed(1)}× ahorro</div>
            <div class="hyp-sub">Haiku+Ontología (${hOnto.passed}/${hOnto.n}, ${fmtUsd(hOnto.cost, 4)}) vs. Opus Gold SQL (${oGold.passed}/${oGold.n}, ${fmtUsd(oGold.cost, 4)}). La arquitectura semántica y documental supera al tamaño bruto del modelo.</div>
          </div>
        `);
      } else {
        cards.push(`
          <div class="hyp-card pending">
            <div class="hyp-title"><span>Hipótesis 2 · Haiku+Onto vs. Opus sin Ontología</span><span class="badge warn">PENDIENTE OPUS</span></div>
            <div class="hyp-big" style="color:var(--muted)">Esperando Opus 5.5</div>
            <div class="hyp-sub">Comparará si Haiku 5.5 con ontología iguala o supera a Opus 5.5 sin ontología (Gold SQL) a una fracción del costo.</div>
          </div>
        `);
      }

      // Card 3: Haiku+Onto vs Sonnet sin Ontología
      if (hOnto && sGold) {
        const costRatio = hOnto.costPerQuery > 0 ? (sGold.costPerQuery / hOnto.costPerQuery) : 0;
        const deltaAcc = hOnto.passPct - sGold.passPct;
        cards.push(`
          <div class="hyp-card ${deltaAcc >= 0 ? "highlight" : ""}">
            <div class="hyp-title"><span>Comparativa · Haiku+Onto vs. Sonnet sin Onto</span><span class="badge ${deltaAcc >= 0 ? "ok" : "info"}">${deltaAcc >= 0 ? "HAIKU+ONTO SUPERIOR" : "SONNET MAYOR"}</span></div>
            <div class="hyp-big" style="color:var(--cyan)">${fmtPct(hOnto.passPct)} vs ${fmtPct(sGold.passPct)} · ${costRatio.toFixed(1)}× menos costo</div>
            <div class="hyp-sub">Sonnet 5.5 Gold SQL (${sGold.passed}/${sGold.n}, ${fmtUsd(sGold.costPerQuery, 4)}/q) vs. Haiku+Onto (${hOnto.passed}/${hOnto.n}, ${fmtUsd(hOnto.costPerQuery, 4)}/q). Sonnet+Onto: ${sOnto ? fmtPct(sOnto.passPct) : "—"}.</div>
          </div>
        `);
      } else {
        cards.push(`
          <div class="hyp-card pending">
            <div class="hyp-title"><span>Comparativa · Haiku+Onto vs. Sonnet 5.5</span><span class="badge warn">PENDIENTE SONNET</span></div>
            <div class="hyp-big" style="color:var(--muted)">Esperando Sonnet 5.5</div>
            <div class="hyp-sub">Evaluará Sonnet 5.5 con y sin ontología frente a Haiku 5.5 con ontología (~20× diferencia en tarifa).</div>
          </div>
        `);
      }

      // Card 4: Lift de la ontología por modelo (Opus con vs sin, Sonnet con vs sin, Haiku con vs sin)
      const lifts = [];
      if (hOnto && hGold) lifts.push(`Haiku: <strong>${(hOnto.passPct - hGold.passPct) >= 0 ? "+" : ""}${(hOnto.passPct - hGold.passPct).toFixed(1)} pp</strong>`);
      if (sOnto && sGold) lifts.push(`Sonnet: <strong>${(sOnto.passPct - sGold.passPct) >= 0 ? "+" : ""}${(sOnto.passPct - sGold.passPct).toFixed(1)} pp</strong>`);
      if (oOnto && oGold) lifts.push(`Opus: <strong>${(oOnto.passPct - oGold.passPct) >= 0 ? "+" : ""}${(oOnto.passPct - oGold.passPct).toFixed(1)} pp</strong>`);
      const opusDelta = (oOnto && oGold) ? (oOnto.passPct - oGold.passPct) : null;
      cards.push(`
        <div class="hyp-card">
          <div class="hyp-title"><span>Hipótesis 3 · Lift de Ontología por Modelo</span><span class="badge info">CON vs SIN (GOLD)</span></div>
          <div class="hyp-big" style="color:var(--accent)">${opusDelta !== null ? `Opus ${opusDelta >= 0 ? "+" : ""}${opusDelta.toFixed(1)} pp` : (hOnto && hGold ? `Haiku +${(hOnto.passPct - hGold.passPct).toFixed(1)} pp` : "—")}</div>
          <div class="hyp-sub">${lifts.join(" · ") || "Activa Ontología y Gold SQL para ver el lift."}<br/>Mide cuánto mejora cada modelo al recibir el grafo SCD2 + evidencia PROV-O.</div>
        </div>
      `);

      document.getElementById("hypothesis-cards").innerHTML = cards.join("");
    }

    function renderPareto(groups) {
      const container = document.getElementById("chart-pareto");
      const legend = document.getElementById("pareto-legend");
      legend.innerHTML = `
        <span class="badge ok">▭ Zona óptima</span>
        ${DATA.models_present.map(m => `<span class="leg-item"><span class="swatch" style="background:${mMeta(m).color}"></span>${mMeta(m).short}</span>`).join("")}
        <span style="opacity:.4">|</span>
        <span class="leg-item">● Ontología</span>
        <span class="leg-item">◆ Gold SQL</span>
        <span class="leg-item">▲ Silver SQL</span>
      `;
      if (!groups.length) { container.innerHTML = "<p class='desc'>Sin datos para los filtros activos.</p>"; return; }

      const W = 1220, H = 400, pad = { t: 48, r: 54, b: 54, l: 74 };
      const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;

      const costs = groups.map(g => Math.max(0.0005, g.costPerQuery));
      const minLog = Math.floor(Math.log10(Math.min(...costs) * 0.6));
      const maxLog = Math.ceil(Math.log10(Math.max(...costs) * 1.8));
      const logMin = Math.min(minLog, -3);
      const logMax = Math.max(maxLog, -0.5);

      const xScale = (c) => pad.l + ((Math.log10(Math.max(1e-4, c)) - logMin) / (logMax - logMin)) * plotW;
      const yScale = (pct) => pad.t + plotH - (Math.max(0, Math.min(105, pct)) / 105) * plotH;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      // Optimal zone highlight (upper-left)
      svg += `<defs>
        <linearGradient id="optZone" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#22c55e" stop-opacity="0.14"/>
          <stop offset="100%" stop-color="#22c55e" stop-opacity="0.0"/>
        </linearGradient>
        <marker id="arrowHead" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8"/>
        </marker>
      </defs>`;
      svg += `<rect x="${pad.l}" y="${pad.t}" width="${plotW * 0.42}" height="${plotH * 0.36}" rx="10" fill="url(#optZone)" stroke="rgba(34,197,94,0.28)" stroke-dasharray="4 4"/>`;

      // Y gridlines
      for (const yv of [0, 20, 40, 60, 80, 100]) {
        const y = yScale(yv);
        svg += `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" class="grid-line"/>`;
        svg += `<text x="${pad.l - 10}" y="${y + 4}" text-anchor="end" class="axis-label">${yv}%</text>`;
      }

      // X log gridlines
      for (let e = Math.floor(logMin); e <= Math.ceil(logMax); e++) {
        for (const mult of [1, 2, 5]) {
          const val = mult * Math.pow(10, e);
          const lv = Math.log10(val);
          if (lv < logMin - 0.01 || lv > logMax + 0.01) continue;
          const x = xScale(val);
          svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line" opacity="${mult === 1 ? 0.9 : 0.4}"/>`;
          if (mult === 1 || mult === 2 || mult === 5) {
            const lbl = val >= 0.1 ? "$" + val.toFixed(2) : val >= 0.01 ? "$" + val.toFixed(2) : "$" + val.toFixed(3);
            svg += `<text x="${x}" y="${H - pad.b + 20}" text-anchor="middle" class="axis-label">${lbl}</text>`;
          }
        }
      }

      // Axis titles
      svg += `<text x="${pad.l + plotW / 2}" y="${H - 10}" text-anchor="middle" class="axis-label" style="font-size:12px">Costo promedio por consulta (USD · escala logarítmica)</text>`;
      svg += `<text x="18" y="${pad.t + plotH / 2}" text-anchor="middle" class="axis-label" style="font-size:12px" transform="rotate(-90 18 ${pad.t + plotH / 2})">Precisión estricta (% PASS)</text>`;

      // Pareto frontier (non-dominated points sorted by cost asc)
      const sorted = [...groups].sort((a, b) => a.costPerQuery - b.costPerQuery);
      const pareto = [];
      let bestAcc = -1;
      for (const g of sorted) {
        if (g.passPct > bestAcc) {
          pareto.push(g);
          bestAcc = g.passPct;
        }
      }
      if (pareto.length >= 2) {
        const pts = pareto.map(g => `${xScale(g.costPerQuery).toFixed(1)},${yScale(g.passPct).toFixed(1)}`).join(" ");
        svg += `<polyline points="${pts}" fill="none" stroke="#22c55e" stroke-width="2" stroke-dasharray="6 4" opacity="0.75"/>`;
      }

      // Connect Gold SQL -> Ontologia within each model with subtle directional arrow
      for (const m of DATA.models_present) {
        const gGold = groups.find(g => g.model === m && g.mode === "text_to_sql_gold");
        const gOnto = groups.find(g => g.model === m && g.mode === "ontologia");
        if (gGold && gOnto) {
          const x1 = xScale(gGold.costPerQuery), y1 = yScale(gGold.passPct);
          const x2 = xScale(gOnto.costPerQuery), y2 = yScale(gOnto.passPct);
          if (Math.hypot(x2 - x1, y2 - y1) > 16) {
            svg += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${mMeta(m).color}" stroke-width="1.8" stroke-dasharray="4 3" opacity="0.7" marker-end="url(#arrowHead)"/>`;
          }
        }
      }

      // Plot points (with deterministic label offset so overlapping 100% points stay readable)
      const placed = [];
      groups.forEach((g, idx) => {
        const cx = xScale(Math.max(0.0005, g.costPerQuery));
        const cy = yScale(g.passPct);
        const col = mMeta(g.model).color;
        let shape = "";
        if (g.mode === "ontologia") {
          shape = `<circle cx="${cx}" cy="${cy}" r="11" fill="${col}" stroke="#fff" stroke-width="2.2"/>`;
        } else if (g.mode === "text_to_sql_gold") {
          shape = `<polygon points="${cx},${cy - 11} ${cx + 11},${cy} ${cx},${cy + 11} ${cx - 11},${cy}" fill="${col}" fill-opacity="0.82" stroke="#e2e8f0" stroke-width="1.8"/>`;
        } else {
          shape = `<polygon points="${cx},${cy - 11} ${cx + 11},${cy + 9} ${cx - 11},${cy + 9}" fill="${col}" fill-opacity="0.65" stroke="#cbd5e1" stroke-width="1.6"/>`;
        }
        // Smart label placement strictly outside the 11px marker radius (above: -29/-16, below: +24/+37)
        let dy = g.mode === "ontologia" ? -29 : 25;
        let dx = 0, anchor = "middle";
        if (cx > W - pad.r - 95) { anchor = "end"; dx = -12; }
        else if (cx < pad.l + 95) { anchor = "start"; dx = 12; }
        for (const p of placed) {
          if (Math.abs(p.x - (cx + dx)) < 145 && Math.abs(p.y - (cy + dy)) < 32) {
            dy = dy < 0 ? 25 : -29;
          }
        }
        placed.push({ x: cx + dx, y: cy + dy });

        svg += `<g class="hoverable" data-gidx="${idx}">
          ${shape}
          <text x="${cx + dx}" y="${cy + dy}" text-anchor="${anchor}" class="val-label">${g.label}</text>
          <text x="${cx + dx}" y="${cy + dy + 13}" text-anchor="${anchor}" class="sub-label">${g.passed}/${g.n} (${fmtPct(g.passPct)}) · ${fmtUsd(g.costPerQuery, 4)}/q</text>
        </g>`;
      });

      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderAccuracy(groups) {
      const container = document.getElementById("chart-accuracy");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 92, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;
      const xS = (v) => pad.l + (v / 100) * plotW;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const tick of [0, 25, 50, 75, 100]) {
        const x = xS(tick);
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">${tick}%</text>`;
      }
      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const bw = Math.max(2, (g.passPct / 100) * plotW);
        const col = mMeta(g.model).color;
        const op = g.mode === "ontologia" ? 0.96 : g.mode === "text_to_sql_gold" ? 0.68 : 0.42;
        const cxCheck = xS(g.checksPct);
        const cyMid = y + bh / 2;
        svg += `<g class="hoverable" data-gidx="${i}">
          <text x="${pad.l - 10}" y="${cyMid + 4}" text-anchor="end" class="axis-label" fill="#e2e8f0">${g.label}</text>
          <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="6" fill="rgba(255,255,255,0.04)"/>
          <rect x="${pad.l}" y="${y}" width="${bw}" height="${bh}" rx="6" fill="${col}" fill-opacity="${op}" stroke="${g.mode === "ontologia" ? "#fff" : "none"}" stroke-opacity="0.45"/>
          <polygon points="${cxCheck},${cyMid - 5} ${cxCheck + 5},${cyMid} ${cxCheck},${cyMid + 5} ${cxCheck - 5},${cyMid}" fill="#fff" stroke="#060a14" stroke-width="1"/>
          <text x="${pad.l + plotW + 8}" y="${cyMid + 4}" class="val-label">${fmtPct(g.passPct)} <tspan class="sub-label">(${g.passed}/${g.n})</tspan></text>
        </g>`;
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderCost(groups) {
      const container = document.getElementById("chart-cost");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 122, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;

      const baseline = groups.find(g => g.model === "claude-haiku-5-5" && g.mode === "ontologia") || groups[0];
      const maxCost = Math.max(...groups.map(g => g.cost), 0.01);
      const minLog = Math.log10(Math.min(...groups.map(g => Math.max(0.001, g.cost))) * 0.5);
      const maxLog = Math.log10(maxCost * 1.3);

      const xS = (v) => {
        if (state.costScale === "log") {
          const lv = Math.log10(Math.max(0.001, v));
          return pad.l + Math.max(0.02, (lv - minLog) / (maxLog - minLog)) * plotW;
        }
        return pad.l + (v / (maxCost * 1.08)) * plotW;
      };

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      const ticks = state.costScale === "log"
        ? [0.01, 0.05, 0.1, 0.5, 1, 2, 5].filter(v => Math.log10(v) >= minLog && Math.log10(v) <= maxLog)
        : [0, 0.25, 0.5, 0.75, 1].map(f => f * maxCost * 1.08);
      for (const tk of ticks) {
        const x = xS(tk);
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">$${tk >= 1 ? tk.toFixed(2) : tk.toFixed(3)}</text>`;
      }

      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const bw = Math.max(3, xS(g.cost) - pad.l);
        const col = mMeta(g.model).color;
        const op = g.mode === "ontologia" ? 0.96 : g.mode === "text_to_sql_gold" ? 0.68 : 0.42;
        const mult = baseline && baseline.costPerQuery > 0 ? (g.costPerQuery / baseline.costPerQuery) : 1;
        const multTxt = `${mult.toFixed(1)}×`;
        svg += `<g class="hoverable" data-gidx="${i}">
          <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label" fill="#e2e8f0">${g.label}</text>
          <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="6" fill="rgba(255,255,255,0.04)"/>
          <rect x="${pad.l}" y="${y}" width="${bw}" height="${bh}" rx="6" fill="${col}" fill-opacity="${op}"/>
          <text x="${pad.l + plotW + 8}" y="${y + bh / 2 + 4}" class="val-label">${fmtUsd(g.cost, 4)} <tspan fill="${mult > 10 ? "#fda4af" : "#86efac"}" font-size="10.5">${multTxt}</tspan></text>
        </g>`;
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderCostPerPass(groups) {
      const container = document.getElementById("chart-cost-per-pass");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 108, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;
      const valid = groups.filter(g => g.costPerPass !== null);
      const maxV = Math.max(...valid.map(g => g.costPerPass), 0.005);

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const f of [0, 0.25, 0.5, 0.75, 1]) {
        const v = f * maxV * 1.1;
        const x = pad.l + f * plotW;
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">$${v >= 0.1 ? v.toFixed(2) : v.toFixed(4)}</text>`;
      }
      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const col = mMeta(g.model).color;
        if (g.costPerPass === null) {
          svg += `<g class="hoverable" data-gidx="${i}">
            <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label">${g.label}</text>
            <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="6" fill="rgba(244,63,94,0.12)" stroke="rgba(244,63,94,0.45)" stroke-dasharray="4 3"/>
            <text x="${pad.l + 10}" y="${y + bh / 2 + 4}" fill="#fda4af" font-size="11" font-weight="800">∞ (0 PASS · ${fmtUsd(g.cost, 4)} desperdiciados)</text>
          </g>`;
        } else {
          const bw = Math.max(3, (g.costPerPass / (maxV * 1.1)) * plotW);
          svg += `<g class="hoverable" data-gidx="${i}">
            <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label">${g.label}</text>
            <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="6" fill="rgba(255,255,255,0.04)"/>
            <rect x="${pad.l}" y="${y}" width="${bw}" height="${bh}" rx="6" fill="${col}" fill-opacity="${g.mode === "ontologia" ? 0.96 : 0.65}"/>
            <text x="${pad.l + plotW + 8}" y="${y + bh / 2 + 4}" class="val-label">${fmtUsd(g.costPerPass, 4)}/PASS</text>
          </g>`;
        }
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderCacheSavings(groups) {
      const container = document.getElementById("chart-cache-savings");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 112, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;
      const maxV = Math.max(...groups.map(g => g.costNoCache), 0.01) * 1.08;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const f of [0, 0.25, 0.5, 0.75, 1]) {
        const v = f * maxV;
        const x = pad.l + f * plotW;
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">$${v >= 1 ? v.toFixed(2) : v.toFixed(3)}</text>`;
      }
      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const bwNo = Math.max(3, (g.costNoCache / maxV) * plotW);
        const bwReal = Math.max(2, (g.cost / maxV) * plotW);
        svg += `<g class="hoverable" data-gidx="${i}">
          <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label">${g.label}</text>
          <rect x="${pad.l}" y="${y}" width="${bwNo}" height="${bh}" rx="6" fill="rgba(148,163,184,0.14)" stroke="#64748b" stroke-dasharray="3 2"/>
          <rect x="${pad.l}" y="${y + 3}" width="${bwReal}" height="${bh - 6}" rx="4" fill="#22c55e" fill-opacity="0.88"/>
          <text x="${pad.l + plotW + 8}" y="${y + bh / 2 + 4}" class="val-label" fill="#86efac">-${fmtPct(g.cacheSavingsPct)} <tspan class="sub-label">(-${fmtUsd(g.cacheSavings, 3)})</tspan></text>
        </g>`;
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderTokens(groups) {
      const container = document.getElementById("chart-tokens");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 120, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;
      const maxTok = Math.max(...groups.map(g => g.totTok), 1000) * 1.08;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const f of [0, 0.25, 0.5, 0.75, 1]) {
        const v = f * maxTok;
        const x = pad.l + f * plotW;
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">${(v / 1000).toFixed(0)}k</text>`;
      }
      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const segs = [
          { v: g.nonCachedIn, c: "#38bdf8" },
          { v: g.cwTok, c: "#f59e0b" },
          { v: g.crTok, c: "#22c55e" },
          { v: g.outTok, c: "#f43f5e" },
        ];
        let curX = pad.l;
        let rects = "";
        for (const s of segs) {
          const w = (s.v / maxTok) * plotW;
          if (w > 0.3) {
            rects += `<rect x="${curX}" y="${y}" width="${w}" height="${bh}" fill="${s.c}" fill-opacity="0.9"/>`;
            curX += w;
          }
        }
        svg += `<g class="hoverable" data-gidx="${i}">
          <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label">${g.label}</text>
          <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="5" fill="rgba(255,255,255,0.04)"/>
          ${rects}
          <text x="${pad.l + plotW + 8}" y="${y + bh / 2 + 4}" class="val-label">${(g.totTok / 1000).toFixed(0)}k <tspan class="sub-label">(${fmtPct(g.cacheHitPct)} hit)</tspan></text>
        </g>`;
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderLatency(groups) {
      const container = document.getElementById("chart-latency");
      if (!groups.length) { container.innerHTML = ""; return; }
      const W = 620, H = Math.max(250, 56 + groups.length * 46), pad = { t: 18, r: 120, b: 36, l: 162 };
      const plotW = W - pad.l - pad.r, rowH = (H - pad.t - pad.b) / groups.length;
      const maxLat = Math.max(...groups.map(g => g.avgLatencyS), 5) * 1.15;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const f of [0, 0.25, 0.5, 0.75, 1]) {
        const v = f * maxLat;
        const x = pad.l + f * plotW;
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" class="grid-line"/>`;
        svg += `<text x="${x}" y="${H - 12}" text-anchor="middle" class="axis-label">${v.toFixed(0)}s</text>`;
      }
      groups.forEach((g, i) => {
        const y = pad.t + i * rowH + rowH * 0.16;
        const bh = Math.min(26, rowH * 0.62);
        const bw = Math.max(3, (g.avgLatencyS / maxLat) * plotW);
        const col = mMeta(g.model).color;
        svg += `<g class="hoverable" data-gidx="${i}">
          <text x="${pad.l - 10}" y="${y + bh / 2 + 4}" text-anchor="end" class="axis-label">${g.label}</text>
          <rect x="${pad.l}" y="${y}" width="${plotW}" height="${bh}" rx="6" fill="rgba(255,255,255,0.04)"/>
          <rect x="${pad.l}" y="${y}" width="${bw}" height="${bh}" rx="6" fill="${col}" fill-opacity="0.78"/>
          <text x="${pad.l + plotW + 8}" y="${y + bh / 2 + 4}" class="val-label">${g.avgLatencyS.toFixed(1)}s <tspan class="sub-label">· ${g.avgTools.toFixed(1)} tools</tspan></text>
        </g>`;
      });
      svg += `</svg>`;
      container.innerHTML = svg;
      bindGroupTooltips(container, groups);
    }

    function renderHeatmap(records, groups) {
      const container = document.getElementById("chart-heatmap");
      if (!records.length || !groups.length) { container.innerHTML = "<p class='desc'>Sin corridas para los filtros activos.</p>"; return; }

      const cases = [];
      const seen = new Set();
      for (const r of records) {
        if (!seen.has(r.case_key)) {
          seen.add(r.case_key);
          cases.push({ key: r.case_key, label: r.case_label, suite: r.suite, role: r.role });
        }
      }
      cases.sort((a, b) => a.key.localeCompare(b.key));

      const lookup = new Map();
      for (const r of records) lookup.set(`${r.case_key}|${r.model}|${r.mode}`, r);

      const maxCost = Math.max(...records.map(r => r.cost_usd), 0.001);
      const maxTok = Math.max(...records.map(r => r.tokens_used), 1);
      const maxLat = Math.max(...records.map(r => r.latency_ms), 1);

      let html = `<table class="hm"><thead><tr><th class="left">Pregunta (Caso · Rol)</th>`;
      for (const g of groups) {
        html += `<th><span class="swatch" style="background:${mMeta(g.model).color};margin-right:4px"></span>${mMeta(g.model).short}<br/><span style="color:${modeMeta(g.mode).accent};font-weight:700">${modeMeta(g.mode).short}</span></th>`;
      }
      html += `</tr></thead><tbody>`;

      cases.forEach(c => {
        html += `<tr><td class="case-col">${c.label} <span style="color:var(--muted)">(${c.role})</span></td>`;
        groups.forEach(g => {
          const r = lookup.get(`${c.key}|${g.model}|${g.mode}`);
          if (!r) {
            html += `<td class="empty">—</td>`;
            return;
          }
          let bg = "", fg = "#fff", mainTxt = "", subTxt = "";
          if (state.heatmapMetric === "result") {
            if (r.passed) {
              bg = "rgba(34,197,94,0.22)"; fg = "#86efac";
              mainTxt = `PASS ${r.checks_passed}/${r.checks_total}`;
            } else if (!r.cut_leak_free) {
              bg = "rgba(245,158,11,0.24)"; fg = "#fcd34d";
              mainTxt = `LEAK ${r.checks_passed}/${r.checks_total}`;
            } else {
              bg = "rgba(244,63,94,0.22)"; fg = "#fda4af";
              mainTxt = `FAIL ${r.checks_passed}/${r.checks_total}`;
            }
            subTxt = `${fmtUsd(r.cost_usd, 4)} · ${(r.latency_ms / 1000).toFixed(1)}s`;
          } else if (state.heatmapMetric === "cost") {
            const ratio = Math.min(1, Math.log10(1 + (r.cost_usd / maxCost) * 9));
            bg = `rgba(244,63,94,${(0.10 + ratio * 0.62).toFixed(2)})`;
            mainTxt = fmtUsd(r.cost_usd, 4);
            subTxt = r.passed ? "PASS" : "FAIL";
          } else if (state.heatmapMetric === "tokens") {
            const ratio = Math.min(1, r.tokens_used / maxTok);
            bg = `rgba(56,189,248,${(0.10 + ratio * 0.60).toFixed(2)})`;
            mainTxt = `${(r.tokens_used / 1000).toFixed(1)}k`;
            subTxt = r.passed ? "PASS" : "FAIL";
          } else {
            const ratio = Math.min(1, r.latency_ms / maxLat);
            bg = `rgba(168,85,247,${(0.10 + ratio * 0.60).toFixed(2)})`;
            mainTxt = `${(r.latency_ms / 1000).toFixed(1)}s`;
            subTxt = `${r.tool_calls_count} tools`;
          }
          const rKey = encodeURIComponent(`${c.key}|${g.model}|${g.mode}`);
          html += `<td class="cell" style="background:${bg};color:${fg}" data-rkey="${rKey}">${mainTxt}<span class="sub">${subTxt}</span></td>`;
        });
        html += `</tr>`;
      });
      html += `</tbody></table>`;
      container.innerHTML = html;

      const escHtml = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      container.querySelectorAll("td.cell").forEach(td => {
        const r = lookup.get(decodeURIComponent(td.dataset.rkey));
        if (!r) return;
        const judgeLine = (r.judge_passed !== null && r.judge_passed !== undefined)
          ? `<div class="tt-row"><span>Juez (${escHtml(r.judge_model || "sonnet-5-5")} · ligero)</span><strong style="color:${r.judge_passed ? "#86efac" : "#fda4af"}">${r.judge_passed ? "PASS" : "FAIL"}${r.judge_factual_accuracy != null ? ` · acc ${(r.judge_factual_accuracy * 100).toFixed(0)}%` : ""}</strong></div>`
          : "";
        const rationaleLine = r.judge_rationale
          ? `<div style="margin-top:6px;padding-top:6px;border-top:1px solid rgba(143,165,203,0.2);font-size:0.75rem;color:#cbd5e1;line-height:1.35"><em>${escHtml(r.judge_rationale)}</em></div>`
          : "";
        td.onmouseenter = (e) => showTip(e, `
          <div class="tt-title">${r.case_label} · ${mMeta(r.model).short} (${modeMeta(r.mode).short})</div>
          <div class="tt-row"><span>Resultado híbrido</span><strong>${r.passed ? "PASS" : "FAIL"} (código ${r.code_passed ? "PASS" : "FAIL"} ${r.checks_passed}/${r.checks_total})</strong></div>
          ${judgeLine}
          <div class="tt-row"><span>Aislamiento corte</span><strong>${r.cut_leak_free ? "Sin fuga (OK)" : "FUGA TEMPORAL"}</strong></div>
          <div class="tt-row"><span>Costo real / sin caché</span><strong>${fmtUsd(r.cost_usd, 5)} / ${fmtUsd(r.cost_without_cache_usd, 5)}</strong></div>
          <div class="tt-row"><span>Tokens (in / cr / cw / out)</span><strong>${fmtInt(r.non_cached_input_tokens)} / ${fmtInt(r.cache_read_tokens)} / ${fmtInt(r.cache_write_tokens)} / ${fmtInt(r.output_tokens)}</strong></div>
          <div class="tt-row"><span>Latencia · Tools · Citas</span><strong>${(r.latency_ms / 1000).toFixed(2)}s · ${r.tool_calls_count} · ${r.citations_verified}</strong></div>
          ${r.failed_checks.length ? `<div class="tt-row"><span>Checks código fallidos</span><strong style="color:#fda4af">${r.failed_checks.join(", ")}</strong></div>` : ""}
          ${rationaleLine}
        `);
        td.onmousemove = moveTip;
        td.onmouseleave = hideTip;
      });
    }

    function bindGroupTooltips(container, groups) {
      container.querySelectorAll("[data-gidx]").forEach(el => {
        const g = groups[Number(el.dataset.gidx)];
        if (!g) return;
        el.onmouseenter = (e) => showTip(e, `
          <div class="tt-title">${mMeta(g.model).label} · ${modeMeta(g.mode).label}</div>
          <div class="tt-row"><span>PASS estrictos</span><strong>${g.passed}/${g.n} (${fmtPct(g.passPct)})</strong></div>
          <div class="tt-row"><span>Checks individuales</span><strong>${g.checksPassed}/${g.checksTotal} (${fmtPct(g.checksPct)})</strong></div>
          <div class="tt-row"><span>Sin fuga temporal</span><strong>${g.leakFree}/${g.n} (${fmtPct(g.leakFreePct)})</strong></div>
          <div class="tt-row"><span>Costo total / por consulta</span><strong>${fmtUsd(g.cost, 4)} / ${fmtUsd(g.costPerQuery, 4)}</strong></div>
          <div class="tt-row"><span>Costo por PASS</span><strong>${g.costPerPass !== null ? fmtUsd(g.costPerPass, 4) : "∞ (0 PASS)"}</strong></div>
          <div class="tt-row"><span>Ahorro Prompt Cache</span><strong>-${fmtUsd(g.cacheSavings, 4)} (-${fmtPct(g.cacheSavingsPct)})</strong></div>
          <div class="tt-row"><span>Tokens totales (Cache Hit)</span><strong>${fmtInt(g.totTok)} (${fmtPct(g.cacheHitPct)})</strong></div>
          <div class="tt-row"><span>Latencia media · Tools</span><strong>${g.avgLatencyS.toFixed(2)}s · ${g.avgTools.toFixed(1)}/q</strong></div>
        `);
        el.onmousemove = moveTip;
        el.onmouseleave = hideTip;
      });
    }

    function renderFooter() {
      const pricesHtml = Object.entries(DATA.model_meta).map(([id, m]) => `
        <div class="price-row">
          <span><span class="swatch" style="background:${m.color};margin-right:6px"></span><strong>${m.short}</strong> (<code>${id}</code>)</span>
          <span>In $${m.pricing.input.toFixed(2)} · Out $${m.pricing.output.toFixed(2)} · CW $${m.pricing.cache_write.toFixed(3)} · CR $${m.pricing.cache_read.toFixed(2)} /1M</span>
        </div>
      `).join("");

      const sessHtml = DATA.sessions.map(s => `
        <div class="price-row">
          <span><code>${s.session_id}</code> (${s.suite})</span>
          <span>${s.runs_count} runs · ${fmtUsd(s.total_cost_usd, 4)}</span>
        </div>
      `).join("");

      document.getElementById("footer-audit").innerHTML = `
        <div>
          <h3>Tarifas Oficiales Anthropic 5.5 (Sincronizadas en Langfuse v4 + pricing.py)</h3>
          ${pricesHtml}
        </div>
        <div>
          <h3>Sesiones Registradas en Langfuse v4 (<a href="http://127.0.0.1:3000" target="_blank">Abrir Langfuse UI</a>)</h3>
          ${sessHtml || "Sin sesiones"}
          <div style="margin-top:8px;font-size:0.73rem;">Generado automáticamente el <code>${DATA.generated_at_utc}</code> por <code>build_experiment_dashboard.py</code>.</div>
        </div>
      `;
    }

    function renderLayerLines(groups) {
      const container = document.getElementById("chart-layer-lines");
      const legend = document.getElementById("layer-legend");
      legend.innerHTML = DATA.models_present.map(m =>
        `<span class="leg-item"><span class="swatch" style="background:${mMeta(m).color}"></span>${mMeta(m).short}</span>`
      ).join("");

      const layers = [
        { id: "text_to_sql_silver", title: "Sin capa semántica", sub: "(Silver SQL crudo)" },
        { id: "text_to_sql_gold", title: "Capa semántica", sub: "(Gold SQL · sin grafo ni docs)" },
        { id: "ontologia", title: "Ontología v3", sub: "(Grafo SCD2 + 6 primitivas + PROV-O)" },
      ];

      // 100% dynamic data-driven toggle:
      // - "strict" (default): Hybrid score (Hard deterministic guards + lightweight Sonnet 5.5 LLM-as-a-Judge)
      // - "audited": Pure deterministic code-only score (for side-by-side comparison with the LLM judge)
      const W = 1220, H = 360, pad = { t: 42, r: 215, b: 78, l: 118 };
      const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;
      const xPos = (idx) => pad.l + 40 + (idx / 2) * (plotW - 40);
      const yPos = (pct) => pad.t + plotH - (Math.max(0, Math.min(105, pct)) / 105) * plotH;

      let svg = `<svg class="viz" viewBox="0 0 ${W} ${H}">`;
      for (const yv of [0, 20, 40, 60, 80, 100]) {
        const y = yPos(yv);
        svg += `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" class="grid-line"/>`;
        svg += `<text x="${pad.l - 12}" y="${y + 4}" text-anchor="end" class="axis-label">${yv}%</text>`;
      }
      layers.forEach((ly, i) => {
        const x = xPos(i);
        svg += `<line x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}" stroke="rgba(143,165,203,0.18)" stroke-dasharray="4 4"/>`;
        svg += `<text x="${x}" y="${H - pad.b + 24}" text-anchor="middle" class="val-label" style="font-size:12px">${ly.title}</text>`;
        svg += `<text x="${x}" y="${H - pad.b + 40}" text-anchor="middle" class="sub-label">${ly.sub}</text>`;
      });

      const useCodeOnly = state.layerScoreMode === "audited";
      const yOffsetsByPoint = new Map();

      DATA.models_present.forEach((model, mIdx) => {
        if (!state.models.has(model)) return;
        const col = mMeta(model).color;
        const pts = [];
        layers.forEach((ly, lIdx) => {
          const g = groups.find(x => x.model === model && x.mode === ly.id);
          if (!g) return;
          const pct = useCodeOnly ? g.codePassPct : g.passPct;
          const passed = useCodeOnly ? g.codePassed : g.passed;
          const n = g.n;
          const note = useCodeOnly
            ? `Solo código: ${g.codePassed}/${g.n} · Híbrido (Juez): ${g.passed}/${g.n} · ${fmtUsd(g.cost, 4)}`
            : `Híbrido (Juez Sonnet 5.5): ${g.passed}/${g.n} · Código: ${g.codePassed}/${g.n} · ${fmtUsd(g.cost, 4)}`;
          pts.push({ lIdx, x: xPos(lIdx), y: yPos(pct), pct, passed, n, g, note });
        });
        if (pts.length >= 2) {
          const dStr = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
          svg += `<path d="${dStr}" fill="none" stroke="${col}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" opacity="0.92"/>`;
        }
        pts.forEach(p => {
          // Stagger overlapping points vertically for readability when models tie (e.g. 100% or 57.1%)
          const bucket = `${p.lIdx}|${Math.round(p.pct)}`;
          const count = yOffsetsByPoint.get(bucket) || 0;
          yOffsetsByPoint.set(bucket, count + 1);
          const lblDx = p.lIdx === 2 ? 16 : (p.lIdx === 0 ? 16 : (count % 2 === 0 ? -16 : 16));
          const anchor = p.lIdx === 2 ? "start" : (p.lIdx === 0 ? "start" : (count % 2 === 0 ? "end" : "start"));
          const lblDy = (count === 0 ? -10 : count === 1 ? 8 : 26);
          const circleOffsetX = (count === 0 ? 0 : count === 1 ? -5 : 5);
          svg += `<g class="hoverable" data-layer-tip="${encodeURIComponent(JSON.stringify({ model, mode: p.g.mode, pct: p.pct, passed: p.passed, n: p.n, cost: p.g.cost, note: p.note }))}">
            <circle cx="${p.x + circleOffsetX}" cy="${p.y}" r="8.5" fill="${col}" stroke="#fff" stroke-width="2"/>
            <text x="${p.x + lblDx}" y="${p.y + lblDy}" text-anchor="${anchor}" fill="${col}" font-size="11.5" font-weight="800">${mMeta(model).short}: ${fmtPct(p.pct)} (${p.passed}/${p.n})</text>
          </g>`;
        });
      });

      if (state.models.has("claude-sonnet-5-5") || state.models.has("claude-opus-5-5")) {
        svg += `<text x="${xPos(0)}" y="${H - pad.b + 58}" text-anchor="middle" fill="#64748b" font-size="10.5" font-style="italic">*Sonnet/Opus Silver no corridos (presupuesto)</text>`;
      }
      svg += `</svg>`;
      container.innerHTML = svg;
      container.querySelectorAll("[data-layer-tip]").forEach(el => {
        const info = JSON.parse(decodeURIComponent(el.dataset.layerTip));
        el.onmouseenter = (e) => showTip(e, `
          <div class="tt-title">${mMeta(info.model).label} · ${modeMeta(info.mode).short}</div>
          <div class="tt-row"><span>Precisión mostrada</span><strong>${fmtPct(info.pct)} (${info.passed}/${info.n})</strong></div>
          <div class="tt-row"><span>Costo total</span><strong>${fmtUsd(info.cost, 4)}</strong></div>
          <div class="tt-row"><span>Auditoría</span><strong>${info.note}</strong></div>
        `);
        el.onmousemove = moveTip;
        el.onmouseleave = hideTip;
      });
    }

    function renderForensicAudit() {
      const el = document.getElementById("forensic-audit");
      const items = [
        {
          title: "Ontología v3 · Escala limpia: Haiku 85.7% → Sonnet 100% = Opus 100%",
          badge: `<span class="badge ok">CURVA MONOTÓNICA</span>`,
          body: `Con un solo prompt simétrico y evaluación híbrida (guardrails + <strong>Juez Sonnet 5.5 ligero</strong>): <strong>Opus 5.5 ($0.7407)</strong> y <strong>Sonnet 5.5 ($0.3767 · 2× más barato)</strong> logran <strong>7/7 (100%, 0 fugas)</strong>, mientras <strong>Haiku 5.5 ($0.0180 · 41× más barato que Opus)</strong> logra <strong>6/7 (85.7%, 0 fugas)</strong> — superando a Opus Gold SQL (<code>57.1%</code>) por +28.6 pts a <strong>54× menos costo</strong>.`,
          pills: `<span class="badge ok">Haiku Onto: 6/7 ($0.0180)</span><span class="badge ok">Sonnet Onto: 7/7 ($0.3767)</span><span class="badge ok">Opus Onto: 7/7 ($0.7407)</span>`,
        },
        {
          title: "Qué aportó el Juez Sonnet 5.5 ligero (3 correcciones reales sobre regex)",
          badge: `<span class="badge violet">LLM-AS-A-JUDGE</span>`,
          body: `(1) <strong>Rescató a Opus Ontología en HOLD-06</strong> de un falso negativo regex (<code>code=False → judge=True → 7/7</code>). (2) <strong>Detectó un matiz real en Haiku Ontología HOLD-02</strong> (<code>code=True → judge=False</code>: Haiku dijo <em>"no observable"</em> en vez de conectar <code>V-001</code> con Black Friday). (3) <strong>Detectó fuga temporal sutil en Sonnet Gold SQL HOLD-03</strong> (escribió <em>"Existe una revisión posterior..."</em> sin mencionar <code>2026-12-03</code>).`,
          pills: `<span class="badge ok">Rescató Opus HOLD-06</span><span class="badge warn">Detectó matiz Haiku HOLD-02</span><span class="badge warn">Detectó fuga sutil Sonnet HOLD-03</span>`,
        },
        {
          title: "HOLD-02, HOLD-04 y HOLD-05 en Gold SQL · Techo estructural 4/7 (57.1%)",
          badge: `<span class="badge bad">FALLO ESTRUCTURAL 3/3</span>`,
          body: `Sin <code>operations_documents</code> en el sandbox SQL, <strong>Haiku, Sonnet y Opus fallaron exactamente las mismas 3 preguntas documentales</strong> en Gold SQL: <code>HOLD-02</code> (<code>promotion_policy.md</code> piso 24%), <code>HOLD-04</code> (correo MOQ 150 / +4%) y <code>HOLD-05</code> (3 PDFs de <code>PO-00663</code>). Por eso el techo sin documentos es <strong>4/7 (57.1%)</strong>, alcanzado por <strong>Opus (4/7)</strong> y <strong>Haiku (4/7)</strong>.`,
          pills: `<span class="badge bad">Gold SQL: 0/3 en docs</span><span class="badge ok">Opus/Sonnet Onto: 3/3 en docs</span>`,
        },
        {
          title: "HOLD-03 (Auditoría al corte 14:00) · Prompt simétrico vs. aislamiento físico",
          badge: `<span class="badge warn">AISLAMIENTO BITEMPORAL</span>`,
          body: `Con el prompt simétrico (misma regla genérica de <code>cut_t</code> para los 3 modos, cero horas hardcodeadas), <strong>Opus Gold SQL</strong> y <strong>Haiku Gold SQL</strong> sí respetaron el corte (<code>4/7</code>), pero <strong>Sonnet Gold SQL</strong> aún filtró la existencia de una revisión posterior al corte (detectado por el Juez). En <strong>Ontología v3</strong>, las vistas pre-filtradas y SCD Tipo 2 hacen la fuga físicamente imposible (<strong>0 fugas en los 3 modelos</strong>).`,
          pills: `<span class="badge ok">Opus/Haiku Gold: OK</span><span class="badge warn">Sonnet Gold: fuga sutil</span><span class="badge ok">Ontología: 0 fugas 3/3</span>`,
        },
      ];
      el.innerHTML = items.map(it => `
        <div class="audit-item">
          <div class="audit-head"><span>${it.title}</span>${it.badge}</div>
          <div class="audit-body">${it.body}</div>
          <div class="audit-pills">${it.pills}</div>
        </div>
      `).join("");
    }

    function renderAll() {
      renderControls();
      const recs = filteredRecords();
      const groups = aggregateGroups(recs);
      renderHeroAndHypotheses(recs, groups);
      renderLayerLines(groups);
      renderPareto(groups);
      renderAccuracy(groups);
      renderCost(groups);
      renderCostPerPass(groups);
      renderCacheSavings(groups);
      renderTokens(groups);
      renderLatency(groups);
      renderHeatmap(recs, groups);
      renderForensicAudit();
      renderFooter();
    }

    document.querySelectorAll("#layer-score-toggle button").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll("#layer-score-toggle button").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        state.layerScoreMode = btn.dataset.lmode;
        renderLayerLines(aggregateGroups(filteredRecords()));
      };
    });

    document.querySelectorAll("#cost-scale-toggle button").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll("#cost-scale-toggle button").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        state.costScale = btn.dataset.scale;
        renderCost(aggregateGroups(filteredRecords()));
      };
    });

    document.querySelectorAll("#heatmap-metric-toggle button").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll("#heatmap-metric-toggle button").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        state.heatmapMetric = btn.dataset.metric;
        const recs = filteredRecords();
        renderHeatmap(recs, aggregateGroups(recs));
      };
    });

    renderAll();
  </script>
</body>
</html>
"""


def build_dashboard(out_html: Path = DEFAULT_OUT_HTML) -> dict[str, Any]:
    payload = load_v3_experiments()
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", json.dumps(payload, ensure_ascii=False))
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    if WEB_CHARTS_HTML.parent.exists():
        shutil.copy2(out_html, WEB_CHARTS_HTML)
    return {
        "output_html": str(out_html),
        "web_copy": str(WEB_CHARTS_HTML) if WEB_CHARTS_HTML.exists() else None,
        "models_present": payload["models_present"],
        "suites_present": payload["suites_present"],
        "sessions_count": len(payload["sessions"]),
        "records_count": len(payload["records"]),
    }


if __name__ == "__main__":
    info = build_dashboard()
    print(json.dumps(info, indent=2, ensure_ascii=False))
