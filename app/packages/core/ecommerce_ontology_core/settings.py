from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(APP_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Storage
    storage_backend: Literal["azurite", "local_fs"] = Field(default="azurite")
    azure_storage_connection_string: str = Field(
        default=(
            "DefaultEndpointsProtocol=http;"
            "AccountName=devstoreaccount1;"
            "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
            "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
        )
    )
    local_storage_root: str = Field(default=str(APP_ROOT / ".local_storage"))
    cache_dir: str = Field(default=str(APP_ROOT / ".cache"))

    # Database
    database_url: str = Field(
        default="postgresql://ecommerce_ontology:ecommerce_ontology_dev@127.0.0.1:5432/ecommerce_ontology"
    )

    # Dataset & Store
    dataset_zip_path: str = Field(
        default=str(APP_ROOT.parent / "demo" / "dataset" / "brumaveta-raw.zip")
    )
    default_store_id: str = Field(default="taller-brumaveta")

    # LLM / ModelFactory
    llm_provider: Literal["mock", "anthropic", "gemini", "azure_foundry", "vertex", "vercel"] = Field(
        default="mock"
    )
    llm_model: str = Field(default="mock-analyst-v1")
    agent_max_tokens: int = Field(default=300000)

    # Anthropic Direct API (Claude Haiku 5.5 / Sonnet 5.5)
    anthropic_api_key: str = Field(default="")
    anthropic_model: str = Field(default="claude-haiku-5-5")
    anthropic_prompt_cache: Literal["", "5m", "1h"] = Field(default="5m")

    # Google AI Studio (Gemini Developer API)
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-4-hydrogen")
    gemini_thinking_level: Literal["", "low", "medium", "high", "xhigh"] = Field(default="low")

    # Microsoft Foundry (Azure AI Foundry - soporta Claude Haiku 5.5 y OpenAI GPT-6 Luna)
    azure_foundry_endpoint: str = Field(default="")
    azure_foundry_api_key: str = Field(default="")
    azure_foundry_api_version: str = Field(default="2024-10-21")
    azure_foundry_deployment: str = Field(default="claude-haiku-5-5")
    azure_foundry_api_format: Literal["auto", "anthropic", "openai"] = Field(default="auto")

    vertex_project_id: str = Field(default="")
    vertex_location: str = Field(default="us-central1")
    vertex_model: str = Field(default="gemini-2.5-pro")

    vercel_ai_gateway_api_key: str = Field(default="")
    vercel_ai_gateway_base_url: str = Field(default="https://ai-gateway.vercel.sh/v1")
    vercel_ai_gateway_model: str = Field(default="openai/gpt-4.1")

    # Auth & API
    auth_mode: Literal["local_header", "entra_id"] = Field(default="local_header")
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)

    # Optional observability (Langfuse via OpenTelemetry OTLP)
    otel_exporter_otlp_endpoint: str = Field(default="")
    langfuse_host: str = Field(default="https://cloud.langfuse.com")
    langfuse_public_key: str = Field(default="")
    langfuse_secret_key: str = Field(default="")

    def resolve_dataset_zip(self) -> Path:
        p = Path(self.dataset_zip_path)
        if not p.is_absolute():
            p = (APP_ROOT / p).resolve()
        return p

    def resolve_local_storage(self) -> Path:
        p = Path(self.local_storage_root)
        if not p.is_absolute():
            p = (APP_ROOT / p).resolve()
        return p

    def resolve_cache_dir(self) -> Path:
        p = Path(self.cache_dir)
        if not p.is_absolute():
            p = (APP_ROOT / p).resolve()
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
