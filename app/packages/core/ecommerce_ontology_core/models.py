from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["Finanzas", "Compras", "Marketing", "Soporte"]
AgentMode = Literal["ontologia", "text_to_sql_gold", "text_to_sql_silver", "text_to_sql"]
CanonicalAgentMode = Literal["ontologia", "text_to_sql_gold", "text_to_sql_silver"]
StorageContainer = Literal["bronze", "silver", "gold", "evidencia"]

VALID_ROLES: tuple[Role, ...] = ("Finanzas", "Compras", "Marketing", "Soporte")
VALID_MODES: tuple[AgentMode, ...] = ("ontologia", "text_to_sql_gold", "text_to_sql_silver", "text_to_sql")


def normalize_agent_mode(mode: str) -> CanonicalAgentMode:
    """Normalize AgentMode, mapping legacy alias 'text_to_sql' -> 'text_to_sql_silver'."""
    m = mode.strip().lower()
    if m == "text_to_sql":
        return "text_to_sql_silver"
    if m in ("ontologia", "text_to_sql_gold", "text_to_sql_silver"):
        return m  # type: ignore[return-value]
    raise ValueError(f"Modo invalido: {mode!r}. Permitidos: {', '.join(VALID_MODES)}")

DEFAULT_STORE_ID = "taller-brumaveta"
CUT_BEFORE = "2026-11-23T14:00:00Z"
CUT_AFTER = "2026-11-23T18:30:00Z"
DEFAULT_LATEST_CUT = CUT_AFTER

GRAPH_URI_PREFIX = "https://ecommerce-ontology.example/brumaveta/"
ONTOLOGY_URI_PREFIX = "https://ecommerce-ontology.example/ontology#"


def tenant_graph_uri(store_id: str = DEFAULT_STORE_ID) -> str:
    slug = store_id.strip().lower().replace("_", "-")
    return f"https://ecommerce-ontology.example/tenant/{slug}"


def normalize_cut(cut_t: str) -> str:
    """Normalize ISO-8601 UTC cut timestamp to canonical YYYY-MM-DDTHH:MM:SSZ."""
    raw = cut_t.strip()
    if raw in ("2026-11-23T1400Z", "2026-11-23T14:00Z", "2026-11-23T140000Z"):
        return CUT_BEFORE
    if raw in ("2026-11-23T1830Z", "2026-11-23T18:30Z", "2026-11-23T183000Z"):
        return CUT_AFTER
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def cut_slug(cut_t: str) -> str:
    """Convert canonical cut timestamp into compact graph slug, e.g. corte-20261123T1400Z."""
    canonical = normalize_cut(cut_t)
    dt = datetime.fromisoformat(canonical.replace("Z", "+00:00")).astimezone(timezone.utc)
    return f"corte-{dt.strftime('%Y%m%dT%H%MZ')}"


def cut_graph_uri(cut_t: str) -> str:
    return f"{GRAPH_URI_PREFIX}{cut_slug(cut_t)}"


class SessionContext(BaseModel):
    user_id: str = Field(default="demo-user")
    store_id: str = Field(default="taller-brumaveta")
    role: Role
    auth_provider: str = Field(default="local_header")


class EvidenceLocator(BaseModel):
    evidence_id: str
    container: StorageContainer = "evidencia"
    path: str
    source_path: str
    locator_type: Literal[
        "csv_row",
        "tsv_row",
        "jsonl_line",
        "json_path",
        "pdf_page",
        "markdown_section",
    ]
    row_number: int | None = None
    page_number: int | None = None
    section: str | None = None
    sha256: str | None = None
    known_at: str
    extracted_at: str
    allowed_roles: list[Role] = Field(
        default_factory=lambda: ["Finanzas", "Compras", "Marketing", "Soporte"]
    )
    summary: str = ""


class Citation(BaseModel):
    evidence_id: str
    source_path: str
    locator: str
    known_at: str
    excerpt: str = ""


class MetricResult(BaseModel):
    metric: str
    value: Any
    unit: str
    source_currency: str | None = None
    reporting_currency: str | None = None
    grain: str
    cut_t: str
    freshness_at: str
    assumptions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    status: Literal["ok", "pending", "denied"] = "ok"
    notes: str | None = None


class RunResult(BaseModel):
    question: str
    store_id: str
    role: Role
    cut_t: str
    mode: AgentMode
    provider: str
    model: str
    status: Literal["ok", "denied", "pending", "error"] = "ok"
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    unit_currency: str = "unidades / USD"
    freshness: str = ""
    assumptions: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    pending_decision: str | None = None
    is_projection: bool = False
    tool_calls: list[str] = Field(default_factory=list)
    denial_reason: str | None = None


class ActionProposal(BaseModel):
    proposal_id: str | None = None
    store_id: str
    role: Role
    cut_t: str
    title: str
    description: str
    status: Literal["proposed", "approved", "rejected"] = "proposed"
    evidence_ids: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


def to_decimal_str(value: Decimal | int | float | str, places: int = 2) -> str:
    d = Decimal(str(value))
    q = Decimal("1." + "0" * places) if places > 0 else Decimal("1")
    return str(d.quantize(q))
