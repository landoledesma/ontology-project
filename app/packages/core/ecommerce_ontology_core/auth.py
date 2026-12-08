from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Mapping

from ecommerce_ontology_core.models import VALID_ROLES, Role, SessionContext
from ecommerce_ontology_core.settings import Settings, get_settings


class AuthError(PermissionError):
    """Raised when session authentication or role validation fails."""


class AuthPort(ABC):
    @abstractmethod
    def authenticate(self, headers: Mapping[str, str]) -> SessionContext: ...


class LocalHeaderAuthProvider(AuthPort):
    """Local session provider using HTTP headers; swappable for Entra ID JWT."""

    def __init__(self, default_store_id: str = "taller-brumaveta") -> None:
        self.default_store_id = default_store_id

    def authenticate(self, headers: Mapping[str, str]) -> SessionContext:
        lowered = {k.lower(): v for k, v in headers.items()}
        raw_role = lowered.get("x-ontology-role", "").strip()
        if raw_role not in VALID_ROLES:
            raise AuthError(
                f"Rol inválido o ausente: {raw_role!r}. Roles permitidos: {', '.join(VALID_ROLES)}"
            )
        role: Role = raw_role  # type: ignore[assignment]
        store_id = lowered.get("x-ontology-store", self.default_store_id).strip() or self.default_store_id
        user_id = lowered.get("x-ontology-user", f"demo-{role.lower()}").strip() or f"demo-{role.lower()}"
        return SessionContext(
            user_id=user_id,
            store_id=store_id,
            role=role,
            auth_provider="local_header",
        )


class EntraIdAuthProvider(AuthPort):
    """Placeholder contract for Azure Entra ID JWT validation in cloud pilot."""

    def authenticate(self, headers: Mapping[str, str]) -> SessionContext:
        auth = {k.lower(): v for k, v in headers.items()}.get("authorization", "")
        if not auth.startswith("Bearer "):
            raise AuthError("Se requiere token Bearer de Entra ID.")
        raise AuthError(
            "EntraIdAuthProvider requiere configuración de JWKS/Tenant en Azure Container Apps."
        )


def get_auth_provider(settings: Settings | None = None) -> AuthPort:
    cfg = settings or get_settings()
    if cfg.auth_mode == "entra_id":
        return EntraIdAuthProvider()
    return LocalHeaderAuthProvider(default_store_id=cfg.default_store_id)
