from __future__ import annotations

import base64
import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Iterator

import httpx

from ecommerce_ontology_core.pricing import langfuse_custom_model_definitions
from ecommerce_ontology_core.settings import Settings, get_settings

_CONFIGURED_SIGNATURE: str | None = None
_PRICING_SYNCED_SIGNATURE: str | None = None
_TRACER_PROVIDER: Any = None

_TRACE_ATTRS_CTX: ContextVar[dict[str, Any] | None] = ContextVar("ecom_ontology_langfuse_trace_attrs", default=None)

_DUPLICATE_LLM_SDK_SCOPES = frozenset({"com.anthropic.sdk.python"})


class _DeduplicatingSpanExporter:
    """Drops redundant LLM SDK spans already captured at the pydantic-ai layer."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def export(self, spans: Any) -> Any:
        filtered = [
            sp
            for sp in spans
            if getattr(getattr(sp, "instrumentation_scope", None), "name", None)
            not in _DUPLICATE_LLM_SDK_SCOPES
        ]
        if not filtered:
            from opentelemetry.sdk.trace.export import SpanExportResult

            return SpanExportResult.SUCCESS
        return self._inner.export(filtered)

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


class _LangfuseContextSpanProcessor:
    """Propagates Langfuse trace-level attributes (name, session, user, tags) onto every child span."""

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        attrs = _TRACE_ATTRS_CTX.get()
        if not attrs:
            return
        for key, value in attrs.items():
            if value is not None:
                try:
                    span.set_attribute(key, value)
                except Exception:
                    pass

    def _on_ending(self, span: Any) -> None:
        return None

    def on_end(self, span: Any) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def _langfuse_auth_headers(cfg: Settings) -> tuple[str, dict[str, str]] | None:
    pk = cfg.langfuse_public_key.strip()
    sk = cfg.langfuse_secret_key.strip()
    if not (pk and sk):
        return None
    base_host = (cfg.langfuse_host.strip() or "https://cloud.langfuse.com").rstrip("/")
    auth_b64 = base64.b64encode(f"{pk}:{sk}".encode("utf-8")).decode("ascii")
    return base_host, {"Authorization": f"Basic {auth_b64}"}


def configure_observability(settings: Settings | None = None) -> bool:
    """Configure OpenTelemetry OTLP export to Langfuse (or generic OTLP endpoint) and instrument Pydantic AI.

    Activates automatically when LANGFUSE_PUBLIC_KEY + LANGFUSE_SECRET_KEY (or OTEL_EXPORTER_OTLP_ENDPOINT)
    are set in .env. Safe idempotent no-op when unconfigured (e.g. offline pytest).
    """
    global _CONFIGURED_SIGNATURE, _TRACER_PROVIDER
    cfg = settings or get_settings()

    pk = cfg.langfuse_public_key.strip()
    sk = cfg.langfuse_secret_key.strip()
    otlp_override = cfg.otel_exporter_otlp_endpoint.strip()

    if not ((pk and sk) or otlp_override):
        return False

    if pk and sk:
        base_host = (cfg.langfuse_host.strip() or "https://cloud.langfuse.com").rstrip("/")
        endpoint = f"{base_host}/api/public/otel/v1/traces"
        sig = f"langfuse:{endpoint}:{pk}"
        auth_b64 = base64.b64encode(f"{pk}:{sk}".encode("utf-8")).decode("ascii")
        headers = {
            "Authorization": f"Basic {auth_b64}",
            "x-langfuse-ingestion-version": "4",
        }
    else:
        endpoint = otlp_override
        sig = f"otlp:{endpoint}"
        headers = {}

    if _CONFIGURED_SIGNATURE == sig:
        return True

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from pydantic_ai import Agent

    # Disable Anthropic SDK's built-in OpenTelemetry spans so pydantic-ai remains the single source of LLM generation spans.
    os.environ["ANTHROPIC_OPEN_TELEMETRY"] = "false"

    resource = Resource.create(
        {
            "service.name": "ecommerce-ontology-poc",
            "service.environment": "local-poc",
        }
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(_LangfuseContextSpanProcessor())
    exporter = _DeduplicatingSpanExporter(OTLPSpanExporter(endpoint=endpoint, headers=headers))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    Agent.instrument_all()

    _TRACER_PROVIDER = provider
    _CONFIGURED_SIGNATURE = sig
    if pk and sk:
        ensure_langfuse_model_pricing(cfg)
    return True


def ensure_langfuse_model_pricing(
    settings: Settings | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Idempotently register Claude 5.5 custom model pricing tiers in Langfuse via /api/public/models.

    Ensures Langfuse natively calculates USD costs (including prompt cache reads/writes) for
    claude-haiku-5-5, claude-sonnet-5-5, and claude-opus-5-5 without manual UI setup.
    """
    global _PRICING_SYNCED_SIGNATURE
    cfg = settings or get_settings()
    auth = _langfuse_auth_headers(cfg)
    if auth is None:
        return {"configured": False, "created": [], "existing": [], "errors": []}

    base_host, headers = auth
    sig = f"{base_host}:{cfg.langfuse_public_key.strip()}"
    if not force and _PRICING_SYNCED_SIGNATURE == sig:
        return {"configured": True, "skipped": True, "created": [], "existing": [], "errors": []}

    existing_custom: set[str] = set()
    errors: list[str] = []
    try:
        page = 1
        while True:
            resp = httpx.get(
                f"{base_host}/api/public/models",
                params={"limit": 100, "page": page},
                headers=headers,
                timeout=8.0,
            )
            if resp.status_code != 200:
                errors.append(f"GET /api/public/models -> {resp.status_code}")
                break
            body = resp.json()
            for item in body.get("data", []):
                if not item.get("isLangfuseManaged", True):
                    name = str(item.get("modelName") or "").strip().lower()
                    if name:
                        existing_custom.add(name)
            total_pages = int((body.get("meta") or {}).get("totalPages") or 1)
            if page >= total_pages:
                break
            page += 1
    except Exception as exc:
        return {"configured": True, "created": [], "existing": [], "errors": [str(exc)[:240]]}

    created: list[str] = []
    already_present: list[str] = []
    json_headers = {**headers, "Content-Type": "application/json"}
    for spec in langfuse_custom_model_definitions():
        mname = str(spec["modelName"])
        if mname.lower() in existing_custom:
            already_present.append(mname)
            continue
        try:
            r_post = httpx.post(
                f"{base_host}/api/public/models",
                headers=json_headers,
                json=spec,
                timeout=8.0,
            )
            if 200 <= r_post.status_code < 300:
                created.append(mname)
            else:
                errors.append(f"POST {mname} -> {r_post.status_code}: {r_post.text[:220]}")
        except Exception as exc:
            errors.append(f"POST {mname} -> {str(exc)[:220]}")

    if not errors:
        _PRICING_SYNCED_SIGNATURE = sig
    return {
        "configured": True,
        "created": created,
        "existing": already_present,
        "errors": errors,
    }


@dataclass
class TraceHandle:
    trace_id: str | None = None
    span: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def set_output(self, payload: Any) -> None:
        if self.span is None:
            return
        try:
            serialized = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
            self.span.set_attribute("langfuse.trace.output", serialized[:12000])
            self.span.set_attribute("langfuse.observation.output", serialized[:12000])
        except Exception:
            pass

    def set_metadata(self, extra: dict[str, Any]) -> None:
        if self.span is None:
            return
        for key, val in extra.items():
            if val is None:
                continue
            try:
                attr_val = val if isinstance(val, (str, int, float, bool)) else json.dumps(val, ensure_ascii=False, default=str)
                self.span.set_attribute(f"langfuse.trace.metadata.{key}", attr_val)
            except Exception:
                pass


@contextmanager
def langfuse_trace_context(
    settings: Settings | None,
    *,
    name: str,
    session_id: str | None = None,
    user_id: str | None = None,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    input_payload: Any = None,
) -> Iterator[TraceHandle]:
    """Create a root OpenTelemetry span carrying Langfuse semantic attributes and returning its 32-hex trace_id."""
    if not configure_observability(settings):
        yield TraceHandle(trace_id=None, span=None)
        return

    from opentelemetry import trace

    propagated: dict[str, Any] = {"langfuse.trace.name": name}
    if session_id:
        propagated["langfuse.session.id"] = session_id
    if user_id:
        propagated["langfuse.user.id"] = user_id
    if tags:
        propagated["langfuse.trace.tags"] = [str(t) for t in tags if t]

    token = _TRACE_ATTRS_CTX.set(propagated)
    tracer = trace.get_tracer("ecommerce_ontology.analyst")
    try:
        with tracer.start_as_current_span(name) as span:
            ctx = span.get_span_context()
            trace_id_hex = format(ctx.trace_id, "032x") if ctx and ctx.trace_id else None
            handle = TraceHandle(trace_id=trace_id_hex, span=span)
            if input_payload is not None:
                try:
                    serialized_in = (
                        input_payload
                        if isinstance(input_payload, str)
                        else json.dumps(input_payload, ensure_ascii=False, default=str)
                    )
                    span.set_attribute("langfuse.trace.input", serialized_in[:12000])
                    span.set_attribute("langfuse.observation.input", serialized_in[:12000])
                except Exception:
                    pass
            if metadata:
                handle.set_metadata(metadata)
            yield handle
    finally:
        _TRACE_ATTRS_CTX.reset(token)


def record_langfuse_score(
    settings: Settings | None = None,
    *,
    trace_id: str | None,
    name: str,
    value: float | int | str,
    data_type: str = "NUMERIC",
    comment: str | None = None,
) -> bool:
    """Attach an evaluation score to an existing Langfuse trace via /api/public/scores."""
    if not trace_id:
        return False
    cfg = settings or get_settings()
    auth = _langfuse_auth_headers(cfg)
    if auth is None:
        return False
    base_host, headers = auth
    payload: dict[str, Any] = {
        "traceId": trace_id,
        "name": name,
        "value": value,
        "dataType": data_type,
    }
    if comment:
        payload["comment"] = comment[:1000]
    try:
        resp = httpx.post(
            f"{base_host}/api/public/scores",
            headers={**headers, "Content-Type": "application/json"},
            json=payload,
            timeout=10.0,
        )
        return 200 <= resp.status_code < 300
    except Exception:
        return False


def verify_langfuse_connection(settings: Settings | None = None) -> dict[str, Any]:
    """Check Langfuse health and API key validity."""
    cfg = settings or get_settings()
    auth = _langfuse_auth_headers(cfg)
    if auth is None:
        return {"configured": False, "healthy": False, "auth_ok": False}
    base_host, headers = auth
    health_ok = False
    auth_ok = False
    projects_count = 0
    try:
        h = httpx.get(f"{base_host}/api/public/health", timeout=5.0)
        health_ok = h.status_code == 200
    except Exception:
        pass
    try:
        p = httpx.get(f"{base_host}/api/public/projects", headers=headers, timeout=5.0)
        auth_ok = p.status_code == 200
        if auth_ok:
            projects_count = len(p.json().get("data", []))
    except Exception:
        pass
    return {
        "configured": True,
        "host": base_host,
        "healthy": health_ok,
        "auth_ok": auth_ok,
        "projects_count": projects_count,
    }


def flush_observability(timeout_millis: int = 10000) -> None:
    """Force-flush pending OpenTelemetry spans to Langfuse before CLI exit."""
    if _TRACER_PROVIDER is not None:
        try:
            _TRACER_PROVIDER.force_flush(timeout_millis=timeout_millis)
        except Exception:
            pass
